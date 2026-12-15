from __future__ import annotations

import os
import queue
import threading
import time
from pathlib import Path
from datetime import date
from collections import deque
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

import cv2

try:
    import serial
except Exception:
    serial = None

try:
    cv2.setNumThreads(1)
except Exception:
    pass

from vision.camera import CameraManager
from vision.config import load_config
from vision.inspection import Inspector
from vision.model_registry import ModelRegistry

from utils.logger import logger, configure_logger
from utils.thread_monitor import ThreadMonitor

from services.shift_service import ShiftServiceMixin

from services import (
    UIServiceMixin,
    SettingsServiceMixin,
    CameraServiceMixin,
    FocusServiceMixin,
    SerialServiceMixin,
    USBMonitorServiceMixin,
    HeartbeatServiceMixin,
    LineManagerMixin,
)


class TuboVisionApp(
    ShiftServiceMixin,
    FocusServiceMixin,
    UIServiceMixin,
    SettingsServiceMixin,
    CameraServiceMixin,
    SerialServiceMixin,
    USBMonitorServiceMixin,
    HeartbeatServiceMixin,
    LineManagerMixin,
):

    def __init__(self, root: tk.Tk):
        app_init_started = time.perf_counter()
        self.root = root

        phase_started = time.perf_counter()
        self.cfg = load_config()
        self._startup_phase_timings = {
            "load_config": (time.perf_counter() - phase_started) * 1000.0
        }
        self._startup_slow_threshold_ms = 120.0

        # Versão interna da camada de recuperação de câmera.
        self.camera_recovery_version = "018.3.3"

        # Diagnóstico industrial do TuboVision.
        # Gera ai_module/logs/runtime.log e ai_module/logs/error.log.
        try:
            configure_logger(self.cfg.root_dir)
            logger.info("APP", f"Iniciando TuboVision | {self.cfg.instance.name} | {self.cfg.instance.id}")
        except Exception:
            pass

        # Proteção contra abrir a mesma linha duas vezes.
        # O launcher pode ser clicado mais de uma vez ou chamado novamente pelo operador;
        # nesse caso a Linha 1 não deve abrir duplicada. A Linha 2 continua podendo abrir
        # normalmente pelo botão Nova linha, porque usa outro instance_id.
        self._single_instance_duplicate = False
        self._single_instance_mutex_handle = None
        if not self._acquire_single_instance_guard():
            self._single_instance_duplicate = True
            try:
                self.root.after(50, self.root.destroy)
            except Exception:
                pass
            return

        phase_started = time.perf_counter()
        self.registry = ModelRegistry(self.cfg)
        self._startup_phase_timings["model_registry"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self.inspector = Inspector(self.cfg, self.registry)
        self._startup_phase_timings["inspector_init"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self.camera_manager = CameraManager(self.cfg)
        self._startup_phase_timings["camera_manager_init"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        self.root.title(f"TuboVision | {self.cfg.instance.name}")

        phase_started = time.perf_counter()
        self._configure_window()
        self._startup_phase_timings["configure_window"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._configure_professional_theme()
        self._startup_phase_timings["configure_theme"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        # Atualização 018.1:
        # fila única/coalescente para impedir workers de acessar Tkinter.
        phase_started = time.perf_counter()
        self._init_ui_dispatcher()
        self._startup_phase_timings["init_ui_dispatcher"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        # Atualização 018.3.3 — estados centrais do Slow Function Detector.
        self.slow_detector_version = "018.3.3"
        self.slow_piece_lock = threading.Lock()
        self.slow_piece_timings = {}
        self.slow_detector_enabled = True
        self.slow_detector_warn_ms = 250.0
        self.slow_detector_error_ms = 1000.0
        self.slow_detector_last_main_delay_ms = 0.0
        self.slow_detector_last_main_delay_ts = 0.0
        self.slow_detector_last_piece_id = None

        self.current_frame = None
        self.preview_after_id = None
        self.preview_photo = None

        # Geometria estável do preview.
        # O tamanho só muda quando o viewport físico da câmera muda.
        self.preview_size_cache = None
        self.preview_size_cache_ts = 0.0

        # Blindagem da câmera/USB:
        # a leitura da câmera fica em uma thread separada, e a interface Tkinter
        # apenas consome o último frame válido. Assim uma falha de USB/OpenCV
        # não congela a tela nem derruba o sistema durante a produção.
        self.camera_io_lock = threading.RLock()
        self.camera_frame_lock = threading.Lock()
        self.camera_worker_stop_event = threading.Event()
        self.camera_worker_thread = None
        self.camera_reader_generation = 0
        self.camera_recovery_attempts = 0
        self.camera_latest_raw_frame = None
        self.camera_latest_frame_ts = 0.0
        self.camera_last_error = ""
        self.camera_last_status_update_ts = 0.0
        self.camera_reader_started = False
        self.camera_reopen_failures = 0
        self.camera_black_frame_count = 0
        self.camera_blank_start_ts = 0.0
        self.camera_auto_fallback_indices_tried = set()

        # Atualização 018.2 — Camera Recovery Industrial.
        #
        # Estados compartilhados com camera_service.py:
        # - somente um recovery pode rodar por vez;
        # - cada nova tentativa invalida gerações antigas;
        # - o fechamento pode cancelar o backoff imediatamente;
        # - a câmera configurada não é trocada automaticamente;
        # - o último frame válido permanece disponível durante a recuperação.
        self.camera_recovery_lock = threading.Lock()
        self.camera_recovery_cancel_event = threading.Event()
        self.camera_recovery_thread = None
        self.camera_recovery_generation = 0
        self.camera_recovery_reason = ""
        self.camera_recovery_max_attempts = 5
        self.camera_reconnect_in_progress = False
        self.camera_last_reopen_ts = 0.0
        self.camera_reconnect_cooldown_sec = 2.0

        # Watchdog de travamento de imagem:
        # em algumas webcams/USB o cap.read() continua retornando "ok",
        # mas entrega exatamente o mesmo frame por vários segundos depois
        # de um acionamento físico/ruído elétrico. Visualmente parece que
        # o sistema travou e ele perde a próxima peça. O watchdog detecta
        # frame congelado e reabre a câmera em segundo plano, sem bloquear
        # a inspeção nem a interface.
        self.camera_frozen_watchdog_enabled = True
        self.camera_frozen_last_small_gray = None
        self.camera_frozen_same_frames = 0
        self.camera_frozen_frames_to_recover = 90  # ~3s em 30 FPS
        self.camera_frozen_diff_threshold = 0.02
        self.camera_frozen_last_recover_ts = 0.0
        self.camera_frozen_recover_cooldown_sec = 6.0

        # Plano B: a tela inicial de Visão deve abrir limpa, focada na inspeção.
        # Os painéis de configuração ficam ocultos e aparecem somente quando
        # o operador clicar nos menus laterais Modelos/Config/Ajuste.
        self.show_startup_config_panel = False

        # Ajustes reais da imagem da câmera, salvos pela própria tela.
        # Esses valores são aplicados no frame exibido e também no frame usado
        # para detecção/inspeção, quando "Usar na inspeção" estiver ativo.
        self.image_settings_file = self.cfg.root_dir / "configs" / "camera_image_settings.json"
        self.image_settings = self._load_camera_image_settings()
        self.image_brightness_var = tk.DoubleVar(value=float(self.image_settings.get("brightness", 0.0)))
        self.image_contrast_var = tk.DoubleVar(value=float(self.image_settings.get("contrast", 100.0)))
        self.image_saturation_var = tk.DoubleVar(value=float(self.image_settings.get("saturation", 100.0)))
        self.image_gamma_var = tk.DoubleVar(value=float(self.image_settings.get("gamma", 100.0)))
        self.image_sharpness_var = tk.DoubleVar(value=float(self.image_settings.get("sharpness", 0.0)))
        self.image_apply_to_inspection_var = tk.BooleanVar(
            value=bool(self.image_settings.get("apply_to_inspection", True))
        )

        # Controle de foco da câmera.
        # Algumas webcams voltam a ligar o autofocus sozinhas e a imagem fica
        # embasada durante a inspeção. O padrão agora é manter o foco travado
        # e bloquear a inspeção automática enquanto o frame estiver sem nitidez.
        self.camera_focus_lock_enabled_var = tk.BooleanVar(
            value=bool(self.image_settings.get("camera_focus_lock_enabled", True))
        )
        self.camera_blur_guard_enabled_var = tk.BooleanVar(
            value=bool(self.image_settings.get("camera_blur_guard_enabled", True))
        )
        self.camera_blur_min_score_var = tk.DoubleVar(
            value=float(self.image_settings.get("camera_blur_min_score", 18.0))
        )
        self.camera_focus_status_var = tk.StringVar(value="Foco travado: ativo")
        self.last_focus_lock_apply_ts = 0.0
        self.last_focus_warning_ts = 0.0
        self.last_focus_score = 0.0
        # Autofoco inteligente de inicialização:
        # ao abrir o sistema, a câmera precisa procurar foco primeiro.
        # Só depois de a imagem ficar nítida o sistema tenta travar o foco.
        self.camera_autofocus_until_ts = 0.0
        self.camera_autofocus_active = False
        self.camera_focus_good_frames = 0
        self.camera_focus_startup_seconds = 8.0
        self.camera_focus_retry_seconds = 5.0
        # A câmera estava "caçando foco" durante a produção. Agora o sistema
        # só trava o foco depois de vários frames bons e só tenta uma nova busca
        # quando a imagem ficar ruim por muitos frames seguidos.
        self.camera_focus_good_frames_required = 12
        self.camera_last_autofocus_apply_ts = 0.0
        self.camera_focus_score_ema = 0.0
        self.camera_blurry_consecutive_frames = 0
        self.camera_focus_recovery_cooldown_sec = 30.0
        self.camera_focus_blurry_frames_to_retry = 45
        self.camera_last_focus_recovery_ts = 0.0

        self.auto_mode = tk.BooleanVar(value=False)

        # Atualização 020 — intertravamento físico de emergência.
        # Quando o botão do Arduino correspondente à linha é acionado:
        # - o modo automático é desligado;
        # - nenhuma nova inspeção pode iniciar;
        # - filas e resultados pendentes são descartados;
        # - a liberação não rearma automaticamente a produção.
        self.emergency_inspection_interlock_active = False
        self.emergency_inspection_interlock_side = ""
        self.emergency_inspection_generation = 0
        self.emergency_inspection_last_reason = ""

        # Câmera da linha atual:
        # - Se a linha foi aberta com --camera/TUBOVISION_CAMERA_INDEX, usa esse índice;
        # - Caso contrário, carrega a última câmera escolhida e salva para esta linha;
        # - O operador sempre pode trocar pelo menu Config > Câmera.
        try:
            env_camera_index = os.getenv("TUBOVISION_CAMERA_INDEX")
            initial_camera_index = int(env_camera_index) if env_camera_index not in (None, "") else int(self.camera_manager.load_selected_index())
        except Exception:
            initial_camera_index = int(getattr(self.cfg.camera, "index", 0) or 0)
        self.selected_camera = tk.IntVar(value=initial_camera_index)
        self.selected_model = tk.StringVar(value=self.registry.get_selected_model())
        self.selected_model_cached = str(self.selected_model.get() or "").strip()
        self.available_models_cache = []
        self.available_models_cache_ts = 0.0
        self.last_dashboard_publish_key = ""
        self.active_model_display = tk.StringVar(value=f"Modelo ativo: {self.selected_model.get() or 'Nenhum'}")
        self.reference_count_var = tk.StringVar(value="Referências do modelo: 0")
        self.model_reference_preview_info_var = tk.StringVar(value="Miniatura da 1ª referência: indisponível")
        self.model_reference_preview_photo = None
        self.model_reference_preview_label = None
        # Miniatura rápida no cabeçalho da tela principal, ao lado do modelo ativo.
        self.header_reference_preview_photo = None
        self.header_reference_preview_label = None
        self.selected_model.trace_add("write", lambda *_: self._on_selected_model_changed_safe())
        self.selected_model.trace_add("write", lambda *_: self._refresh_reference_count())
        self.selected_turno = tk.StringVar(value="1")
        self.shift_status_var = tk.StringVar(value="Turno automático por horário")

        self.status_var = tk.StringVar(value="Pronto")
        self.result_var = tk.StringVar(value="Sem inspeção")
        # Painel "Resultados por ID": só muda quando um ID entra em teste
        # ou quando a inspeção desse ID termina.
        # Não é mais atualizado a cada frame, para evitar texto piscando/oscilando
        # entre "Sem inspeção", "Pendente" e mensagens temporárias.
        self.last_result_panel_piece_id = None
        self.last_result_panel_text = "Sem inspeção"
        self.last_status_text = ""
        self.last_confidence_text = ""
        self.last_parameters_text = ""
        self.ui_waiting_clean = False
        self.ui_piece_present = False
        self.confidence_var = tk.StringVar(
            value=(
                "Último teste: aguardando\n"
                "Confiança: --\n"
                "Similaridade: --\n"
                "Tempo: --"
            )
        )
        self.parameters_var = tk.StringVar(
            value=(
                "Aguardando o primeiro teste.\n"
                "Depois da inspeção, os parâmetros completos da peça aparecerão aqui."
            )
        )
        self.last_inspection_duration_text = ""

        self.total_count = 0
        self.approved_count = 0
        self.rejected_count = 0
        self.counts_var = tk.StringVar(value=self._format_counts())

        # ANDON / ALARME DE REJEITOS:
        # 1) alerta por NG seguidos;
        # 2) alerta por NG total acumulado, mesmo sem serem seguidos.
        # O Arduino mantém vermelho/buzzer até o operador liberar.
        self.andon_reject_threshold = 3  # compatibilidade: usado como limite de NG seguidos
        self.andon_consecutive_reject_threshold = 3
        self.andon_total_reject_threshold = 10
        self.consecutive_rejected_count = 0
        self.andon_alarm_trigger_reason = ""
        self.andon_alarm_active = False
        self.andon_alarm_ack_rejected_count = 0
        self.andon_alarm_ack_total_rejected_count = 0
        self.andon_alarm_stop_event = threading.Event()
        self.andon_alarm_thread = None
        self.andon_alarm_window = None
        self.andon_alarm_blink_interval_sec = 0.45
        # Comandos esperados no Arduino para sinaleira/buzzer:
        # 1 liga vermelho/buzzer | 0 desliga vermelho/buzzer
        # L liga verde           | D desliga verde
        # Comandos ANDON persistentes para o Arduino:
        # ALARME_ON  -> Arduino desliga verde e fica piscando vermelho/buzzer até liberar.
        # ALARME_OFF -> Arduino desliga vermelho/buzzer e volta verde.
        # Mantemos também os comandos antigos 1/0/L/D como fallback/teste manual.
        self.andon_alarm_on_command = "ALARME_ON"
        self.andon_alarm_off_command = "ALARME_OFF"
        self.andon_red_on_command = "1"
        self.andon_red_off_command = "0"
        self.andon_green_on_command = "L"
        self.andon_green_off_command = "D"

        self.auto_item_present = False
        self.auto_frames_with_item = 0
        self.auto_frames_without_item = 0
        self.auto_last_result = None
        self.auto_piece_tested = False
        self.track_results = {}

        # Segurança do braço de rejeito:
        # o comando físico só pode ser enviado uma única vez por ID testado
        # e somente depois que a inspeção desse ID terminar como REPROVADO.
        self.reject_command_sent_piece_ids = set()

        # Rastreamento individual de capilares dentro da ROI.
        # Antes o sistema tratava todos os objetos dentro da ROI como uma peça só.
        # Agora cada capilar recebe um ID temporário, é testado uma única vez
        # e o próximo capilar pode ser testado mesmo que o anterior ainda esteja na ROI.
        self.track_next_id = 1
        self.object_tracks = {}
        self.active_track_id = None
        self.track_max_missing_frames = 1
        self.track_max_distance_px = 140
        # Produção automática:
        # o overlay aparece rápido, mas a inspeção só dispara quando o box da peça
        # está completo e estável por alguns frames. Isso evita inspecionar no
        # momento em que a peça ainda está entrando/virando na ROI.
        self.track_stable_frames_required = 1
        self.track_full_inside_frames_required = 1

        # No ambiente real a peça pode vibrar e a iluminação pode oscilar.
        # Por isso o automático não pode depender de estabilidade perfeita do box,
        # senão fica PENDENTE para sempre. Usamos estabilidade como preferência,
        # mas liberamos por tempo mínimo se a peça estiver completa.
        self.track_bbox_stable_frames_required = 0
        self.track_auto_max_wait_frames = 2

        # ID diário: só é consumido quando a peça é realmente enviada para inspeção.
        # Assim, peças apenas aguardando dentro da ROI não pulam numeração.
        self.daily_piece_id_file = self.cfg.root_dir / "configs" / "daily_piece_ids.json"
        self.daily_piece_id_date = date.today().isoformat()
        self.daily_piece_next_id = self._load_daily_piece_next_id()

        # Ajustes mais conservadores para evitar falso positivo sem peça.
        self.auto_stable_frames_required = 4
        self.auto_exit_frames_required = 2

        # Detecção de presença mais segura:
        # usa a cor cobre/metálica do capilar para evitar que riscos,
        # manchas, sombras ou brilho da esteira azul sejam testados como peça.
        self.presence_min_contour_area = 260
        self.presence_min_mask_pixels = 650
        self.presence_min_bbox_w = 65
        self.presence_min_bbox_h = 16
        self.presence_min_occupancy_ratio = 0.0018
        self.presence_max_occupancy_ratio = 0.22
        self.presence_min_fill_ratio = 0.012

        # Gatilho extra: só testa automaticamente quando a presença estiver forte.
        # Valores maiores reduzem falso objeto por brilho, sombra ou sujeira na esteira.
        self.presence_strong_min_contour_area = 520
        self.presence_strong_min_mask_pixels = 1050
        self.presence_strong_min_bbox_w = 90
        self.presence_strong_min_bbox_h = 18
        self.presence_strong_min_fill_ratio = 0.016
        self.presence_strong_min_occupancy_ratio = 0.0025

        self.is_processing = False
        # Fila real de inspeção: quando uma peça entra no ROI, o sistema cria ID,
        # captura um snapshot imediatamente e coloca na fila. Assim outra peça que
        # entra enquanto a anterior está processando não é perdida.
        self.inspection_queue = deque()
        # Worker único de visão: evita criar uma thread diferente para cada peça.
        self.inspection_worker_queue = queue.Queue(maxsize=16)
        self.inspection_worker_stop_event = threading.Event()
        self.inspection_worker_thread = None
        self.queued_track_ids = set()
        self.processing_track_ids = set()
        self.last_inspection_ts = 0.0
        self.auto_trigger_cooldown_sec = 0.02
        # ============================================================
        # MÃO DE REJEITO / ESTEIRA - CONFIGURAÇÃO PRINCIPAL
        # ============================================================
        # Altere aqui se precisar ajustar a comunicação com o Arduino.
        self.reject_serial_enabled = True

        # Porta principal da mão de rejeito.
        # No PC atual o Arduino NG está na COM4.
        self.reject_serial_port = "COM5"

        # Lista de tentativa automática.
        # Se o Windows mudar a porta ou a COM4 falhar, o sistema tenta COM1 até COM5
        # sem travar a tela.
        self.reject_serial_ports_to_try = ["COM5", "COM3", "COM4", "COM1", "COM2", "COM6"]

        self.reject_serial_baudrate = 115200
        self.reject_serial_command = "ESTEIRA_1_NG"

        # Timeouts curtos para evitar travamento quando o cabo USB/Arduino desconectar.
        self.reject_serial_timeout = 0.20
        self.reject_serial_write_timeout = 1.0
        self.reject_serial_warmup_seconds = 2.0  # usado apenas ao conectar, nunca durante o envio do NG

        # Configurações operacionais salvas pela própria tela do sistema.
        # Não é necessário editar código para ajustar tempo do rejeito ou
        # range de confiança. O arquivo é criado automaticamente em configs/.
        self.inspection_settings_file = self.cfg.root_dir / "configs" / "inspection_settings.json"
        self.inspection_settings = self._load_inspection_settings()

        # >>> COMUNICAÇÃO SERIAL DOS DOIS ARDUINOS <<<
        # Lado A: Arduino da Esteira 1 (padrão COM4 / ESTEIRA_1_NG / ALARME_A_ON/OFF)
        # Lado B: Arduino da Esteira 2 (padrão COM5 / ESTEIRA_2_NG / ALARME_B_ON/OFF)
        # A porta COM e o baudrate são configuráveis pelo menu Config e ficam salvos
        # em configs/inspection_settings.json para carregar automaticamente ao abrir.
        # Padrão atual validado no ngrejeito.py da máquina:
        # Lado A = COM5 | Lado B = COM3 | Baudrate = 115200.
        # Se existir ngrejeito_config.json, ele prevalece sobre o inspection_settings.json.
        ng_cfg = self._load_ngrejeito_serial_config()
        self.reject_serial_port_a = str(ng_cfg.get("lado_a_porta", self.inspection_settings.get("reject_serial_port_a", "COM5")) or "COM5").strip().upper()
        self.reject_serial_port_b = str(ng_cfg.get("lado_b_porta", self.inspection_settings.get("reject_serial_port_b", "COM3")) or "COM3").strip().upper()
        self.reject_serial_baudrate = int(ng_cfg.get("baudrate", self.inspection_settings.get("reject_serial_baudrate", 115200)) or 115200)
        self.reject_active_side = str(self.inspection_settings.get("reject_active_side", "AUTO") or "AUTO").strip().upper()
        if self.reject_active_side not in {"AUTO", "A", "B"}:
            self.reject_active_side = "AUTO"
        self.reject_auto_connect_on_startup = bool(self.inspection_settings.get("reject_auto_connect_on_startup", True))

        self.reject_serial_port_a_var = tk.StringVar(value=self.reject_serial_port_a)
        self.reject_serial_port_b_var = tk.StringVar(value=self.reject_serial_port_b)
        self.reject_serial_baudrate_var = tk.StringVar(value=str(self.reject_serial_baudrate))
        self.reject_active_side_var = tk.StringVar(value=self.reject_active_side)
        self.reject_auto_connect_var = tk.BooleanVar(value=self.reject_auto_connect_on_startup)
        self.reject_serial_status_var = tk.StringVar(value=self._format_reject_serial_status())

        # >>> MONITOR USB / ALERTA DE CONEXÕES <<<
        # Monitora, com tolerância, as conexões USB críticas da linha:
        # câmera da janela atual e Arduinos configurados para Lado A/B.
        # O alerta só aparece depois de falhas consecutivas, para evitar falso
        # positivo por pequena oscilação do Windows/USB.
        self.usb_monitor_enabled = True
        self.usb_monitor_interval_ms = 60000  # monitor leve em segundo plano; sem varredura agressiva para não travar
        # Tempo maior de estabilização para evitar falso alerta logo ao abrir,
        # principalmente porque o Windows demora a liberar câmera/CH340 após reset USB.
        self.usb_monitor_grace_until_ts = 0.0  # não esconde o status inicial; a proteção anti-falso-alerta fica nos contadores
        # Só alerta após várias falhas consecutivas. Não pode acusar queda por uma
        # oscilação curta de leitura, scan de câmera ou porta COM ocupada.
        self.usb_monitor_fail_threshold = 3
        self.usb_monitor_recover_threshold = 2
        self.usb_monitor_last_alert_ts = {}
        self.usb_monitor_alert_cooldown_sec = 90.0
        self.usb_monitor_fail_counts = {"camera": 0, "camera_0": 0, "camera_1": 0, "arduino_a": 0, "arduino_b": 0}
        self.usb_monitor_ok_counts = {"camera": 0, "camera_0": 0, "camera_1": 0, "arduino_a": 0, "arduino_b": 0}
        self.usb_monitor_alert_active = {"camera": False, "camera_0": False, "camera_1": False, "arduino_a": False, "arduino_b": False}
        # Só mostramos popup de queda depois que o dispositivo já ficou OK ao menos uma vez.
        # Isso evita falso alarme quando a COM ainda está subindo ou quando a outra linha ainda não foi aberta.
        self.usb_monitor_ever_ok = {"camera": False, "camera_0": False, "camera_1": False, "arduino_a": False, "arduino_b": False}
        self.usb_monitor_status_var = tk.StringVar(
            value=("Clique em 'Verificar conexões agora' para checar Câmera 0, Câmera 1, Arduino A e Arduino B.")
        )

        # >>> QUANTIDADE DE REJEITOS PARA ACIONAR O ANDON <<<
        # NG seguidos: dispara se houver, por exemplo, 3 peças NG uma atrás da outra.
        # NG total: dispara se houver, por exemplo, 10 NG acumulados no lote/turno,
        # mesmo que eles não sejam seguidos.
        self.andon_consecutive_reject_threshold = int(
            self.inspection_settings.get(
                "andon_consecutive_reject_threshold",
                self.inspection_settings.get("andon_reject_threshold", 3),
            ) or 3
        )
        self.andon_total_reject_threshold = int(
            self.inspection_settings.get("andon_total_reject_threshold", 10) or 10
        )
        self.andon_reject_threshold = self.andon_consecutive_reject_threshold
        self.andon_consecutive_reject_threshold_var = tk.IntVar(value=self.andon_consecutive_reject_threshold)
        self.andon_total_reject_threshold_var = tk.IntVar(value=self.andon_total_reject_threshold)
        self.andon_threshold_status_var = tk.StringVar(
            value=(
                f"Alarme atual: {self.andon_consecutive_reject_threshold} NG seguidos "
                f"ou {self.andon_total_reject_threshold} NG total"
            )
        )
        # Compatibilidade com versões anteriores da tela, caso alguma função antiga acesse este nome.
        self.andon_reject_threshold_var = self.andon_consecutive_reject_threshold_var

        # >>> TEMPO PARA ACIONAR A MÃO DE REJEITO <<<
        # Valor carregado de configs/inspection_settings.json.
        line_model_ops = self._get_line_model_operational_settings()
        self.reject_delay_seconds = float(line_model_ops.get("reject_delay_seconds", self.inspection_settings.get("reject_delay_seconds", 1.0)))
        self.reject_delay_var = tk.DoubleVar(value=self.reject_delay_seconds)

        # >>> TEMPO REAL DO BRAÇO DE REJEITO LIGADO <<<
        # Com os Arduinos novos, o app envia REJEITO_ON, aguarda este tempo
        # em thread separada e depois envia REJEITO_OFF. Assim o tempo não fica
        # preso no delay() do Arduino e pode ser ajustado pela tela Config.
        try:
            ng_reject_time = ng_cfg.get(
                "reject_activation_seconds",
                ng_cfg.get("tempo_braco_ligado", ng_cfg.get("tempo_rejeito_ligado", None)),
            )
        except Exception:
            ng_reject_time = None
        self.reject_activation_seconds = float(
            line_model_ops.get("reject_activation_seconds")
            if line_model_ops.get("reject_activation_seconds") is not None
            else (ng_reject_time if ng_reject_time is not None else self.inspection_settings.get("reject_activation_seconds", 0.5))
        )
        self.reject_activation_seconds = max(0.1, min(8.0, self.reject_activation_seconds))
        self.reject_activation_var = tk.DoubleVar(value=self.reject_activation_seconds)

        self.reject_delay_status_var = tk.StringVar(
            value=(
                f"Atraso: {self.reject_delay_seconds:.1f}s | "
                f"Braço ligado: {self.reject_activation_seconds:.1f}s"
            )
        )

        # >>> TEMPO DE CAPTURA DA INSPEÇÃO APÓS O ID <<<
        # Mantém a lógica original de detecção/ROI, mas permite regular pela tela
        # quanto tempo o sistema deve esperar depois que a peça recebeu ID
        # para capturar o frame usado na comparação visual.
        self.inspection_capture_delay_seconds = float(
            line_model_ops.get("inspection_capture_delay_seconds", self.inspection_settings.get("inspection_capture_delay_seconds", 0.0))
        )
        self.inspection_capture_delay_var = tk.DoubleVar(value=self.inspection_capture_delay_seconds)
        self.inspection_capture_delay_status_var = tk.StringVar(
            value=f"Captura salva: {self.inspection_capture_delay_seconds:.1f}s após ID"
        )

        # >>> RANGE DE CONFIANÇA DA INSPEÇÃO <<<
        # Quando ativo, o sistema aprova somente se a confiança ficar dentro
        # do intervalo configurado na tela. Fora do intervalo, reprova.
        self.confidence_range_enabled_var = tk.BooleanVar(
            value=bool(self.inspection_settings.get("confidence_range_enabled", False))
        )
        self.confidence_min_pct_var = tk.DoubleVar(
            value=float(self.inspection_settings.get("confidence_min_pct", 80.0))
        )
        self.confidence_max_pct_var = tk.DoubleVar(
            value=float(self.inspection_settings.get("confidence_max_pct", 90.0))
        )
        self.confidence_range_status_var = tk.StringVar(value=self._format_confidence_range_status())

        # Controle para ativar/desativar o acionamento físico da mão de rejeito.
        # Quando estiver False, a inspeção continua reprovando normalmente,
        # mas NÃO envia o comando ESTEIRA_1_NG para a esteira.
        self.reject_hand_enabled_var = tk.BooleanVar(value=True)
        self.reject_hand_status_var = tk.StringVar(value="Rejeito NG: ATIVO")

        # Atalhos da tela principal de visão.
        # Esses textos são atualizados somente quando o operador liga/desliga
        # o teste automático ou o braço NG, evitando painel tremendo a cada frame.
        self.main_auto_shortcut_var = tk.StringVar(value="ESTEIRA AUTO: DESLIGADA")
        self.main_reject_shortcut_var = tk.StringVar(value="BRAÇO NG: ON")

        # >>> ALERTA VISUAL DO BOTÃO DE EMERGÊNCIA <<<
        # Fica oculto normalmente e aparece em vermelho quando o Arduino informar
        # EMERGENCY_A_ON / BOTAO_EMERGENCIA_ACIONADO / STATUS com emergência acionada.
        self.emergency_banner_var = tk.StringVar(value="")
        self.emergency_banner_frame = None
        self.emergency_banner_label = None

        # Conexões seriais separadas para os dois Arduinos.
        # Mantemos self.reject_serial por compatibilidade com partes antigas,
        # mas os envios novos usam self.reject_serials["A"] e ["B"].
        self.reject_serial = None
        self.reject_serials = {"A": None, "B": None}
        self.reject_serial_lock = threading.RLock()

        # Heartbeat serial do executável Python para o Arduino.
        # Este controle é independente do heartbeat HTTP usado pela API.
        # O firmware atualizado com APP_HEARTBEAT pertence ao Lado A;
        # o Lado B permanece desabilitado até receber firmware equivalente.
        self.serial_heartbeat_stop_events = {"A": threading.Event(), "B": threading.Event()}
        self.serial_heartbeat_threads = {"A": None, "B": None}
        self.serial_heartbeat_running_by_side = {"A": False, "B": False}
        self.serial_heartbeat_enabled_by_side = {"A": True, "B": True}
        self.serial_heartbeat_interval_sec = 1.0
        self.serial_heartbeat_last_ok_ts_by_side = {"A": 0.0, "B": 0.0}
        self.serial_heartbeat_last_error_log_ts_by_side = {"A": 0.0, "B": 0.0}

        # Bloqueia novos comandos assim que o encerramento central começar.
        # O line_manager.py utiliza esta flag antes de APP_OFFLINE/fechamento da COM.
        self._application_closing = False
        self.reject_serial_connected = False
        self.reject_serial_connected_by_side = {"A": False, "B": False}
        self.reject_serial_last_error = ""
        self.reject_serial_last_error_by_side = {"A": "", "B": ""}
        # Blindagem da serial/Arduino:
        # evita abrir/fechar COM em loop, que pode resetar Arduino e travar USB.
        self.reject_serial_connect_in_progress = False
        self.reject_serial_connect_in_progress_by_side = {"A": False, "B": False}
        self.reject_serial_last_connect_attempt_ts = 0.0
        self.reject_serial_last_connect_attempt_ts_by_side = {"A": 0.0, "B": 0.0}
        self.reject_serial_reconnect_cooldown_sec = 4.0
        self.reject_serial_full_scan_interval_sec = 60.0
        self.reject_serial_last_full_scan_ts = 0.0

        # Envio serial assíncrono em fila:
        # a inspeção/câmera nunca deve esperar Arduino, COM, flush ou reconexão.
        # Quando uma peça reprova, o comando é colocado na fila e uma thread dedicada
        # envia para o Arduino. Isso evita travar a tela e perder a próxima peça.
        self.reject_serial_queues = {"A": queue.Queue(maxsize=100), "B": queue.Queue(maxsize=100)}
        self.reject_serial_writer_stop_event = threading.Event()
        self.reject_serial_writer_threads = {}

        # >>> MONITOR DO BOTÃO DE EMERGÊNCIA PELO ARDUINO <<<
        # O Arduino Lado A agora envia pela serial:
        #   EMERGENCY_A_ON  / BOTAO_EMERGENCIA_ACIONADO
        #   EMERGENCY_A_OFF / BOTAO_EMERGENCIA_LIBERADO
        # A thread abaixo fica lendo essas mensagens sem travar câmera/inspeção.
        self.reject_serial_reader_stop_event = threading.Event()
        self.reject_serial_reader_threads = {}
        self.emergency_alert_active_by_side = {"A": False, "B": False}
        self.emergency_alert_window_by_side = {"A": None, "B": None}
        self.emergency_last_line_by_side = {"A": "", "B": ""}
        self.emergency_last_change_ts_by_side = {"A": 0.0, "B": 0.0}
        # Polling de segurança: além de ouvir EMERGENCY_A_ON/OFF espontâneo,
        # o sistema pergunta STATUS ao Arduino periodicamente. Assim o alerta
        # também aparece se o botão já estiver acionado antes do app abrir ou
        # se o Arduino não enviar a mudança por algum ruído/instabilidade.
        self.emergency_status_poll_enabled = True
        self.emergency_status_poll_interval_sec = 1.0
        self.emergency_status_last_poll_ts_by_side = {"A": 0.0, "B": 0.0}

        # >>> CONTROLE DO ESTADO OPERACIONAL DA MÁQUINA <<<
        # Os firmwares dos lados A e B enviam:
        # MACHINE_STATUS;GREEN_RUNNING=...;YELLOW_STOPPED=...;RED_MAINTENANCE=...
        #
        # Nos testes elétricos com INPUT_PULLUP foi confirmado:
        # LOW (0) = sinal acionado | HIGH (1) = sinal inativo.
        #
        # Estes estados ficam separados por lado. Cada janela continua abrindo
        # somente a COM correspondente à sua linha, sem criar conexão duplicada.
        self.machine_signal_active_level_by_name = {
            "GREEN_RUNNING": 0,
            "YELLOW_STOPPED": 0,
            "RED_MAINTENANCE": 0,
        }
        self.machine_state_lock = threading.RLock()
        self.machine_raw_status_by_side = {"A": None, "B": None}
        self.machine_current_state_by_side = {"A": None, "B": None}
        self.machine_previous_state_by_side = {"A": None, "B": None}
        self.machine_state_started_at_by_side = {"A": None, "B": None}
        self.machine_last_update_at_by_side = {"A": None, "B": None}
        self.machine_elapsed_seconds_by_side = {"A": 0.0, "B": 0.0}
        self.machine_active_period_by_side = {"A": None, "B": None}
        self.machine_period_history_by_side = {
            "A": deque(maxlen=500),
            "B": deque(maxlen=500),
        }
        self.machine_stop_reason_by_side = {"A": None, "B": None}
        self.machine_stop_reason_detail_by_side = {"A": None, "B": None}
        self.machine_inconsistent_signals_by_side = {"A": [], "B": []}
        self.machine_state_last_error_by_side = {"A": "", "B": ""}
        self.machine_state_last_event_by_side = {"A": None, "B": None}

        # Variáveis prontas para a futura aba da interface.
        self.machine_state_display_var_by_side = {
            "A": tk.StringVar(value="Aguardando estado da máquina"),
            "B": tk.StringVar(value="Aguardando estado da máquina"),
        }
        self.machine_state_started_display_var_by_side = {
            "A": tk.StringVar(value="Início: --"),
            "B": tk.StringVar(value="Início: --"),
        }
        self.machine_state_elapsed_display_var_by_side = {
            "A": tk.StringVar(value="Tempo neste estado: 00:00:00"),
            "B": tk.StringVar(value="Tempo neste estado: 00:00:00"),
        }
        self.machine_stop_reason_display_var_by_side = {
            "A": tk.StringVar(value=""),
            "B": tk.StringVar(value=""),
        }

        phase_started = time.perf_counter()
        self._start_reject_serial_writer_threads()
        self._startup_phase_timings["serial_writer_threads"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._start_reject_serial_reader_threads()
        self._startup_phase_timings["serial_reader_threads"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        # Controle de estabilidade da câmera/USB.
        # Se a câmera perder frame ou desconectar, o sistema tenta reabrir em
        # segundo plano, sem travar a interface e sem ficar abrindo messagebox.
        self.camera_failure_count = 0
        # camera_last_reopen_ts, camera_reconnect_in_progress e
        # camera_reconnect_cooldown_sec já foram inicializados no bloco 018.2.

        self.processing_lock = threading.Lock()

        # Desempenho do preview/automático:
        # antes a segmentação da peça rodava a cada 40 ms mesmo durante a inspeção.
        # Isso deixava a câmera com sensação de delay/travamento no modo automático.
        # MODO PRODUÇÃO LISO:
        # A câmera continua lendo em thread separada, mas a interface não pode
        # disputar CPU com inspeção, dashboard, Docker e serial. Esses valores
        # priorizam estabilidade e contagem sem congelar a tela.
        self.preview_interval_idle_ms = 33   # ~30 FPS de visualização, câmera mais lisa
        self.preview_interval_processing_ms = 45  # mantém preview fluido mesmo enquanto processa
        self.auto_detection_interval_sec = 0.065  # reduz CPU da segmentação sem perder contagem na esteira
        self.side_status_interval_sec = 0.70
        self.last_presence_detection_ts = 0.0
        self.last_side_status_ts = 0.0
        self.cached_presence = None
        self.preview_size_cache = (900, 520)
        self.preview_size_cache_ts = 0.0
        self.last_focus_manage_ts = 0.0
        self.focus_manage_interval_sec = 1.50

        # Estabilização do reconhecimento visual:
        # evita caixa/ID piscando quando a máscara oscila por reflexo, sombra ou
        # por a parte reta do capilar ficar muito fina em alguns frames.
        self.no_piece_clear_frames_required = 1
        self.no_piece_clear_frames = 0

        # O overlay precisa aparecer imediatamente quando a peça entra na ROI.
        # A estabilidade continua sendo exigida somente para salvar gabarito
        # e para liberar inspeção automática/manual.
        self.show_piece_after_seen_frames = 1
        self.reference_stable_frames_required = 5

        # Estabilização visual do ROI da peça:
        # usada somente com o automático desligado, principalmente para gravar
        # gabarito sem tremor. No modo automático/esteira o bbox é imediato,
        # sem suavização, para não gerar atraso no reconhecimento.
        self.track_smoothing_alpha = 1.0
        self.track_max_dimension_jump_ratio = 0.65
        self.track_hold_missing_frames = 0
        self.track_bbox_deadzone_px = 0
        self.track_bbox_deadzone_size_px = 0
        self.track_bbox_follow_alpha = 1.0
        self.track_bbox_stable_lock_frames = 0
        self.track_rotated_box_deadzone_px = 0

        self.heartbeat_stop_event = threading.Event()

        # Monitor leve de threads para diagnóstico de travamentos.
        # Não interfere na inspeção; apenas registra mudanças em logs.
        self.thread_monitor = ThreadMonitor(interval_sec=30.0)
        try:
            self.thread_monitor.start()
        except Exception:
            pass

        phase_started = time.perf_counter()
        self._build_ui()
        self._startup_phase_timings["build_ui"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._start_main_thread_watchdog()
        self._startup_phase_timings["main_thread_watchdog"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._start_line_running_heartbeat()
        self._startup_phase_timings["line_running_heartbeat"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._load_models()
        self._startup_phase_timings["load_models"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._scan_cameras(initial=True)  # preenchimento leve; varredura pesada só sob demanda
        self._startup_phase_timings["scan_cameras_initial"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._open_camera()
        self._startup_phase_timings["open_camera_request"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._start_heartbeat_loop()
        self.root.after(500, self._shift_tick)
        self._startup_phase_timings["start_heartbeat_loop"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        phase_started = time.perf_counter()
        self._update_preview()
        self._startup_phase_timings["first_preview"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        try:
            self.root.after(15000, self._start_usb_device_monitor_loop)
        except Exception:
            pass

        phase_started = time.perf_counter()
        self._start_remote_line_close_watchdog()
        self._startup_phase_timings["remote_line_watchdog"] = (
            time.perf_counter() - phase_started
        ) * 1000.0

        if bool(getattr(self, "reject_auto_connect_on_startup", True)):
            # Cada janela deve abrir somente o Arduino do seu lado ativo.
            # Linha/Esteira 1 -> Lado A | Linha/Esteira 2 -> Lado B.
            # Isso evita uma janela segurar a COM do outro lado e bloquear o teste.
            phase_started = time.perf_counter()
            self._connect_reject_serial_async(side=self._get_active_reject_side())
            self._startup_phase_timings["serial_connect_request"] = (
                time.perf_counter() - phase_started
            ) * 1000.0

        total_init_ms = (time.perf_counter() - app_init_started) * 1000.0
        self._startup_phase_timings["app_init_total"] = total_init_ms

        try:
            slow_phases = sorted(
                (
                    (name, float(value))
                    for name, value in self._startup_phase_timings.items()
                    if float(value) >= float(self._startup_slow_threshold_ms)
                ),
                key=lambda item: item[1],
                reverse=True,
            )

            if slow_phases:
                details = " | ".join(
                    f"{name}={value:.1f}ms"
                    for name, value in slow_phases
                )
                level_method = logger.error if total_init_ms >= 5000.0 else logger.warning
                level_method(
                    "APP",
                    (
                        f"SLOW STARTUP total={total_init_ms:.1f}ms | "
                        f"{details}"
                    ),
                )
            else:
                logger.info(
                    "APP",
                    f"Startup concluído em {total_init_ms:.1f} ms",
                )
        except Exception:
            pass


def main():
    root = tk.Tk()
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    # Estilo compacto para caber todas as informações em tela cheia,
    # sem remover nem mudar a posição dos controles.
    try:
        style.configure("TButton", font=("Segoe UI", 8), padding=(2, 2))
        style.configure("TLabel", font=("Segoe UI", 8))
        style.configure("TCheckbutton", font=("Segoe UI", 8), padding=(1, 1))
        style.configure("TCombobox", font=("Segoe UI", 8), padding=(1, 1))
        style.configure("TLabelframe.Label", font=("Segoe UI", 8, "bold"))
    except Exception:
        pass

    app_create_started = time.perf_counter()
    app = TuboVisionApp(root)
    app_create_ms = (time.perf_counter() - app_create_started) * 1000.0

    try:
        if app_create_ms >= 250.0:
            logger.warning(
                "APP",
                f"SLOW criação TuboVisionApp -> {app_create_ms:.1f} ms",
            )
    except Exception:
        pass

    if getattr(app, "_single_instance_duplicate", False):
        # Já existe uma janela desta linha aberta. Fecha esta instância silenciosamente.
        try:
            root.destroy()
        except Exception:
            pass
        return
    try:
        logger.info("APP", "Entrando no Tk mainloop")
    except Exception:
        pass
    root.mainloop()

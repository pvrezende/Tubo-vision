from __future__ import annotations

import json
import urllib.request
import urllib.error
import re
import subprocess
import sys
import shutil
import threading
import time
from datetime import date
from collections import deque
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

import cv2
import numpy as np
from PIL import Image, ImageTk

# Integração com a mão de rejeito da esteira.
# Requer: pip install pyserial
try:
    import serial
except Exception:
    serial = None

# Evita que o OpenCV use muitos threads e deixe a interface Tkinter travando,
# principalmente durante o modo automático.
try:
    cv2.setNumThreads(1)
except Exception:
    pass

from vision.binarization import binarize, largest_contour_mask
from vision.camera import CameraManager
from vision.config import load_config
from vision.inspection import Inspector
from vision.model_registry import ModelRegistry
from vision.roi import draw_roi
from vision.segmentation_filter import robust_capillary_mask


class LineVisionApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.registry = ModelRegistry(self.cfg)
        self.inspector = Inspector(self.cfg, self.registry)
        self.camera_manager = CameraManager(self.cfg)

        self.root.title(f"LineVision | {self.cfg.instance.name}")
        self._configure_window()
        self._configure_professional_theme()

        self.current_frame = None
        self.preview_after_id = None
        self.preview_photo = None

        # Blindagem da câmera/USB:
        # a leitura da câmera fica em uma thread separada, e a interface Tkinter
        # apenas consome o último frame válido. Assim uma falha de USB/OpenCV
        # não congela a tela nem derruba o sistema durante a produção.
        self.camera_io_lock = threading.RLock()
        self.camera_worker_stop_event = threading.Event()
        self.camera_worker_thread = None
        self.camera_latest_raw_frame = None
        self.camera_latest_frame_ts = 0.0
        self.camera_last_error = ""
        self.camera_last_status_update_ts = 0.0
        self.camera_reader_started = False
        self.camera_reopen_failures = 0

        # Plano B: a tela inicial de Núcleo de Visão deve abrir limpa, focada na inspeção.
        # Os painéis de configuração ficam ocultos e aparecem somente quando
        # o operador clicar nos menus laterais Modelos IA/Central de Controle/Ajuste.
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
        self.camera_focus_startup_seconds = 5.0
        self.camera_focus_retry_seconds = 2.5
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

        # Usa a câmera definida no config/argumento de inicialização.
        # Importante para multi-linha: cada janela precisa abrir sua própria câmera
        # e não pode depender do selected_camera.json compartilhado pela outra janela.
        self.selected_camera = tk.IntVar(value=int(self.cfg.camera.index))
        self.selected_model = tk.StringVar(value=self.registry.get_selected_model())
        self.active_model_display = tk.StringVar(value=f"Modelo neural ativo: {self.selected_model.get() or 'Nenhum'}")
        self.reference_count_var = tk.StringVar(value="Referências do modelo: 0")
        self.model_reference_preview_info_var = tk.StringVar(value="Miniatura da 1ª referência: indisponível")
        self.model_reference_preview_photo = None
        self.model_reference_preview_label = None
        # Miniatura rápida no cabeçalho da tela principal, ao lado do modelo ativo.
        self.header_reference_preview_photo = None
        self.header_reference_preview_label = None
        self.selected_model.trace_add("write", lambda *_: self._refresh_active_model_display())
        self.selected_model.trace_add("write", lambda *_: self._refresh_reference_count())
        self.selected_turno = tk.StringVar(value="1")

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
        # Varredura Autônoma automática:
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
        self.reject_serial_port = "COM4"

        # Lista de tentativa automática.
        # Se o Windows mudar a porta ou a COM4 falhar, o sistema tenta COM1 até COM5
        # sem travar a tela.
        self.reject_serial_ports_to_try = ["COM4", "COM1", "COM2", "COM3", "COM5"]

        self.reject_serial_baudrate = 115200
        self.reject_serial_command = "ESTEIRA_1_NG"

        # Timeouts curtos para evitar travamento quando o cabo USB/Arduino desconectar.
        self.reject_serial_timeout = 0.20
        self.reject_serial_write_timeout = 0.35
        self.reject_serial_warmup_seconds = 0.35

        # Configurações operacionais salvas pela própria tela do sistema.
        # Não é necessário editar código para ajustar tempo do rejeito ou
        # range de confiança. O arquivo é criado automaticamente em configs/.
        self.inspection_settings_file = self.cfg.root_dir / "configs" / "inspection_settings.json"
        self.inspection_settings = self._load_inspection_settings()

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
        self.reject_delay_seconds = float(self.inspection_settings.get("reject_delay_seconds", 1.0))
        self.reject_delay_var = tk.DoubleVar(value=self.reject_delay_seconds)
        self.reject_delay_status_var = tk.StringVar(
            value=f"Tempo salvo: {self.reject_delay_seconds:.1f}s"
        )

        # >>> TEMPO DE CAPTURA DA INSPEÇÃO APÓS O ID <<<
        # Mantém a lógica original de detecção/ROI, mas permite regular pela tela
        # quanto tempo o sistema deve esperar depois que a peça recebeu ID
        # para capturar o frame usado na comparação visual.
        self.inspection_capture_delay_seconds = float(
            self.inspection_settings.get("inspection_capture_delay_seconds", 0.0)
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

        self.reject_serial = None
        self.reject_serial_lock = threading.Lock()
        self.reject_serial_connected = False
        self.reject_serial_last_error = ""
        # Blindagem da serial/Arduino:
        # evita abrir/fechar COM em loop, que pode resetar Arduino e travar USB.
        self.reject_serial_connect_in_progress = False
        self.reject_serial_last_connect_attempt_ts = 0.0
        self.reject_serial_reconnect_cooldown_sec = 4.0
        self.reject_serial_full_scan_interval_sec = 60.0
        self.reject_serial_last_full_scan_ts = 0.0

        # Controle de estabilidade da câmera/USB.
        # Se a câmera perder frame ou desconectar, o sistema tenta reabrir em
        # segundo plano, sem travar a interface e sem ficar abrindo messagebox.
        self.camera_failure_count = 0
        self.camera_last_reopen_ts = 0.0
        self.camera_reconnect_in_progress = False
        self.camera_reconnect_cooldown_sec = 2.0

        self.processing_lock = threading.Lock()

        # Desempenho do preview/automático:
        # antes a segmentação da peça rodava a cada 40 ms mesmo durante a inspeção.
        # Isso deixava a câmera com sensação de delay/travamento no modo automático.
        self.preview_interval_idle_ms = 5
        self.preview_interval_processing_ms = 8
        self.auto_detection_interval_sec = 0.03
        self.side_status_interval_sec = 0.30
        self.last_presence_detection_ts = 0.0
        self.last_side_status_ts = 0.0
        self.cached_presence = None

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

        # Estado visual/mockado do Teste de Núcleo de Vazão.
        # Por enquanto não depende de Arduino real; os botões APROVAR/REPROVAR
        # simulam exatamente o que futuramente chegará pela serial.
        self.flow_status_var = tk.StringVar(value="AGUARDANDO TESTE")
        self.flow_status_color = "#64748b"
        self.flow_last_serial_var = tk.StringVar(value="Serial mockado: aguardando comando")
        self.flow_ok_count = 0
        self.flow_ng_count = 0
        self.flow_total_count = 0
        self.flow_counts_var = tk.StringVar(value=self._format_flow_counts())
        self.flow_serial_connected = tk.BooleanVar(value=False)

        self._build_ui()
        self._load_models()
        self._scan_cameras(initial=True)
        self._open_camera()
        self._start_heartbeat_loop()
        self._update_preview()
        self._connect_reject_serial_async()

    def _configure_window(self):
        self.root.update_idletasks()
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()

        width = min(screen_width, max(900, int(screen_width * 0.98)))
        height = min(screen_height, max(560, int(screen_height * 0.96)))

        x = max(0, (screen_width - width) // 2)
        y = max(0, (screen_height - height) // 2)

        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(900, 560)

        # Tela cheia real para monitores menores/diferentes.
        # F11 alterna tela cheia. ESC sai da tela cheia.
        try:
            self.root.attributes("-fullscreen", True)
        except Exception:
            try:
                self.root.state("zoomed")
            except Exception:
                pass

        self.root.bind("<F11>", self._toggle_fullscreen)
        self.root.bind("<Escape>", self._exit_fullscreen)

    def _toggle_fullscreen(self, event=None):
        try:
            current = bool(self.root.attributes("-fullscreen"))
            self.root.attributes("-fullscreen", not current)
        except Exception:
            pass

    def _exit_fullscreen(self, event=None):
        try:
            self.root.attributes("-fullscreen", False)
            self.root.state("zoomed")
        except Exception:
            pass



    def _configure_professional_theme(self):
        """Tema futurista escuro para divulgação pública: LineVision."""
        self.ui_colors = {
            "bg": "#050816",
            "surface": "#0b1020",
            "surface_2": "#111827",
            "surface_3": "#0f1f35",
            "sidebar": "#070b16",
            "border": "#1e3a5f",
            "text": "#e5f7ff",
            "muted": "#7dd3fc",
            "accent": "#00e5ff",
            "accent_2": "#7c3aed",
            "success": "#39ff88",
            "warning": "#facc15",
            "danger": "#ff2d75",
            "yellow": "#facc15",
        }

        c = self.ui_colors
        try:
            self.root.configure(bg=c["bg"])
        except Exception:
            pass

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        base_font = ("Segoe UI", 9)
        small_font = ("Segoe UI", 8)

        try:
            style.layout("Hidden.TNotebook", [("Notebook.client", {"sticky": "nswe"})])
            style.layout("Hidden.TNotebook.Tab", [])
            style.configure("Hidden.TNotebook", background=c["bg"], borderwidth=0, tabmargins=(0, 0, 0, 0))
            style.configure("Hidden.TNotebook.Tab", padding=(0, 0), borderwidth=0)
        except Exception:
            pass

        style.configure("App.TFrame", background=c["bg"])
        style.configure("Sidebar.TFrame", background=c["sidebar"])
        style.configure("Header.TFrame", background=c["surface"])
        style.configure("Card.TFrame", background=c["surface"], relief="flat", borderwidth=1, bordercolor=c["border"])
        style.configure("CardInner.TFrame", background=c["surface_2"], relief="flat", borderwidth=1, bordercolor=c["border"])
        style.configure("Metric.TFrame", background=c["surface"], relief="flat", borderwidth=1, bordercolor=c["border"])
        style.configure("Soft.TFrame", background=c["surface_3"], relief="flat")

        style.configure("TLabel", background=c["surface"], foreground=c["text"], font=base_font)
        style.configure("App.TLabel", background=c["bg"], foreground=c["text"], font=base_font)
        style.configure("Sidebar.TLabel", background=c["sidebar"], foreground="#77a6c8", font=small_font)
        style.configure("SidebarActive.TLabel", background="#0d1730", foreground=c["accent"], font=("Segoe UI", 12, "bold"))
        style.configure("Sidebar.TButton", background=c["sidebar"], foreground="#b7d7ff", borderwidth=0, focusthickness=0, padding=(10, 13), font=("Segoe UI", 9, "bold"))
        style.map("Sidebar.TButton", background=[("active", "#0f1f35")], foreground=[("active", c["accent"])])
        style.configure("SidebarActive.TButton", background="#10213d", foreground=c["accent"], borderwidth=0, focusthickness=0, padding=(10, 13), font=("Segoe UI", 9, "bold"))
        style.map("SidebarActive.TButton", background=[("active", "#152a50")], foreground=[("active", "#ffffff")])

        style.configure("Title.TLabel", background=c["surface"], foreground="#ffffff", font=("Segoe UI", 17, "bold"))
        style.configure("Subtitle.TLabel", background=c["surface"], foreground=c["accent"], font=("Segoe UI", 9))
        style.configure("TopMeta.TLabel", background=c["surface"], foreground="#dbeafe", font=("Segoe UI", 10, "bold"))
        style.configure("HeaderValue.TLabel", background=c["surface"], foreground=c["accent"], font=("Segoe UI", 13, "bold"))
        style.configure("CardTitle.TLabel", background=c["surface"], foreground=c["accent"], font=("Segoe UI", 9, "bold"))
        style.configure("CardMuted.TLabel", background=c["surface"], foreground="#8fb7d6", font=small_font)
        style.configure("Accent.TLabel", background=c["surface"], foreground=c["accent"], font=("Segoe UI", 9, "bold"))
        style.configure("Success.TLabel", background=c["surface"], foreground=c["success"], font=("Segoe UI", 9, "bold"))
        style.configure("Danger.TLabel", background=c["surface"], foreground=c["danger"], font=("Segoe UI", 9, "bold"))
        style.configure("Warning.TLabel", background=c["surface"], foreground=c["warning"], font=("Segoe UI", 9, "bold"))
        style.configure("MetricNumber.TLabel", background=c["surface"], foreground="#ffffff", font=("Segoe UI", 20, "bold"))
        style.configure("MetricLabel.TLabel", background=c["surface"], foreground="#8fb7d6", font=("Segoe UI", 8, "bold"))
        style.configure("GreenMetric.TLabel", background=c["surface"], foreground=c["success"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultOk.TLabel", background=c["surface"], foreground=c["success"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultNg.TLabel", background=c["surface"], foreground=c["danger"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultProcessing.TLabel", background=c["surface"], foreground=c["warning"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultNeutral.TLabel", background=c["surface"], foreground="#8fb7d6", font=("Segoe UI", 17, "bold"))
        style.configure("ResultSmallOk.TLabel", background=c["surface"], foreground=c["success"], font=("Segoe UI", 9, "bold"))
        style.configure("ResultSmallNg.TLabel", background=c["surface"], foreground=c["danger"], font=("Segoe UI", 9, "bold"))
        style.configure("ResultSmallProcessing.TLabel", background=c["surface"], foreground=c["warning"], font=("Segoe UI", 9, "bold"))
        style.configure("ResultSmallNeutral.TLabel", background=c["surface"], foreground="#8fb7d6", font=("Segoe UI", 9, "bold"))
        style.configure("RedMetric.TLabel", background=c["surface"], foreground=c["danger"], font=("Segoe UI", 17, "bold"))
        style.configure("Mono.TLabel", background=c["surface"], foreground="#dbeafe", font=("Consolas", 8))

        style.configure("TButton", background="#101b33", foreground="#e5f7ff", borderwidth=1, bordercolor=c["border"], focusthickness=0, padding=(10, 7), font=("Segoe UI", 8, "bold"))
        style.map("TButton", background=[("active", "#172647")], foreground=[("active", c["accent"])])
        style.configure("Accent.TButton", background="#062b3a", foreground=c["accent"], bordercolor=c["accent"], padding=(10, 7), font=("Segoe UI", 8, "bold"))
        style.map("Accent.TButton", background=[("active", "#0b3f52")])
        style.configure("Danger.TButton", background="#391327", foreground=c["danger"], bordercolor=c["danger"], padding=(10, 7), font=("Segoe UI", 8, "bold"))
        style.map("Danger.TButton", background=[("active", "#4a1731")])
        style.configure("Success.TButton", background="#07351d", foreground=c["success"], bordercolor=c["success"], padding=(10, 7), font=("Segoe UI", 8, "bold"))

        style.configure("TCheckbutton", background=c["surface"], foreground=c["text"], font=small_font)
        style.configure("TCombobox", fieldbackground="#0f172a", background="#0f172a", foreground=c["text"], arrowcolor=c["accent"], bordercolor=c["border"], padding=4)
        style.map("TCombobox", fieldbackground=[("readonly", "#0f172a")], foreground=[("readonly", c["text"])])
        style.configure("TSpinbox", fieldbackground="#0f172a", background="#0f172a", foreground=c["text"], bordercolor=c["border"], arrowcolor=c["accent"], padding=4)
        style.configure("Vertical.TScrollbar", background="#101b33", troughcolor=c["bg"], bordercolor=c["bg"], arrowcolor=c["accent"])
        style.configure("TSeparator", background=c["border"])

    def _make_card(self, parent, title: str | None = None, padding: int = 12):
        """Cria um card visual padrão usado no front profissional."""
        c = getattr(self, "ui_colors", {})
        card = ttk.Frame(parent, style="Card.TFrame", padding=padding)
        card.columnconfigure(0, weight=1)
        if title:
            ttk.Label(card, text=title.upper(), style="CardTitle.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        return card

    def _make_metric_card(self, parent, title: str, value_var: tk.StringVar | None = None, value: str | None = None, accent_style: str = "MetricNumber.TLabel"):
        card = ttk.Frame(parent, style="Metric.TFrame", padding=12)
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=title, style="MetricLabel.TLabel").grid(row=0, column=0, sticky="w")
        if value_var is not None:
            ttk.Label(card, textvariable=value_var, style=accent_style, justify=tk.LEFT).grid(row=1, column=0, sticky="w", pady=(5, 0))
        else:
            ttk.Label(card, text=value or "--", style=accent_style).grid(row=1, column=0, sticky="w", pady=(5, 0))
        return card

    def _make_switch_button(self, parent, text_on: str, text_off: str, variable: tk.BooleanVar, command, width: int = 26):
        """Cria um botão liga/desliga visual no padrão profissional.

        Substitui os Checkbuttons antigos por um controle mais claro:
        - verde quando ligado;
        - vermelho quando desligado;
        - texto grande e objetivo.
        """
        btn = tk.Button(
            parent,
            text="",
            command=command,
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            width=width,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        btn._switch_text_on = text_on
        btn._switch_text_off = text_off
        btn._switch_var = variable
        self._style_switch_button(btn)
        return btn

    def _style_switch_button(self, btn):
        try:
            on = bool(btn._switch_var.get())
            text = btn._switch_text_on if on else btn._switch_text_off
            bg = "#00c853" if on else "#1f2937"
            active_bg = "#00a846" if on else "#374151"
            btn.configure(
                text=text,
                bg=bg,
                fg="#ffffff",
                activebackground=active_bg,
                activeforeground="#ffffff",
            )
        except Exception:
            pass

    def _refresh_config_switches(self):
        """Atualiza os botões visuais do drawer de configuração."""
        for attr in (
            "drawer_auto_switch_button",
            "drawer_reject_switch_button",
            "drawer_range_switch_button",
        ):
            btn = getattr(self, attr, None)
            if btn is not None:
                self._style_switch_button(btn)

    def _toggle_confidence_range_button(self):
        """Liga/desliga o range de confiança sem checkbox."""
        try:
            self.confidence_range_enabled_var.set(not bool(self.confidence_range_enabled_var.get()))
        except Exception:
            return
        self.confidence_range_status_var.set(self._format_confidence_range_status())
        self._refresh_config_switches()


    def _build_ui(self):
        """Plano B claro: layout novo para Núcleo de Visão/Núcleo de Vazão, mantendo a lógica existente."""
        self._configure_professional_theme()
        c = self.ui_colors

        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.notebook = ttk.Notebook(self.root, style="Hidden.TNotebook")
        self.notebook.grid(row=0, column=0, sticky="nsew")

        self.vision_tab = ttk.Frame(self.notebook, style="App.TFrame")
        self.flow_tab = ttk.Frame(self.notebook, style="App.TFrame")
        self.notebook.add(self.vision_tab, text="Núcleo de Visão")
        self.notebook.add(self.flow_tab, text="Núcleo de Vazão")

        self.vision_tab.columnconfigure(0, weight=1)
        self.vision_tab.rowconfigure(0, weight=1)

        shell = ttk.Frame(self.vision_tab, style="App.TFrame")
        shell.grid(row=0, column=0, sticky="nsew")
        shell.columnconfigure(1, weight=1)
        shell.rowconfigure(0, weight=1)

        # Menu lateral claro, diferente da versão escura.
        sidebar = ttk.Frame(shell, style="Sidebar.TFrame", width=230)
        sidebar.grid(row=0, column=0, sticky="ns")
        sidebar.grid_propagate(False)
        sidebar.columnconfigure(0, weight=1)

        ttk.Label(sidebar, text="LineVision", style="SidebarActive.TLabel", anchor="center", font=("Segoe UI", 12, "bold")).grid(row=0, column=0, sticky="ew", pady=(18, 6), padx=8)
        ttk.Label(sidebar, text="Inspeção Neural", style="Sidebar.TLabel", anchor="center").grid(row=1, column=0, sticky="ew", pady=(0, 18), padx=10)

        self.sidebar_buttons = {}
        nav_items = [
            ("visao", "◈  Visão Neural", "SidebarActive.TButton", lambda: self._sidebar_go_to("visao")),
            ("vazao", "≋  Vazão", "Sidebar.TButton", lambda: self._sidebar_go_to("vazao")),
            ("nova_linha", "+  Nova Linha", "Sidebar.TButton", lambda: self._sidebar_go_to("nova_linha")),
            ("ajuste_imagem", "◌  Ajuste Visual", "Sidebar.TButton", lambda: self._sidebar_go_to("ajuste_imagem")),
            ("modelos", "⬡  Modelos IA", "Sidebar.TButton", lambda: self._sidebar_go_to("modelos")),
            ("relatorios", "▦  Registro de Dados", "Sidebar.TButton", lambda: self._sidebar_go_to("relatorios")),
            ("config", "⚙  Central de Controle", "Sidebar.TButton", lambda: self._sidebar_go_to("config")),
        ]
        for idx, (key, label, style_name, command) in enumerate(nav_items, start=2):
            btn = ttk.Button(sidebar, text=label, style=style_name, command=command)
            btn.grid(row=idx, column=0, sticky="ew", padx=12, pady=5)
            self.sidebar_buttons[key] = btn

        sidebar.rowconfigure(99, weight=1)
        ttk.Button(sidebar, text="?  Ajuda", style="Sidebar.TButton", command=self._show_help_dialog).grid(row=100, column=0, sticky="ew", padx=12, pady=(8, 4))
        ttk.Button(sidebar, text="↩  Sair", style="Sidebar.TButton", command=self._on_close).grid(row=101, column=0, sticky="ew", padx=12, pady=(4, 16))

        content = ttk.Frame(shell, style="App.TFrame", padding=(8, 6, 8, 8))
        content.grid(row=0, column=1, sticky="nsew")
        content.columnconfigure(0, weight=1, minsize=0)
        content.columnconfigure(1, weight=0, minsize=320)
        content.rowconfigure(1, weight=1)

        self.content_frame = content

        # Header em faixa clara.
        header = ttk.Frame(content, style="Header.TFrame", padding=(10, 7))
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        for col in range(7):
            header.columnconfigure(col, weight=1 if col in (1, 2, 4) else 0)
        header.columnconfigure(3, weight=0, minsize=220)

        title_box = ttk.Frame(header, style="Header.TFrame")
        title_box.grid(row=0, column=0, sticky="w", padx=(0, 18))
        ttk.Label(title_box, text="LineVision", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(title_box, text="Inspeção Neural", style="Subtitle.TLabel").grid(row=1, column=0, sticky="w")

        self.line_label_var = tk.StringVar(value=f"{self.cfg.instance.name}  •  ID: {self.cfg.instance.id}")
        ttk.Label(header, text="LINHA", style="CardMuted.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Label(header, textvariable=self.line_label_var, style="TopMeta.TLabel").grid(row=1, column=1, sticky="w")

        ttk.Label(header, text="MODELO ATIVO", style="CardMuted.TLabel").grid(row=0, column=2, sticky="w")
        self.active_model_label = ttk.Label(header, textvariable=self.active_model_display, style="HeaderValue.TLabel")
        self.active_model_label.grid(row=1, column=2, sticky="w")

        self.header_reference_preview_label = tk.Label(
            header,
            text="Sem referência",
            bg="#07111f",
            fg="#00e5ff",
            relief="solid",
            bd=1,
            width=28,
            height=6,
            anchor="center",
            justify="center",
            font=("Segoe UI", 7, "bold"),
        )
        # Miniatura do modelo ativo na tela principal.
        # Mantém um espaço maior no cabeçalho para a referência não ficar espremida.
        self.header_reference_preview_label.grid(row=0, column=3, rowspan=2, sticky="nsew", padx=(18, 22), pady=(0, 0))

        ttk.Label(header, text="MODO", style="CardMuted.TLabel").grid(row=0, column=4, sticky="w")
        ttk.Label(header, text="Varredura Autônoma", style="Success.TLabel").grid(row=1, column=4, sticky="w")

        ttk.Label(header, text="● NÚCLEO ONLINE", style="Success.TLabel").grid(row=0, column=5, rowspan=2, sticky="e", padx=(12, 18))
        ttk.Label(header, text="Operador\nAdmin", style="Subtitle.TLabel", justify=tk.RIGHT).grid(row=0, column=6, rowspan=2, sticky="e")

        # Área de trabalho nova: câmera grande + cards operacionais na direita.
        workspace = ttk.Frame(content, style="App.TFrame")
        workspace.grid(row=1, column=0, sticky="nsew", padx=(0, 12))
        workspace.columnconfigure(0, weight=1)
        workspace.rowconfigure(0, weight=1)
        self.main_camera_area = workspace

        # Navegação Núcleo de Visão/Núcleo de Vazão fica somente no menu lateral esquerdo.
        # Removidos os botões duplicados do topo da área de trabalho.
        camera_card = ttk.Frame(workspace, style="Card.TFrame", padding=6)
        camera_card.grid(row=0, column=0, sticky="nsew")
        camera_card.columnconfigure(0, weight=1)
        camera_card.rowconfigure(1, weight=1, minsize=320)

        cam_top = ttk.Frame(camera_card, style="Card.TFrame")
        cam_top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        cam_top.columnconfigure(1, weight=1)
        ttk.Label(cam_top, text="◉ VARREDURA AO VIVO", style="Success.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(cam_top, text="HUD ROI • rastreio neural por peça", style="CardMuted.TLabel").grid(row=0, column=1, sticky="w", padx=(12, 0))
        ttk.Label(cam_top, text="NÚCLEO CÂMERA 0", style="Accent.TLabel").grid(row=0, column=2, sticky="e")

        self.preview_label = ttk.Label(camera_card, anchor="center", background="#020617")
        self.preview_label.grid(row=1, column=0, sticky="nsew")

        camera_tools = ttk.Frame(camera_card, style="CardInner.TFrame", padding=(6, 5))
        camera_tools.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        for col in range(3):
            camera_tools.columnconfigure(col, weight=1)
        ttk.Label(camera_tools, text="● Imagem ao vivo", style="Success.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(camera_tools, text="Resolução: 1920 x 1080", style="CardMuted.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Label(camera_tools, text="FPS: 30", style="CardMuted.TLabel").grid(row=0, column=2, sticky="w")
        self._refresh_main_shortcut_labels()

        # Cards inferiores responsivos para telas 1366x768.
        # Eram 5 cards estreitos; isso cortava textos no notebook/monitor menor.
        # Agora ficam 4 cards, com o card de resultado mais largo.
        bottom = ttk.Frame(workspace, style="App.TFrame")
        bottom.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.bottom_summary_panel = bottom
        bottom.columnconfigure(0, weight=1, minsize=120)
        bottom.columnconfigure(1, weight=1, minsize=120)
        bottom.columnconfigure(2, weight=1, minsize=120)
        bottom.columnconfigure(3, weight=3, minsize=300)

        auto_card = self._make_card(bottom, None, padding=8)
        auto_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ttk.Label(auto_card, text="LINHA AUTO", style="MetricLabel.TLabel", wraplength=120).grid(row=0, column=0, sticky="w")
        ttk.Label(auto_card, text="● Operacional", style="Success.TLabel", wraplength=120).grid(row=1, column=0, sticky="w", pady=(3, 6))
        self.auto_state_button = tk.Button(
            auto_card,
            text="",
            command=self._toggle_auto_mode_shortcut,
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.auto_state_button.grid(row=2, column=0, sticky="ew")

        braco_card = self._make_card(bottom, None, padding=8)
        braco_card.grid(row=0, column=1, sticky="nsew", padx=3)
        ttk.Label(braco_card, text="BRAÇO REJEITO", style="MetricLabel.TLabel", wraplength=120).grid(row=0, column=0, sticky="w")
        ttk.Label(braco_card, text="● Rejeição", style="Danger.TLabel", wraplength=120).grid(row=1, column=0, sticky="w", pady=(3, 6))
        self.braco_state_button = tk.Button(
            braco_card,
            text="",
            command=self._toggle_reject_hand_shortcut,
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.braco_state_button.grid(row=2, column=0, sticky="ew")

        stats_card = self._make_card(bottom, None, padding=8)
        stats_card.grid(row=0, column=2, sticky="nsew", padx=3)
        ttk.Label(stats_card, text="TELEMETRIA", style="MetricLabel.TLabel", wraplength=130).grid(row=0, column=0, sticky="w")
        ttk.Label(stats_card, textvariable=self.counts_var, style="Accent.TLabel", justify=tk.LEFT, wraplength=130).grid(row=1, column=0, sticky="w", pady=(4, 0))

        result_card = self._make_card(bottom, None, padding=8)
        result_card.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        result_card.columnconfigure(0, weight=1)
        ttk.Label(result_card, text="RESULTADO DA VARREDURA / STATUS", style="MetricLabel.TLabel", wraplength=360).grid(row=0, column=0, sticky="w")
        ttk.Label(result_card, textvariable=self.confidence_var, style="Accent.TLabel", justify=tk.LEFT, wraplength=360).grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.result_summary_label = ttk.Label(result_card, textvariable=self.result_var, style="ResultSmallNeutral.TLabel", justify=tk.LEFT, wraplength=360)
        self.result_summary_label.grid(row=2, column=0, sticky="w", pady=(2, 0))

        # Lateral direita compacta: resultado, inspeção, rejeição, ferramentas.
        right = ttk.Frame(content, style="App.TFrame", width=340)
        right.grid(row=1, column=1, sticky="nsew")
        right.grid_propagate(False)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self.controls_drawer = right
        self.controls_drawer_visible = True

        # Painel direito rolável.
        # Nenhum parâmetro fica oculto: Câmera, Inspeção, Reject Control,
        # Range e Teste manual continuam acessíveis com a rolagem.
        self.controls_canvas = tk.Canvas(right, highlightthickness=0, bd=0, bg=c["bg"])
        self.controls_scrollbar = ttk.Scrollbar(right, orient="vertical", command=self.controls_canvas.yview)
        self.controls_canvas.grid(row=0, column=0, sticky="nsew")
        self.controls_scrollbar.grid(row=0, column=1, sticky="ns")
        self.controls_canvas.configure(yscrollcommand=self.controls_scrollbar.set)

        controls_panel = ttk.Frame(self.controls_canvas, style="App.TFrame")
        controls_panel.columnconfigure(0, weight=1)
        self.controls_canvas_window = self.controls_canvas.create_window((0, 0), window=controls_panel, anchor="nw")

        def _on_controls_panel_configure(event):
            try:
                self.controls_canvas.configure(scrollregion=self.controls_canvas.bbox("all"))
            except Exception:
                pass

        def _on_controls_canvas_configure(event):
            try:
                self.controls_canvas.itemconfigure(self.controls_canvas_window, width=event.width)
            except Exception:
                pass

        def _on_controls_mousewheel(event):
            try:
                self.controls_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            except Exception:
                pass

        controls_panel.bind("<Configure>", _on_controls_panel_configure)
        self.controls_canvas.bind("<Configure>", _on_controls_canvas_configure)
        self.controls_canvas.bind("<Enter>", lambda _e: self.controls_canvas.bind_all("<MouseWheel>", _on_controls_mousewheel))
        self.controls_canvas.bind("<Leave>", lambda _e: self.controls_canvas.unbind_all("<MouseWheel>"))

        result_panel = self._make_card(controls_panel, "Resultado HUD", padding=10)
        result_panel.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        result_panel.columnconfigure(0, weight=1)
        self.result_status_label = ttk.Label(result_panel, textvariable=self.result_var, style="ResultNeutral.TLabel", wraplength=320)
        self.result_status_label.grid(row=1, column=0, sticky="w")
        ttk.Label(result_panel, textvariable=self.confidence_var, style="CardMuted.TLabel", justify=tk.LEFT, wraplength=320).grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.result_controls_card = result_panel

        camera_controls = self._make_card(controls_panel, "Câmera", padding=9)
        camera_controls.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.camera_controls_card = camera_controls
        ttk.Label(camera_controls, text="Sensor visual", style="CardMuted.TLabel").grid(row=1, column=0, sticky="w")
        self.camera_combo = ttk.Combobox(camera_controls, state="readonly")
        self.camera_combo.grid(row=2, column=0, sticky="ew", pady=(6, 6))
        ttk.Button(camera_controls, text="Escanear câmeras", command=self._scan_cameras).grid(row=3, column=0, sticky="ew", pady=(0, 4))
        ttk.Button(camera_controls, text="Usar câmera selecionada", style="Accent.TButton", command=self._apply_selected_camera).grid(row=4, column=0, sticky="ew")
        ttk.Button(camera_controls, text="Buscar foco automático", style="Accent.TButton", command=self._search_camera_focus_now_from_ui).grid(row=5, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(camera_controls, text="Travar foco agora", style="Success.TButton", command=self._lock_camera_focus_now_from_ui).grid(row=6, column=0, sticky="ew", pady=(6, 0))

        model_controls = self._make_card(controls_panel, "Modelo neural ativo", padding=10)
        model_controls.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.model_controls_card = model_controls
        self.model_combo = ttk.Combobox(model_controls, textvariable=self.selected_model, state="readonly")
        self.model_combo.grid(row=1, column=0, sticky="ew")
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_selected)
        ttk.Label(model_controls, textvariable=self.reference_count_var, style="Accent.TLabel", wraplength=320).grid(row=2, column=0, sticky="w", pady=(6, 4))
        ttk.Label(model_controls, text="Miniatura da 1ª referência", style="CardMuted.TLabel").grid(row=3, column=0, sticky="w", pady=(4, 2))
        preview_frame = ttk.Frame(model_controls, style="Card.TFrame")
        preview_frame.grid(row=4, column=0, sticky="ew")
        preview_frame.configure(width=260, height=95)
        preview_frame.grid_propagate(False)
        preview_frame.columnconfigure(0, weight=1)
        self.model_reference_preview_label = tk.Label(
            preview_frame,
            text="Sem imagem de referência",
            bg="#07111f",
            fg="#00e5ff",
            relief="solid",
            bd=1,
            anchor="center",
            justify="center",
            font=("Segoe UI", 8, "bold"),
        )
        # Moldura fixa grande para a miniatura não virar uma faixa fina.
        # Usa o mesmo padrão visual da miniatura da tela principal.
        self.model_reference_preview_label.place(x=0, y=0, width=260, height=95)
        ttk.Label(model_controls, textvariable=self.model_reference_preview_info_var, style="CardMuted.TLabel", wraplength=320).grid(row=5, column=0, sticky="w", pady=(4, 6))
        ttk.Button(model_controls, text="Ampliar 1ª referência", style="Accent.TButton", command=self._open_model_reference_preview_dialog).grid(row=6, column=0, sticky="ew", pady=(0, 6))
        btns_model = ttk.Frame(model_controls, style="Card.TFrame")
        btns_model.grid(row=7, column=0, sticky="ew")
        btns_model.columnconfigure(0, weight=1)
        btns_model.columnconfigure(1, weight=1)
        ttk.Button(btns_model, text="Atualizar", command=self._load_models).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ttk.Button(btns_model, text="Criar", command=self._create_model).grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ttk.Button(model_controls, text="Salvar referência deste frame", style="Accent.TButton", command=self._save_reference).grid(row=8, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(model_controls, text="Excluir modelo ativo", style="Danger.TButton", command=self._delete_selected_model).grid(row=9, column=0, sticky="ew", pady=(6, 0))

        inspection_controls = self._make_card(controls_panel, "Inspeção", padding=9)
        inspection_controls.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        self.inspection_controls_card = inspection_controls
        ttk.Label(inspection_controls, text="Turno do teste", style="CardMuted.TLabel").grid(row=1, column=0, sticky="w")
        self.turno_combo = ttk.Combobox(inspection_controls, textvariable=self.selected_turno, state="readonly", values=["1", "2", "3"])
        self.turno_combo.grid(row=2, column=0, sticky="ew", pady=(5, 8))
        self.turno_combo.set("1")
        ttk.Button(inspection_controls, text="Inspecionar frame atual", style="Accent.TButton", command=self._inspect_once).grid(row=3, column=0, sticky="ew", pady=(0, 6))

        ttk.Separator(inspection_controls, orient="horizontal").grid(row=4, column=0, sticky="ew", pady=(4, 6))
        ttk.Label(inspection_controls, text="Tempo para capturar após ID", style="CardMuted.TLabel").grid(row=5, column=0, sticky="w")
        capture_delay_frame = ttk.Frame(inspection_controls, style="Card.TFrame")
        capture_delay_frame.grid(row=6, column=0, sticky="ew", pady=(5, 6))
        capture_delay_frame.columnconfigure(0, weight=1)
        capture_delay_frame.columnconfigure(1, weight=1)
        self.inspection_capture_delay_spinbox = ttk.Spinbox(
            capture_delay_frame,
            from_=0.0,
            to=10.0,
            increment=0.1,
            textvariable=self.inspection_capture_delay_var,
            width=8,
        )
        self.inspection_capture_delay_spinbox.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(
            capture_delay_frame,
            text="Salvar captura",
            style="Accent.TButton",
            command=self._save_inspection_capture_delay_from_ui,
        ).grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ttk.Label(
            inspection_controls,
            textvariable=self.inspection_capture_delay_status_var,
            style="Accent.TLabel",
            wraplength=300,
        ).grid(row=7, column=0, sticky="w", pady=(0, 6))

        ttk.Button(inspection_controls, text="Zerar contadores", command=self._reset_counters).grid(row=8, column=0, sticky="ew", pady=(0, 6))
        ttk.Button(inspection_controls, text="Excluir evidências", style="Danger.TButton", command=self._delete_evidences_by_day).grid(row=9, column=0, sticky="ew")

        reject_controls = self._make_card(controls_panel, "Reject Control", padding=9)
        reject_controls.grid(row=4, column=0, sticky="ew", pady=(0, 10))
        self.reject_controls_card = reject_controls
        reject_controls.columnconfigure(0, weight=1)
        reject_controls.columnconfigure(1, weight=1)
        ttk.Label(reject_controls, text="Tempo de atuação", style="CardMuted.TLabel").grid(row=1, column=0, sticky="w")
        self.reject_delay_spinbox = ttk.Spinbox(reject_controls, from_=0.1, to=60.0, increment=0.1, textvariable=self.reject_delay_var, width=8)
        self.reject_delay_spinbox.grid(row=2, column=0, sticky="ew", pady=(5, 8))
        ttk.Button(reject_controls, text="Salvar tempo", style="Accent.TButton", command=self._save_reject_delay_from_ui).grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=(5, 8))
        self.reject_state_button = tk.Button(reject_controls, text="BRAÇO NG", command=self._toggle_reject_hand_shortcut, relief="flat", bd=0, padx=12, pady=7, font=("Segoe UI", 8, "bold"), cursor="hand2")
        self.reject_state_button.grid(row=3, column=0, columnspan=2, sticky="ew")

        # Confidence Gate visível dentro do próprio card de Reject Control.
        # Compacto para caber em telas 1366x768.
        ttk.Separator(reject_controls, orient="horizontal").grid(row=4, column=0, columnspan=2, sticky="ew", pady=(5, 4))
        ttk.Label(reject_controls, text="Confidence Gate", style="CardMuted.TLabel").grid(row=5, column=0, columnspan=2, sticky="w")
        self.range_state_button = tk.Button(
            reject_controls,
            text="",
            command=self._toggle_confidence_range_from_ui,
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.range_state_button.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(3, 4))
        ttk.Label(reject_controls, text="De %", style="CardMuted.TLabel").grid(row=7, column=0, sticky="w")
        ttk.Label(reject_controls, text="Até %", style="CardMuted.TLabel").grid(row=7, column=1, sticky="w", padx=(8, 0))
        ttk.Spinbox(reject_controls, from_=0, to=100, increment=1, textvariable=self.confidence_min_pct_var, width=8).grid(row=8, column=0, sticky="ew", pady=(3, 4))
        ttk.Spinbox(reject_controls, from_=0, to=100, increment=1, textvariable=self.confidence_max_pct_var, width=8).grid(row=8, column=1, sticky="ew", padx=(8, 0), pady=(3, 4))
        ttk.Button(reject_controls, text="Salvar range", style="Accent.TButton", command=self._save_confidence_range_from_ui).grid(row=9, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        ttk.Label(reject_controls, textvariable=self.confidence_range_status_var, style="Accent.TLabel", wraplength=300).grid(row=10, column=0, columnspan=2, sticky="w", pady=(0, 4))
        self.range_controls_card = reject_controls

        # Configuração do ANDON por quantidade de rejeitos.
        # O operador pode disparar alerta por NG seguidos e também por NG total.
        ttk.Separator(reject_controls, orient="horizontal").grid(row=11, column=0, columnspan=2, sticky="ew", pady=(5, 4))
        ttk.Label(reject_controls, text="ANDON Quality Alarm", style="CardMuted.TLabel").grid(row=12, column=0, columnspan=2, sticky="w")

        andon_threshold_frame = ttk.Frame(reject_controls, style="Card.TFrame")
        andon_threshold_frame.grid(row=13, column=0, columnspan=2, sticky="ew", pady=(4, 4))
        andon_threshold_frame.columnconfigure(0, weight=1)
        andon_threshold_frame.columnconfigure(1, weight=1)
        andon_threshold_frame.columnconfigure(2, weight=1)

        ttk.Label(andon_threshold_frame, text="NG seguidos", style="CardMuted.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 6))
        ttk.Label(andon_threshold_frame, text="NG total", style="CardMuted.TLabel").grid(row=0, column=1, sticky="w", padx=(6, 6))
        ttk.Spinbox(
            andon_threshold_frame,
            from_=1,
            to=999,
            increment=1,
            textvariable=self.andon_consecutive_reject_threshold_var,
            width=8,
        ).grid(row=1, column=0, sticky="ew", padx=(0, 6))
        ttk.Spinbox(
            andon_threshold_frame,
            from_=1,
            to=999,
            increment=1,
            textvariable=self.andon_total_reject_threshold_var,
            width=8,
        ).grid(row=1, column=1, sticky="ew", padx=(6, 6))
        ttk.Button(
            andon_threshold_frame,
            text="Salvar limites",
            style="Accent.TButton",
            command=self._save_andon_threshold_from_ui,
        ).grid(row=1, column=2, sticky="ew", padx=(6, 0))

        ttk.Label(
            reject_controls,
            text="Ex.: 3 NG seguidos ou 6 NG no total acumulado.",
            style="CardMuted.TLabel",
            wraplength=300,
        ).grid(row=14, column=0, columnspan=2, sticky="w", pady=(0, 2))
        ttk.Label(reject_controls, textvariable=self.andon_threshold_status_var, style="Accent.TLabel", wraplength=300).grid(row=15, column=0, columnspan=2, sticky="w", pady=(0, 4))

        # Botão exclusivo de manutenção/regulagem.
        # Ele aciona a mão uma única vez para teste manual, sem depender de peça, ID ou resultado NG.
        # A proteção por ID reprovado continua valendo para o acionamento automático da inspeção.
        self.reject_test_button = tk.Button(
            reject_controls,
            text="TESTAR MÃO DE REJEITO",
            command=self._test_reject_hand_from_config,
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
            bg="#f59e0b",
            fg="#ffffff",
            activebackground="#d97706",
            activeforeground="#ffffff",
        )
        self.reject_test_button.grid(row=16, column=0, columnspan=2, sticky="ew", pady=(4, 0))

        ttk.Label(reject_controls, text="Manutenção/regulagem manual.", style="CardMuted.TLabel", wraplength=300).grid(row=17, column=0, columnspan=2, sticky="w", pady=(3, 0))
        ttk.Label(reject_controls, textvariable=self.reject_delay_status_var, style="Success.TLabel").grid(row=18, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(reject_controls, textvariable=self.reject_hand_status_var, style="Danger.TLabel").grid(row=19, column=0, columnspan=2, sticky="w", pady=(1, 0))

        tools_card = self._make_card(controls_panel, "Ferramentas", padding=10)
        tools_card.grid(row=6, column=0, sticky="ew")
        self.results_controls_card = tools_card
        tools_card.columnconfigure(0, weight=1)
        tools_card.columnconfigure(1, weight=1)
        ttk.Button(tools_card, text="Ajuste de imagem", command=self._show_camera_adjust_dialog).grid(row=1, column=0, sticky="ew", padx=(0, 5))
        ttk.Button(tools_card, text="Relatório rápido", command=self._show_reports_dialog).grid(row=1, column=1, sticky="ew", padx=(5, 0))

        self.tips_controls_card = ttk.Frame(controls_panel, style="Card.TFrame")

        self._refresh_state_buttons()
        self._build_flow_tab()
        self._hide_controls_drawer()
        try:
            self.root.after_idle(self._hide_controls_drawer)
        except Exception:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)



    def _hide_controls_drawer(self) -> None:
        """Restaura a tela inicial de Núcleo de Visão.

        Sempre que o operador clicar em Núcleo de Visão, a tela precisa voltar ao mesmo
        estado de abertura: câmera grande + barra de status + cards inferiores.
        O painel direito de configuração não deve ocupar espaço nem deixar
        coluna vazia.
        """
        try:
            if hasattr(self, "controls_drawer"):
                self.controls_drawer.grid_remove()

            if hasattr(self, "main_camera_area"):
                self.main_camera_area.grid_configure(row=1, column=0, columnspan=2, sticky="nsew", padx=(0, 0))

            if hasattr(self, "content_frame"):
                self.content_frame.columnconfigure(0, weight=1, minsize=0)
                self.content_frame.columnconfigure(1, weight=0, minsize=0)

            # Mantém os cards inferiores visíveis na tela inicial:
            # LINHA AUTO, BRAÇO REJEITO, Último teste e Resultado HUD.
            self.controls_drawer_visible = False
        except Exception:
            pass

    def _show_controls_drawer(self, target: str = "config") -> None:
        """Mostra o drawer correto conforme o menu lateral selecionado.

        target:
        - modelos: somente controles de modelo
        - config: câmera, inspeção, rejeito e range
        """
        try:
            if hasattr(self, "main_camera_area"):
                self.main_camera_area.grid_configure(row=1, column=0, columnspan=1, sticky="nsew", padx=(0, 8))

            if hasattr(self, "content_frame"):
                self.content_frame.columnconfigure(0, weight=1, minsize=0)
                self.content_frame.columnconfigure(1, weight=0, minsize=320)

            if hasattr(self, "controls_drawer"):
                self.controls_drawer.grid(row=1, column=1, sticky="nsew")
                self.controls_drawer_visible = True
        except Exception:
            pass

        try:
            if hasattr(self, "controls_canvas"):
                self.controls_canvas.yview_moveto(0.0)
        except Exception:
            pass

        self._apply_controls_drawer_mode(target)

        try:
            self.controls_canvas.yview_moveto(0.0)
        except Exception:
            pass


    def _apply_controls_drawer_mode(self, target: str) -> None:
        """Filtra os cards do painel direito para não misturar menus.

        Antes o menu Modelos IA abria o mesmo painel completo usado em Central de Controle,
        então apareciam câmera, inspeção, rejeito e range junto com modelo.
        Agora cada menu mostra apenas o que pertence a ele.
        """
        target = (target or "config").lower()

        model_cards = ["model_controls_card"]
        config_cards = [
            "camera_controls_card",
            "inspection_controls_card",
            "reject_controls_card",
        ]
        status_cards = [
            "result_controls_card",
            "results_controls_card",
            "tips_controls_card",
        ]
        all_cards = model_cards + config_cards + status_cards

        if target == "modelos":
            visible_cards = set(model_cards)
        elif target == "config":
            visible_cards = set(config_cards)
        else:
            visible_cards = set(all_cards)

        for attr_name in all_cards:
            try:
                widget = getattr(self, attr_name, None)
                if widget is None:
                    continue
                if attr_name in visible_cards:
                    widget.grid()
                else:
                    widget.grid_remove()
            except Exception:
                pass
    def _set_sidebar_active(self, active_key: str) -> None:
        """Atualiza destaque visual do menu lateral em todas as telas."""
        for attr_name in ("sidebar_buttons", "flow_sidebar_buttons"):
            try:
                for key, btn in getattr(self, attr_name, {}).items():
                    btn.configure(style="SidebarActive.TButton" if key == active_key else "Sidebar.TButton")
            except Exception:
                pass

    def _scroll_controls_to(self, fraction: float) -> None:
        """Move o painel lateral para uma posição sem depender de clique manual."""
        try:
            self.controls_canvas.update_idletasks()
            self.controls_canvas.yview_moveto(max(0.0, min(1.0, float(fraction))))
        except Exception:
            pass

    def _sidebar_go_to(self, target: str) -> None:
        """Ações reais do menu lateral profissional."""
        target = (target or "visao").strip().lower()

        if target == "visao":
            try:
                self.notebook.select(self.vision_tab)
            except Exception:
                pass
            self._set_sidebar_active("visao")
            self._hide_controls_drawer()
            return

        if target == "vazao":
            try:
                self.notebook.select(self.flow_tab)
            except Exception:
                pass
            self._set_sidebar_active("vazao")
            return

        if target == "nova_linha":
            self._set_sidebar_active("nova_linha")
            self._open_new_line_window()
            # Depois de tentar abrir a nova linha, volta o destaque para a tela atual.
            try:
                current_tab = self.notebook.select()
                active = "vazao" if current_tab == str(self.flow_tab) else "visao"
                self._set_sidebar_active(active)
            except Exception:
                pass
            return

        if target == "ajuste_imagem":
            try:
                self.notebook.select(self.vision_tab)
            except Exception:
                pass
            self._set_sidebar_active("ajuste_imagem")
            self._hide_controls_drawer()
            self._show_camera_adjust_dialog()
            return

        # Os demais itens abrem o drawer lateral somente quando o operador precisar configurar algo.
        try:
            self.notebook.select(self.vision_tab)
        except Exception:
            pass

        if target == "modelos":
            self._set_sidebar_active("modelos")
            self._show_controls_drawer("modelos")
            return

        if target == "relatorios":
            self._set_sidebar_active("relatorios")
            self._hide_controls_drawer()
            self._show_reports_dialog()
            return

        if target == "config":
            self._set_sidebar_active("config")
            self._show_controls_drawer("config")
            return

    def _show_reports_dialog(self) -> None:
        """Relatório rápido funcional sem sair da tela de produção."""
        try:
            total = int(getattr(self, "total_count", 0) or 0)
            ok = int(getattr(self, "approved_count", 0) or 0)
            ng = int(getattr(self, "rejected_count", 0) or 0)
            aproveitamento = (ok / total * 100.0) if total else 0.0
            model = (self.selected_model.get() or "-").strip()
            msg = (
                "Resumo da produção atual\n\n"
                f"Modelo neural ativo: {model}\n"
                f"Turno: {self.selected_turno.get()}\n"
                f"Total testado: {total}\n"
                f"Aprovados: {ok}\n"
                f"Reprovados: {ng}\n"
                f"Aproveitamento: {aproveitamento:.1f}%\n\n"
                "Os dados são os mesmos contadores da tela atual."
            )
            messagebox.showinfo("Registro de Dados", msg, parent=self.root)
        except Exception as exc:
            messagebox.showerror("Registro de Dados", str(exc), parent=self.root)

    def _show_help_dialog(self) -> None:
        """Ajuda rápida funcional do sistema."""
        messagebox.showinfo(
            "Ajuda - LineVision",
            "Fluxo recomendado:\n\n"
            "1. Escolha a câmera correta.\n"
            "2. Selecione o modelo ativo.\n"
            "3. Cadastre referências boas do capilar.\n"
            "4. Ajuste o tempo da mão de rejeito.\n"
            "5. Configure o range de confiança.\n"
            "6. Ative o teste automático da esteira.\n\n"
            "No modo Núcleo de Visão, a tela fica limpa e prioriza a câmera. Use Modelos IA ou Central de Controle para abrir o painel lateral somente quando precisar alterar algo.",
            parent=self.root,
        )

    def _default_camera_image_settings(self) -> dict:
        return {
            "brightness": 0.0,
            "contrast": 100.0,
            "saturation": 100.0,
            "gamma": 100.0,
            "sharpness": 0.0,
            "apply_to_inspection": True,
            "camera_focus_lock_enabled": True,
            "camera_blur_guard_enabled": True,
            "camera_blur_min_score": 18.0,
        }

    def _load_camera_image_settings(self) -> dict:
        settings = self._default_camera_image_settings()
        try:
            path = getattr(self, "image_settings_file", None)
            if path is not None and path.exists():
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    settings.update(loaded)
        except Exception:
            pass
        return settings

    def _save_camera_image_settings(self) -> None:
        settings = {
            "brightness": round(float(self.image_brightness_var.get()), 1),
            "contrast": round(float(self.image_contrast_var.get()), 1),
            "saturation": round(float(self.image_saturation_var.get()), 1),
            "gamma": round(float(self.image_gamma_var.get()), 1),
            "sharpness": round(float(self.image_sharpness_var.get()), 1),
            "apply_to_inspection": bool(self.image_apply_to_inspection_var.get()),
            "camera_focus_lock_enabled": bool(self.camera_focus_lock_enabled_var.get()),
            "camera_blur_guard_enabled": bool(self.camera_blur_guard_enabled_var.get()),
            "camera_blur_min_score": round(float(self.camera_blur_min_score_var.get()), 1),
        }
        try:
            self.image_settings_file.parent.mkdir(parents=True, exist_ok=True)
            self.image_settings_file.write_text(
                json.dumps(settings, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            self.image_settings = dict(settings)
            self._set_status_text("Ajustes da imagem salvos com sucesso.")
        except Exception as exc:
            messagebox.showerror("Ajustar imagem", f"Não foi possível salvar os ajustes:\n{exc}", parent=self.root)

    def _reset_camera_image_settings(self) -> None:
        defaults = self._default_camera_image_settings()
        self.image_brightness_var.set(defaults["brightness"])
        self.image_contrast_var.set(defaults["contrast"])
        self.image_saturation_var.set(defaults["saturation"])
        self.image_gamma_var.set(defaults["gamma"])
        self.image_sharpness_var.set(defaults["sharpness"])
        self.image_apply_to_inspection_var.set(defaults["apply_to_inspection"])
        self.camera_focus_lock_enabled_var.set(defaults["camera_focus_lock_enabled"])
        self.camera_blur_guard_enabled_var.set(defaults["camera_blur_guard_enabled"])
        self.camera_blur_min_score_var.set(defaults["camera_blur_min_score"])
        self._save_camera_image_settings()

    def _apply_camera_image_adjustments(self, frame: np.ndarray, *, for_inspection: bool = True) -> np.ndarray:
        """Aplica brilho, contraste, saturação, gamma e nitidez no frame da câmera.

        Quando apply_to_inspection estiver desligado, os ajustes continuam valendo
        para a visualização, mas a inspeção pode usar o frame original.
        """
        if frame is None:
            return frame

        try:
            if for_inspection and hasattr(self, "image_apply_to_inspection_var"):
                if not bool(self.image_apply_to_inspection_var.get()):
                    return frame

            result = frame.copy()

            contrast = max(10.0, min(300.0, float(self.image_contrast_var.get()))) / 100.0
            brightness = max(-150.0, min(150.0, float(self.image_brightness_var.get())))
            if abs(contrast - 1.0) > 0.001 or abs(brightness) > 0.001:
                result = cv2.convertScaleAbs(result, alpha=contrast, beta=brightness)

            gamma_pct = max(10.0, min(300.0, float(self.image_gamma_var.get())))
            if abs(gamma_pct - 100.0) > 0.5:
                gamma = gamma_pct / 100.0
                inv_gamma = 1.0 / max(0.01, gamma)
                table = np.array([((i / 255.0) ** inv_gamma) * 255 for i in range(256)], dtype=np.uint8)
                result = cv2.LUT(result, table)

            saturation_pct = max(0.0, min(300.0, float(self.image_saturation_var.get())))
            if abs(saturation_pct - 100.0) > 0.5:
                hsv = cv2.cvtColor(result, cv2.COLOR_BGR2HSV).astype(np.float32)
                hsv[:, :, 1] = np.clip(hsv[:, :, 1] * (saturation_pct / 100.0), 0, 255)
                result = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

            sharpness = max(0.0, min(100.0, float(self.image_sharpness_var.get())))
            if sharpness > 0.5:
                amount = sharpness / 100.0
                blurred = cv2.GaussianBlur(result, (0, 0), 1.2)
                result = cv2.addWeighted(result, 1.0 + amount, blurred, -amount, 0)

            return result
        except Exception:
            return frame


    def _get_camera_capture(self):
        """Retorna o objeto cv2.VideoCapture ativo, quando disponível."""
        try:
            camera_obj = getattr(self.inspector, "camera", None)
            cap = getattr(camera_obj, "cap", None)
            if cap is not None:
                return cap
        except Exception:
            pass
        return None

    def _set_camera_autofocus_enabled(self, enabled: bool) -> bool:
        """Liga/desliga o autofocus da câmera sem travar a interface."""
        ok_values = []
        try:
            cap = self._get_camera_capture()
            if cap is None:
                return False

            value = 1 if enabled else 0
            try:
                ok_values.append(bool(cap.set(cv2.CAP_PROP_AUTOFOCUS, value)))
            except Exception:
                pass
            try:
                ok_values.append(bool(cap.set(cv2.CAP_PROP_AUTOFOCUS, float(value))))
            except Exception:
                pass

            self.camera_last_autofocus_apply_ts = time.time()
            return any(ok_values)
        except Exception:
            return False

    def _start_camera_autofocus_search(self, seconds: float | None = None, reason: str = "") -> None:
        """Força a câmera a procurar foco por alguns segundos.

        Isso evita o problema de iniciar o sistema e travar o foco enquanto
        a imagem ainda está embasada. Depois que a nitidez estabilizar,
        o sistema pode travar novamente.
        """
        try:
            duration = float(seconds if seconds is not None else self.camera_focus_startup_seconds)
            duration = max(1.0, min(15.0, duration))
            self.camera_autofocus_until_ts = time.time() + duration
            self.camera_autofocus_active = True
            self.camera_focus_good_frames = 0
            self._set_camera_autofocus_enabled(True)
            msg = f"Buscando foco automático por {duration:.1f}s"
            if reason:
                msg += f" ({reason})"
            self.camera_focus_status_var.set(msg)
            self._set_status_text(msg)
        except Exception:
            pass

    def _search_camera_focus_now_from_ui(self) -> None:
        try:
            self.camera_focus_lock_enabled_var.set(True)
            self._start_camera_autofocus_search(seconds=self.camera_focus_startup_seconds, reason="manual")
            self._save_camera_image_settings()
        except Exception as exc:
            messagebox.showerror("Foco da câmera", str(exc), parent=self.root)

    def _manage_camera_focus_during_preview(self, frame: np.ndarray | None, frame_blurry: bool) -> None:
        """Gerencia autofocus/travamento durante o preview sem atrapalhar inspeção.

        Ajuste importante:
        antes, qualquer queda momentânea de nitidez religava o autofocus. Isso fazia
        a câmera ficar procurando foco sem parar e a imagem oscilava. Agora o fluxo é:
        1) busca foco ao iniciar ou quando o operador pedir;
        2) trava o foco após vários frames bons;
        3) só tenta recuperar automaticamente se a imagem ficar ruim por muitos
           frames seguidos e respeitando cooldown.
        """
        try:
            if not bool(self.camera_focus_lock_enabled_var.get()):
                self.camera_blurry_consecutive_frames = 0
                return

            now = time.time()

            # Durante a janela de busca, mantém autofocus ligado de forma controlada.
            if self.camera_autofocus_active or now < float(getattr(self, "camera_autofocus_until_ts", 0.0)):
                if (now - float(getattr(self, "camera_last_autofocus_apply_ts", 0.0))) >= 1.2:
                    self._set_camera_autofocus_enabled(True)

                if frame_blurry:
                    self.camera_focus_good_frames = 0
                    self.camera_focus_status_var.set(
                        f"Buscando foco automático | nitidez {self.last_focus_score:.1f}"
                    )
                    # Não fica estendendo para sempre. Se não encontrar foco no tempo,
                    # trava mesmo assim e aguarda uma recuperação controlada posterior.
                    if now >= float(getattr(self, "camera_autofocus_until_ts", 0.0)):
                        self.camera_autofocus_active = False
                        self.camera_autofocus_until_ts = 0.0
                        self._apply_camera_focus_lock(force=True)
                    return

                self.camera_focus_good_frames += 1
                self.camera_focus_status_var.set(
                    f"Foco estabilizando | {self.camera_focus_good_frames}/{self.camera_focus_good_frames_required} | nitidez {self.last_focus_score:.1f}"
                )

                if self.camera_focus_good_frames >= self.camera_focus_good_frames_required:
                    self.camera_autofocus_active = False
                    self.camera_autofocus_until_ts = 0.0
                    self.camera_blurry_consecutive_frames = 0
                    self._apply_camera_focus_lock(force=True)
                return

            # Varredura Autônoma normal: não religar autofocus por um frame ruim isolado.
            if frame_blurry:
                self.camera_blurry_consecutive_frames = int(getattr(self, "camera_blurry_consecutive_frames", 0)) + 1
                self.camera_focus_status_var.set(
                    f"Foco travado | nitidez baixa {self.last_focus_score:.1f} | frames {self.camera_blurry_consecutive_frames}"
                )

                should_retry = self.camera_blurry_consecutive_frames >= int(getattr(self, "camera_focus_blurry_frames_to_retry", 45))
                cooldown_ok = (now - float(getattr(self, "camera_last_focus_recovery_ts", 0.0))) >= float(getattr(self, "camera_focus_recovery_cooldown_sec", 30.0))
                if should_retry and cooldown_ok:
                    self.camera_last_focus_recovery_ts = now
                    self.camera_blurry_consecutive_frames = 0
                    self._start_camera_autofocus_search(seconds=self.camera_focus_retry_seconds, reason="recuperação controlada")
                    return

                # Mantém foco travado para evitar a oscilação da lente.
                self._apply_camera_focus_lock(force=False)
                return

            self.camera_blurry_consecutive_frames = 0
            self._apply_camera_focus_lock(force=False)
        except Exception:
            pass

    def _apply_camera_focus_lock(self, force: bool = False) -> None:
        """Mantém o foco da câmera travado para evitar autofocus caçando.

        Observação: nem toda câmera aceita CAP_PROP_AUTOFOCUS pelo OpenCV.
        Quando não aceita, a função falha silenciosamente e o sistema continua.
        """
        try:
            if not bool(self.camera_focus_lock_enabled_var.get()):
                self.camera_focus_status_var.set("Foco travado: desligado")
                return

            now = time.time()
            if not force and (now - float(getattr(self, "last_focus_lock_apply_ts", 0.0))) < 2.0:
                return

            cap = self._get_camera_capture()
            if cap is None:
                return

            ok_values = []
            try:
                ok_values.append(bool(cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)))
            except Exception:
                pass
            try:
                # Algumas câmeras DirectShow usam 0.0 como desligado.
                ok_values.append(bool(cap.set(cv2.CAP_PROP_AUTOFOCUS, 0.0)))
            except Exception:
                pass

            self.last_focus_lock_apply_ts = now
            suffix = "aplicado" if any(ok_values) else "tentativa enviada"
            self.camera_focus_status_var.set(f"Foco travado: {suffix}")
        except Exception:
            pass

    def _frame_focus_score(self, frame: np.ndarray | None) -> float:
        """Calcula nitidez pelo ROI usando variância do Laplaciano."""
        try:
            if frame is None or getattr(frame, "size", 0) == 0:
                return 0.0
            roi = self.inspector.get_roi(frame)
            if roi is None or getattr(roi, "size", 0) == 0:
                roi = frame
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
            h, w = gray.shape[:2]
            if h > 240 or w > 320:
                scale = min(320.0 / max(1, w), 240.0 / max(1, h))
                gray = cv2.resize(gray, (max(1, int(w * scale)), max(1, int(h * scale))))
            score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            # Suaviza a leitura de foco. Sem isso, um frame isolado escuro/ruidoso
            # pode fazer o sistema religar o autofocus e a câmera começa a oscilar.
            previous = float(getattr(self, "camera_focus_score_ema", 0.0) or 0.0)
            if previous <= 0.0:
                ema = score
            else:
                ema = (previous * 0.82) + (score * 0.18)
            self.camera_focus_score_ema = ema
            self.last_focus_score = ema
            return ema
        except Exception:
            return 0.0

    def _is_frame_too_blurry(self, frame: np.ndarray | None) -> bool:
        """Indica se a imagem está sem foco para inspeção automática."""
        try:
            if not bool(self.camera_blur_guard_enabled_var.get()):
                return False
            score = self._frame_focus_score(frame)
            min_score = max(1.0, float(self.camera_blur_min_score_var.get()))
            return score < min_score
        except Exception:
            return False

    def _warn_blurry_frame_if_needed(self) -> None:
        try:
            now = time.time()
            if (now - float(getattr(self, "last_focus_warning_ts", 0.0))) < 1.5:
                return
            self.last_focus_warning_ts = now
            self._set_status_text(
                f"Imagem sem foco/embasada. Inspeção automática pausada até estabilizar. Nitidez: {self.last_focus_score:.1f}"
            )
        except Exception:
            pass

    def _lock_camera_focus_now_from_ui(self) -> None:
        try:
            self.camera_focus_lock_enabled_var.set(True)
            self._apply_camera_focus_lock(force=True)
            self._save_camera_image_settings()
            self._set_status_text("Foco da câmera travado. Se ainda estiver embasado, ajuste o foco físico da lente e clique novamente.")
        except Exception as exc:
            messagebox.showerror("Foco da câmera", str(exc), parent=self.root)


    def _show_camera_adjust_dialog(self) -> None:
        """Abre uma janela clara e funcional para ajustar a imagem da câmera."""
        try:
            if hasattr(self, "camera_adjust_dialog") and self.camera_adjust_dialog is not None:
                try:
                    if self.camera_adjust_dialog.winfo_exists():
                        self.camera_adjust_dialog.lift()
                        self.camera_adjust_dialog.focus_force()
                        return
                except Exception:
                    pass

            dialog = tk.Toplevel(self.root)
            self.camera_adjust_dialog = dialog
            dialog.title("Ajustar imagem da câmera")
            dialog.transient(self.root)
            dialog.configure(bg="#f8fafc")
            dialog.resizable(False, False)

            def on_close():
                try:
                    self.camera_adjust_dialog = None
                except Exception:
                    pass
                dialog.destroy()

            dialog.protocol("WM_DELETE_WINDOW", on_close)

            container = tk.Frame(dialog, bg="#f8fafc", padx=18, pady=16)
            container.pack(fill="both", expand=True)

            tk.Label(container, text="Ajustar imagem da câmera", bg="#f8fafc", fg="#111827", font=("Segoe UI", 14, "bold"), anchor="w").grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))
            tk.Label(container, text="Mova os controles e veja o efeito ao vivo na câmera.", bg="#f8fafc", fg="#64748b", font=("Segoe UI", 9), anchor="w").grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, 12))
            container.columnconfigure(1, weight=1)

            def add_scale(row: int, label: str, var: tk.DoubleVar, from_: float, to: float, suffix: str = ""):
                value_var = tk.StringVar(value=f"{float(var.get()):.0f}{suffix}")
                tk.Label(container, text=label, bg="#f8fafc", fg="#111827", font=("Segoe UI", 9, "bold"), width=12, anchor="w").grid(row=row, column=0, sticky="w", padx=(0, 10), pady=7)
                scale = tk.Scale(container, from_=from_, to=to, orient="horizontal", resolution=1, variable=var, bg="#f8fafc", fg="#111827", troughcolor="#dbeafe", activebackground="#0ea5e9", highlightthickness=0, bd=0, length=360, showvalue=False)
                scale.grid(row=row, column=1, sticky="ew", pady=7)
                tk.Label(container, textvariable=value_var, bg="#f8fafc", fg="#0ea5e9", font=("Segoe UI", 9, "bold"), width=8, anchor="e").grid(row=row, column=2, sticky="e", padx=(10, 0), pady=7)
                def on_change(_=None):
                    try:
                        value_var.set(f"{float(var.get()):.0f}{suffix}")
                    except Exception:
                        pass
                scale.configure(command=on_change)

            add_scale(2, "Brilho", self.image_brightness_var, -100, 100, "")
            add_scale(3, "Contraste", self.image_contrast_var, 10, 220, "%")
            add_scale(4, "Saturação", self.image_saturation_var, 0, 220, "%")
            add_scale(5, "Gamma", self.image_gamma_var, 30, 220, "%")
            add_scale(6, "Nitidez", self.image_sharpness_var, 0, 100, "%")

            tk.Checkbutton(container, text="Usar estes ajustes também na inspeção/detecção", variable=self.image_apply_to_inspection_var, bg="#f8fafc", fg="#111827", activebackground="#f8fafc", activeforeground="#0ea5e9", selectcolor="#ffffff", font=("Segoe UI", 9)).grid(row=7, column=0, columnspan=3, sticky="w", pady=(10, 3))
            tk.Checkbutton(container, text="Travar foco da câmera e evitar autofocus", variable=self.camera_focus_lock_enabled_var, bg="#f8fafc", fg="#111827", activebackground="#f8fafc", activeforeground="#0ea5e9", selectcolor="#ffffff", font=("Segoe UI", 9)).grid(row=8, column=0, columnspan=3, sticky="w", pady=(3, 3))
            tk.Checkbutton(container, text="Pausar inspeção automática quando a imagem estiver embasada", variable=self.camera_blur_guard_enabled_var, bg="#f8fafc", fg="#111827", activebackground="#f8fafc", activeforeground="#0ea5e9", selectcolor="#ffffff", font=("Segoe UI", 9)).grid(row=9, column=0, columnspan=3, sticky="w", pady=(3, 8))
            add_scale(10, "Foco mín.", self.camera_blur_min_score_var, 1, 120, "")
            tk.Label(container, textvariable=self.camera_focus_status_var, bg="#f8fafc", fg="#0ea5e9", font=("Segoe UI", 9, "bold"), anchor="w").grid(row=11, column=0, columnspan=3, sticky="ew", pady=(0, 8))

            actions = tk.Frame(container, bg="#f8fafc")
            actions.grid(row=12, column=0, columnspan=3, sticky="ew", pady=(8, 0))
            actions.columnconfigure(0, weight=1)
            tk.Button(actions, text="Buscar foco", command=self._search_camera_focus_now_from_ui, bg="#2563eb", fg="#ffffff", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=0, padx=4)
            tk.Button(actions, text="Travar foco agora", command=self._lock_camera_focus_now_from_ui, bg="#16a34a", fg="#ffffff", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=1, padx=4)
            tk.Button(actions, text="Resetar", command=self._reset_camera_image_settings, bg="#f1f5f9", fg="#111827", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=2, padx=4)
            tk.Button(actions, text="Salvar ajustes", command=self._save_camera_image_settings, bg="#0ea5e9", fg="#ffffff", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=3, padx=4)
            tk.Button(actions, text="Fechar", command=on_close, bg="#e5e7eb", fg="#111827", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=4, padx=4)

            try:
                dialog.update_idletasks()
                x = self.root.winfo_rootx() + max(120, (self.root.winfo_width() - dialog.winfo_width()) // 2)
                y = self.root.winfo_rooty() + max(90, (self.root.winfo_height() - dialog.winfo_height()) // 2)
                dialog.geometry(f"+{x}+{y}")
            except Exception:
                pass
        except Exception as exc:
            messagebox.showerror("Ajustar imagem", f"Não foi possível abrir o ajuste de imagem:\n{exc}", parent=self.root)


    def _default_inspection_settings(self) -> dict:
        return {
            "reject_delay_seconds": 1.0,
            "inspection_capture_delay_seconds": 0.0,
            # Fallback global para compatibilidade com arquivos antigos.
            # A calibração correta agora é por modelo em confidence_ranges_by_model.
            "confidence_range_enabled": False,
            "confidence_min_pct": 80.0,
            "confidence_max_pct": 90.0,
            "confidence_ranges_by_model": {},
            # ANDON por NG seguidos e por NG total acumulado.
            # Ex.: alerta com 3 NG seguidos OU 10 NG no total do lote/turno.
            "andon_reject_threshold": 3,  # compatibilidade com versões antigas
            "andon_consecutive_reject_threshold": 3,
            "andon_total_reject_threshold": 10,
        }

    def _load_inspection_settings(self) -> dict:
        """Carrega configurações salvas pela tela do sistema.

        Arquivo usado:
        ai_module/configs/inspection_settings.json
        """
        settings = self._default_inspection_settings()
        try:
            path = getattr(self, "inspection_settings_file", None)
            if path is None:
                return settings
            if path.exists():
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    settings.update(loaded)
        except Exception:
            pass
        return self._normalize_inspection_settings(settings)

    def _normalize_inspection_settings(self, settings: dict) -> dict:
        clean = self._default_inspection_settings()
        try:
            clean["reject_delay_seconds"] = max(0.1, min(60.0, float(settings.get("reject_delay_seconds", 1.0))))
        except Exception:
            clean["reject_delay_seconds"] = 1.0

        try:
            clean["inspection_capture_delay_seconds"] = max(0.0, min(10.0, float(settings.get("inspection_capture_delay_seconds", 0.0))))
        except Exception:
            clean["inspection_capture_delay_seconds"] = 0.0

        clean["confidence_range_enabled"] = bool(settings.get("confidence_range_enabled", False))

        try:
            min_pct = float(settings.get("confidence_min_pct", 80.0))
        except Exception:
            min_pct = 80.0
        try:
            max_pct = float(settings.get("confidence_max_pct", 90.0))
        except Exception:
            max_pct = 90.0

        min_pct = max(0.0, min(100.0, min_pct))
        max_pct = max(0.0, min(100.0, max_pct))
        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct

        clean["confidence_min_pct"] = min_pct
        clean["confidence_max_pct"] = max_pct

        # Range por modelo: cada modelo pode ter sua própria faixa de aprovação.
        # Ex.: modelo 2501 pode aprovar apenas de 70% até 78%, enquanto outro
        # modelo usa outra faixa. Mantém compatibilidade com o range global antigo.
        model_ranges = settings.get("confidence_ranges_by_model", {})
        clean_ranges = {}
        if isinstance(model_ranges, dict):
            for model_name, item in model_ranges.items():
                model_key = str(model_name or "").strip()
                if not model_key or not isinstance(item, dict):
                    continue
                try:
                    item_min = float(item.get("min_pct", item.get("confidence_min_pct", min_pct)))
                except Exception:
                    item_min = min_pct
                try:
                    item_max = float(item.get("max_pct", item.get("confidence_max_pct", max_pct)))
                except Exception:
                    item_max = max_pct
                item_min = max(0.0, min(100.0, item_min))
                item_max = max(0.0, min(100.0, item_max))
                if item_min > item_max:
                    item_min, item_max = item_max, item_min
                clean_ranges[model_key] = {
                    "enabled": bool(item.get("enabled", clean["confidence_range_enabled"])),
                    "min_pct": float(item_min),
                    "max_pct": float(item_max),
                }
        clean["confidence_ranges_by_model"] = clean_ranges

        try:
            consecutive_threshold = int(float(settings.get(
                "andon_consecutive_reject_threshold",
                settings.get("andon_reject_threshold", 3),
            )))
        except Exception:
            consecutive_threshold = 3
        consecutive_threshold = max(1, min(999, consecutive_threshold))

        try:
            total_threshold = int(float(settings.get("andon_total_reject_threshold", 10)))
        except Exception:
            total_threshold = 10
        total_threshold = max(1, min(999, total_threshold))

        clean["andon_reject_threshold"] = consecutive_threshold
        clean["andon_consecutive_reject_threshold"] = consecutive_threshold
        clean["andon_total_reject_threshold"] = total_threshold

        return clean

    def _get_model_confidence_range(self, model_name: str | None = None) -> dict:
        """Retorna a calibração de confiança do modelo atual.

        Se o modelo ainda não tiver faixa própria, usa a faixa global antiga como
        fallback. Assim nenhum arquivo antigo de configuração quebra.
        """
        settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
        model = str(model_name or self.selected_model.get() or "").strip()
        ranges = settings.get("confidence_ranges_by_model", {}) if isinstance(settings, dict) else {}
        if model and isinstance(ranges, dict) and model in ranges:
            item = ranges.get(model) or {}
            return {
                "enabled": bool(item.get("enabled", False)),
                "min_pct": float(item.get("min_pct", 0.0)),
                "max_pct": float(item.get("max_pct", 100.0)),
            }
        return {
            "enabled": bool(settings.get("confidence_range_enabled", False)),
            "min_pct": float(settings.get("confidence_min_pct", 80.0)),
            "max_pct": float(settings.get("confidence_max_pct", 90.0)),
        }

    def _set_model_confidence_range(self, model_name: str, enabled: bool, min_pct: float, max_pct: float) -> None:
        """Salva a faixa de aprovação separada para o modelo selecionado."""
        model = str(model_name or "").strip()
        if not model:
            return
        settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
        ranges = dict(settings.get("confidence_ranges_by_model", {}) or {})
        min_pct = max(0.0, min(100.0, float(min_pct)))
        max_pct = max(0.0, min(100.0, float(max_pct)))
        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct
        ranges[model] = {
            "enabled": bool(enabled),
            "min_pct": float(min_pct),
            "max_pct": float(max_pct),
        }
        settings["confidence_ranges_by_model"] = ranges
        # Também atualiza o fallback global para compatibilidade com inspection.py antigo.
        settings["confidence_range_enabled"] = bool(enabled)
        settings["confidence_min_pct"] = float(min_pct)
        settings["confidence_max_pct"] = float(max_pct)
        self.inspection_settings = settings

    def _sync_confidence_range_ui_for_model(self, model_name: str | None = None) -> None:
        """Carrega na tela o range salvo do modelo ativo."""
        try:
            item = self._get_model_confidence_range(model_name)
            self.confidence_range_enabled_var.set(bool(item.get("enabled", False)))
            self.confidence_min_pct_var.set(round(float(item.get("min_pct", 80.0)), 1))
            self.confidence_max_pct_var.set(round(float(item.get("max_pct", 90.0)), 1))
            self.confidence_range_status_var.set(self._format_confidence_range_status(model_name))
            self._refresh_state_buttons()
        except Exception:
            pass

    def _save_inspection_settings(self) -> None:
        """Salva configurações operacionais sem precisar alterar código."""
        try:
            self.inspection_settings_file.parent.mkdir(parents=True, exist_ok=True)
            self.inspection_settings = self._normalize_inspection_settings(self.inspection_settings)
            self.inspection_settings_file.write_text(
                json.dumps(self.inspection_settings, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as exc:
            messagebox.showerror(
                "Erro ao salvar configurações",
                f"Não foi possível salvar as configurações da inspeção.\n\n{exc}",
                parent=self.root,
            )
            raise

    def _format_confidence_range_status(self, model_name: str | None = None) -> str:
        try:
            model = str(model_name or self.selected_model.get() or "").strip()
            item = self._get_model_confidence_range(model)
            enabled = bool(item.get("enabled", False))
            min_pct = float(item.get("min_pct", 80.0))
            max_pct = float(item.get("max_pct", 90.0))
        except Exception:
            settings = getattr(self, "inspection_settings", self._default_inspection_settings())
            model = str(model_name or "").strip()
            enabled = bool(settings.get("confidence_range_enabled", False))
            min_pct = float(settings.get("confidence_min_pct", 80.0))
            max_pct = float(settings.get("confidence_max_pct", 90.0))

        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct

        label = f"modelo {model}" if model else "modelo atual"
        if enabled:
            return f"Range ativo ({label}): aprova de {min_pct:.1f}% até {max_pct:.1f}%"
        return f"Range desativado ({label}) | salvo {min_pct:.1f}% a {max_pct:.1f}%"

    def _save_confidence_range_from_ui(self):
        """Salva pela tela o range de confiança de aprovação/rejeição por modelo."""
        model = str(self.selected_model.get() or "").strip()
        if not model:
            messagebox.showwarning(
                "Modelo não selecionado",
                "Selecione ou crie um modelo antes de salvar o range de confiança.",
                parent=self.root,
            )
            return

        try:
            min_pct = float(self.confidence_min_pct_var.get())
            max_pct = float(self.confidence_max_pct_var.get())
        except Exception:
            messagebox.showwarning(
                "Range inválido",
                "Informe valores numéricos para o range de confiança.",
                parent=self.root,
            )
            return

        min_pct = max(0.0, min(100.0, min_pct))
        max_pct = max(0.0, min(100.0, max_pct))
        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct

        self.confidence_min_pct_var.set(round(min_pct, 1))
        self.confidence_max_pct_var.set(round(max_pct, 1))

        self._set_model_confidence_range(
            model_name=model,
            enabled=bool(self.confidence_range_enabled_var.get()),
            min_pct=float(min_pct),
            max_pct=float(max_pct),
        )
        self._save_inspection_settings()

        self.confidence_range_status_var.set(self._format_confidence_range_status(model))
        self._refresh_config_switches()
        self._refresh_main_shortcut_labels()
        self.status_var.set(f"Range do modelo {model} salvo: {self._format_confidence_range_status(model)}")

    def _get_confidence_range_settings(self, model_name: str | None = None) -> tuple[bool, float, float]:
        try:
            item = self._get_model_confidence_range(model_name)
            enabled = bool(item.get("enabled", False))
            min_pct = float(item.get("min_pct", 80.0))
            max_pct = float(item.get("max_pct", 90.0))
        except Exception:
            settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
            enabled = bool(settings.get("confidence_range_enabled", False))
            min_pct = float(settings.get("confidence_min_pct", 80.0))
            max_pct = float(settings.get("confidence_max_pct", 90.0))

        min_pct = max(0.0, min(100.0, min_pct))
        max_pct = max(0.0, min(100.0, max_pct))
        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct
        return enabled, min_pct, max_pct

    def _get_result_confidence_pct(self, result) -> float:
        try:
            confidence = float(self.inspector._rank(result))
        except Exception:
            confidence = 0.0
        return max(0.0, min(100.0, confidence * 100.0))

    def _apply_confidence_range_to_result(self, result):
        """Aplica o range salvo para o modelo do resultado.

        Regra solicitada: com range ativo, aprova somente dentro do intervalo.
        Ex.: 70% a 78% => 69.9% reprova e 78.1% também reprova.
        """
        model_name = str(getattr(result, "model_name", None) or self.selected_model.get() or "").strip()
        enabled, min_pct, max_pct = self._get_confidence_range_settings(model_name)
        confidence_pct = self._get_result_confidence_pct(result)

        if not enabled:
            return result

        in_range = min_pct <= confidence_pct <= max_pct
        result.approved = bool(in_range)

        reason = (
            f"range_modelo_{model_name}_ok:{confidence_pct:.1f}%_entre_{min_pct:.1f}_{max_pct:.1f}"
            if in_range
            else f"range_modelo_{model_name}_reprovado:{confidence_pct:.1f}%_fora_{min_pct:.1f}_{max_pct:.1f}"
        )
        try:
            if reason not in result.reasons:
                result.reasons.append(reason)
        except Exception:
            pass

        return result

    def _refresh_main_shortcut_labels(self):
        """Atualiza textos e cores dos botões de estado da tela principal."""
        try:
            auto_on = bool(self.auto_mode.get())
            reject_on = bool(self.reject_hand_enabled_var.get())

            self.main_auto_shortcut_var.set(
                "ESTEIRA AUTO: LIGADA" if auto_on else "ESTEIRA AUTO: DESLIGADA"
            )
            self.main_reject_shortcut_var.set(
                "BRAÇO NG: LIGADO" if reject_on else "BRAÇO NG: DESLIGADO"
            )
            self.reject_hand_status_var.set(
                "Rejeito NG: ATIVO" if reject_on else "Rejeito NG: DESATIVADO"
            )

            def style_state_button(button, on, text_on, text_off):
                if button is None:
                    return
                button.configure(
                    text=text_on if on else text_off,
                    bg="#16a34a" if on else "#dc2626",
                    fg="#ffffff",
                    activebackground="#15803d" if on else "#b91c1c",
                    activeforeground="#ffffff",
                )

            style_state_button(
                getattr(self, "auto_state_button", None),
                auto_on,
                "LIGADO",
                "DESLIGADO",
            )
            style_state_button(
                getattr(self, "braco_state_button", None),
                reject_on,
                "LIGADO",
                "DESLIGADO",
            )
            style_state_button(
                getattr(self, "main_auto_shortcut_button", None),
                auto_on,
                "ESTEIRA AUTO: LIGADA",
                "ESTEIRA AUTO: DESLIGADA",
            )
            style_state_button(
                getattr(self, "main_reject_shortcut_button", None),
                reject_on,
                "BRAÇO NG: LIGADO",
                "BRAÇO NG: DESLIGADO",
            )
            style_state_button(
                getattr(self, "reject_state_button", None),
                reject_on,
                "BRAÇO NG LIGADO",
                "BRAÇO NG DESLIGADO",
            )

            range_on = bool(self.confidence_range_enabled_var.get())
            style_state_button(
                getattr(self, "range_state_button", None),
                range_on,
                "RANGE LIGADO",
                "RANGE DESLIGADO",
            )
        except Exception:
            pass


    def _toggle_auto_mode_shortcut(self):
        """Liga/desliga o teste automático direto pela tela principal."""
        try:
            self.auto_mode.set(not bool(self.auto_mode.get()))
        except Exception:
            return
        self._toggle_auto_mode()
        self._refresh_main_shortcut_labels()

    def _toggle_reject_hand_shortcut(self):
        """Liga/desliga o acionamento físico do braço NG direto pela tela principal."""
        try:
            self.reject_hand_enabled_var.set(not self._is_reject_hand_enabled())
        except Exception:
            return
        self._toggle_reject_hand_enabled()
        self._refresh_main_shortcut_labels()


    def _refresh_state_buttons(self):
        """Atualiza todos os botões de estado do front novo."""
        try:
            self._refresh_main_shortcut_labels()
        except Exception:
            pass
        try:
            self._refresh_config_switches()
        except Exception:
            pass

    def _save_reject_delay_from_ui(self):
        """Compatibilidade do front novo: salva o tempo do braço NG."""
        return self._apply_reject_delay_from_ui()

    def _toggle_confidence_range_from_ui(self):
        """Liga/desliga o range do modelo ativo e salva imediatamente."""
        try:
            self.confidence_range_enabled_var.set(not bool(self.confidence_range_enabled_var.get()))
            model = str(self.selected_model.get() or "").strip()
            if model:
                self._set_model_confidence_range(
                    model_name=model,
                    enabled=bool(self.confidence_range_enabled_var.get()),
                    min_pct=float(self.confidence_min_pct_var.get()),
                    max_pct=float(self.confidence_max_pct_var.get()),
                )
                self._save_inspection_settings()
            self.confidence_range_status_var.set(self._format_confidence_range_status(model))
        except Exception:
            pass
        self._refresh_state_buttons()

    def _draw_flow_indicator(self):
        """Compatibilidade do front novo: redesenha o farol de vazão com o estado atual."""
        try:
            status_text = str(self.flow_status_var.get()).upper()
            if "APROV" in status_text or "OK" in status_text:
                status = "OK"
            elif "REPROV" in status_text or "NG" in status_text:
                status = "NG"
            else:
                status = "WAIT"
            self._draw_flow_light(status)
        except Exception:
            pass

    def _mock_flow_connect(self):
        """Compatibilidade do front novo: conecta/desconecta serial mockada da vazão."""
        return self._toggle_mock_serial()

    def _get_reject_delay_seconds(self) -> float:
        """Lê e valida o tempo configurado para acionar a mão de rejeito.

        O valor pode ser alterado pela tela no painel:
        "Esteira / mão de rejeito".

        Limites:
        - mínimo: 0.1 segundo
        - máximo: 60.0 segundos
        """
        try:
            if hasattr(self, "reject_delay_var"):
                delay = float(self.reject_delay_var.get())
            else:
                delay = float(getattr(self, "reject_delay_seconds", 3.0) or 3.0)
        except Exception:
            delay = 1.0

        delay = max(0.1, min(60.0, delay))
        self.reject_delay_seconds = delay

        try:
            if hasattr(self, "reject_delay_var"):
                self.reject_delay_var.set(round(delay, 1))
        except Exception:
            pass

        try:
            if hasattr(self, "reject_delay_status_var"):
                self.reject_delay_status_var.set(f"Tempo atual: {delay:.1f}s")
        except Exception:
            pass

        return delay

    def _get_inspection_capture_delay_seconds(self) -> float:
        """Tempo configurável entre ID criado e captura do frame de inspeção."""
        try:
            delay = float(self.inspection_capture_delay_var.get())
        except Exception:
            delay = float(getattr(self, "inspection_capture_delay_seconds", 0.0) or 0.0)

        delay = max(0.0, min(10.0, delay))
        try:
            self.inspection_capture_delay_var.set(round(delay, 1))
        except Exception:
            pass
        self.inspection_capture_delay_seconds = delay
        return delay

    def _save_inspection_capture_delay_from_ui(self):
        """Salva pela tela o tempo de captura após a peça receber ID."""
        delay = self._get_inspection_capture_delay_seconds()
        self.inspection_settings["inspection_capture_delay_seconds"] = float(delay)
        self._save_inspection_settings()

        msg = f"Captura salva: {delay:.1f}s após ID"
        try:
            self.inspection_capture_delay_status_var.set(msg)
        except Exception:
            pass
        self._set_status_text(f"Tempo de captura da inspeção salvo: {delay:.1f}s após ID.")

    def _apply_reject_delay_from_ui(self):
        """Salva pela interface o tempo da esteira/mão de rejeito."""
        delay = self._get_reject_delay_seconds()
        command = str(getattr(self, "reject_serial_command", "ESTEIRA_1_NG")).strip()

        self.inspection_settings["reject_delay_seconds"] = float(delay)
        self._save_inspection_settings()

        self.reject_delay_status_var.set(f"Tempo salvo: {delay:.1f}s")
        self.status_var.set(
            f"Tempo da mão de rejeito SALVO: {delay:.1f}s | Comando: {command}"
        )
        self._append_reject_log(f"Tempo de rejeito salvo pela tela: {delay:.1f}s")

    def _is_reject_hand_enabled(self) -> bool:
        """Retorna se a mão de rejeito física está liberada para NG."""
        try:
            return bool(self.reject_hand_enabled_var.get())
        except Exception:
            return True

    def _toggle_reject_hand_enabled(self):
        """Ativa ou desativa apenas o acionamento físico da mão de rejeito.

        A inspeção continua funcionando normalmente:
        - se a peça for NG, continua reprovando;
        - continua salvando evidência;
        - continua atualizando contadores/dashboard;
        - só bloqueia/libera o envio do comando ESTEIRA_1_NG.
        """
        enabled = self._is_reject_hand_enabled()
        status = "ATIVO" if enabled else "DESATIVADO"

        try:
            self.reject_hand_status_var.set(f"Rejeito NG: {status}")
        except Exception:
            pass

        if enabled:
            msg = "Mão de rejeito ATIVADA para peças NG."
        else:
            msg = "Mão de rejeito DESATIVADA. Peças NG não acionarão a esteira."

        self._append_reject_log(msg)
        try:
            self.status_var.set(msg)
        except Exception:
            pass

        self._refresh_main_shortcut_labels()


    def _connect_reject_serial_async(self):
        """Tenta abrir a serial da mão de rejeito em segundo plano, com cooldown.

        A função impede várias tentativas simultâneas de abrir COM, porque abrir e
        fechar a serial repetidamente pode resetar Arduino e agravar queda USB.
        """
        if not getattr(self, "reject_serial_enabled", True):
            return

        now = time.time()
        if getattr(self, "reject_serial_connect_in_progress", False):
            return
        if (now - float(getattr(self, "reject_serial_last_connect_attempt_ts", 0.0))) < float(getattr(self, "reject_serial_reconnect_cooldown_sec", 4.0)):
            return

        self.reject_serial_connect_in_progress = True
        self.reject_serial_last_connect_attempt_ts = now

        def worker():
            ok, msg = self._ensure_reject_serial(force=True)
            def update_status():
                self.reject_serial_connect_in_progress = False
                if ok:
                    self._append_reject_log(f"Serial rejeito conectada: {msg}")
                else:
                    self._append_reject_log(f"Serial rejeito aguardando conexão: {msg}")
            try:
                self.root.after(0, update_status)
            except Exception:
                self.reject_serial_connect_in_progress = False

        threading.Thread(target=worker, daemon=True).start()


    def _append_reject_log(self, message: str):
        """Registra status da mão de rejeito sem travar a interface."""
        try:
            print(f"[REJEITO] {message}")
        except Exception:
            pass


    def _get_reject_serial_candidates(self, full_scan: bool = False) -> list[str]:
        """Retorna portas COM candidatas para a mão de rejeito.

        Durante produção, tenta primeiro somente a porta preferida para não ficar
        abrindo COMs inexistentes em loop. A varredura completa fica limitada por
        intervalo de tempo.
        """
        candidates = []
        try:
            preferred = str(getattr(self, "reject_serial_port", "") or "").strip().upper()
            if preferred:
                candidates.append(preferred)
        except Exception:
            pass

        now = time.time()
        allow_full_scan = bool(full_scan) or (now - float(getattr(self, "reject_serial_last_full_scan_ts", 0.0))) >= float(getattr(self, "reject_serial_full_scan_interval_sec", 60.0))
        if not allow_full_scan:
            return candidates or ["COM4"]

        self.reject_serial_last_full_scan_ts = now
        for port in getattr(self, "reject_serial_ports_to_try", ["COM4", "COM1", "COM2", "COM3", "COM5"]):
            port = str(port or "").strip().upper()
            if port and port not in candidates:
                candidates.append(port)

        return candidates or ["COM4"]

    def _close_reject_serial_safely(self) -> None:
        """Fecha a serial NG sem derrubar a aplicação."""
        try:
            if self.reject_serial is not None:
                try:
                    if getattr(self.reject_serial, "is_open", False):
                        self.reject_serial.close()
                except Exception:
                    pass
        finally:
            self.reject_serial = None
            self.reject_serial_connected = False


    def _ensure_reject_serial(self, force: bool = False) -> tuple[bool, str]:
        """Garante conexão serial aberta para enviar comando ao Arduino.

        Robusto contra desconexão USB:
        - usa timeout curto;
        - tenta COM5 e depois COM1 até COM5;
        - fecha conexão quebrada automaticamente;
        - nunca mostra erro em janela dentro do loop de produção.
        """
        if not getattr(self, "reject_serial_enabled", True):
            return False, "integração desativada"

        if serial is None:
            return False, "pyserial não instalado. Rode: pip install pyserial"

        with self.reject_serial_lock:
            # Reutiliza conexão aberta quando estiver válida.
            try:
                if self.reject_serial is not None and getattr(self.reject_serial, "is_open", False):
                    self.reject_serial_connected = True
                    return True, f"{getattr(self, 'reject_serial_port', 'COM?')} @ {self.reject_serial_baudrate}"
            except Exception:
                self._close_reject_serial_safely()

            now = time.time()
            if not force and (now - float(getattr(self, "reject_serial_last_connect_attempt_ts", 0.0))) < float(getattr(self, "reject_serial_reconnect_cooldown_sec", 4.0)):
                return False, "aguardando intervalo seguro para reconectar serial"
            self.reject_serial_last_connect_attempt_ts = now

            last_error = ""
            for port in self._get_reject_serial_candidates(full_scan=force):
                try:
                    self._close_reject_serial_safely()
                    ser = serial.Serial(
                        port=port,
                        baudrate=int(self.reject_serial_baudrate),
                        timeout=float(getattr(self, "reject_serial_timeout", 0.20)),
                        write_timeout=float(getattr(self, "reject_serial_write_timeout", 0.35)),
                        dsrdtr=False,
                        rtscts=False,
                    )

                    # Warm-up curto. Antes era 2s e dava sensação de travamento/demora.
                    warmup = float(getattr(self, "reject_serial_warmup_seconds", 0.35))
                    if warmup > 0:
                        time.sleep(min(0.8, max(0.0, warmup)))

                    self.reject_serial = ser
                    self.reject_serial_port = port
                    self.reject_serial_connected = True
                    self.reject_serial_last_error = ""
                    return True, f"{port} @ {self.reject_serial_baudrate}"
                except Exception as exc:
                    last_error = f"{port}: {exc}"
                    self.reject_serial_last_error = last_error
                    self.reject_serial_connected = False
                    try:
                        self._close_reject_serial_safely()
                    except Exception:
                        pass

            return False, last_error or "nenhuma porta COM1-COM5 disponível"


    def _test_reject_hand_from_config(self):
        """Aciona a mão de rejeito uma vez para teste/regulagem pelo menu Central de Controle.

        Esta função é manual e não altera a regra de segurança da produção:
        durante a inspeção automática, o braço continua acionando somente quando
        uma peça com ID real termina REPROVADA.
        """
        command = str(getattr(self, "reject_serial_command", "ESTEIRA_1_NG")).strip()
        if not command:
            messagebox.showerror("Teste da mão de rejeito", "Comando de rejeito vazio. Verifique a configuração.")
            return

        delay = self._get_reject_delay_seconds()
        confirm = messagebox.askyesno(
            "Teste da mão de rejeito",
            "Acionar a mão de rejeito agora para teste/regulagem?\n\n"
            f"Comando: {command}\n"
            f"Tempo configurado: {delay:.1f}s\n\n"
            "Use somente com a área segura e sem risco para o operador.",
        )
        if not confirm:
            return

        def worker():
            ok, msg = self._ensure_reject_serial()
            if not ok:
                self._append_reject_log(f"Teste manual falhou ao conectar serial: {msg}")
                try:
                    self.root.after(0, lambda: messagebox.showerror("Teste da mão de rejeito", f"Falha serial: {msg}"))
                except Exception:
                    pass
                return

            try:
                with self.reject_serial_lock:
                    self.reject_serial.write((command + "\n").encode())
                    self.reject_serial.flush()

                self._append_reject_log(f"TESTE MANUAL -> {command}")
                try:
                    self.root.after(0, lambda: self.status_var.set(f"[REJEITO] Teste manual enviado: {command}"))
                except Exception:
                    pass
            except Exception as exc:
                self.reject_serial_connected = False
                self.reject_serial_last_error = str(exc)
                self._append_reject_log(f"Erro no teste manual da mão de rejeito: {exc}")
                try:
                    self.root.after(0, lambda: messagebox.showerror("Teste da mão de rejeito", f"Erro ao enviar comando: {exc}"))
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def _send_serial_command_now(self, command: str, label: str = "SERIAL", retry: bool = True) -> bool:
        """Envia um comando serial genérico para o Arduino sem travar a interface.

        Usado tanto pelo rejeito físico quanto pelo ANDON/sinaleira.
        Mantém a mesma conexão COM já usada pelo braço NG.
        """
        command = str(command or "").strip()
        if not command:
            self._append_reject_log(f"{label}: comando vazio. Nada enviado.")
            return False

        def try_write_once() -> tuple[bool, str]:
            ok, msg = self._ensure_reject_serial()
            if not ok:
                return False, msg
            try:
                with self.reject_serial_lock:
                    if self.reject_serial is None or not getattr(self.reject_serial, "is_open", False):
                        return False, "serial fechada"
                    self.reject_serial.write((command + "\n").encode("utf-8"))
                    self.reject_serial.flush()
                return True, msg
            except Exception as exc:
                self.reject_serial_last_error = str(exc)
                self._close_reject_serial_safely()
                return False, str(exc)

        ok, msg = try_write_once()
        if not ok and retry:
            self._append_reject_log(f"{label}: primeira tentativa falhou ({msg}). Tentando reconectar...")
            ok, msg = try_write_once()

        if ok:
            self._append_reject_log(f"TX {label} -> {command} | {msg}")
            return True

        self._append_reject_log(f"Falha TX {label} -> {command}: {msg}")
        return False


    def _send_reject_command_now(self, piece_id: int | str | None = None):
        """Envia o comando de NG para a mão de rejeito sem travar a tela."""
        if not self._is_reject_hand_enabled():
            self._append_reject_log(
                "Envio bloqueado: mão de rejeito está DESATIVADA. Comando NG não enviado."
            )
            return

        command = str(getattr(self, "reject_serial_command", "ESTEIRA_1_NG")).strip()
        if not command:
            self._append_reject_log("Comando vazio. Nada enviado.")
            return

        label_id = f" ID {piece_id}" if piece_id is not None else ""
        ok = self._send_serial_command_now(command, label=f"NG{label_id}", retry=True)

        if ok:
            try:
                mensagem = f"[REJEITO] Comando NG enviado para a esteira{label_id}."
                self.root.after(0, lambda msg=mensagem: self.status_var.set(msg))
            except Exception:
                pass
        else:
            try:
                self.root.after(0, lambda: self.status_var.set(
                    self.status_var.get() + "\n[REJEITO] USB/Serial indisponível para acionar NG"
                ))
            except Exception:
                pass


    def _save_andon_threshold_from_ui(self) -> None:
        """Salva os limites do ANDON: NG seguidos e NG total acumulado."""
        try:
            consecutive_threshold = int(float(self.andon_consecutive_reject_threshold_var.get()))
            total_threshold = int(float(self.andon_total_reject_threshold_var.get()))
        except Exception:
            messagebox.showerror(
                "Alarme ANDON",
                "Informe quantidades válidas. Exemplo: 3 NG seguidos e 10 NG total.",
                parent=self.root,
            )
            return

        consecutive_threshold = max(1, min(999, consecutive_threshold))
        total_threshold = max(1, min(999, total_threshold))

        self.andon_consecutive_reject_threshold = consecutive_threshold
        self.andon_total_reject_threshold = total_threshold
        self.andon_reject_threshold = consecutive_threshold

        try:
            self.andon_consecutive_reject_threshold_var.set(consecutive_threshold)
            self.andon_total_reject_threshold_var.set(total_threshold)
        except Exception:
            pass

        try:
            settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
            settings["andon_reject_threshold"] = int(consecutive_threshold)
            settings["andon_consecutive_reject_threshold"] = int(consecutive_threshold)
            settings["andon_total_reject_threshold"] = int(total_threshold)
            self.inspection_settings = settings
            self._save_inspection_settings()
        except Exception:
            return

        status = f"Alarme atual: {consecutive_threshold} NG seguidos ou {total_threshold} NG total"
        try:
            self.andon_threshold_status_var.set(status)
        except Exception:
            pass

        try:
            self._append_reject_log(
                f"Limites ANDON salvos: {consecutive_threshold} NG seguidos | {total_threshold} NG total."
            )
        except Exception:
            pass

        try:
            self.status_var.set(status)
        except Exception:
            pass

        # Se o operador reduziu algum limite e a contagem atual já atingiu o valor,
        # o alerta pode disparar imediatamente.
        self._start_andon_reject_alarm_if_needed()

    def _send_andon_command_async(self, command: str, label: str = "ANDON") -> None:
        """Envia comando de sinaleira em segundo plano."""
        def worker():
            self._send_serial_command_now(command, label=label, retry=True)
        threading.Thread(target=worker, daemon=True).start()

    def _send_andon_command_sequence_async(self, commands: list[tuple[str, str]], delay_sec: float = 0.15) -> None:
        """Envia uma sequência curta de comandos ANDON sem travar a interface.

        O comando principal do Arduino atualizado é ALARME_ON/ALARME_OFF.
        Mesmo assim mantemos D/1 e 0/L como redundância elétrica segura para
        garantir que a sinaleira mude de estado caso a placa ainda esteja com
        uma versão anterior do código ou perca um comando isolado.
        A serial continua usando lock interno, então o rejeito ESTEIRA_1_NG
        não é bloqueado permanentemente pelo ANDON.
        """
        def worker():
            for idx, (cmd, lbl) in enumerate(commands):
                try:
                    self._send_serial_command_now(cmd, label=lbl, retry=True)
                except Exception as exc:
                    try:
                        self._append_reject_log(f"Falha ao enviar {lbl}: {exc}")
                    except Exception:
                        pass
                if idx < len(commands) - 1:
                    time.sleep(max(0.05, float(delay_sec or 0.15)))

        threading.Thread(target=worker, daemon=True).start()

    def _start_andon_reject_alarm_if_needed(self) -> None:
        """Dispara alerta ANDON por NG seguidos ou por NG total acumulado."""
        try:
            consecutive_threshold = int(getattr(self, "andon_consecutive_reject_threshold", getattr(self, "andon_reject_threshold", 3)) or 3)
        except Exception:
            consecutive_threshold = 3
        try:
            total_threshold = int(getattr(self, "andon_total_reject_threshold", 10) or 10)
        except Exception:
            total_threshold = 10

        consecutive_threshold = max(1, consecutive_threshold)
        total_threshold = max(1, total_threshold)

        rejected_total = int(getattr(self, "rejected_count", 0) or 0)
        consecutive_ng = int(getattr(self, "consecutive_rejected_count", 0) or 0)
        last_total_ack = int(getattr(self, "andon_alarm_ack_total_rejected_count", getattr(self, "andon_alarm_ack_rejected_count", 0)) or 0)

        # ANDON por total acumulado:
        # antes o sistema exigia "mais X rejeitos depois da última liberação".
        # Isso fazia uma liberação por NG seguidos em 3 NG adiar o alerta total
        # de 6 NG para 9 NG. Agora o total dispara por marco acumulado:
        # limite 6 => dispara em 6, depois 12, depois 18...
        try:
            next_total_target = ((max(0, last_total_ack) // total_threshold) + 1) * total_threshold
        except Exception:
            next_total_target = total_threshold

        if self.andon_alarm_active:
            return

        reason = ""
        detail = ""
        if rejected_total >= total_threshold and rejected_total >= next_total_target:
            reason = "NG total"
            detail = f"{rejected_total} NG acumulados no total. Limite atual: {total_threshold}. Próximo marco: {next_total_target}."
        elif consecutive_ng >= consecutive_threshold:
            reason = "NG seguidos"
            detail = f"{consecutive_ng} NG seguidos. Limite: {consecutive_threshold}."
        else:
            return

        self.andon_alarm_trigger_reason = reason
        self.andon_alarm_active = True
        self.andon_alarm_stop_event.clear()
        self._append_reject_log(f"ANDON acionado por {reason}: {detail} Aguardando liberação do operador.")

        try:
            self.status_var.set(
                self.status_var.get()
                + f"\n[ANDON] ALERTA por {reason}: {detail} Clique em LIBERAR para voltar ao verde."
            )
        except Exception:
            pass

        # Aciona o ANDON no Arduino.
        # Mantém ALARME_ON como comando principal e envia D/1 como redundância
        # para garantir verde desligado e vermelho/buzzer ligado.
        # Esses comandos são rápidos e não alteram a lógica do braço de rejeito,
        # que continua recebendo ESTEIRA_1_NG quando uma peça reprova.
        self._send_andon_command_sequence_async(
            [
                (self.andon_alarm_on_command, "ANDON_ALARME_ON"),
                (self.andon_green_off_command, "ANDON_VERDE_OFF_SEGURANCA"),
                (self.andon_red_on_command, "ANDON_RED_BUZZER_ON_SEGURANCA"),
            ],
            delay_sec=0.15,
        )

        self._show_andon_alarm_window(
            rejected_total,
            reason=reason,
            consecutive_count=consecutive_ng,
            consecutive_threshold=consecutive_threshold,
            total_threshold=total_threshold,
        )

    def _start_andon_blink_thread(self) -> None:
        """Pisca luz vermelha/buzzer até o operador liberar."""
        if self.andon_alarm_thread is not None and self.andon_alarm_thread.is_alive():
            return

        def worker():
            red_on = False
            while not self.andon_alarm_stop_event.is_set():
                red_on = not red_on
                command = self.andon_red_on_command if red_on else self.andon_red_off_command
                label = "ANDON_RED_ON" if red_on else "ANDON_RED_OFF"
                self._send_serial_command_now(command, label=label, retry=True)
                time.sleep(float(getattr(self, "andon_alarm_blink_interval_sec", 0.45) or 0.45))

        self.andon_alarm_thread = threading.Thread(target=worker, daemon=True)
        self.andon_alarm_thread.start()

    def _center_andon_alarm_window(self, win, width: int = 720, height: int = 360) -> None:
        """Centraliza o alerta ANDON na tela principal."""
        try:
            self.root.update_idletasks()
            win.update_idletasks()

            root_x = int(self.root.winfo_rootx())
            root_y = int(self.root.winfo_rooty())
            root_w = int(self.root.winfo_width())
            root_h = int(self.root.winfo_height())

            if root_w <= 1 or root_h <= 1:
                screen_w = int(win.winfo_screenwidth())
                screen_h = int(win.winfo_screenheight())
                x = max(0, (screen_w - width) // 2)
                y = max(0, (screen_h - height) // 2)
            else:
                x = max(0, root_x + (root_w - width) // 2)
                y = max(0, root_y + (root_h - height) // 2)

            win.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            try:
                screen_w = int(win.winfo_screenwidth())
                screen_h = int(win.winfo_screenheight())
                x = max(0, (screen_w - width) // 2)
                y = max(0, (screen_h - height) // 2)
                win.geometry(f"{width}x{height}+{x}+{y}")
            except Exception:
                pass

    def _show_andon_alarm_window(
        self,
        rejected_count_snapshot: int,
        *,
        reason: str = "NG total",
        consecutive_count: int = 0,
        consecutive_threshold: int | None = None,
        total_threshold: int | None = None,
    ) -> None:
        """Abre alerta de rejeitos centralizado com botão obrigatório de liberação."""
        try:
            if self.andon_alarm_window is not None and self.andon_alarm_window.winfo_exists():
                try:
                    self._center_andon_alarm_window(self.andon_alarm_window, 720, 360)
                    self.andon_alarm_window.lift()
                    self.andon_alarm_window.focus_force()
                except Exception:
                    pass
                return
        except Exception:
            pass

        try:
            win = tk.Toplevel(self.root)
            self.andon_alarm_window = win
            win.title("ALERTA DE REJEITOS")
            win.configure(bg="#fef2f2")
            win.resizable(False, False)
            try:
                win.attributes("-topmost", True)
            except Exception:
                pass
            try:
                win.transient(self.root)
            except Exception:
                pass

            frame = tk.Frame(win, bg="#fef2f2", padx=34, pady=26)
            frame.pack(fill="both", expand=True)

            tk.Label(
                frame,
                text="⚠ ALERTA DE QUALIDADE",
                bg="#fef2f2",
                fg="#dc2626",
                font=("Segoe UI", 22, "bold"),
                anchor="center",
                justify="center",
            ).pack(fill="x", pady=(0, 18))

            try:
                consecutive_threshold = int(consecutive_threshold or getattr(self, "andon_consecutive_reject_threshold", 3) or 3)
            except Exception:
                consecutive_threshold = 3
            try:
                total_threshold = int(total_threshold or getattr(self, "andon_total_reject_threshold", 10) or 10)
            except Exception:
                total_threshold = 10

            if reason == "NG seguidos":
                message = (
                    f"Alerta por NG seguidos: {int(consecutive_count or 0)} NG seguidos.\n"
                    f"Limite configurado: {consecutive_threshold} NG seguidos."
                )
            else:
                message = (
                    f"Alerta por NG total: {int(rejected_count_snapshot or 0)} peças rejeitadas acumuladas.\n"
                    f"Limite configurado: {total_threshold} rejeitos no total."
                )

            tk.Label(
                frame,
                text=message,
                bg="#fef2f2",
                fg="#111827",
                font=("Segoe UI", 13, "bold"),
                wraplength=640,
                justify="center",
                anchor="center",
            ).pack(fill="x", pady=(0, 12))

            tk.Label(
                frame,
                text=(
                    "A luz vermelha/buzzer deve ficar piscando até a liberação manual.\n"
                    "A luz verde só volta depois que o operador clicar no botão abaixo."
                ),
                bg="#fef2f2",
                fg="#374151",
                justify="center",
                anchor="center",
                wraplength=640,
                font=("Segoe UI", 11),
            ).pack(fill="x", pady=(0, 24))

            tk.Button(
                frame,
                text="LIBERAR ALARME E VOLTAR PARA VERDE",
                command=self._release_andon_alarm,
                bg="#16a34a",
                fg="#ffffff",
                activebackground="#15803d",
                activeforeground="#ffffff",
                relief="flat",
                bd=0,
                padx=18,
                pady=16,
                font=("Segoe UI", 11, "bold"),
                cursor="hand2",
            ).pack(fill="x")

            self._center_andon_alarm_window(win, 720, 360)

            # Não permite fechar pelo X sem liberar, para não deixar alarme ativo sem controle.
            win.protocol("WM_DELETE_WINDOW", lambda: None)
            try:
                win.grab_set()
            except Exception:
                pass
            try:
                win.lift()
                win.focus_force()
            except Exception:
                pass
        except Exception as exc:
            self._append_reject_log(f"Falha ao abrir alerta ANDON: {exc}")

    def _release_andon_alarm(self) -> None:
        """Libera o alerta: para vermelho/buzzer e volta a sinaleira verde."""
        self.andon_alarm_stop_event.set()
        self.andon_alarm_active = False
        try:
            current_rejected_total = int(getattr(self, "rejected_count", 0) or 0)
            self.andon_alarm_ack_rejected_count = current_rejected_total
            self.andon_alarm_ack_total_rejected_count = current_rejected_total
        except Exception:
            self.andon_alarm_ack_rejected_count = 0
            self.andon_alarm_ack_total_rejected_count = 0

        # Depois da liberação manual, o alerta de NG seguidos começa uma nova sequência.
        try:
            self.consecutive_rejected_count = 0
        except Exception:
            pass

        # Libera o ANDON no Arduino.
        # Mantém ALARME_OFF como comando principal e envia 0/L como redundância
        # para garantir vermelho/buzzer desligado e verde ligado.
        self._send_andon_command_sequence_async(
            [
                (self.andon_alarm_off_command, "ANDON_ALARME_OFF"),
                (self.andon_red_off_command, "ANDON_RED_BUZZER_OFF_SEGURANCA"),
                (self.andon_green_on_command, "ANDON_VERDE_ON_SEGURANCA"),
            ],
            delay_sec=0.15,
        )

        try:
            if self.andon_alarm_window is not None and self.andon_alarm_window.winfo_exists():
                try:
                    self.andon_alarm_window.grab_release()
                except Exception:
                    pass
                self.andon_alarm_window.destroy()
        except Exception:
            pass
        self.andon_alarm_window = None

        try:
            self.status_var.set(
                self.status_var.get()
                + f"\n[ANDON] Alarme liberado pelo operador. Rejeitos atuais: {self.rejected_count}."
            )
        except Exception:
            pass
        self._append_reject_log("ANDON liberado: ALARME_OFF enviado, vermelho/buzzer OFF e verde ON.")


    def _normalize_piece_id_for_reject(self, piece_id: int | str | None) -> str | None:
        """Normaliza e valida ID da peça para liberar o braço NG."""
        if piece_id is None:
            return None
        value = str(piece_id).strip()
        if not value or value.lower() in {"none", "null", "sem id", "sem_id"}:
            return None
        return value

    def _track_confirms_rejected_piece(self, track_id: int | None, piece_id: str) -> bool:
        """Confirma que o ID pertence a uma peça testada e reprovada."""
        if track_id is None:
            # Inspeção manual sem track não deve acionar o braço físico.
            # O braço NG é exclusivo para peça rastreada/testada na ROI.
            return False

        track = self.object_tracks.get(track_id)
        if not track:
            # A peça pode sair da câmera antes do fim do processamento.
            # Como o snapshot e o ID já foram gerados a partir de uma presença real,
            # o NG continua autorizado para não perder rejeição na esteira.
            return True

        try:
            track_piece_id = self._normalize_piece_id_for_reject(track.get("piece_id"))
        except Exception:
            track_piece_id = None

        if track_piece_id != piece_id:
            return False
        if not bool(track.get("tested", False)):
            return False
        if str(track.get("result_text", "")).upper() != "NG":
            return False
        if bool(track.get("approved", True)):
            return False

        return True

    def _schedule_reject_command_if_needed(self, result, piece_id: int | str | None = None, track_id: int | None = None):
        """Agenda a mão de rejeito para cada ID realmente testado e REPROVADO.

        Regra operacional:
        - cada ID NG aciona a mão de rejeito uma vez;
        - se 4 peças diferentes forem NG, a mão será acionada 4 vezes;
        - peça aprovada não aciona;
        - resultado sem ID confirmado não aciona;
        - não depende da peça continuar visível depois do resultado final.
        """
        if result is None:
            return

        if bool(getattr(result, "approved", False)):
            return

        result_piece_id = self._normalize_piece_id_for_reject(getattr(result, "item_id", None))
        requested_piece_id = self._normalize_piece_id_for_reject(piece_id)
        final_piece_id = result_piece_id or requested_piece_id

        if final_piece_id is None:
            self._append_reject_log(
                "NG ignorado: resultado reprovado sem ID de peça confirmado. BRAÇO REJEITO não acionado."
            )
            return

        if result_piece_id is not None and requested_piece_id is not None and result_piece_id != requested_piece_id:
            self._append_reject_log(
                f"NG ignorado: ID do resultado ({result_piece_id}) diferente do ID solicitado ({requested_piece_id})."
            )
            return

        # Confirma no momento do resultado final quando houver track.
        # Depois de agendado, não cancelamos só porque a peça saiu da ROI,
        # pois na esteira a peça pode sair da câmera antes do tempo de atuação.
        if track_id is not None and not self._track_confirms_rejected_piece(track_id, final_piece_id):
            self._append_reject_log(
                f"NG ignorado para ID {final_piece_id}: track não confirma peça testada e reprovada no resultado final."
            )
            return

        if final_piece_id in self.reject_command_sent_piece_ids:
            self._append_reject_log(
                f"NG ignorado para ID {final_piece_id}: comando já foi enviado/agendado para esta peça."
            )
            return

        if not self._is_reject_hand_enabled():
            self._append_reject_log(
                f"NG confirmado no ID {final_piece_id}, mas o braço NG está DESATIVADO. Comando não será enviado."
            )
            try:
                self.status_var.set(
                    self.status_var.get()
                    + "\n[REJEITO] NG confirmado, mas acionamento físico está DESATIVADO"
                )
            except Exception:
                pass
            return

        self.reject_command_sent_piece_ids.add(final_piece_id)

        delay = self._get_reject_delay_seconds()
        command = str(getattr(self, "reject_serial_command", "ESTEIRA_1_NG")).strip()

        self._append_reject_log(
            f"NG confirmado. Agendando comando {command} em {delay:.1f}s para ID {final_piece_id}."
        )

        try:
            self.status_var.set(
                self.status_var.get() + f"\n[REJEITO] {command} agendado em {delay:.1f}s para ID {final_piece_id}"
            )
        except Exception:
            pass

        def delayed_sender(piece_id_snapshot=final_piece_id):
            time.sleep(max(0.0, delay))

            if not self._is_reject_hand_enabled():
                self._append_reject_log(
                    f"Envio cancelado: braço NG foi DESATIVADO antes do disparo do ID {piece_id_snapshot}."
                )
                return

            # Importante:
            # não validar o track novamente aqui. A decisão NG já foi finalizada
            # para o ID. Se a peça sair da ROI antes do delay, o rejeito ainda
            # precisa acionar no tempo configurado.
            self._send_reject_command_now(piece_id=piece_id_snapshot)

        threading.Thread(target=delayed_sender, daemon=True).start()


    def _hide_right_drawer(self):
        """Mantém a tela Núcleo de Visão limpa: câmera + status principal."""
        for attr in ("right_panel", "controls_panel", "side_panel", "config_panel", "right_drawer", "drawer_frame"):
            panel = getattr(self, attr, None)
            if panel is not None:
                try:
                    panel.grid_remove()
                except Exception:
                    try:
                        panel.pack_forget()
                    except Exception:
                        pass

    def _show_right_drawer(self):
        """Mostra o painel lateral apenas quando o menu pedir configuração."""
        shown = False
        for attr in ("right_panel", "controls_panel", "side_panel", "config_panel", "right_drawer", "drawer_frame"):
            panel = getattr(self, attr, None)
            if panel is not None:
                try:
                    panel.grid()
                    shown = True
                    break
                except Exception:
                    try:
                        panel.pack(side=tk.RIGHT, fill=tk.Y)
                        shown = True
                        break
                    except Exception:
                        pass
        return shown


    def _build_flow_tab(self):
        """Tela de Núcleo de Vazão no mesmo Plano B claro do sistema."""
        c = getattr(self, "ui_colors", {}) or {}
        self.flow_tab.columnconfigure(0, weight=1)
        self.flow_tab.rowconfigure(0, weight=1)

        shell = ttk.Frame(self.flow_tab, style="App.TFrame")
        shell.grid(row=0, column=0, sticky="nsew")
        shell.columnconfigure(1, weight=1)
        shell.rowconfigure(0, weight=1)

        sidebar = ttk.Frame(shell, style="Sidebar.TFrame", width=230)
        sidebar.grid(row=0, column=0, sticky="ns")
        sidebar.grid_propagate(False)
        sidebar.columnconfigure(0, weight=1)

        ttk.Label(sidebar, text="LineVision", style="SidebarActive.TLabel", anchor="center", font=("Segoe UI", 12, "bold")).grid(row=0, column=0, sticky="ew", pady=(18, 6), padx=8)
        ttk.Label(sidebar, text="Inspeção Neural", style="Sidebar.TLabel", anchor="center").grid(row=1, column=0, sticky="ew", pady=(0, 18), padx=10)

        self.flow_sidebar_buttons = {}
        nav_items = [
            ("visao", "▣  Visão Neural", "Sidebar.TButton", lambda: self._sidebar_go_to("visao")),
            ("vazao", "≈  Vazão", "SidebarActive.TButton", lambda: self._sidebar_go_to("vazao")),
            ("nova_linha", "+  Nova Linha", "Sidebar.TButton", lambda: self._sidebar_go_to("nova_linha")),
            ("ajuste_imagem", "◌  Ajuste Visual", "Sidebar.TButton", lambda: self._sidebar_go_to("ajuste_imagem")),
            ("modelos", "⬡  Modelos IA", "Sidebar.TButton", lambda: self._sidebar_go_to("modelos")),
            ("relatorios", "▦  Registro de Dados", "Sidebar.TButton", lambda: self._sidebar_go_to("relatorios")),
            ("config", "⚙  Central de Controle", "Sidebar.TButton", lambda: self._sidebar_go_to("config")),
        ]
        for idx, (key, label, style_name, command) in enumerate(nav_items, start=2):
            btn = ttk.Button(sidebar, text=label, style=style_name, command=command)
            btn.grid(row=idx, column=0, sticky="ew", padx=12, pady=5)
            self.flow_sidebar_buttons[key] = btn

        sidebar.rowconfigure(99, weight=1)
        ttk.Button(sidebar, text="?  Ajuda", style="Sidebar.TButton", command=self._show_help_dialog).grid(row=100, column=0, sticky="ew", padx=12, pady=(8, 4))
        ttk.Button(sidebar, text="↩  Sair", style="Sidebar.TButton", command=self._on_close).grid(row=101, column=0, sticky="ew", padx=12, pady=(4, 16))

        content = ttk.Frame(shell, style="App.TFrame", padding=(8, 6, 8, 8))
        content.grid(row=0, column=1, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)
        content.rowconfigure(1, weight=1)

        header = ttk.Frame(content, style="Header.TFrame", padding=(10, 7))
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="LineVision", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, text=f"Teste de Núcleo de Vazão  •  {self.cfg.instance.name}  •  ID: {self.cfg.instance.id}", style="HeaderValue.TLabel").grid(row=0, column=1, sticky="n")
        ttk.Label(header, text="● NÚCLEO ONLINE", style="Success.TLabel").grid(row=0, column=2, sticky="e")

        left = self._make_card(content, "Farol do teste", padding=16)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)

        self.flow_canvas = tk.Canvas(left, height=360, bg="#f8fafc", highlightthickness=0)
        self.flow_canvas.grid(row=1, column=0, sticky="nsew", pady=(8, 12))

        self.flow_status_label = ttk.Label(
            left,
            textvariable=self.flow_status_var,
            font=("Segoe UI", 28, "bold"),
            anchor="center",
            foreground="#64748b",
            background="#ffffff",
        )
        self.flow_status_label.grid(row=2, column=0, sticky="ew", pady=(0, 10))

        ttk.Label(left, textvariable=self.flow_last_serial_var, style="CardMuted.TLabel", anchor="center").grid(row=3, column=0, sticky="ew", pady=(0, 10))

        buttons = ttk.Frame(left, style="Card.TFrame")
        buttons.grid(row=4, column=0, sticky="ew")
        buttons.columnconfigure(0, weight=1)
        buttons.columnconfigure(1, weight=1)
        buttons.columnconfigure(2, weight=1)
        ttk.Button(buttons, text="SIMULAR APROVADO", style="Success.TButton", command=self._mock_flow_approved).grid(row=0, column=0, sticky="ew", padx=4)
        ttk.Button(buttons, text="SIMULAR REPROVADO", style="Danger.TButton", command=self._mock_flow_rejected).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(buttons, text="ZERAR VAZÃO", command=self._reset_flow_counts).grid(row=0, column=2, sticky="ew", padx=4)

        right = ttk.Frame(content, style="App.TFrame")
        right.grid(row=1, column=1, sticky="nsew", padx=(8, 0))
        right.columnconfigure(0, weight=1)

        serial_card = self._make_card(right, "Conexão serial", padding=14)
        serial_card.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        serial_card.columnconfigure(1, weight=1)
        ttk.Label(serial_card, text="Porta", style="CardMuted.TLabel").grid(row=1, column=0, sticky="w")
        self.flow_port_combo = ttk.Combobox(serial_card, values=["MOCK-COM", "COM1", "COM2", "COM3", "COM4", "COM5"], state="readonly")
        self.flow_port_combo.grid(row=1, column=1, sticky="ew", padx=(8, 0))
        self.flow_port_combo.set("MOCK-COM")
        ttk.Button(serial_card, text="Conectar serial mockada", style="Accent.TButton", command=self._mock_flow_connect).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))

        counts_card = self._make_card(right, "Contadores", padding=14)
        counts_card.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(counts_card, textvariable=self.flow_counts_var, style="MetricNumber.TLabel", justify=tk.LEFT).grid(row=1, column=0, sticky="w")

        hist_card = self._make_card(right, "Histórico da serial", padding=14)
        hist_card.grid(row=2, column=0, sticky="nsew")
        hist_card.rowconfigure(1, weight=1)
        hist_card.columnconfigure(0, weight=1)
        self.flow_history_text = tk.Text(hist_card, height=16, wrap="word", bg="#ffffff", fg="#111827", insertbackground="#0ea5e9", relief="flat", bd=1, font=("Consolas", 9))
        self.flow_history_text.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        self.flow_history_text.insert("end", "Aguardando testes de vazão...\n")
        self.flow_history_text.configure(state="disabled")

        try:
            self.root.after(250, self._draw_flow_indicator)
        except Exception:
            pass

    def _format_flow_counts(self) -> str:
        eficiencia = (self.flow_ok_count / self.flow_total_count * 100.0) if self.flow_total_count else 0.0
        return (
            f"Total testado: {self.flow_total_count}\n"
            f"Aprovados: {self.flow_ok_count}\n"
            f"Reprovados: {self.flow_ng_count}\n"
            f"Eficiência vazão: {eficiencia:.1f}%"
        )

    def _draw_flow_light(self, status: str):
        if not hasattr(self, "flow_canvas"):
            return

        colors = {
            "OK": ("#10b981", "APROVADO"),
            "NG": ("#ef4444", "REPROVADO"),
            "WAIT": ("#94a3b8", "AGUARDANDO"),
        }
        color, text = colors.get(status, colors["WAIT"])
        self.flow_status_color = color

        self.flow_canvas.delete("all")
        w = max(420, self.flow_canvas.winfo_width() or 640)
        cx = w // 2
        cy = 175
        r = 105
        self.flow_canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill=color, outline="#0f172a", width=5)
        self.flow_canvas.create_oval(cx - r + 22, cy - r + 22, cx - 25, cy - 25, fill="#ffffff", outline="", stipple="gray50")
        self.flow_canvas.create_text(cx, cy + 145, text=text, font=("Segoe UI", 26, "bold"), fill=color)

        if hasattr(self, "flow_status_label"):
            self.flow_status_label.configure(foreground=color)

    def _append_flow_history(self, message: str):
        if not hasattr(self, "flow_history"):
            return
        timestamp = time.strftime("%H:%M:%S")
        self.flow_history.configure(state="normal")
        self.flow_history.insert("end", f"[{timestamp}] {message}\n")
        self.flow_history.see("end")
        self.flow_history.configure(state="disabled")

    def _toggle_mock_serial(self):
        connected = not bool(self.flow_serial_connected.get())
        self.flow_serial_connected.set(connected)
        if connected:
            self.flow_connect_button.configure(text="Desconectar serial mockada")
            self.flow_last_serial_var.set(f"Serial mockada conectada em {self.flow_port_var.get()}")
            self._append_flow_history(f"CONECTADO: {self.flow_port_var.get()}")
        else:
            self.flow_connect_button.configure(text="Conectar serial mockada")
            self.flow_last_serial_var.set("Serial mockada desconectada")
            self._append_flow_history("DESCONECTADO")
            self.flow_status_var.set("AGUARDANDO TESTE")
            self._draw_flow_light("WAIT")

    def _process_flow_serial_message(self, message: str):
        msg = (message or "").strip().upper()
        if not msg:
            return

        if any(token in msg for token in ["APROVADO", "APROVADA", "OK", "PASS"]):
            self.flow_total_count += 1
            self.flow_ok_count += 1
            self.flow_status_var.set("VAZÃO APROVADA")
            self.flow_last_serial_var.set(f"Serial recebida: {message}")
            self._draw_flow_light("OK")
            self._append_flow_history(f"{message} -> APROVADO")
        elif any(token in msg for token in ["REPROVADO", "REPROVADA", "NG", "FAIL"]):
            self.flow_total_count += 1
            self.flow_ng_count += 1
            self.flow_status_var.set("VAZÃO REPROVADA")
            self.flow_last_serial_var.set(f"Serial recebida: {message}")
            self._draw_flow_light("NG")
            self._append_flow_history(f"{message} -> REPROVADO")
        else:
            self.flow_last_serial_var.set(f"Serial não reconhecida: {message}")
            self._append_flow_history(f"{message} -> COMANDO IGNORADO")

        self.flow_counts_var.set(self._format_flow_counts())

    def _mock_flow_approved(self):
        self._process_flow_serial_message("APROVADO")

    def _mock_flow_rejected(self):
        self._process_flow_serial_message("REPROVADO")

    def _reset_flow_counts(self):
        self.flow_ok_count = 0
        self.flow_ng_count = 0
        self.flow_total_count = 0
        self.flow_counts_var.set(self._format_flow_counts())
        self.flow_status_var.set("AGUARDANDO TESTE")
        self.flow_last_serial_var.set("Serial mockado: aguardando comando")
        self._draw_flow_light("WAIT")
        self._append_flow_history("CONTADORES DE VAZÃO ZERADOS")


    def _get_current_line_number(self) -> int:
        """Extrai o número da linha atual a partir do instance_id/nome."""
        values = [
            str(getattr(self.cfg.instance, "id", "") or ""),
            str(getattr(self.cfg.instance, "name", "") or ""),
        ]

        for value in values:
            match = re.search(r"(\d+)", value)
            if match:
                try:
                    return max(1, int(match.group(1)))
                except Exception:
                    pass

        return 1

    def _build_line_launch_command(self, line_number: int, instance_id: str, line_name: str, camera_index: int) -> list[str]:
        """Monta comando para abrir outra instância da visão."""
        root_dir = self.cfg.root_dir
        run_app_path = root_dir / "run_app.py"

        # IMPORTANTE:
        # run_app.py aceita --line, --instance-id, --name e --camera.
        # A versão anterior usava --line-name, que não existe no argparse e fazia
        # a nova janela abrir rapidamente e fechar em seguida.
        if getattr(sys, "frozen", False):
            return [
                sys.executable,
                "--line",
                str(line_number),
                "--instance-id",
                instance_id,
                "--name",
                line_name,
                "--camera",
                str(camera_index),
            ]

        return [
            sys.executable,
            str(run_app_path),
            "--line",
            str(line_number),
            "--instance-id",
            instance_id,
            "--name",
            line_name,
            "--camera",
            str(camera_index),
        ]

    def _choose_camera_for_new_line(self) -> int | None:
        """Escolhe automaticamente uma câmera diferente da janela atual.

        Para evitar travar a câmera que já está aberta na Linha 1, primeiro usa a
        última lista de câmeras já escaneada pela interface. Só faz novo scan se
        ainda não houver lista disponível.
        """
        cams = list(getattr(self, "cameras", []) or [])

        if not cams:
            try:
                cams = self.camera_manager.scan_cameras()
                self.cameras = cams
            except Exception:
                cams = []

        if not cams:
            return None

        current_camera = int(self.selected_camera.get())
        for cam in cams:
            if int(cam.index) != current_camera:
                return int(cam.index)

        return None

    def _open_new_line_window(self):
        """Abre uma nova janela do mesmo sistema para outra esteira/linha."""
        current_line = self._get_current_line_number()
        suggested_line = current_line + 1

        line_number = simpledialog.askinteger(
            "Abrir nova linha",
            "Número da nova linha:",
            initialvalue=suggested_line,
            minvalue=1,
            maxvalue=99,
            parent=self.root,
        )
        if line_number is None:
            return

        instance_id = f"linha_{line_number}"
        line_name = f"Linha {line_number} - Esteira {line_number}"

        if instance_id == str(getattr(self.cfg.instance, "id", "")):
            messagebox.showwarning(
                "Linha já aberta",
                f"Esta janela já está usando o ID {instance_id}.\nEscolha outro número de linha.",
                parent=self.root,
            )
            return

        camera_index = self._choose_camera_for_new_line()
        if camera_index is None:
            messagebox.showwarning(
                "Outra câmera não encontrada",
                "Não encontrei outra câmera disponível para abrir a nova linha.\n\n"
                "Conecte a segunda câmera USB, clique em Escanear câmeras e tente novamente.\n"
                "A nova linha precisa usar uma câmera diferente da linha atual.",
                parent=self.root,
            )
            return

        confirm = messagebox.askyesno(
            "Confirmar nova linha",
            f"Deseja abrir uma nova janela para:\n\n{line_name}\nID: {instance_id}\nCâmera: {camera_index}\n\n"
            "A nova janela abrirá automaticamente usando essa câmera.",
            parent=self.root,
        )
        if not confirm:
            return

        try:
            cmd = self._build_line_launch_command(line_number, instance_id, line_name, camera_index)
            subprocess.Popen(
                cmd,
                cwd=str(self.cfg.root_dir),
                creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform.startswith("win") else 0,
            )
            self.status_var.set(f"Nova linha aberta: {line_name} | ID: {instance_id} | Câmera {camera_index}")
        except Exception as exc:
            messagebox.showerror(
                "Erro ao abrir nova linha",
                f"Não foi possível abrir a nova linha.\n\nDetalhes: {exc}",
                parent=self.root,
            )

    def _get_available_model_names(self) -> list[str]:
        """Lista todos os modelos cadastrados na pasta models para a dashboard."""
        try:
            return sorted(
                [m for m in self.registry.list_models() if m and m != ".keep"],
                key=lambda x: str(x).lower(),
            )
        except Exception:
            return []

    def _publish_dashboard_state(self, status: str = "online", silent: bool = False):
        """Publica para a dashboard qual modelo está ativo agora.

        Essa função envia o estado atual para o backend-middleware na porta 8001.
        A dashboard lê esse estado em /api/current-model e troca automaticamente
        o filtro para o modelo ativo escolhido no sistema de inspeção.

        Também mantém o heartbeat antigo da API, caso o api_client.py tenha suporte.
        """
        model = (self.selected_model.get() or "").strip()
        models = self._get_available_model_names()

        instance_id = str(getattr(self.cfg.instance, "id", "") or "linha_1")
        line_name = str(getattr(self.cfg.instance, "name", "") or "Linha 1 - Esteira 1")

        # Tenta separar linha e esteira para a dashboard mostrar onde o modelo está rodando.
        linha = line_name
        esteira = ""
        if "-" in line_name:
            parts = [part.strip() for part in line_name.split("-", 1)]
            linha = parts[0] or line_name
            esteira = parts[1] if len(parts) > 1 else ""

        payload = {
            "instance_id": instance_id,
            "linha": linha,
            "esteira": esteira,
            "modelo_ativo": model,
            "active_model": model,
            "model": model,
            "available_models": models,
            "models": models,
            "status": status or "online",
        }

        middleware_ok = False
        middleware_msg = ""

        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                "http://localhost:8001/api/vision/current-state",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )

            with urllib.request.urlopen(req, timeout=0.25) as response:
                response.read()

            middleware_ok = True
            middleware_msg = f"modelo ativo publicado no middleware: {model or '-'}"

            try:
                print(f"[DASHBOARD] Modelo neural ativo publicado: {model or '-'} | {line_name}")
            except Exception:
                pass

        except Exception as exc:
            middleware_ok = False
            middleware_msg = str(exc)

        # Heartbeat antigo: mantém compatibilidade com a API principal.
        heartbeat_ok = True
        heartbeat_msg = "heartbeat não executado"

        try:
            heartbeat_ok, heartbeat_msg = self.inspector.api.send_heartbeat(
                status,
                active_model=model,
                available_models=models,
            )
        except TypeError:
            try:
                heartbeat_ok, heartbeat_msg = self.inspector.api.send_heartbeat(status)
            except Exception as exc:
                heartbeat_ok, heartbeat_msg = False, str(exc)
        except Exception as exc:
            heartbeat_ok, heartbeat_msg = False, str(exc)

        ok = bool(middleware_ok or heartbeat_ok)
        msg = middleware_msg if middleware_ok else heartbeat_msg

        if not silent and not middleware_ok:
            try:
                self.status_var.set(
                    self.status_var.get()
                    + f"\n[DASHBOARD] Falha ao publicar modelo ativo no middleware: {middleware_msg}"
                )
            except Exception:
                pass

        return ok, msg

    def _start_heartbeat_loop(self):
        if not getattr(self.cfg.instance, "heartbeat_enabled", True):
            return

        def worker():
            fail_count = 0
            while not self.heartbeat_stop_event.is_set():
                ok, msg = self._publish_dashboard_state("online", silent=True)
                if ok:
                    fail_count = 0
                    interval = float(getattr(self.cfg.instance, "heartbeat_interval_sec", 5.0) or 5.0)
                else:
                    fail_count += 1
                    # Não polui o terminal nem força rede local em loop quando a API
                    # não está aberta. Depois das primeiras falhas, aumenta o intervalo.
                    if fail_count in (1, 3) or fail_count % 20 == 0:
                        print(f"[HEARTBEAT] API/dashboard indisponível. Tentativa {fail_count}: {msg}")
                    interval = 30.0 if fail_count >= 3 else 8.0
                self.heartbeat_stop_event.wait(max(1.0, interval))

        threading.Thread(target=worker, daemon=True).start()

    def _extract_piece_id_from_filename(self, filename: str) -> int | None:
        """Extrai IDs de evidências no padrão Evidencia_ID_0_...png."""
        try:
            match = re.search(r"(?:^|[_\-\s])ID[_\-\s]*(\d+)(?:[_\-\s]|\.|$)", str(filename), flags=re.IGNORECASE)
            if match:
                return int(match.group(1))
        except Exception:
            pass
        return None

    def _next_piece_id_from_evidences(self, day: str | None = None) -> int:
        """Calcula próximo ID do dia usando somente as evidências daquele dia.

        Regra definitiva:
        - dia novo começa em ID 0;
        - se as evidências do dia foram apagadas, volta para ID 0;
        - se houver IDs antigos altos por bug anterior, normaliza pela quantidade
          de IDs únicos encontrados para impedir continuar em 1880, 1890 etc.
        """
        day = day or date.today().isoformat()
        evidences_root = self.cfg.root_dir / self.cfg.runtime.evidences_dir
        day_dir = evidences_root / day
        if not day_dir.exists() or not day_dir.is_dir():
            return 0

        found_ids: list[int] = []
        try:
            for item in day_dir.rglob("*"):
                if not item.is_file():
                    continue
                piece_id = self._extract_piece_id_from_filename(item.name)
                if piece_id is not None:
                    found_ids.append(piece_id)
        except Exception:
            return 0

        if not found_ids:
            return 0

        unique_ids = sorted(set(int(v) for v in found_ids if int(v) >= 0))
        if not unique_ids:
            return 0

        # Se estiver uma sequência normal 0,1,2..., usa max+1.
        if unique_ids[0] == 0 and unique_ids == list(range(unique_ids[-1] + 1)):
            return unique_ids[-1] + 1

        # Se existir lixo de versões antigas (ex.: só ID 1886), não continua alto.
        return len(unique_ids)

    def _load_daily_piece_next_id(self) -> int:
        today = date.today().isoformat()
        evidence_next_id = self._next_piece_id_from_evidences(today)
        saved_next_id = None
        try:
            if self.daily_piece_id_file.exists():
                data = json.loads(self.daily_piece_id_file.read_text(encoding="utf-8"))
                if data.get("date") == today:
                    saved_next_id = int(data.get("next_id", evidence_next_id))
        except Exception:
            saved_next_id = None

        # Se não tem evidência hoje, começa em 0 independente do histórico.
        if evidence_next_id == 0:
            next_id = 0
        elif saved_next_id is None:
            next_id = evidence_next_id
        else:
            # Não deixa contador antigo/histórico continuar alto.
            # Usa no máximo a sequência real encontrada nas evidências do dia.
            next_id = min(max(0, saved_next_id), evidence_next_id)

        self._save_daily_piece_next_id(today, next_id)
        return int(next_id)

    def _save_daily_piece_next_id(self, day: str | None = None, next_id: int | None = None) -> None:
        day = day or self.daily_piece_id_date
        next_id = max(0, int(next_id if next_id is not None else self.daily_piece_next_id))
        try:
            self.daily_piece_id_file.parent.mkdir(parents=True, exist_ok=True)
            self.daily_piece_id_file.write_text(
                json.dumps({"version": 4, "date": day, "next_id": next_id}, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _allocate_daily_piece_id(self) -> int:
        """Mostra/reserva o ID atual sem avançar o contador.

        O contador só avança em _commit_daily_piece_id_result(), quando o teste
        termina com OK/NG. Se fechar o sistema antes do resultado, o mesmo ID
        será reutilizado na próxima abertura.
        """
        today = date.today().isoformat()
        if today != self.daily_piece_id_date:
            self.daily_piece_id_date = today
            self.daily_piece_next_id = self._next_piece_id_from_evidences(today)
            self._save_daily_piece_next_id(today, self.daily_piece_next_id)
        return int(max(0, self.daily_piece_next_id))

    def _commit_daily_piece_id_result(self, piece_id: int | str | None) -> None:
        """Avança o ID diário somente depois que a peça tem resultado."""
        try:
            if piece_id is None:
                return
            finished_id = int(piece_id)
        except Exception:
            return

        today = date.today().isoformat()
        if today != self.daily_piece_id_date:
            self.daily_piece_id_date = today

        evidence_next_id = self._next_piece_id_from_evidences(today)
        next_id = max(finished_id + 1, evidence_next_id)
        self.daily_piece_next_id = int(max(0, next_id))
        self._save_daily_piece_next_id(today, self.daily_piece_next_id)

    def _assign_daily_id_to_track(self, track_id: int) -> int:
        track = self.object_tracks.get(track_id)
        if track is None:
            return self._allocate_daily_piece_id()

        if track.get("piece_id") is None:
            track["piece_id"] = self._allocate_daily_piece_id()

        return int(track["piece_id"])

    def _format_track_label(self, track_id: int | None, track: dict, obj: dict | None = None) -> str:
        if track_id is None:
            return "PENDENTE"

        piece_id = track.get("piece_id")
        result_text = track.get("result_text")

        if piece_id is not None:
            if result_text == "OK":
                return f"ID {piece_id} OK"
            if result_text == "NG":
                return f"ID {piece_id} NG"
            if result_text == "ERRO":
                return f"ID {piece_id} ERRO"
            if track.get("tested") or track.get("queued") or track.get("processing"):
                return f"ID {piece_id} PROCESSANDO"
            return f"ID {piece_id}"

        if obj is not None and not obj.get("inside_roi_margin", False):
            return f"P{track_id} PARCIAL"

        return f"P{track_id} PENDENTE"

    def _clear_visual_piece_state(self) -> None:
        self.object_tracks = {}
        self.track_results = {}
        self.active_track_id = None
        self.auto_item_present = False
        self.auto_frames_with_item = 0
        self.auto_frames_without_item = 0
        self.auto_piece_tested = False
        self.cached_presence = None


    def _set_status_text(self, text: str) -> None:
        """Atualiza o status somente quando o texto realmente mudou."""
        text = str(text or "").strip()
        if not text:
            return
        if text == getattr(self, "last_status_text", ""):
            return
        self.last_status_text = text
        try:
            self.status_var.set(text)
        except Exception:
            pass

    def _set_result_text(self, text: str) -> None:
        """Atualiza o painel de resultado somente quando o texto mudou."""
        text = str(text or "").strip() or "Sem inspeção"
        if text == getattr(self, "last_result_panel_text", ""):
            return
        self.last_result_panel_text = text
        try:
            self.result_var.set(text)
            self._apply_result_label_style(text)
        except Exception:
            pass

    def _apply_result_label_style(self, text: str) -> None:
        upper = str(text or "").upper()
        if "PROCESSANDO" in upper:
            large_style = "ResultProcessing.TLabel"
            small_style = "ResultSmallProcessing.TLabel"
        elif " NG" in upper or upper.endswith("NG") or "REPROVADO" in upper or "ERRO" in upper:
            large_style = "ResultNg.TLabel"
            small_style = "ResultSmallNg.TLabel"
        elif " OK" in upper or upper.endswith("OK") or "APROVADO" in upper:
            large_style = "ResultOk.TLabel"
            small_style = "ResultSmallOk.TLabel"
        else:
            large_style = "ResultNeutral.TLabel"
            small_style = "ResultSmallNeutral.TLabel"

        for attr, style_name in (("result_status_label", large_style), ("result_summary_label", small_style)):
            try:
                widget = getattr(self, attr, None)
                if widget is not None:
                    widget.configure(style=style_name)
            except Exception:
                pass

    def _set_processing_result_status(self, piece_id: int | str, mode_label: str = "AUTO") -> None:
        self.ui_waiting_clean = False
        self.ui_piece_present = True
        self.last_result_panel_piece_id = piece_id
        text = f"ID {piece_id} PROCESSANDO"
        self._set_result_text(text)
        self._set_status_text(f"[{mode_label}] ID {piece_id} PROCESSANDO | inspeção iniciada")

    def _set_confidence_text(self, text: str) -> None:
        text = str(text or "")
        if text == getattr(self, "last_confidence_text", ""):
            return
        self.last_confidence_text = text
        try:
            self.confidence_var.set(text)
        except Exception:
            pass

    def _set_parameters_text(self, text: str) -> None:
        text = str(text or "")
        if text == getattr(self, "last_parameters_text", ""):
            return
        self.last_parameters_text = text
        try:
            self.parameters_var.set(text)
        except Exception:
            pass

    def _set_waiting_clean_ui(self) -> None:
        """Limpa os textos quando não existe peça real na ROI, sem piscar."""
        if getattr(self, "ui_waiting_clean", False):
            return
        self.ui_waiting_clean = True
        self.ui_piece_present = False
        self.last_result_panel_piece_id = None
        self._set_result_text("Sem peça na ROI")
        self._set_status_text("Aguardando peça na ROI.")
        self._set_confidence_text(
            "Último teste: aguardando\n"
            "Confiança: --\n"
            "Similaridade: --\n"
            "Tempo: --"
        )
        self._set_parameters_text(
            "Aguardando peça na ROI.\n"
            "Quando uma peça for testada, os parâmetros aparecerão aqui."
        )

    def _set_piece_present_ui(self, mode_label: str | None = None) -> None:
        """Mostra presença de peça sem mexer no resultado fixo."""
        self.ui_waiting_clean = False
        mode = mode_label or ("AUTO" if self.auto_mode.get() else "MANUAL")
        self._set_status_text(f"Peça detectada na ROI | Modo={mode} | aguardando resultado do teste")

    def _set_final_result_status(self, panel_text: str) -> None:
        """Fixa o resultado final até a próxima transição real."""
        self.ui_waiting_clean = False
        self.ui_piece_present = True
        self._set_result_text(panel_text)
        self._set_status_text(f"Último resultado: {panel_text}")

    def _has_real_visible_piece(self, presence: dict) -> bool:
        """Retorna True quando existe peça real tocando/entrando na ROI.

        O teste automático não espera mais a peça ficar totalmente dentro do ROI.
        A segurança contra falso NG continua nos filtros de área, tamanho, máscara
        e ocupação calculados em _build_piece_object().
        """
        if not presence or not presence.get("has_piece", False):
            return False

        objects = presence.get("objects", []) or []
        for obj in objects:
            if not bool(obj.get("has_piece", False)):
                continue

            x, y, w, h = obj.get("bbox", (0, 0, 0, 0))
            if w < int(getattr(self, "presence_min_bbox_w", 65)):
                continue
            if h < int(getattr(self, "presence_min_bbox_h", 16)):
                continue
            if obj.get("mask_pixels", obj.get("area_px", 0)) < int(getattr(self, "presence_min_mask_pixels", 950)):
                continue

            return True

        return False

    def _update_side_status_from_tracks(self, mode_label: str | None = None) -> None:
        """Atualiza somente um status estável da ROI.

        Esta função roda várias vezes por segundo. Por isso ela NÃO escreve mais
        no painel de resultado, NÃO lista ID pendente e NÃO altera confiança.
        """
        active_tracks = [
            (track_id, track)
            for track_id, track in sorted(self.object_tracks.items())
            if int(track.get("missing", 0)) == 0
            and track.get("last_object") is not None
            and bool(track.get("last_object", {}).get("has_piece", False))
            and int(track.get("seen", 0)) >= self.show_piece_after_seen_frames
        ]
        if active_tracks:
            self._set_piece_present_ui(mode_label=mode_label)
        elif not self.is_processing:
            self._set_waiting_clean_ui()

        # Não atualiza mais o painel de resultado aqui.
        # Esta função roda várias vezes por segundo para atualizar status da ROI;
        # se ela escrever no result_var, a tela fica oscilando enquanto o box muda.
        # O painel "Resultados por ID" agora só é atualizado no início/fim real
        # de uma inspeção, usando o ID diário da peça.

    def _format_counts(self) -> str:
        return (
            f"Total testado: {self.total_count}\n"
            f"Aprovados: {self.approved_count}\n"
            f"Reprovados: {self.rejected_count}"
        )

    def _refresh_counts(self):
        self.counts_var.set(self._format_counts())

    def _get_reference_count(self, model_name: str | None = None) -> int:
        model = (model_name or self.selected_model.get() or "").strip()
        if not model:
            return 0

        refs_dir = self.cfg.root_dir / "models" / model / "refs"
        if not refs_dir.exists() or not refs_dir.is_dir():
            return 0

        valid_exts = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
        try:
            return len([p for p in refs_dir.iterdir() if p.is_file() and p.suffix.lower() in valid_exts])
        except Exception:
            return 0

    def _get_first_reference_path(self, model_name: str):
        model_name = (model_name or "").strip()
        if not model_name:
            return None
        try:
            refs = self.registry.get_references(model_name)
            return refs[0] if refs else None
        except Exception:
            return None

    def _build_reference_preview_photo(self, ref_path, max_size=(215, 78)):
        """Gera uma miniatura fixa e proporcional da 1ª referência.

        A função sempre devolve uma imagem no tamanho exato de max_size.
        Isso impede que a prévia do menu Modelos IA vire uma faixa fina quando
        a referência original for muito larga. O capilar é recortado com
        margem quando possível e depois centralizado em uma moldura fixa,
        sem distorcer e sem achatar.
        """
        target_w, target_h = int(max_size[0]), int(max_size[1])
        target_w = max(80, target_w)
        target_h = max(45, target_h)

        with Image.open(ref_path) as img:
            img = img.convert("RGB")

            try:
                rgb = np.array(img)
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                mask = robust_capillary_mask(bgr, self.cfg.binarization, mode="presence")
                if mask is not None and getattr(mask, "size", 0) > 0:
                    ys, xs = np.where(mask > 0)
                    if len(xs) > 0 and len(ys) > 0:
                        x1, x2 = int(xs.min()), int(xs.max())
                        y1, y2 = int(ys.min()), int(ys.max())
                        w = max(1, x2 - x1 + 1)
                        h = max(1, y2 - y1 + 1)

                        pad_x = max(35, int(w * 0.45))
                        pad_y = max(35, int(h * 0.65))
                        x1 = max(0, x1 - pad_x)
                        y1 = max(0, y1 - pad_y)
                        x2 = min(img.width - 1, x2 + pad_x)
                        y2 = min(img.height - 1, y2 + pad_y)

                        crop = img.crop((x1, y1, x2 + 1, y2 + 1))
                        if crop.width >= 25 and crop.height >= 25:
                            img = crop
            except Exception:
                pass

            resampling = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
            img.thumbnail((target_w - 8, target_h - 8), resampling)

            canvas = Image.new("RGB", (target_w, target_h), "#ffffff")
            x = max(0, (target_w - img.width) // 2)
            y = max(0, (target_h - img.height) // 2)
            canvas.paste(img, (x, y))
            return ImageTk.PhotoImage(canvas)

    def _refresh_header_reference_preview(self):
        """Atualiza a miniatura da 1ª referência no cabeçalho principal."""
        if not hasattr(self, "header_reference_preview_label") or self.header_reference_preview_label is None:
            return

        model = (self.selected_model.get() or "").strip()
        ref_path = self._get_first_reference_path(model)

        if not model:
            self.header_reference_preview_photo = None
            self.header_reference_preview_label.configure(image="", text="Sem\nmodelo")
            return

        if ref_path is None or not getattr(ref_path, "exists", lambda: False)():
            self.header_reference_preview_photo = None
            self.header_reference_preview_label.configure(image="", text="Sem\nref.")
            return

        try:
            photo = self._build_reference_preview_photo(ref_path, max_size=(215, 78))
            self.header_reference_preview_photo = photo
            self.header_reference_preview_label.configure(image=photo, text="")
        except Exception:
            self.header_reference_preview_photo = None
            self.header_reference_preview_label.configure(image="", text="Erro\nref.")

    def _refresh_model_reference_preview(self):
        if not hasattr(self, "model_reference_preview_label") or self.model_reference_preview_label is None:
            return

        model = (self.selected_model.get() or "").strip()
        ref_path = self._get_first_reference_path(model)

        if not model:
            self.model_reference_preview_photo = None
            self.model_reference_preview_label.configure(image="", text="Nenhum modelo\nselecionado")
            self.model_reference_preview_info_var.set("Escolha um modelo para ver a 1ª referência.")
            return

        if ref_path is None or not getattr(ref_path, "exists", lambda: False)():
            self.model_reference_preview_photo = None
            self.model_reference_preview_label.configure(image="", text="Sem imagem\nde referência")
            self.model_reference_preview_info_var.set(f"Modelo {model} ainda não possui referência salva.")
            return

        try:
            photo = self._build_reference_preview_photo(ref_path, max_size=(260, 95))
            self.model_reference_preview_photo = photo
            self.model_reference_preview_label.configure(image=photo, text="")
            self.model_reference_preview_info_var.set(f"Modelo {model} | 1ª referência: {ref_path.name}")
        except Exception as exc:
            self.model_reference_preview_photo = None
            self.model_reference_preview_label.configure(image="", text="Erro ao abrir\na referência")
            self.model_reference_preview_info_var.set(f"Não foi possível carregar a miniatura: {exc}")

    def _open_model_reference_preview_dialog(self):
        model = (self.selected_model.get() or "").strip()
        ref_path = self._get_first_reference_path(model)
        if not model:
            messagebox.showwarning("Modelo", "Selecione um modelo primeiro.", parent=self.root)
            return
        if ref_path is None or not ref_path.exists():
            messagebox.showinfo("Referência", f"O modelo {model} ainda não possui referência salva.", parent=self.root)
            return

        try:
            dialog = tk.Toplevel(self.root)
            dialog.title(f"1ª referência do modelo {model}")
            dialog.transient(self.root)
            dialog.configure(bg="#f8fafc")
            dialog.resizable(True, True)

            container = tk.Frame(dialog, bg="#f8fafc", padx=14, pady=14)
            container.pack(fill="both", expand=True)

            tk.Label(
                container,
                text=f"Modelo {model} - primeira referência ({ref_path.name})",
                bg="#f8fafc",
                fg="#111827",
                font=("Segoe UI", 12, "bold"),
                anchor="w",
            ).pack(fill="x", pady=(0, 8))

            photo = self._build_reference_preview_photo(ref_path, max_size=(760, 520))
            image_label = tk.Label(container, image=photo, bg="#ffffff", relief="solid", bd=1)
            image_label.image = photo
            image_label.pack(fill="both", expand=True)

            tk.Button(
                container,
                text="Fechar",
                command=dialog.destroy,
                bg="#e5e7eb",
                fg="#111827",
                relief="flat",
                padx=18,
                pady=7,
                font=("Segoe UI", 9, "bold"),
            ).pack(anchor="e", pady=(10, 0))
        except Exception as exc:
            messagebox.showerror("Referência", f"Não foi possível abrir a referência:\n{exc}", parent=self.root)

    def _refresh_reference_count(self):
        model = self.selected_model.get().strip()
        count = self._get_reference_count(model)
        if not model:
            self.reference_count_var.set("Referências do modelo: 0")
        elif count == 1:
            self.reference_count_var.set(f"Referências do modelo: 1 imagem")
        else:
            self.reference_count_var.set(f"Referências do modelo: {count} imagens")

    def _refresh_active_model_display(self):
        model = self.selected_model.get().strip() or "Nenhum"
        self.active_model_display.set(f"Modelo neural ativo: {model}")
        self._refresh_reference_count()
        self._refresh_model_reference_preview()
        self._refresh_header_reference_preview()

    def _reset_counters(self):
        self.total_count = 0
        self.approved_count = 0
        self.rejected_count = 0
        try:
            self.reject_command_sent_piece_ids.clear()
        except Exception:
            pass
        try:
            self.consecutive_rejected_count = 0
            self.andon_alarm_ack_rejected_count = 0
            self.andon_alarm_ack_total_rejected_count = 0
            if self.andon_alarm_active:
                self._release_andon_alarm()
        except Exception:
            pass
        self._refresh_counts()
        self.status_var.set("Contadores zerados")


    def _delete_evidences_by_day(self):
        """Lista as datas existentes e exclui evidências do dia escolhido.

        Antes o operador precisava digitar a data manualmente. Agora o sistema
        lê as pastas existentes em evidences/<AAAA-MM-DD>/, mostra uma lista e
        permite escolher exatamente qual dia será removido.
        """
        evidences_root = self.cfg.root_dir / self.cfg.runtime.evidences_dir

        def is_date_folder(path):
            if not path.exists() or not path.is_dir():
                return False
            try:
                time.strptime(path.name, "%Y-%m-%d")
                return True
            except ValueError:
                return False

        def folder_summary(path):
            total_files = 0
            total_bytes = 0
            try:
                for item in path.rglob("*"):
                    if item.is_file():
                        total_files += 1
                        try:
                            total_bytes += int(item.stat().st_size)
                        except Exception:
                            pass
            except Exception:
                pass
            size_mb = total_bytes / (1024 * 1024)
            return total_files, size_mb

        def format_date_br(date_value: str) -> str:
            try:
                parsed = time.strptime(str(date_value), "%Y-%m-%d")
                return time.strftime("%d/%m/%Y", parsed)
            except Exception:
                return str(date_value)

        try:
            evidences_root.mkdir(parents=True, exist_ok=True)
            day_dirs = [p for p in evidences_root.iterdir() if is_date_folder(p)]
            day_dirs.sort(key=lambda p: p.name, reverse=True)
        except Exception as exc:
            messagebox.showerror(
                "Excluir evidências",
                f"Não foi possível listar as evidências:\n{exc}",
                parent=self.root,
            )
            return

        if not day_dirs:
            messagebox.showinfo(
                "Excluir evidências",
                f"Não encontrei dias com evidências em:\n{evidences_root}",
                parent=self.root,
            )
            return

        selected_day = {"value": None}

        dialog = tk.Toplevel(self.root)
        dialog.title("Excluir evidências por dia")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg="#f8fafc")
        dialog.resizable(False, False)

        container = tk.Frame(dialog, bg="#f8fafc", padx=16, pady=14)
        container.grid(row=0, column=0, sticky="nsew")
        container.columnconfigure(0, weight=1)

        tk.Label(
            container,
            text="Escolha o dia que deseja excluir",
            bg="#f8fafc",
            fg="#111827",
            font=("Segoe UI", 12, "bold"),
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))

        tk.Label(
            container,
            text="O sistema encontrou estas datas na pasta de evidências.",
            bg="#f8fafc",
            fg="#64748b",
            font=("Segoe UI", 9),
            anchor="w",
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))

        list_frame = tk.Frame(container, bg="#f8fafc")
        list_frame.grid(row=2, column=0, columnspan=2, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
        listbox = tk.Listbox(
            list_frame,
            height=min(12, max(5, len(day_dirs))),
            width=52,
            activestyle="dotbox",
            exportselection=False,
            font=("Consolas", 9),
            bg="#ffffff",
            fg="#111827",
            selectbackground="#2563eb",
            selectforeground="#ffffff",
            yscrollcommand=scrollbar.set,
        )
        scrollbar.configure(command=listbox.yview)
        listbox.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        rows = []
        for day_dir in day_dirs:
            files_count, size_mb = folder_summary(day_dir)
            label = f"{format_date_br(day_dir.name)}  |  {files_count:04d} arquivos  |  {size_mb:6.1f} MB"
            rows.append((label, day_dir))
            listbox.insert(tk.END, label)

        if rows:
            listbox.selection_set(0)
            listbox.activate(0)

        info_var = tk.StringVar(value="Selecione uma data e clique em Excluir dia selecionado.")
        tk.Label(
            container,
            textvariable=info_var,
            bg="#f8fafc",
            fg="#0ea5e9",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
            wraplength=430,
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 10))

        buttons = tk.Frame(container, bg="#f8fafc")
        buttons.grid(row=4, column=0, columnspan=2, sticky="ew")
        buttons.columnconfigure(0, weight=1)
        buttons.columnconfigure(1, weight=1)

        def choose_selected():
            try:
                selection = listbox.curselection()
                if not selection:
                    info_var.set("Selecione uma data antes de excluir.")
                    return
                selected_day["value"] = rows[int(selection[0])][1]
                dialog.destroy()
            except Exception as exc:
                info_var.set(f"Erro ao selecionar data: {exc}")

        def cancel():
            selected_day["value"] = None
            dialog.destroy()

        delete_btn = tk.Button(
            buttons,
            text="Excluir dia selecionado",
            command=choose_selected,
            relief="flat",
            bd=0,
            padx=12,
            pady=8,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            bg="#dc2626",
            fg="#ffffff",
            activebackground="#b91c1c",
            activeforeground="#ffffff",
        )
        delete_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        cancel_btn = tk.Button(
            buttons,
            text="Cancelar",
            command=cancel,
            relief="flat",
            bd=0,
            padx=12,
            pady=8,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            bg="#e5e7eb",
            fg="#111827",
            activebackground="#d1d5db",
            activeforeground="#111827",
        )
        cancel_btn.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        listbox.bind("<Double-Button-1>", lambda _event: choose_selected())
        dialog.bind("<Return>", lambda _event: choose_selected())
        dialog.bind("<Escape>", lambda _event: cancel())

        try:
            dialog.update_idletasks()
            x = self.root.winfo_rootx() + max(40, (self.root.winfo_width() - dialog.winfo_width()) // 2)
            y = self.root.winfo_rooty() + max(40, (self.root.winfo_height() - dialog.winfo_height()) // 2)
            dialog.geometry(f"+{x}+{y}")
        except Exception:
            pass

        self.root.wait_window(dialog)
        target_dir = selected_day.get("value")
        if target_dir is None:
            return

        date_str = format_date_br(target_dir.name)
        confirm = messagebox.askyesno(
            "Confirmar exclusão",
            f"Deseja excluir TODAS as evidências do dia {date_str}?\n\n"
            f"Pasta: {target_dir}\n\n"
            "Essa ação remove todos os modelos/status salvos dentro dessa data.",
            parent=self.root,
        )
        if not confirm:
            return

        try:
            shutil.rmtree(target_dir)
            if target_dir.name == date.today().isoformat():
                self.daily_piece_id_date = target_dir.name
                self.daily_piece_next_id = 0
                self._save_daily_piece_next_id(target_dir.name, 0)
                try:
                    self.reject_command_sent_piece_ids.clear()
                except Exception:
                    pass
                next_msg = " Próximo ID do dia: 0."
            else:
                next_msg = ""
            self.status_var.set(f"Evidências de {date_str} excluídas com sucesso.{next_msg}")
            messagebox.showinfo(
                "Exclusão concluída",
                f"As evidências do dia {date_str} foram excluídas.{next_msg}",
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror("Erro ao excluir", str(exc), parent=self.root)

    def _scan_cameras(self, initial: bool = False):
        """Atualiza lista de câmeras sem varrer USB automaticamente na produção.

        Na inicialização, usa apenas a câmera configurada. A varredura real só
        acontece quando o operador clica em "Escanear câmeras". Isso evita
        várias tentativas em índices inexistentes, que geravam warnings DSHOW/MSMF
        e podiam deixar o OpenCV instável.
        """
        current_index = int(self.selected_camera.get())

        if initial:
            self.cameras = [type("CameraInfoLocal", (), {"index": current_index, "label": f"Câmera {current_index} configurada"})()]
            try:
                self.camera_combo["values"] = [f"{current_index} - Câmera {current_index} configurada"]
                self.camera_combo.current(0)
            except Exception:
                pass
            return

        self.status_var.set("Escaneando câmeras USB...")

        def worker():
            cams = []
            try:
                cams = self.camera_manager.scan_cameras()
            except Exception:
                cams = []

            def finish():
                self.cameras = cams
                labels = [f"{c.index} - {c.label}" for c in cams]
                try:
                    self.camera_combo["values"] = labels
                    selected_pos = 0
                    for i, cam in enumerate(cams):
                        if int(cam.index) == current_index:
                            selected_pos = i
                            break
                    if labels:
                        self.camera_combo.current(selected_pos)
                    self.status_var.set(f"{len(labels)} câmera(s) encontrada(s)")
                except Exception:
                    pass

            try:
                self.root.after(0, finish)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _apply_selected_camera(self):
        if not getattr(self, "cameras", None):
            messagebox.showwarning("Câmera", "Nenhuma câmera encontrada.")
            return

        pos = self.camera_combo.current()
        if pos < 0:
            messagebox.showwarning("Câmera", "Selecione uma câmera.")
            return

        cam = self.cameras[pos]
        self.selected_camera.set(int(cam.index))
        self._open_camera(int(cam.index))

    def _open_camera(self, index: int | None = None):
        """Abre somente a câmera selecionada e inicia o leitor protegido."""
        try:
            if index is None:
                index = int(self.selected_camera.get())

            self._stop_camera_reader_worker(join_timeout=0.6)

            with self.camera_io_lock:
                try:
                    if getattr(self.inspector, "camera", None) is not None:
                        self.inspector.camera.release()
                except Exception:
                    pass

                self.inspector.open_camera(index)

            self.selected_camera.set(int(index))
            self.camera_failure_count = 0
            self.camera_reopen_failures = 0
            self.camera_reconnect_in_progress = False
            self.camera_last_error = ""
            self.status_var.set(f"Câmera {index} aberta com sucesso")
            self._start_camera_reader_worker()
            try:
                self.root.after(500, lambda: self._start_camera_autofocus_search(seconds=self.camera_focus_startup_seconds, reason="início"))
            except Exception:
                self._start_camera_autofocus_search(seconds=self.camera_focus_startup_seconds, reason="início")
            return True
        except Exception as exc:
            self.camera_failure_count += 1
            self.camera_last_error = str(exc)
            self.status_var.set(f"Câmera {index} indisponível. Sistema permanece aberto. {exc}")
            self._start_camera_reader_worker()
            return False

    def _stop_camera_reader_worker(self, join_timeout: float = 0.3) -> None:
        try:
            self.camera_worker_stop_event.set()
            worker = getattr(self, "camera_worker_thread", None)
            if worker is not None and worker.is_alive() and threading.current_thread() is not worker:
                worker.join(timeout=max(0.05, float(join_timeout)))
        except Exception:
            pass
        finally:
            self.camera_reader_started = False

    def _start_camera_reader_worker(self) -> None:
        worker = getattr(self, "camera_worker_thread", None)
        if worker is not None and worker.is_alive():
            return

        self.camera_worker_stop_event = threading.Event()
        self.camera_reader_started = True

        def worker_loop():
            local_failures = 0
            while not self.camera_worker_stop_event.is_set():
                frame = None
                error = ""
                try:
                    with self.camera_io_lock:
                        cam_mgr = getattr(self.inspector, "camera", None)
                        cap = getattr(cam_mgr, "cap", None)
                        if cap is None or not getattr(cap, "isOpened", lambda: False)():
                            raise RuntimeError("câmera não aberta")
                        ok, raw = cap.read()
                        if not ok or raw is None or getattr(raw, "size", 0) == 0:
                            raise RuntimeError("falha ao capturar frame")
                        frame = raw.copy()

                    with self.camera_io_lock:
                        self.camera_latest_raw_frame = frame
                        self.camera_latest_frame_ts = time.time()
                    local_failures = 0
                    self.camera_last_error = ""
                    time.sleep(0.003)
                    continue
                except Exception as exc:
                    error = str(exc)
                    local_failures += 1
                    self.camera_last_error = error
                    time.sleep(0.08 if local_failures < 8 else 0.20)

                if local_failures in (5, 15) or (local_failures > 0 and local_failures % 40 == 0):
                    try:
                        self.root.after(0, lambda err=error: self._on_camera_reader_failure(err))
                    except Exception:
                        pass

        self.camera_worker_thread = threading.Thread(target=worker_loop, daemon=True)
        self.camera_worker_thread.start()

    def _get_latest_camera_frame(self, max_age_sec: float = 1.5):
        try:
            with self.camera_io_lock:
                frame = self.camera_latest_raw_frame
                ts = float(self.camera_latest_frame_ts or 0.0)
                if frame is None or (time.time() - ts) > max_age_sec:
                    return None
                return frame.copy()
        except Exception:
            return None

    def _on_camera_reader_failure(self, error: str) -> None:
        self.camera_failure_count += 1
        now = time.time()
        if (now - float(getattr(self, "camera_last_status_update_ts", 0.0))) > 2.0:
            self.camera_last_status_update_ts = now
            self._set_status_text(f"Câmera instável. Reconectando em segundo plano: {error}")
        if self.camera_failure_count >= 5:
            self._recover_camera_async()

    def _warmup_model_cache_async(self, model: str | None = None):
        model = (model or self.selected_model.get() or "").strip()
        if not model or not hasattr(self.inspector, "warmup_model_cache"):
            return

        def worker():
            try:
                self.inspector.warmup_model_cache(model)
                self.root.after(0, lambda: self.status_var.set(f"Cache rápido pronto para modelo {model} | {self.reference_count_var.get()}"))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_model_selected(self, event=None):
        model = self.selected_model.get().strip()
        if model:
            self.registry.set_selected_model(model)
            self._sync_confidence_range_ui_for_model(model)
            self._refresh_active_model_display()
            self._publish_dashboard_state("online", silent=True)
            self.status_var.set(f"Modelo neural ativo alterado para: {model} | {self._format_confidence_range_status(model)}")

    def _load_models(self):
        models = [m for m in self.registry.list_models() if m and m != ".keep"]
        self.model_combo["values"] = models
        current = self.selected_model.get().strip()

        if current and current in models:
            self.model_combo.set(current)
            self.selected_model.set(current)
            self.registry.set_selected_model(current)
        elif models:
            first_model = models[0]
            self.model_combo.set(first_model)
            self.selected_model.set(first_model)
            self.registry.set_selected_model(first_model)
        else:
            self.model_combo.set("")
            self.selected_model.set("")
            self.registry.set_selected_model("")

        self._sync_confidence_range_ui_for_model(self.selected_model.get())
        self._refresh_active_model_display()
        self._refresh_reference_count()
        self.status_var.set(f"{len(models)} modelo(s) disponível(is) | {self.reference_count_var.get()} | {self._format_confidence_range_status(self.selected_model.get())}")
        self._publish_dashboard_state("online", silent=True)
        self._warmup_model_cache_async()

    def _create_model(self):
        name = simpledialog.askstring("Novo modelo", "Nome do modelo (ex.: 2514):", parent=self.root)
        if not name:
            return

        name = name.strip()
        if not name:
            return

        self.registry.create_model(name)
        self.registry.set_selected_model(name)
        self.selected_model.set(name)
        self._load_models()
        self._refresh_active_model_display()
        self._refresh_reference_count()
        self.status_var.set(f"Modelo '{name}' criado | {self.reference_count_var.get()}")
        self._publish_dashboard_state("online", silent=True)

    def _delete_selected_model(self):
        # Pega o modelo diretamente do combobox para evitar falha quando o
        # textvariable ainda não sincronizou com a seleção visual.
        model = (self.model_combo.get() or self.selected_model.get() or "").strip()

        if not model:
            messagebox.showwarning("Modelo", "Selecione um modelo para excluir.")
            return

        if model == ".keep":
            messagebox.showwarning("Modelo", "O arquivo .keep não é um modelo válido para exclusão pela interface.")
            return

        models_dir = self.cfg.root_dir / "models"
        model_dir = models_dir / model

        if not model_dir.exists() or not model_dir.is_dir():
            messagebox.showwarning(
                "Modelo não encontrado",
                f"O modelo selecionado não foi encontrado:\n{model_dir}\n\n"
                "A lista será atualizada agora."
            )
            self._load_models()
            return

        confirm = messagebox.askyesno(
            "Confirmar exclusão",
            f"Deseja realmente excluir o modelo '{model}'?\n\n"
            f"Isto vai apagar a pasta do gabarito e todas as referências deste modelo:\n"
            f"{model_dir}\n\n"
            f"Essa ação não pode ser desfeita.",
            parent=self.root,
        )

        if not confirm:
            self.status_var.set(f"Exclusão do modelo '{model}' cancelada.")
            return

        try:
            # Fecha qualquer processamento em andamento antes da exclusão lógica.
            if self.is_processing:
                messagebox.showwarning(
                    "Processamento em andamento",
                    "Aguarde a inspeção atual terminar antes de excluir o modelo.",
                    parent=self.root,
                )
                return

            shutil.rmtree(model_dir)

            remaining_models = [m for m in self.registry.list_models() if m and m != ".keep"]

            if remaining_models:
                next_model = remaining_models[0]
                self.selected_model.set(next_model)
                self.model_combo["values"] = remaining_models
                self.model_combo.set(next_model)
                self.registry.set_selected_model(next_model)
                self._refresh_active_model_display()
                self.status_var.set(f"Modelo '{model}' excluído. Modelo neural ativo agora: {next_model}")
            else:
                self.selected_model.set("")
                self.model_combo["values"] = []
                self.model_combo.set("")
                self.registry.set_selected_model("")
                self._refresh_active_model_display()
                self.status_var.set(f"Modelo '{model}' excluído. Nenhum modelo disponível.")

            self._refresh_reference_count()
            self._publish_dashboard_state("online", silent=True)
            messagebox.showinfo("Modelo excluído", f"Modelo '{model}' excluído com sucesso.", parent=self.root)
        except PermissionError as exc:
            messagebox.showerror(
                "Erro ao excluir modelo",
                "Não foi possível excluir porque algum arquivo do modelo pode estar aberto em outro programa.\n\n"
                f"Detalhes: {exc}",
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror("Erro ao excluir modelo", str(exc), parent=self.root)

    def _save_reference(self):
        model = self.selected_model.get().strip()

        if not model:
            messagebox.showwarning("Modelo", "Selecione ou crie um modelo primeiro.")
            return

        if self.current_frame is None:
            messagebox.showwarning("Imagem", "Ainda não há frame da câmera.")
            return

        presence = self._get_presence_info(self.current_frame)
        objects = self._update_piece_tracks(list(presence.get("objects", [])))
        presence["objects"] = objects

        stable_reference_objects = []
        for obj in objects:
            track_id = obj.get("track_id")
            track = self.object_tracks.get(track_id)
            if not track:
                continue
            if (
                int(track.get("seen", 0)) >= self.reference_stable_frames_required
                and int(track.get("inside_seen", 0)) >= self.track_full_inside_frames_required
                and obj.get("has_piece", False)
                and obj.get("inside_roi_margin", False)
            ):
                stable_reference_objects.append(obj)

        if not stable_reference_objects:
            messagebox.showwarning(
                "Imagem",
                "A peça ainda não está estável para salvar referência.\n\n"
                "Deixe o capilar parado dentro da ROI por 1 segundo e salve novamente."
            )
            return

        if len(stable_reference_objects) > 1:
            messagebox.showwarning(
                "Imagem",
                "Mais de uma peça/objeto estável foi detectado na ROI.\n\n"
                "Para salvar gabarito, deixe somente uma peça boa dentro da ROI."
            )
            return

        try:
            # Usa o objeto estável para gerar o frame de referência.
            # Assim, quando existir apenas uma peça boa na ROI, o gabarito é salvo
            # com a peça isolada e sem depender do box tremendo do frame atual.
            reference_object = stable_reference_objects[0]
            reference_frame = self._build_single_piece_frame(self.current_frame, reference_object)

            path = self.inspector.save_reference_from_frame(model, reference_frame)
            self.registry.set_selected_model(model)
            if hasattr(self.inspector, "invalidate_model_cache"):
                self.inspector.invalidate_model_cache(model)
            self._refresh_reference_count()
            self._refresh_model_reference_preview()
            self._refresh_header_reference_preview()
            self.status_var.set(
                f"Referência salva em: {path} | {self.reference_count_var.get()} | "
                "ROI estabilizado usado no gabarito | Cache será atualizado"
            )
        except Exception as exc:
            messagebox.showerror("Erro", str(exc))

    def _build_copper_presence_mask(self, roi):
        """
        Máscara de presença rápida e mais completa.

        A versão anterior era conservadora e funcionava bem para capilar,
        mas em peças metálicas finas/prateadas podia reconhecer só uma parte
        da peça e parecer atrasada. Aqui mantemos a máscara robusta e somamos
        bordas metálicas próximas, para fechar a peça inteira no preview.
        """
        if roi is None or getattr(roi, "size", 0) == 0:
            return None

        mask = robust_capillary_mask(roi, self.cfg.binarization, mode="presence")
        if mask is None or getattr(mask, "size", 0) == 0:
            mask = np.zeros(roi.shape[:2], dtype=np.uint8)

        try:
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            gray_blur = cv2.GaussianBlur(gray, (5, 5), 0)
            edges = cv2.Canny(gray_blur, 35, 115)
            edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)

            hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            h, s, v = cv2.split(hsv)

            # Evita transformar a esteira azul em peça.
            blue_background = (
                (h >= 78) & (h <= 132)
                & (s >= 25)
                & (v >= 20)
            )

            # Bordas só entram perto de metal já detectado ou quando são
            # claras/prateadas e não pertencem ao fundo azul.
            support = cv2.dilate((mask > 0).astype("uint8") * 255, np.ones((23, 11), np.uint8), iterations=1) > 0
            bright_metal = (s <= 95) & (v >= 65) & (~blue_background)
            edge_support = support | bright_metal

            edge_mask = ((edges > 0) & edge_support & (~blue_background)).astype("uint8") * 255
            mask = cv2.bitwise_or(mask, edge_mask)

            # Fecha pequenas quebras entre aro, haste e bordas finas.
            kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 7))
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_close, iterations=1)
            mask = cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=1)
        except Exception:
            pass

        if int((mask > 0).sum()) == 0:
            return None
        return mask


    def _empty_presence_info(self, roi, mask=None):
        if mask is None and roi is not None:
            mask = np.zeros(roi.shape[:2], dtype=np.uint8)

        return {
            "has_piece": False,
            "strong_presence": False,
            "area_px": 0,
            "contour_area": 0.0,
            "bbox": (0, 0, 0, 0),
            "rotated_box": None,
            "rotated_rect": None,
            "bbox_area": 0,
            "occupancy_ratio": 0.0,
            "fill_ratio": 0.0,
            "mask_pixels": 0,
            "inside_roi_margin": False,
            "objects": [],
            "selected_object": None,
            "mask": mask,
            "roi": roi,
        }

    def _build_piece_object(self, contour, roi_w: int, roi_h: int, roi_area: int, mask: np.ndarray) -> dict | None:
        area = float(cv2.contourArea(contour))
        if area < 20:
            return None

        x, y, w, h = cv2.boundingRect(contour)
        if w < 3 or h < 3:
            return None

        # Retângulo rotacionado do objeto.
        # O boundingRect comum aumenta muito quando o capilar gira na ROI.
        # O minAreaRect acompanha a inclinação real da peça, deixando o overlay
        # visual do reconhecimento mais fiel ao capilar.
        rotated_rect = cv2.minAreaRect(contour)
        rotated_box = cv2.boxPoints(rotated_rect).astype(int)

        object_mask = np.zeros_like(mask)
        cv2.drawContours(object_mask, [contour], -1, 255, thickness=-1)

        mask_pixels = int((object_mask > 0).sum())
        bbox_area = max(1, w * h)
        occupancy_ratio = mask_pixels / max(1, roi_area)
        fill_ratio = mask_pixels / bbox_area

        margin_x = max(3, int(roi_w * 0.01))
        margin_y = max(3, int(roi_h * 0.01))
        inside_roi_margin = (
            x > margin_x
            and y > margin_y
            and (x + w) < (roi_w - margin_x)
            and (y + h) < (roi_h - margin_y)
        )

        has_piece = (
            area >= self.presence_min_contour_area
            and mask_pixels >= self.presence_min_mask_pixels
            and w >= self.presence_min_bbox_w
            and h >= self.presence_min_bbox_h
            and self.presence_min_occupancy_ratio <= occupancy_ratio <= self.presence_max_occupancy_ratio
            and fill_ratio >= self.presence_min_fill_ratio
        )

        strong_presence = (
            has_piece
            and area >= self.presence_strong_min_contour_area
            and mask_pixels >= self.presence_strong_min_mask_pixels
            and w >= self.presence_strong_min_bbox_w
            and h >= self.presence_strong_min_bbox_h
            and occupancy_ratio >= self.presence_strong_min_occupancy_ratio
            and fill_ratio >= self.presence_strong_min_fill_ratio
        )

        cx = x + (w / 2.0)
        cy = y + (h / 2.0)

        return {
            "track_id": None,
            "has_piece": has_piece,
            "strong_presence": strong_presence,
            "area_px": mask_pixels,
            "contour_area": area,
            "bbox": (x, y, w, h),
            "rotated_box": rotated_box,
            "rotated_rect": rotated_rect,
            "bbox_area": bbox_area,
            "occupancy_ratio": occupancy_ratio,
            "fill_ratio": fill_ratio,
            "mask_pixels": mask_pixels,
            "inside_roi_margin": inside_roi_margin,
            "centroid": (cx, cy),
            "mask": object_mask,
        }

    def _get_presence_info(self, frame):
        roi = self.inspector.get_roi(frame)
        roi_h, roi_w = roi.shape[:2]
        roi_area = max(1, roi_h * roi_w)

        raw_mask = self._build_copper_presence_mask(roi)
        if raw_mask is None:
            return self._empty_presence_info(roi)

        # Agrupamento leve: junta aro + haste fina, mas evita engolir reflexos
        # grandes do fundo. O cálculo final usa pixels reais filtrados.
        kernel_join = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 9))
        group_mask = cv2.morphologyEx(raw_mask, cv2.MORPH_CLOSE, kernel_join, iterations=1)
        group_mask = cv2.dilate(group_mask, np.ones((3, 3), np.uint8), iterations=2)

        contours, _ = cv2.findContours(group_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        objects = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            pad = 14
            x1 = max(0, x - pad)
            y1 = max(0, y - pad)
            x2 = min(roi_w, x + w + pad)
            y2 = min(roi_h, y + h + pad)

            object_mask = np.zeros_like(raw_mask)
            object_mask[y1:y2, x1:x2] = raw_mask[y1:y2, x1:x2]

            obj_cnts, _ = cv2.findContours(object_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            valid_cnts = [c for c in obj_cnts if cv2.contourArea(c) >= 12]
            if not valid_cnts:
                continue

            points = np.vstack(valid_cnts)
            obj = self._build_piece_object(points, roi_w, roi_h, roi_area, object_mask)
            if obj is not None and obj["has_piece"]:
                objects.append(obj)

        objects.sort(key=lambda item: item["bbox"][0])

        if not objects:
            return self._empty_presence_info(roi, raw_mask)

        merged_mask = np.zeros_like(raw_mask)
        for obj in objects:
            merged_mask = cv2.bitwise_or(merged_mask, obj["mask"])

        all_points = []
        for obj in objects:
            cnts, _ = cv2.findContours(obj["mask"], cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if cnts:
                all_points.append(max(cnts, key=cv2.contourArea))

        if all_points:
            points = np.vstack(all_points)
            x, y, w, h = cv2.boundingRect(points)
        else:
            x, y, w, h = objects[0]["bbox"]

        mask_pixels = int((merged_mask > 0).sum())
        bbox_area = max(1, w * h)
        occupancy_ratio = mask_pixels / roi_area
        fill_ratio = mask_pixels / bbox_area
        contour_area = float(sum(obj["contour_area"] for obj in objects))

        strong_objects = [obj for obj in objects if obj["strong_presence"]]
        selected_object = max(strong_objects, key=lambda item: item["area_px"]) if strong_objects else max(objects, key=lambda item: item["area_px"])

        has_piece = any(obj["has_piece"] for obj in objects)
        strong_presence = any(obj["strong_presence"] for obj in objects)
        inside_roi_margin = any(obj["inside_roi_margin"] for obj in objects)

        return {
            "has_piece": has_piece,
            "strong_presence": strong_presence,
            "area_px": mask_pixels,
            "contour_area": contour_area,
            "bbox": (x, y, w, h),
            "bbox_area": bbox_area,
            "occupancy_ratio": occupancy_ratio,
            "fill_ratio": fill_ratio,
            "mask_pixels": mask_pixels,
            "inside_roi_margin": inside_roi_margin,
            "objects": objects,
            "selected_object": selected_object,
            "mask": merged_mask,
            "roi": roi,
        }

    def _inspect_once(self):
        model = self.selected_model.get().strip()
        turno = self.selected_turno.get().strip()

        if not model:
            messagebox.showwarning("Modelo", "Selecione um modelo.")
            return
        if turno not in {"1", "2", "3"}:
            messagebox.showwarning("Turno", "Selecione um turno válido: 1, 2 ou 3.")
            return
        if self.current_frame is None:
            return

        presence = self._get_presence_info(self.current_frame)
        objects = self._update_piece_tracks(list(presence.get("objects", [])))
        presence["objects"] = objects

        ready_objects = []
        for obj in objects:
            track_id = obj.get("track_id")
            if track_id is None:
                continue
            track = self.object_tracks.get(track_id)
            if not track or track.get("tested"):
                continue
            if int(track.get("seen", 0)) < 1:
                continue
            if not obj.get("has_piece", False):
                continue
            ready_objects.append(obj)

        if not ready_objects:
            self.auto_last_result = None
            self._set_status_text("Nenhuma peça real detectada na ROI para testar.")
            return

        ready_objects.sort(key=lambda obj: (self.object_tracks[obj["track_id"]].get("seen", 0) * -1, obj["bbox"][0]))
        selected_object = ready_objects[0]
        track_id = selected_object["track_id"]
        daily_id = self._assign_daily_id_to_track(track_id)
        snapshot = self._build_single_piece_frame(self.current_frame, selected_object)

        if not self._try_begin_processing(cooldown=self.auto_trigger_cooldown_sec):
            self._set_status_text("Processamento em andamento. Aguarde a inspeção atual terminar.")
            return

        self.object_tracks[track_id]["tested"] = True
        self.active_track_id = track_id
        self.registry.set_selected_model(model)
        self.last_result_panel_piece_id = daily_id
        self.ui_waiting_clean = False
        self._set_processing_result_status(daily_id, mode_label="MANUAL")
        self._run_inspection_async(
            snapshot,
            model,
            turno,
            prefix=f"[MANUAL ID {daily_id}] ",
            count_result=True,
            track_id=track_id,
            piece_id=daily_id,
        )

    def _toggle_auto_mode(self):
        self._reset_auto_state()
        if self.auto_mode.get():
            self.status_var.set(f"Teste automático da esteira ativado | Turno {self.selected_turno.get()}")
        else:
            self.status_var.set("Teste automático da esteira desativado")
            # Mantém o último resultado visível; não volta para "Sem inspeção" automaticamente.
        self._refresh_main_shortcut_labels()

    def _reset_auto_state(self):
        self.auto_item_present = False
        self.auto_frames_with_item = 0
        self.auto_frames_without_item = 0
        self.auto_last_result = None
        self.auto_piece_tested = False
        self.active_track_id = None
        self.object_tracks = {}
        self.track_next_id = 1
        self.inspection_queue.clear()
        self.queued_track_ids.clear()
        self.processing_track_ids.clear()

    def _try_begin_processing(self, cooldown: float) -> bool:
        with self.processing_lock:
            now = time.time()
            if self.is_processing:
                return False
            if now - self.last_inspection_ts < cooldown:
                return False
            self.is_processing = True
            self.last_inspection_ts = now
            return True

    def _finish_processing(self):
        with self.processing_lock:
            self.is_processing = False

    def _register_auto_result(self, result):
        self.total_count += 1
        if result.approved:
            self.approved_count += 1
            self.consecutive_rejected_count = 0
        else:
            self.rejected_count += 1
            self.consecutive_rejected_count = int(getattr(self, "consecutive_rejected_count", 0) or 0) + 1
        self._refresh_counts()
        if not bool(getattr(result, "approved", False)):
            self._start_andon_reject_alarm_if_needed()

    def _apply_result_to_ui(self, result, prefix: str = ""):
        text = "APROVADO" if result.approved else "REPROVADO"
        elapsed_ms = float(getattr(result, "elapsed_ms", 0.0) or 0.0)
        elapsed_sec = elapsed_ms / 1000.0

        try:
            confidence = float(self.inspector._rank(result))
        except Exception:
            confidence = 0.0

        confidence_pct = max(0.0, min(100.0, confidence * 100.0))
        iou_pct = max(0.0, min(100.0, float(result.score_iou) * 100.0))
        area_pct = max(0.0, min(100.0, (1.0 - min(float(result.area_diff_ratio), 1.0)) * 100.0))
        hu_pct = max(0.0, min(100.0, (1.0 - min(float(result.hu_distance), 1.0)) * 100.0))

        piece_id = getattr(result, "item_id", None) or self.last_result_panel_piece_id
        piece_label = f"ID {piece_id}" if piece_id is not None else "Última peça"

        if elapsed_ms > 0:
            self.last_inspection_duration_text = f"{elapsed_sec:.2f}s ({elapsed_ms:.0f} ms)"
            panel_text = f"{piece_label}: {text} | {confidence_pct:.1f}% | {elapsed_sec:.2f}s"
        else:
            self.last_inspection_duration_text = ""
            panel_text = f"{piece_label}: {text} | {confidence_pct:.1f}%"

        self.last_result_panel_piece_id = piece_id
        self._set_final_result_status(panel_text)

        ignore_prefixes = (
            "debug_",
            "debug_score",
            "tempo_teste_ms",
            "fast_cached",
            "fast_mode",
            "flip_h",
            "DECISAO:",
            "CRITERIO:",
            "FORMA ",
            "AREA ",
            "CONFIANCA ",
            "DIMENSAO ",
            "CORTE/PONTA/MEDIDA:",
            "largura_real_diferente",
            "altura_real_diferente",
            "proporcao_real_diferente",
        )

        motivos_limpos = []
        all_reasons = []
        for motivo in getattr(result, "reasons", []) or []:
            motivo = str(motivo).strip()
            if not motivo:
                continue
            all_reasons.append(motivo)
            if motivo.startswith(ignore_prefixes):
                continue
            motivos_limpos.append(motivo)

        motivo_principal = "sem divergência crítica"
        for preferred in ("range_confiança_ok", "range_confiança_reprovado", "criterios_combinados_ok", "referencia_especifica_ok"):
            if any(m.startswith(preferred) for m in motivos_limpos):
                motivo_principal = preferred
                break
        else:
            if motivos_limpos:
                motivo_principal = motivos_limpos[0]

        enabled, min_pct, max_pct = self._get_confidence_range_settings()
        if enabled:
            range_status = (
                f"ATIVO {min_pct:.1f}% até {max_pct:.1f}% | "
                f"{'dentro do range' if min_pct <= confidence_pct <= max_pct else 'fora do range'}"
            )
        else:
            range_status = f"DESATIVADO | salvo {min_pct:.1f}% até {max_pct:.1f}%"

        self._set_confidence_text(
            f"Resultado: {text}\n"
            f"Confiança geral: {confidence_pct:.1f}%\n"
            f"Similaridade forma: {iou_pct:.1f}% | Área: {area_pct:.1f}%\n"
            f"Compatibilidade Hu: {hu_pct:.1f}%\n"
            f"Tempo do teste: {elapsed_sec:.2f}s ({elapsed_ms:.0f} ms)\n"
            f"Range: {range_status}\n"
            f"Motivo: {motivo_principal}"
        )

        evidence_path = str(getattr(result, "evidence_path", "") or "-")
        best_reference = str(getattr(result, "best_reference", "") or "-")
        item_id = str(getattr(result, "item_id", "") or "-")
        model_name = str(getattr(result, "model_name", "") or self.selected_model.get() or "-")
        match_count = int(getattr(result, "match_count", 0) or 0)
        inlier_ratio = float(getattr(result, "inlier_ratio", 0.0) or 0.0)
        area_diff_ratio = float(getattr(result, "area_diff_ratio", 0.0) or 0.0)
        hu_distance = float(getattr(result, "hu_distance", 0.0) or 0.0)
        score_iou = float(getattr(result, "score_iou", 0.0) or 0.0)

        reasons_to_show = motivos_limpos or all_reasons or ["sem motivos registrados"]
        reasons_text = "\n".join(f"- {r}" for r in reasons_to_show[:12])
        if len(reasons_to_show) > 12:
            reasons_text += f"\n- ... +{len(reasons_to_show) - 12} motivo(s)"

        self.parameters_var.set(
            f"ID peça: {item_id}\n"
            f"Modelo: {model_name}\n"
            f"Resultado final: {text}\n"
            f"Confiança calculada: {confidence_pct:.1f}%\n"
            f"Range configurado: {range_status}\n"
            f"Forma/IoU: {score_iou:.4f} ({iou_pct:.1f}%)\n"
            f"Área diferença: {area_diff_ratio:.4f} | Área OK: {area_pct:.1f}%\n"
            f"Hu distância: {hu_distance:.4f} | Hu OK: {hu_pct:.1f}%\n"
            f"Matches: {match_count} | Inlier: {inlier_ratio:.4f}\n"
            f"Tempo: {elapsed_sec:.2f}s ({elapsed_ms:.0f} ms)\n"
            f"Referência: {best_reference}\n"
            f"Evidência: {evidence_path}\n"
            f"Motivos/parâmetros:\n{reasons_text}"
        )

        base = (
            f"{prefix}Turno={self.selected_turno.get()} | "
            f"Resultado={text} | "
            f"Confiança={confidence_pct:.1f}% | "
            f"Tempo={elapsed_sec:.2f}s | "
            f"IoU={result.score_iou:.2f} | "
            f"Hu={result.hu_distance:.2f} | "
            f"Motivo={motivo_principal}"
        )

        self.status_var.set(base)

    def _run_inspection_async(self, frame, model: str, turno: str, prefix: str, count_result: bool, track_id: int | None = None, piece_id: int | str | None = None):
        def worker():
            try:
                result = self.inspector.inspect_frame(model, frame, turno=turno, item_id=piece_id)
                self.auto_last_result = result

                def on_success(result=result, track_id=track_id, prefix=prefix, count_result=count_result):
                    result = self._apply_confidence_range_to_result(result)
                    self._apply_result_to_ui(result, prefix=prefix)
                    if track_id is not None:
                        self.processing_track_ids.discard(track_id)
                    if track_id is not None and track_id in self.object_tracks:
                        self.object_tracks[track_id]["processing"] = False
                        self.object_tracks[track_id]["queued"] = False
                        result_text = "OK" if result.approved else "NG"
                        self.object_tracks[track_id]["result_text"] = result_text
                        self.object_tracks[track_id]["approved"] = bool(result.approved)
                        self.object_tracks[track_id]["elapsed_sec"] = float(getattr(result, "elapsed_ms", 0.0) or 0.0) / 1000.0
                        self.object_tracks[track_id].pop("error_message", None)
                        try:
                            self.object_tracks[track_id]["confidence_pct"] = max(0.0, min(100.0, float(self.inspector._rank(result)) * 100.0))
                        except Exception:
                            self.object_tracks[track_id]["confidence_pct"] = 0.0
                        self.track_results[track_id] = result_text
                    if count_result:
                        self._register_auto_result(result)
                        self._commit_daily_piece_id_result(piece_id)
                        self._schedule_reject_command_if_needed(result, piece_id=piece_id, track_id=track_id)

                self.root.after(0, on_success)
            except Exception as exc:
                error_message = str(exc)

                def on_error(error_message=error_message, track_id=track_id, prefix=prefix):
                    self.auto_last_result = None
                    error_piece_id = piece_id if piece_id is not None else self.last_result_panel_piece_id
                    error_panel_text = f"ID {error_piece_id}: ERRO" if error_piece_id is not None else "Último teste: ERRO"
                    self.last_result_panel_piece_id = error_piece_id
                    self._set_final_result_status(error_panel_text)
                    self._set_status_text(f"{prefix}ERRO na inspeção: {error_message}")
                    self._set_confidence_text(
                        "Resultado: ERRO\n"
                        "Confiança geral: --\n"
                        "Similaridade forma: -- | Área: --\n"
                        "Compatibilidade Hu: --\n"
                        "Tempo do teste: --\n"
                        f"Motivo/decisão:\n- {error_message}"
                    )
                    self._set_parameters_text(
                        "Falha ao executar teste.\n"
                        f"Erro: {error_message}"
                    )
                    if track_id is not None:
                        self.processing_track_ids.discard(track_id)
                    if track_id is not None and track_id in self.object_tracks:
                        self.object_tracks[track_id]["processing"] = False
                        self.object_tracks[track_id]["queued"] = False
                        self.object_tracks[track_id]["tested"] = True
                        self.object_tracks[track_id]["result_text"] = "ERRO"
                        self.object_tracks[track_id]["approved"] = None
                        self.object_tracks[track_id]["elapsed_sec"] = 0.0
                        self.object_tracks[track_id]["confidence_pct"] = 0.0
                        self.object_tracks[track_id]["error_message"] = error_message[:80]

                self.root.after(0, on_error)
            finally:
                self._finish_processing()
                try:
                    self.root.after(0, self._process_next_inspection_from_queue)
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def _distance_between_points(self, a, b) -> float:
        ax, ay = a
        bx, by = b
        return float(((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5)

    def _bbox_iou(self, a, b) -> float:
        try:
            ax, ay, aw, ah = a
            bx, by, bw, bh = b
            ax2, ay2 = ax + aw, ay + ah
            bx2, by2 = bx + bw, by + bh
            ix1, iy1 = max(ax, bx), max(ay, by)
            ix2, iy2 = min(ax2, bx2), min(ay2, by2)
            iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
            inter = float(iw * ih)
            union = float(max(1, aw * ah + bw * bh - inter))
            return inter / union
        except Exception:
            return 0.0

    def _bbox_center_distance_px(self, a, b) -> float:
        try:
            ax, ay, aw, ah = [float(v) for v in a]
            bx, by, bw, bh = [float(v) for v in b]
            acx, acy = ax + aw / 2.0, ay + ah / 2.0
            bcx, bcy = bx + bw / 2.0, by + bh / 2.0
            return float(((acx - bcx) ** 2 + (acy - bcy) ** 2) ** 0.5)
        except Exception:
            return 999999.0

    def _stabilize_bbox_for_display(self, track: dict, raw_bbox, previous_bbox, force_reset: bool = False):
        """
        Estabiliza o ROI/box visual.

        A câmera recalcula a máscara a cada frame. Mesmo com a peça parada,
        o retângulo pode mudar 2, 5 ou 8 pixels por reflexo/sombra. Para o
        operador isso parece que o ROI está tremendo. Esta função segura o box
        anterior quando a mudança é pequena e só acompanha quando existe
        movimento real.
        """
        try:
            raw = tuple(int(round(float(v))) for v in raw_bbox)
            prev = tuple(int(round(float(v))) for v in previous_bbox)
        except Exception:
            return raw_bbox

        if force_reset or int(track.get("seen", 0)) <= 0:
            return raw

        px, py, pw, ph = prev
        rx, ry, rw, rh = raw

        center_shift = self._bbox_center_distance_px(raw, prev)
        size_shift = max(abs(rw - pw), abs(rh - ph))

        dead_center = float(getattr(self, "track_bbox_deadzone_px", 10))
        dead_size = float(getattr(self, "track_bbox_deadzone_size_px", 10))
        stable_frames = int(track.get("bbox_stable_seen", 0))
        lock_frames = int(getattr(self, "track_bbox_stable_lock_frames", 2))

        # Quando já está estável e a diferença é pequena, mantém travado.
        if stable_frames >= lock_frames and center_shift <= dead_center and size_shift <= dead_size:
            return prev

        # Quando a diferença é pequena, também segura para não vibrar no preview.
        if center_shift <= max(4.0, dead_center * 0.65) and size_shift <= max(4.0, dead_size * 0.65):
            return prev

        # Movimento real: acompanha suavemente, sem pular.
        alpha = float(getattr(self, "track_bbox_follow_alpha", 0.22))
        alpha = max(0.05, min(0.90, alpha))
        return tuple(int(round(prev[i] * (1.0 - alpha) + raw[i] * alpha)) for i in range(4))

    def _stabilize_rotated_box_for_display(self, track: dict, raw_box, force_reset: bool = False):
        try:
            new_box = self._order_box_points(np.array(raw_box, dtype=np.float32).reshape(4, 2))
        except Exception:
            return None

        old_box = track.get("rotated_box")
        if old_box is None or force_reset or int(track.get("seen", 0)) <= 0:
            return np.round(new_box).astype(np.int32)

        try:
            old_box_arr = self._order_box_points(np.array(old_box, dtype=np.float32).reshape(4, 2))
            movement = float(np.max(np.linalg.norm(new_box - old_box_arr, axis=1)))
            deadzone = float(getattr(self, "track_rotated_box_deadzone_px", 8))
            stable_frames = int(track.get("bbox_stable_seen", 0))
            lock_frames = int(getattr(self, "track_bbox_stable_lock_frames", 2))

            if stable_frames >= lock_frames and movement <= deadzone:
                return np.round(old_box_arr).astype(np.int32)

            if movement <= max(3.0, deadzone * 0.65):
                return np.round(old_box_arr).astype(np.int32)

            alpha = float(getattr(self, "track_bbox_follow_alpha", 0.22))
            alpha = max(0.05, min(0.90, alpha))
            smoothed = (old_box_arr * (1.0 - alpha)) + (new_box * alpha)
            return np.round(smoothed).astype(np.int32)
        except Exception:
            return np.round(new_box).astype(np.int32)

    def _update_piece_tracks(self, objects: list[dict]) -> list[dict]:
        """
        Tracking em tempo real para a esteira.

        Esta versão não segura bbox antigo, não suaviza e não reutiliza track
        quando a peça atual já está longe da posição anterior. O foco do ROI
        passa a ser sempre a detecção do frame atual, evitando que depois de
        alguns segundos o reconhecimento "grude" em uma posição errada.
        """
        current_objects = [obj for obj in (objects or []) if obj.get("has_piece", False)]

        if not current_objects:
            self.object_tracks = {}
            self.active_track_id = None
            return []

        # Marca todos como não casados neste frame. Track não casado some agora,
        # para não deixar ROI fantasma ou foco antigo na tela.
        for track in self.object_tracks.values():
            track["matched"] = False
            track["missing"] = int(track.get("missing", 0)) + 1

        frame_track_ids: set[int] = set()

        for obj in current_objects:
            obj_bbox = tuple(int(v) for v in obj.get("bbox", (0, 0, 0, 0)))
            x, y, w, h = obj_bbox
            centroid = obj.get("centroid")
            if centroid is None:
                centroid = (x + w / 2.0, y + h / 2.0)
            centroid = (float(centroid[0]), float(centroid[1]))

            # Distância máxima dinâmica: suficiente para acompanhar a peça,
            # mas pequena o bastante para não prender em outro ponto da esteira.
            dyn_max_distance = max(55.0, min(float(self.track_max_distance_px), max(float(w), float(h)) * 0.85))

            best_id = None
            best_score = None

            for track_id, track in list(self.object_tracks.items()):
                if track.get("matched"):
                    continue

                old_bbox = tuple(int(v) for v in track.get("bbox", obj_bbox))
                old_centroid = track.get("centroid", centroid)
                distance = self._distance_between_points(centroid, old_centroid)
                iou = self._bbox_iou(obj_bbox, old_bbox)

                # Só aceita o mesmo ID se ele realmente ainda estiver na mesma peça.
                # Isso impede que tracks antigos puxem o ROI para uma posição errada.
                if iou < 0.08 and distance > dyn_max_distance:
                    continue

                score = (iou * 1000.0) - distance
                if best_score is None or score > best_score:
                    best_id = track_id
                    best_score = score

            if best_id is None:
                best_id = self.track_next_id
                self.track_next_id += 1
                self.object_tracks[best_id] = {
                    # ID de produção só é atribuído quando a peça entra em teste.
                    # Apenas detectar/desenhar a caixa não pode consumir ID.
                    "piece_id": None,
                    "tested": False,
                    "result_text": None,
                    "approved": None,
                    "elapsed_sec": 0.0,
                    "confidence_pct": 0.0,
                }

            track = self.object_tracks[best_id]

            # Atualização do tracking:
            # - no automático, usa o frame atual sem suavização para não atrasar a esteira;
            # - no manual/cadastro, estabiliza apenas o overlay visual para eliminar tremedeira.
            previous_display_bbox = track.get("smoothed_bbox", track.get("bbox", obj_bbox))
            auto_enabled = False
            try:
                auto_enabled = bool(self.auto_mode.get())
            except Exception:
                auto_enabled = False

            # Reconhecimento em tempo real:
            # usa sempre o bbox do frame atual para não atrasar quando a peça entra na ROI.
            # A estabilidade do teste continua controlada por seen/inside_seen,
            # mas o desenho visual não fica "correndo atrás" da peça.
            display_bbox = obj_bbox
            display_rotated_box = self._order_box_points(obj.get("rotated_box")) if obj.get("rotated_box") is not None else None

            track["centroid"] = centroid
            track["bbox"] = obj_bbox
            track["smoothed_bbox"] = display_bbox
            track["last_raw_bbox"] = obj_bbox
            track["rotated_box"] = display_rotated_box
            track["seen"] = int(track.get("seen", 0)) + 1
            track["inside_seen"] = int(track.get("inside_seen", 0)) + 1 if obj.get("inside_roi_margin", False) else 0
            track["bbox_stable_seen"] = int(track.get("bbox_stable_seen", 0)) + 1
            track["missing"] = 0
            track["matched"] = True

            obj["track_id"] = best_id
            obj["raw_bbox"] = obj_bbox
            obj["bbox"] = display_bbox
            if display_rotated_box is not None:
                obj["rotated_box"] = np.array(display_rotated_box, dtype=np.int32)

            track["last_object"] = obj

            frame_track_ids.add(best_id)

        # Remove imediatamente qualquer track que não apareceu neste frame.
        # Esse é o ponto principal para o foco não se perder após algum tempo.
        for track_id in list(self.object_tracks.keys()):
            if track_id not in frame_track_ids:
                self.object_tracks.pop(track_id, None)
                if self.active_track_id == track_id:
                    self.active_track_id = None

        return current_objects

    def _build_single_piece_frame(self, frame, piece_object: dict):
        """
        Cria um frame de inspeção contendo somente o capilar escolhido e já
        normalizado/alinhado.

        Objetivo: a mesma peça deve comparar contra as referências mesmo se
        entrar um pouco rotacionada na ROI. O sistema isola o capilar, rotaciona
        pela caixa mínima do objeto, centraliza na ROI e só então envia para a
        comparação do Inspector.
        """
        isolated = frame.copy()
        x1, y1, x2, y2 = self.cfg.roi.x1, self.cfg.roi.y1, self.cfg.roi.x2, self.cfg.roi.y2
        x1 = max(0, min(frame.shape[1] - 1, x1))
        y1 = max(0, min(frame.shape[0] - 1, y1))
        x2 = max(x1 + 1, min(frame.shape[1], x2))
        y2 = max(y1 + 1, min(frame.shape[0], y2))

        roi = isolated[y1:y2, x1:x2].copy()
        mask = piece_object.get("mask")
        if mask is None or mask.shape[:2] != roi.shape[:2]:
            return isolated

        try:
            mask_bin = (mask > 0).astype(np.uint8) * 255
            object_mask = cv2.dilate(mask_bin, np.ones((9, 9), np.uint8), iterations=2)
            background_pixels = roi[object_mask == 0]
            if background_pixels.size > 0:
                background_color = np.median(background_pixels.reshape(-1, 3), axis=0).astype(np.uint8)
            else:
                background_color = np.array([120, 80, 40], dtype=np.uint8)

            cleaned_roi = np.zeros_like(roi)
            cleaned_roi[:, :] = background_color
            cleaned_roi[object_mask > 0] = roi[object_mask > 0]

            contours, _ = cv2.findContours(mask_bin, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not contours:
                isolated[y1:y2, x1:x2] = cleaned_roi
                return isolated

            contour = max(contours, key=cv2.contourArea)
            if cv2.contourArea(contour) < 20:
                isolated[y1:y2, x1:x2] = cleaned_roi
                return isolated

            rect = cv2.minAreaRect(contour)
            (cx, cy), (rw, rh), angle = rect
            if rw <= 1 or rh <= 1:
                isolated[y1:y2, x1:x2] = cleaned_roi
                return isolated

            # Ajusta a orientação para deixar o maior eixo do capilar horizontal.
            if rw < rh:
                angle += 90.0

            h, w = roi.shape[:2]
            rot_mat = cv2.getRotationMatrix2D((float(cx), float(cy)), float(angle), 1.0)
            rotated_roi = cv2.warpAffine(
                cleaned_roi,
                rot_mat,
                (w, h),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=tuple(int(v) for v in background_color.tolist()),
            )
            rotated_mask = cv2.warpAffine(
                object_mask,
                rot_mat,
                (w, h),
                flags=cv2.INTER_NEAREST,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=0,
            )

            ys, xs = np.where(rotated_mask > 0)
            if len(xs) == 0 or len(ys) == 0:
                isolated[y1:y2, x1:x2] = cleaned_roi
                return isolated

            pad = 18
            bx1 = max(0, int(xs.min()) - pad)
            bx2 = min(w, int(xs.max()) + pad + 1)
            by1 = max(0, int(ys.min()) - pad)
            by2 = min(h, int(ys.max()) + pad + 1)
            crop = rotated_roi[by1:by2, bx1:bx2].copy()
            crop_mask = rotated_mask[by1:by2, bx1:bx2]
            if crop.size == 0:
                isolated[y1:y2, x1:x2] = cleaned_roi
                return isolated

            # Coloca a peça alinhada no centro da ROI sem mudar sua escala.
            # Só reduz se o crop for maior que a área disponível.
            out_roi = np.zeros_like(roi)
            out_roi[:, :] = background_color
            ch, cw = crop.shape[:2]
            max_w = max(1, w - 12)
            max_h = max(1, h - 12)
            scale = min(1.0, max_w / max(1.0, float(cw)), max_h / max(1.0, float(ch)))
            if scale < 1.0:
                new_w = max(1, int(round(cw * scale)))
                new_h = max(1, int(round(ch * scale)))
                crop = cv2.resize(crop, (new_w, new_h), interpolation=cv2.INTER_AREA)
                crop_mask = cv2.resize(crop_mask, (new_w, new_h), interpolation=cv2.INTER_NEAREST)
                ch, cw = crop.shape[:2]

            px = max(0, (w - cw) // 2)
            py = max(0, (h - ch) // 2)
            target = out_roi[py:py + ch, px:px + cw]
            target[crop_mask > 0] = crop[crop_mask > 0]
            isolated[y1:y2, x1:x2] = out_roi
            return isolated
        except Exception:
            # Segurança: se qualquer etapa de alinhamento falhar, mantém o fluxo antigo.
            try:
                object_mask = cv2.dilate((mask > 0).astype(np.uint8) * 255, np.ones((9, 9), np.uint8), iterations=2)
                background_pixels = roi[object_mask == 0]
                if background_pixels.size > 0:
                    background_color = np.median(background_pixels.reshape(-1, 3), axis=0).astype(np.uint8)
                else:
                    background_color = np.array([120, 80, 40], dtype=np.uint8)
                cleaned_roi = np.zeros_like(roi)
                cleaned_roi[:, :] = background_color
                cleaned_roi[object_mask > 0] = roi[object_mask > 0]
                isolated[y1:y2, x1:x2] = cleaned_roi
            except Exception:
                pass
            return isolated

    def _enqueue_inspection_job(self, frame, obj: dict, model: str, turno: str, mode_label: str = "AUTO") -> bool:
        """Cria ID, salva snapshot imediato e coloca a peça na fila de inspeção."""
        if frame is None or obj is None or not obj.get("has_piece", False):
            return False

        track_id = obj.get("track_id")
        if track_id is None:
            return False

        track = self.object_tracks.get(track_id)
        if not track:
            return False

        if track.get("tested") or track.get("queued") or track.get("processing"):
            return False

        if track_id in self.queued_track_ids or track_id in self.processing_track_ids:
            return False

        piece_id = self._assign_daily_id_to_track(track_id)
        capture_delay = self._get_inspection_capture_delay_seconds()

        track["tested"] = True
        track["queued"] = True
        track["processing"] = False
        track["result_text"] = None
        track["approved"] = None
        track["elapsed_sec"] = 0.0
        track["confidence_pct"] = 0.0

        self.queued_track_ids.add(track_id)
        self._set_processing_result_status(piece_id, mode_label=mode_label)

        if capture_delay > 0:
            self._set_status_text(
                f"[{mode_label}] ID {piece_id} PROCESSANDO | captura em {capture_delay:.1f}s"
            )

        try:
            self.root.after(
                int(round(capture_delay * 1000.0)),
                lambda tid=track_id, pid=piece_id, m=model, t=turno, ml=mode_label: self._capture_and_queue_inspection_job(tid, pid, m, t, ml),
            )
        except Exception:
            self._capture_and_queue_inspection_job(track_id, piece_id, model, turno, mode_label)

        return True

    def _capture_and_queue_inspection_job(self, track_id, piece_id, model: str, turno: str, mode_label: str = "AUTO") -> None:
        """Captura o frame após o tempo configurado e só então entra na fila da inspeção."""
        frame = getattr(self, "current_frame", None)
        track = self.object_tracks.get(track_id) if track_id is not None else None

        if frame is None or track is None:
            self.queued_track_ids.discard(track_id)
            if track is not None:
                track["queued"] = False
            self._set_status_text(f"[{mode_label}] ID {piece_id}: captura cancelada sem frame válido.")
            return

        obj = track.get("last_object")
        missing = int(track.get("missing", 0) or 0)
        if obj is None or missing > max(1, int(getattr(self, "track_max_missing_frames", 1))):
            self.queued_track_ids.discard(track_id)
            track["queued"] = False
            self._set_status_text(f"[{mode_label}] ID {piece_id}: peça saiu antes da captura. Ajuste o tempo em Central de Controle.")
            return

        try:
            snapshot = self._build_single_piece_frame(frame.copy(), obj)
        except Exception:
            snapshot = frame.copy()

        self.inspection_queue.append({
            "frame": snapshot,
            "model": model,
            "turno": turno,
            "track_id": track_id,
            "piece_id": piece_id,
            "prefix": f"[{mode_label} ID {piece_id}] ",
            "count_result": True,
            "mode_label": mode_label,
        })

        self._process_next_inspection_from_queue()

    def _process_next_inspection_from_queue(self) -> None:
        """Processa a próxima peça da fila sem perder entradas durante a inspeção."""
        if self.is_processing:
            return
        if not self.inspection_queue:
            return

        job = self.inspection_queue.popleft()
        track_id = job.get("track_id")
        piece_id = job.get("piece_id")
        mode_label = job.get("mode_label", "AUTO")

        if track_id is not None:
            self.queued_track_ids.discard(track_id)
            self.processing_track_ids.add(track_id)
            if track_id in self.object_tracks:
                self.object_tracks[track_id]["queued"] = False
                self.object_tracks[track_id]["processing"] = True

        if not self._try_begin_processing(cooldown=0.0):
            if track_id is not None:
                self.processing_track_ids.discard(track_id)
                self.queued_track_ids.add(track_id)
                if track_id in self.object_tracks:
                    self.object_tracks[track_id]["queued"] = True
                    self.object_tracks[track_id]["processing"] = False
            self.inspection_queue.appendleft(job)
            return

        self.active_track_id = track_id
        self.last_result_panel_piece_id = piece_id
        self.ui_waiting_clean = False
        self.registry.set_selected_model(job["model"])
        self._set_processing_result_status(piece_id, mode_label=mode_label)
        self._run_inspection_async(
            job["frame"],
            job["model"],
            job["turno"],
            prefix=job["prefix"],
            count_result=bool(job.get("count_result", True)),
            track_id=track_id,
            piece_id=piece_id,
        )

    def _run_auto_inspection(self, frame, presence):
        model = self.selected_model.get().strip()
        turno = self.selected_turno.get().strip()

        if not model:
            self._set_status_text("[AUTO] Selecione um modelo ativo.")
            return
        if turno not in {"1", "2", "3"}:
            self._set_status_text("[AUTO] Selecione um turno válido.")
            return

        try:
            objects = [obj for obj in list(presence.get("objects", [])) if obj.get("has_piece", False)]

            if objects:
                self.auto_item_present = True
                self._set_piece_present_ui(mode_label="AUTO")

                # Ordem da esteira: esquerda para direita dentro da ROI.
                # Cada objeto real recebe snapshot e entra na fila imediatamente,
                # sem aguardar ficar 100% dentro do retângulo.
                objects.sort(key=lambda obj: obj.get("bbox", (0, 0, 0, 0))[0])
                queued_any = False
                for obj in objects:
                    track_id = obj.get("track_id")
                    if track_id is None:
                        continue
                    track = self.object_tracks.get(track_id)
                    if not track:
                        continue
                    if int(track.get("seen", 0)) < 1:
                        continue
                    if self._enqueue_inspection_job(frame, obj, model, turno, mode_label="AUTO"):
                        queued_any = True

                self._process_next_inspection_from_queue()
                if queued_any:
                    return

                if not self.is_processing and not self.inspection_queue:
                    self._update_side_status_from_tracks(mode_label="AUTO")
                return

            self.auto_item_present = False
            self.active_track_id = None
            self.auto_last_result = None
            if not self.is_processing and not self.inspection_queue:
                self._set_waiting_clean_ui()
        except Exception as exc:
            self._set_status_text(f"[AUTO] {exc}")

    def _get_preview_size(self):
        self.preview_label.update_idletasks()

        width = self.preview_label.winfo_width()
        height = self.preview_label.winfo_height()

        if width <= 1 or height <= 1:
            try:
                width = max(640, int(self.root.winfo_screenwidth() * 0.78))
                height = max(360, int(self.root.winfo_screenheight() * 0.62))
            except Exception:
                width, height = 900, 520

        return width, height

    def _resize_keep_aspect(self, image, max_width, max_height):
        img_h, img_w = image.shape[:2]
        if img_w == 0 or img_h == 0:
            return image

        scale = min(max_width / img_w, max_height / img_h)
        scale = max(scale, 0.1)

        new_w = max(1, int(img_w * scale))
        new_h = max(1, int(img_h * scale))

        return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)

    def _order_box_points(self, box: np.ndarray) -> np.ndarray:
        """Ordena os 4 pontos do retângulo rotacionado em sentido horário.

        Isso evita o efeito visual de linhas cruzadas ou "trançadas" quando a
        ordem dos pontos varia.
        """
        pts = np.array(box, dtype=np.float32).reshape(4, 2)
        s = pts.sum(axis=1)
        diff = np.diff(pts, axis=1).reshape(-1)

        ordered = np.zeros((4, 2), dtype=np.float32)
        ordered[0] = pts[np.argmin(s)]
        ordered[2] = pts[np.argmax(s)]
        ordered[1] = pts[np.argmin(diff)]
        ordered[3] = pts[np.argmax(diff)]
        return ordered

    def _draw_rotated_box(self, display, box: np.ndarray, color: tuple[int, int, int], thickness: int = 2) -> None:
        """Desenha o box rotacionado com linhas retas e suaves."""
        ordered = self._order_box_points(box)
        ordered = np.round(ordered).astype(np.int32)
        for i in range(4):
            p1 = tuple(ordered[i])
            p2 = tuple(ordered[(i + 1) % 4])
            cv2.line(display, p1, p2, color, thickness, lineType=cv2.LINE_AA)

    def _draw_label_box(self, display, text: str, x: int, y: int, color: tuple[int, int, int]) -> None:
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = 0.52
        thickness = 2
        (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
        x = max(2, min(x, display.shape[1] - tw - 8))
        y = max(th + 6, min(y, display.shape[0] - 6))
        cv2.rectangle(display, (x - 3, y - th - 5), (x + tw + 5, y + baseline + 3), (0, 0, 0), -1)
        cv2.putText(display, text, (x, y), font, scale, color, thickness)

    def _draw_presence_overlay(self, display, presence):
        """
        Mantém a área da câmera limpa: dentro da ROI aparecem apenas as caixas
        dos capilares e o identificador de cada peça. Informações gerais ficam
        no painel lateral da interface, não sobre a imagem da câmera.
        """
        objects = presence.get("objects", []) or []
        rx1, ry1 = self.cfg.roi.x1, self.cfg.roi.y1

        if objects:
            for obj in objects:
                if not obj.get("has_piece", False):
                    continue
                x, y, w, h = obj["bbox"]
                track_id = obj.get("track_id")
                track = self.object_tracks.get(track_id, {}) if track_id is not None else {}
                result_text = track.get("result_text")
                tested = bool(track.get("tested", False))

                if result_text == "OK":
                    obj_color = (0, 255, 0)
                elif result_text == "NG":
                    obj_color = (0, 0, 255)
                elif tested:
                    obj_color = (0, 255, 255)
                elif obj.get("strong_presence", False):
                    obj_color = (0, 255, 0)
                elif obj.get("has_piece", False):
                    obj_color = (0, 165, 255)
                else:
                    obj_color = (255, 200, 0)

                rotated_box = obj.get("rotated_box")
                if rotated_box is not None:
                    try:
                        box = np.array(rotated_box, dtype=np.float32).reshape(-1, 2)
                        box[:, 0] += float(rx1)
                        box[:, 1] += float(ry1)
                        self._draw_rotated_box(display, box, obj_color, 2)
                    except Exception:
                        cv2.rectangle(display, (rx1 + x, ry1 + y), (rx1 + x + w, ry1 + y + h), obj_color, 2)
                else:
                    cv2.rectangle(display, (rx1 + x, ry1 + y), (rx1 + x + w, ry1 + y + h), obj_color, 2)

                label = self._format_track_label(track_id, track, obj)

                # O ID fica preso na peça para o operador saber qual é qual.
                # As demais informações foram removidas da área da câmera.
                label_x = rx1 + x
                label_y = ry1 + y - 8 if y > 22 else ry1 + y + h + 22
                self._draw_label_box(display, label, label_x, label_y, obj_color)
        else:
            return

    def _draw_result_overlay(self, display, presence):
        # Intencionalmente vazio: os resultados, totais, modo e status ficam
        # no painel lateral da tela para não atrapalhar a visualização da ROI.
        return

    def _recover_camera_async(self):
        """Tenta reabrir a câmera em segundo plano, com circuit breaker."""
        now = time.time()
        if self.camera_reconnect_in_progress:
            return
        cooldown = float(getattr(self, "camera_reconnect_cooldown_sec", 2.0))
        if self.camera_reopen_failures >= 3:
            cooldown = max(cooldown, 6.0)
        if (now - float(getattr(self, "camera_last_reopen_ts", 0.0))) < cooldown:
            return

        self.camera_reconnect_in_progress = True
        self.camera_last_reopen_ts = now

        def worker():
            index = int(self.selected_camera.get())
            ok = False
            msg = ""
            try:
                with self.camera_io_lock:
                    try:
                        if getattr(self.inspector, "camera", None) is not None:
                            self.inspector.camera.release()
                    except Exception:
                        pass
                    time.sleep(0.15)
                    self.inspector.open_camera(index)
                ok = True
                msg = f"Câmera {index} reconectada"
            except Exception as exc:
                msg = f"Câmera {index} ainda indisponível: {exc}"

            def finish():
                try:
                    self.camera_reconnect_in_progress = False
                    if ok:
                        self.camera_failure_count = 0
                        self.camera_reopen_failures = 0
                        self.camera_last_error = ""
                        self._start_camera_reader_worker()
                        try:
                            self._start_camera_autofocus_search(seconds=self.camera_focus_retry_seconds, reason="reconexão")
                        except Exception:
                            pass
                    else:
                        self.camera_reopen_failures += 1
                    self.status_var.set(msg)
                except Exception:
                    pass

            try:
                self.root.after(0, finish)
            except Exception:
                self.camera_reconnect_in_progress = False

        threading.Thread(target=worker, daemon=True).start()

    def _update_preview(self):
        next_delay_ms = self.preview_interval_idle_ms

        try:
            # Mantém tolerância maior para evitar tela preta durante processamento,
            # envio serial ou abertura do alerta ANDON. A câmera pode atrasar alguns
            # frames sem estar realmente desconectada.
            raw_frame = self._get_latest_camera_frame(max_age_sec=6.0)
            if raw_frame is None or getattr(raw_frame, "size", 0) == 0:
                raise RuntimeError(self.camera_last_error or "câmera sem frame válido")

            # Algumas webcams/USB continuam retornando frame válido, mas totalmente
            # preto, quando o driver falha momentaneamente. Antes isso era desenhado
            # na tela e parecia que a câmera desconectou. Agora frame preto é tratado
            # como falha temporária e o último frame bom permanece na tela.
            try:
                gray_check = cv2.cvtColor(raw_frame, cv2.COLOR_BGR2GRAY)
                mean_check = float(np.mean(gray_check))
                std_check = float(np.std(gray_check))
                if mean_check < 8.0 and std_check < 5.0:
                    raise RuntimeError("câmera retornou frame preto/sem imagem")
            except RuntimeError:
                raise
            except Exception:
                pass

            self.camera_failure_count = 0

            display_frame = self._apply_camera_image_adjustments(raw_frame, for_inspection=False)
            frame = self._apply_camera_image_adjustments(raw_frame, for_inspection=True)
            self.current_frame = frame.copy()
            display = draw_roi(display_frame, self.cfg.roi)
            now = time.time()
            frame_blurry = self._is_frame_too_blurry(frame)
            self._manage_camera_focus_during_preview(frame, frame_blurry)
            presence = self._get_presence_info(frame)

            if self._has_real_visible_piece(presence):
                self.no_piece_clear_frames = 0
                self.ui_waiting_clean = False
                tracked_objects = self._update_piece_tracks(list(presence.get("objects", [])))
                presence["objects"] = tracked_objects
                if tracked_objects:
                    strong_objects = [obj for obj in tracked_objects if obj.get("strong_presence")]
                    presence["selected_object"] = strong_objects[0] if strong_objects else tracked_objects[0]
                self.cached_presence = presence
                if self.auto_mode.get():
                    if frame_blurry:
                        self._warn_blurry_frame_if_needed()
                    else:
                        self._run_auto_inspection(frame, presence)
                self._draw_presence_overlay(display, presence)
                self._draw_result_overlay(display, presence)
            else:
                self.no_piece_clear_frames += 1
                self._clear_visual_piece_state()
                presence = self._empty_presence_info(self.inspector.get_roi(frame))
                self.cached_presence = presence
                self.auto_last_result = None
                if not self.is_processing:
                    self._set_waiting_clean_ui()

            if not self.is_processing and (now - self.last_side_status_ts) >= self.side_status_interval_sec:
                if self._has_real_visible_piece(presence):
                    self._update_side_status_from_tracks()
                else:
                    self._set_waiting_clean_ui()
                self.last_side_status_ts = now

            target_w, target_h = self._get_preview_size()
            resized = self._resize_keep_aspect(display, target_w, target_h)
            rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(rgb)
            photo = ImageTk.PhotoImage(image=image)
            self.preview_label.configure(image=photo)
            self.preview_label.image = photo
            self.preview_photo = photo

        except Exception as exc:
            # Não trava a aplicação se a câmera/USB cair.
            self.camera_failure_count += 1
            next_delay_ms = 250

            if self.camera_failure_count == 1 or self.camera_failure_count % 15 == 0:
                self._set_status_text(f"Câmera instável/desconectada. Tentando reconectar... {exc}")

            if self.camera_failure_count >= 3:
                self._recover_camera_async()

        self.preview_after_id = self.root.after(next_delay_ms, self._update_preview)


    def _on_close(self):
        try:
            self.andon_alarm_stop_event.set()
            # Garante saída segura da sinaleira ao fechar o sistema.
            self._send_serial_command_now(self.andon_red_off_command, label="ANDON_RED_OFF_FECHAR", retry=False)
            self._send_serial_command_now(self.andon_green_on_command, label="ANDON_VERDE_ON_FECHAR", retry=False)
        except Exception:
            pass

        try:
            self.heartbeat_stop_event.set()
            self.inspector.api.send_heartbeat("offline")
        except Exception:
            pass

        if self.preview_after_id:
            self.root.after_cancel(self.preview_after_id)

        try:
            self._stop_camera_reader_worker(join_timeout=0.8)
        except Exception:
            pass

        try:
            with self.camera_io_lock:
                self.inspector.camera.release()
        except Exception:
            pass

        try:
            if self.reject_serial is not None and getattr(self.reject_serial, "is_open", False):
                self.reject_serial.close()
        except Exception:
            pass

        self.root.destroy()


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

    LineVisionApp(root)
    root.mainloop()

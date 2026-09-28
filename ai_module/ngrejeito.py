import json
import os
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import messagebox, ttk

import serial

try:
    from serial.tools import list_ports
except Exception:
    list_ports = None


# ============================================================
# CONFIGURAÇÕES SALVAS
# ============================================================
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(APP_DIR, "ngrejeito_config.json")

DEFAULT_CONFIG = {
    "lado_a_porta": "COM5",
    "lado_b_porta": "COM3",
    "baudrate": 115200,
    "auto_conectar": False,
    "tempo_rejeito_segundos": 1.0,
}


def carregar_config():
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as arquivo:
                dados = json.load(arquivo)

            config = DEFAULT_CONFIG.copy()
            config.update(dados)
            return config
    except Exception:
        pass

    return DEFAULT_CONFIG.copy()


def salvar_config():
    config = {
        "lado_a_porta": porta_a_var.get().strip().upper() or "COM6",
        "lado_b_porta": porta_b_var.get().strip().upper() or "COM10",
        "baudrate": int(baudrate_var.get().strip() or "115200"),
        "auto_conectar": bool(auto_conectar_var.get()),
        "tempo_rejeito_segundos": obter_tempo_rejeito(silencioso=True),
    }

    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as arquivo:
            json.dump(config, arquivo, indent=2, ensure_ascii=False)

        atualizar_log(f"CONFIG -> Salvo em: {CONFIG_FILE}")
        atualizar_log(
            f"CONFIG -> Lado A: {config['lado_a_porta']} | "
            f"Lado B: {config['lado_b_porta']} | "
            f"Baudrate: {config['baudrate']} | "
            f"Tempo rejeito: {config['tempo_rejeito_segundos']:.2f}s | "
            f"Auto conectar: {'SIM' if config['auto_conectar'] else 'NAO'}"
        )

        messagebox.showinfo(
            "Configuração salva",
            "Portas COM e baudrate salvos com sucesso.\n"
            "Esses dados serão carregados automaticamente ao abrir o sistema."
        )
    except Exception as e:
        messagebox.showerror("Erro ao salvar", str(e))


def obter_baudrate():
    try:
        return int(baudrate_var.get().strip())
    except Exception:
        messagebox.showerror("Baudrate inválido", "Informe um baudrate válido. Exemplo: 115200")
        return None


def obter_tempo_rejeito(silencioso=False):
    try:
        valor = float(str(tempo_rejeito_var.get()).replace(",", ".").strip())
        if valor <= 0:
            raise ValueError("tempo menor ou igual a zero")
        if valor > 8.0:
            raise ValueError("tempo maior que 8 segundos")
        return valor
    except Exception:
        if not silencioso:
            messagebox.showerror(
                "Tempo inválido",
                "Informe um tempo válido para o braço ficar ligado. Exemplo: 0.5, 1.0, 3.5.\n"
                "Por segurança, use no máximo 8 segundos."
            )
        return 1.0


# ============================================================
# LOG THREAD-SAFE E COMPACTO
# ============================================================
MAX_LOG_LINES = 1800

# Linhas de STATUS continuam atualizando os cartões da tela,
# mas não poluem o log textual continuamente.
STATUS_SILENCIOSO_PREFIXOS = (
    "===== STATUS ",
    "IDENTIDADE=",
    "ALARME_A_ATIVO=",
    "ALARME_B_ATIVO=",
    "ALARME_SERIAL_A_ATIVO=",
    "ALARME_SERIAL_B_ATIVO=",
    "EMERGENCIA_FISICA_A=",
    "EMERGENCIA_FISICA_B=",
    "REJEITO_LIGADO=",
    "BOTAO_EMERGENCIA=",
    "PINO_REJEITO_4=",
    "PINO_VERMELHO_BUZZER_2=",
    "PINO_VERDE_3=",
    "PINO_EMERGENCY_5=",
    "=========================",
    "COMANDO_RECEBIDO_LADO_A: STATUS",
    "COMANDO_RECEBIDO_LADO_B: STATUS",
    "APP_HEARTBEAT_OK",
)

ultimo_log_por_chave = {}
LOG_REPETICAO_INTERVALO = 2.0


def _deve_mostrar_no_log(texto):
    texto_limpo = str(texto or "").strip()
    texto_upper = texto_limpo.upper()

    # Não mostra blocos completos de STATUS no painel textual.
    # As informações continuam sendo processadas e aparecem nos cartões.
    if " RX -> " in texto_upper:
        conteudo = texto_upper.split(" RX -> ", 1)[1].strip()
        if conteudo.startswith(STATUS_SILENCIOSO_PREFIXOS):
            return False

    # Evita repetição da mesma mensagem em sequência.
    chave = texto_limpo
    agora = time.time()
    ultimo = float(ultimo_log_por_chave.get(chave, 0.0) or 0.0)
    if agora - ultimo < LOG_REPETICAO_INTERVALO:
        return False

    ultimo_log_por_chave[chave] = agora
    return True


def atualizar_log(texto, forcar=False):
    texto = str(texto or "").strip()
    if not texto:
        return

    if not forcar and not _deve_mostrar_no_log(texto):
        return

    horario = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    linha = f"[{horario}] {texto}"

    try:
        janela.after(0, lambda l=linha: _atualizar_log_ui(l))
    except Exception:
        pass


def _atualizar_log_ui(texto):
    try:
        log_text.configure(state="normal")
        log_text.insert(tk.END, texto + "\n")

        total_linhas = int(log_text.index("end-1c").split(".")[0])
        if total_linhas > MAX_LOG_LINES:
            remover_ate = total_linhas - MAX_LOG_LINES + 1
            log_text.delete("1.0", f"{remover_ate}.0")

        log_text.see(tk.END)
        log_text.configure(state="disabled")
    except Exception:
        pass


def limpar_log():
    try:
        log_text.configure(state="normal")
        log_text.delete("1.0", tk.END)
        log_text.configure(state="disabled")
    except Exception:
        pass


def atualizar_status(label, texto):
    try:
        janela.after(0, lambda: label.config(text=texto))
    except Exception:
        pass


# ============================================================
# MONITOR DO BOTÃO DE EMERGÊNCIA
# ============================================================
estado_detalhado_por_lado = {
    "LADO A": {"identidade":"LADO_A","firmware":"--","alarme_ativo":False,"alarme_serial_ativo":False,"emergencia_fisica":False,"rejeito_ligado":False,"pino_rejeito":"--","pino_vermelho_buzzer":"--","pino_verde":"--","pino_emergency":"--"},
    "LADO B": {"identidade":"LADO_B","firmware":"--","alarme_ativo":False,"alarme_serial_ativo":False,"emergencia_fisica":False,"rejeito_ligado":False,"pino_rejeito":"--","pino_vermelho_buzzer":"--","pino_verde":"--","pino_emergency":"--"},
}

emergencia_ativa_por_lado = {
    "LADO A": False,
    "LADO B": False,
}


def _label_emergencia_por_lado(nome_lado):
    return emergencia_a_label if nome_lado == "LADO A" else emergencia_b_label if nome_lado == "LADO B" else None

def _detalhes_widgets_por_lado(nome_lado):
    if nome_lado == "LADO A": return detalhes_a_var, firmware_a_var
    if nome_lado == "LADO B": return detalhes_b_var, firmware_b_var
    return None, None

def _bool_text(v): return "SIM" if bool(v) else "NAO"

def _atualizar_detalhes_ui(nome_lado):
    estado = estado_detalhado_por_lado.get(nome_lado, {})
    detalhes_var, firmware_var = _detalhes_widgets_por_lado(nome_lado)
    if detalhes_var is None: return
    detalhes_var.set(
        f"Emergência física: {'ACIONADA' if estado.get('emergencia_fisica') else 'LIBERADA'}\n"
        f"Alarme geral: {_bool_text(estado.get('alarme_ativo'))}\n"
        f"Alarme serial: {_bool_text(estado.get('alarme_serial_ativo'))}\n"
        f"Rejeito ligado: {_bool_text(estado.get('rejeito_ligado'))}\n"
        f"Pino rejeito 4: {estado.get('pino_rejeito','--')}\n"
        f"Pino vermelho/buzzer 2: {estado.get('pino_vermelho_buzzer','--')}\n"
        f"Pino verde 3: {estado.get('pino_verde','--')}\n"
        f"Pino emergência 5: {estado.get('pino_emergency','--')}"
    )
    if firmware_var is not None:
        firmware_var.set(f"Identidade: {estado.get('identidade','--')} | Firmware: {estado.get('firmware','--')}")

def _set_emergencia_ui(nome_lado, ativo, origem=""):
    label=_label_emergencia_por_lado(nome_lado)
    if label is None: return
    if ativo:
        label.config(text=f"{nome_lado}: EMERGÊNCIA ACIONADA", bg="#dc2626", fg="white")
    else:
        label.config(text=f"{nome_lado}: EMERGÊNCIA LIBERADA", bg="#dcfce7", fg="#166534")
    _atualizar_detalhes_ui(nome_lado)

def definir_estado_emergencia(nome_lado, ativo, origem=""):
    nome_lado=str(nome_lado or "").strip().upper()
    if nome_lado not in emergencia_ativa_por_lado: return
    anterior=bool(emergencia_ativa_por_lado.get(nome_lado))
    ativo=bool(ativo)
    emergencia_ativa_por_lado[nome_lado]=ativo
    estado_detalhado_por_lado[nome_lado]["emergencia_fisica"]=ativo
    try: janela.after(0, lambda: _set_emergencia_ui(nome_lado, ativo, origem))
    except Exception: pass
    if ativo and not anterior:
        atualizar_log(f"{nome_lado} -> 🚨 EMERGÊNCIA FÍSICA ACIONADA | origem={origem}", forcar=True)
        try: janela.after(0, janela.bell)
        except Exception: pass
    elif (not ativo) and anterior:
        atualizar_log(f"{nome_lado} -> ✅ EMERGÊNCIA FÍSICA LIBERADA | origem={origem}", forcar=True)

def _parse_sim_nao(v):
    return str(v or '').strip().upper() in {'SIM','S','1','TRUE','ON','ACIONADA','ACIONADO'}

def processar_linha_emergencia(nome_lado, linha):
    nome_lado=str(nome_lado or '').strip().upper()
    texto_original=str(linha or '').strip()
    texto=texto_original.upper()
    if nome_lado not in estado_detalhado_por_lado or not texto: return
    estado=estado_detalhado_por_lado[nome_lado]
    letra='A' if nome_lado=='LADO A' else 'B'
    if texto=='ARDUINO_LADO_A': estado['identidade']='LADO_A'
    elif texto=='ARDUINO_LADO_B': estado['identidade']='LADO_B'
    elif texto.startswith('FIRMWARE='): estado['firmware']=texto_original.split('=',1)[1].strip()
    elif texto in {f'EMERGENCY_{letra}_ON','BOTAO_EMERGENCIA_ACIONADO','SONORO_EMERGENCIA_ON'}:
        estado['alarme_ativo']=True; definir_estado_emergencia(nome_lado,True,texto_original)
    elif texto in {f'EMERGENCY_{letra}_OFF','BOTAO_EMERGENCIA_LIBERADO','SONORO_EMERGENCIA_OFF'}:
        definir_estado_emergencia(nome_lado,False,texto_original)
    elif texto.startswith(f'ALARME_{letra}_ATIVO='): estado['alarme_ativo']=_parse_sim_nao(texto.split('=',1)[1])
    elif texto.startswith(f'ALARME_SERIAL_{letra}_ATIVO='): estado['alarme_serial_ativo']=_parse_sim_nao(texto.split('=',1)[1])
    elif texto.startswith(f'EMERGENCIA_FISICA_{letra}='): definir_estado_emergencia(nome_lado,_parse_sim_nao(texto.split('=',1)[1]),texto_original)
    elif texto.startswith('REJEITO_LIGADO='): estado['rejeito_ligado']=_parse_sim_nao(texto.split('=',1)[1])
    elif texto.startswith('BOTAO_EMERGENCIA='): definir_estado_emergencia(nome_lado,'ACIONADO' in texto and 'LIBERADO' not in texto,texto_original)
    elif texto.startswith('PINO_REJEITO_4='): estado['pino_rejeito']=texto_original.split('=',1)[1].strip()
    elif texto.startswith('PINO_VERMELHO_BUZZER_2='): estado['pino_vermelho_buzzer']=texto_original.split('=',1)[1].strip()
    elif texto.startswith('PINO_VERDE_3='): estado['pino_verde']=texto_original.split('=',1)[1].strip()
    elif texto.startswith('PINO_EMERGENCY_5='):
        estado['pino_emergency']=texto_original.split('=',1)[1].strip()
        if 'LOW' in texto or texto.endswith('=0'): definir_estado_emergencia(nome_lado,True,texto_original)
        elif 'HIGH' in texto or texto.endswith('=1'): definir_estado_emergencia(nome_lado,False,texto_original)
    try: janela.after(0, lambda: _atualizar_detalhes_ui(nome_lado))
    except Exception: pass

# ============================================================
# CONEXÃO SERIAL POR LADO
# ============================================================
class SerialLado:
    HEARTBEAT_INTERVALO_SEGUNDOS = 1.0
    HEARTBEAT_LOG_ERRO_INTERVALO = 10.0

    def __init__(self, nome, status_label):
        self.nome = nome
        self.status_label = status_label
        self.ser = None

        # Uma única trava protege todas as escritas e leituras curtas na porta.
        self.lock = threading.RLock()

        self.parar_leitura = False
        self.thread_rx = None
        self.ultimo_status_enviado = 0.0
        self.intervalo_status_normal = 5.0
        self.intervalo_status_emergencia = 0.60

        # Os firmwares dos lados A e B agora exigem heartbeat serial.
        self.heartbeat_habilitado = self.nome in {"LADO A", "LADO B"}
        self.heartbeat_stop_event = threading.Event()
        self.thread_heartbeat = None
        self.heartbeat_em_execucao = False
        self.ultimo_heartbeat_ok = 0.0
        self.ultimo_erro_heartbeat_log = 0.0
        self.encerrando = False

    def conectado(self):
        with self.lock:
            return self.ser is not None and self.ser.is_open

    def _escrever_direto(self, comando, *, registrar_tx=True):
        """Escreve um comando completo usando a trava compartilhada."""
        comando = str(comando or "").strip().upper()
        if not comando:
            return False

        with self.lock:
            if self.ser is None or not self.ser.is_open:
                return False

            self.ser.write((comando + "\n").encode("utf-8"))
            self.ser.flush()

        if registrar_tx:
            atualizar_log(f"{self.nome} TX -> {comando}")

        return True

    def iniciar_heartbeat(self):
        """Inicia um único heartbeat serial para o Arduino conectado."""
        if not self.heartbeat_habilitado or self.encerrando:
            return

        if not self.conectado():
            return

        if self.thread_heartbeat is not None and self.thread_heartbeat.is_alive():
            return

        self.heartbeat_stop_event.clear()
        self.heartbeat_em_execucao = True

        # O primeiro heartbeat deve chegar imediatamente após a conexão.
        try:
            self._escrever_direto("APP_HEARTBEAT", registrar_tx=False)
        except Exception as exc:
            atualizar_log(f"{self.nome} -> Falha no primeiro APP_HEARTBEAT: {exc}")

        self.thread_heartbeat = threading.Thread(
            target=self._heartbeat_loop,
            name=f"NGRejeitoHeartbeat-{self.nome.replace(' ', '')}",
            daemon=True,
        )
        self.thread_heartbeat.start()
        atualizar_log(f"{self.nome} -> Heartbeat serial iniciado (APP_HEARTBEAT a cada 1s).", forcar=True)

    def _heartbeat_loop(self):
        try:
            while not self.heartbeat_stop_event.wait(self.HEARTBEAT_INTERVALO_SEGUNDOS):
                if self.encerrando:
                    break

                try:
                    if not self.conectado():
                        continue

                    self._escrever_direto("APP_HEARTBEAT", registrar_tx=False)
                except Exception as exc:
                    agora = time.time()
                    if (agora - self.ultimo_erro_heartbeat_log) >= self.HEARTBEAT_LOG_ERRO_INTERVALO:
                        self.ultimo_erro_heartbeat_log = agora
                        atualizar_log(f"{self.nome} -> Falha controlada no heartbeat: {exc}")
        finally:
            self.heartbeat_em_execucao = False

    def parar_heartbeat(self, aguardar=True):
        """Sinaliza a parada e evita heartbeat após APP_OFFLINE."""
        self.heartbeat_stop_event.set()

        thread = self.thread_heartbeat
        if (
            aguardar
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            try:
                thread.join(timeout=1.5)
            except Exception:
                pass

        self.thread_heartbeat = None
        self.heartbeat_em_execucao = False

    def conectar(self, porta, baudrate):
        porta = str(porta).strip().upper()

        if not porta:
            messagebox.showerror("Erro", f"Porta COM do {self.nome} não informada.")
            return

        threading.Thread(
            target=self._conectar_thread,
            args=(porta, baudrate),
            daemon=True
        ).start()

    def _conectar_thread(self, porta, baudrate):
        try:
            atualizar_status(self.status_label, f"{self.nome}: conectando em {porta}...")

            # Encerra de forma segura uma conexão anterior antes de trocar a COM.
            self.desconectar(logar=False)
            self.encerrando = False

            with self.lock:
                self.ser = serial.Serial(
                    porta,
                    baudrate,
                    timeout=0.2,
                    write_timeout=0.5
                )

            time.sleep(2)

            self.parar_leitura = False
            self.thread_rx = threading.Thread(
                target=self._receber_serial,
                name=f"NGRejeitoRX-{self.nome.replace(' ', '')}",
                daemon=True,
            )
            self.thread_rx.start()

            atualizar_status(self.status_label, f"{self.nome}: conectado em {porta} @ {baudrate}")
            atualizar_log(f"{self.nome} -> Conectado em {porta} @ {baudrate}")

            # Mantém a identificação e o STATUS existentes.
            self.enviar("IDENTIFY", mostrar_erro=False)
            self.enviar("STATUS", mostrar_erro=False)

            if self.heartbeat_habilitado:
                self.iniciar_heartbeat()

        except Exception as e:
            erro = str(e)
            self.parar_heartbeat(aguardar=False)
            atualizar_status(self.status_label, f"{self.nome}: erro ao conectar")
            atualizar_log(f"{self.nome} -> ERRO SERIAL: {erro}")

            if "PermissionError" in erro or "Access is denied" in erro or "Acesso negado" in erro:
                atualizar_log(f"{self.nome} -> Porta ocupada. Feche Arduino IDE Monitor Serial, outro ngrejeito.py ou app.py usando essa COM.")
                msg = (
                    f"Não consegui abrir a porta serial do {self.nome}.\n\n"
                    "Motivo provável: a porta COM está ocupada por outro programa.\n\n"
                    "Feche o Monitor Serial do Arduino IDE, o app.py, outro ngrejeito.py ou qualquer programa usando essa COM e tente conectar novamente."
                )
            else:
                msg = erro

            try:
                janela.after(0, lambda: messagebox.showerror(f"Erro Serial - {self.nome}", msg))
            except Exception:
                pass

    def desconectar(self, logar=True):
        """Para heartbeat, envia APP_OFFLINE e fecha a porta com segurança."""
        self.encerrando = True
        self.parar_leitura = True
        self.parar_heartbeat(aguardar=True)

        porta = None
        try:
            with self.lock:
                if self.ser is not None and self.ser.is_open:
                    porta = self.ser.port

                    if self.heartbeat_habilitado:
                        try:
                            self.ser.write(b"APP_OFFLINE\n")
                            self.ser.flush()
                            atualizar_log(f"{self.nome} TX -> APP_OFFLINE", forcar=True)
                        except Exception as exc:
                            atualizar_log(f"{self.nome} -> APP_OFFLINE indisponível: {exc}")

                    self.ser.close()

                self.ser = None

            if logar and porta:
                atualizar_log(f"{self.nome} -> Desconectado de {porta}")
        except Exception as e:
            if logar:
                atualizar_log(f"{self.nome} -> Erro ao desconectar: {e}")
        finally:
            self.encerrando = False

    def _receber_serial(self):
        while not self.parar_leitura:
            try:
                linha = ""
                agora = time.time()
                emergencia_ativa = bool(emergencia_ativa_por_lado.get(self.nome, False))
                intervalo = self.intervalo_status_emergencia if emergencia_ativa else self.intervalo_status_normal

                with self.lock:
                    conectado = self.ser is not None and self.ser.is_open
                    if conectado and (agora - self.ultimo_status_enviado) >= intervalo:
                        self.ser.write(b"STATUS\n")
                        self.ser.flush()
                        self.ultimo_status_enviado = agora

                    if conectado and self.ser.in_waiting:
                        linha = self.ser.readline().decode(errors="ignore").strip()

                if linha:
                    linha_upper = linha.upper()

                    # ACK de heartbeat não deve poluir o painel a cada segundo.
                    if linha_upper == "APP_HEARTBEAT_OK":
                        self.ultimo_heartbeat_ok = time.time()
                    else:
                        atualizar_log(f"{self.nome} RX -> {linha}")

                    if linha_upper == "APP_OFFLINE_OK":
                        atualizar_log(f"{self.nome} -> Arduino confirmou APP_OFFLINE.", forcar=True)
                    elif linha_upper == "APP_PYTHON_OFFLINE":
                        atualizar_log(f"{self.nome} -> Arduino detectou ausência do heartbeat.", forcar=True)
                    elif linha_upper == "ANDON_NORMAL_PROGRAMA_INATIVO":
                        atualizar_log(f"{self.nome} -> ANDON normal: programa Python inativo.")
                    elif linha_upper == "SONORO_EMERGENCIA_BLOQUEADO":
                        atualizar_log(f"{self.nome} -> Sonoro bloqueado porque o programa está inativo.")
                    elif linha_upper == "ALARME_A_ON_IGNORADO_PROGRAMA_INATIVO":
                        atualizar_log(f"{self.nome} -> ALARME_A_ON ignorado: programa inativo.", forcar=True)

                    processar_linha_emergencia(self.nome, linha)

            except Exception as e:
                if not self.parar_leitura:
                    atualizar_log(f"{self.nome} -> ERRO RX: {e}")
                self.heartbeat_stop_event.set()
                break

            # Mantido apenas para a leitura existente; o heartbeat usa Event.wait().
            time.sleep(0.01)

    def enviar(self, comando, mostrar_erro=True):
        comando = str(comando).strip().upper()

        if not comando:
            return False

        if self.encerrando and comando != "APP_OFFLINE":
            return False

        try:
            ok = self._escrever_direto(comando, registrar_tx=True)
            if not ok and mostrar_erro:
                messagebox.showerror("Erro", f"{self.nome} não está conectado.")
            return ok

        except Exception as e:
            atualizar_log(f"{self.nome} -> ERRO TX: {e}")
            if mostrar_erro:
                messagebox.showerror(f"Erro Envio - {self.nome}", str(e))
            return False

    def acionar_rejeito_temporizado(self, tempo_segundos):
        try:
            tempo_segundos = float(tempo_segundos)
        except Exception:
            tempo_segundos = 1.0

        threading.Thread(
            target=self._acionar_rejeito_temporizado_thread,
            args=(tempo_segundos,),
            daemon=True,
        ).start()

    def _acionar_rejeito_temporizado_thread(self, tempo_segundos):
        if tempo_segundos <= 0:
            tempo_segundos = 1.0
        if tempo_segundos > 8.0:
            tempo_segundos = 8.0

        atualizar_log(f"{self.nome} -> REJEITO temporizado iniciado ({tempo_segundos:.2f}s)")
        ok = self.enviar("REJEITO_ON", mostrar_erro=True)
        if not ok:
            atualizar_log(f"{self.nome} -> REJEITO temporizado cancelado: serial desconectada")
            return

        time.sleep(tempo_segundos)
        self.enviar("REJEITO_OFF", mostrar_erro=True)
        atualizar_log(f"{self.nome} -> REJEITO temporizado finalizado")


# ============================================================
# AÇÕES DE CONEXÃO
# ============================================================
def conectar_lado_a():
    baudrate = obter_baudrate()
    if baudrate is None:
        return

    lado_a.conectar(porta_a_var.get(), baudrate)


def conectar_lado_b():
    baudrate = obter_baudrate()
    if baudrate is None:
        return

    lado_b.conectar(porta_b_var.get(), baudrate)


def conectar_todos():
    conectar_lado_a()
    conectar_lado_b()


def desconectar_todos():
    lado_a.desconectar()
    lado_b.desconectar()

    status_a_label.config(text="Lado A: desconectado")
    status_b_label.config(text="Lado B: desconectado")


def atualizar_lista_portas():
    portas = []

    if list_ports is not None:
        try:
            portas = [porta.device for porta in list_ports.comports()]
        except Exception:
            portas = []

    if not portas:
        portas = ["COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9", "COM10"]

    porta_a_combo["values"] = portas
    porta_b_combo["values"] = portas

    atualizar_log("PORTAS -> " + ", ".join(portas))


# ============================================================
# REJEITO TEMPORIZADO PELO PYTHON
# ============================================================
def acionar_rejeito_lado_a_temporizado():
    tempo = obter_tempo_rejeito()
    entrada_comando_a.delete(0, tk.END)
    entrada_comando_a.insert(0, f"REJEITO_ON -> {tempo:.2f}s -> REJEITO_OFF")
    lado_a.acionar_rejeito_temporizado(tempo)


def acionar_rejeito_lado_b_temporizado():
    tempo = obter_tempo_rejeito()
    entrada_comando_b.delete(0, tk.END)
    entrada_comando_b.insert(0, f"REJEITO_ON -> {tempo:.2f}s -> REJEITO_OFF")
    lado_b.acionar_rejeito_temporizado(tempo)


def rejeito_a_on():
    entrada_comando_a.delete(0, tk.END)
    entrada_comando_a.insert(0, "REJEITO_ON")
    enviar_a("REJEITO_ON")


def rejeito_a_off():
    entrada_comando_a.delete(0, tk.END)
    entrada_comando_a.insert(0, "REJEITO_OFF")
    enviar_a("REJEITO_OFF")


def rejeito_b_on():
    entrada_comando_b.delete(0, tk.END)
    entrada_comando_b.insert(0, "REJEITO_ON")
    enviar_b("REJEITO_ON")


def rejeito_b_off():
    entrada_comando_b.delete(0, tk.END)
    entrada_comando_b.insert(0, "REJEITO_OFF")
    enviar_b("REJEITO_OFF")


# ============================================================
# COMANDOS LADO A
# ============================================================
def enviar_a(comando):
    lado_a.enviar(comando)


def teste_esteira_1():
    # Novo padrão: tempo do braço controlado pelo Python.
    # O Arduino recebe REJEITO_ON, espera o tempo configurado aqui, e depois recebe REJEITO_OFF.
    acionar_rejeito_lado_a_temporizado()


def alarme_a_on():
    entrada_comando_a.delete(0, tk.END)
    entrada_comando_a.insert(0, "ALARME_A_ON")
    enviar_a("ALARME_A_ON")


def alarme_a_off():
    entrada_comando_a.delete(0, tk.END)
    entrada_comando_a.insert(0, "ALARME_A_OFF")
    enviar_a("ALARME_A_OFF")


def status_a():
    entrada_comando_a.delete(0, tk.END)
    entrada_comando_a.insert(0, "STATUS")
    enviar_a("STATUS")


def enviar_digitado_a():
    enviar_a(entrada_comando_a.get())


# ============================================================
# COMANDOS LADO B
# ============================================================
def enviar_b(comando):
    lado_b.enviar(comando)


def teste_esteira_2():
    # Novo padrão: tempo do braço controlado pelo Python.
    # O Arduino recebe REJEITO_ON, espera o tempo configurado aqui, e depois recebe REJEITO_OFF.
    acionar_rejeito_lado_b_temporizado()


def alarme_b_on():
    entrada_comando_b.delete(0, tk.END)
    entrada_comando_b.insert(0, "ALARME_B_ON")
    enviar_b("ALARME_B_ON")


def alarme_b_off():
    entrada_comando_b.delete(0, tk.END)
    entrada_comando_b.insert(0, "ALARME_B_OFF")
    enviar_b("ALARME_B_OFF")


def status_b():
    entrada_comando_b.delete(0, tk.END)
    entrada_comando_b.insert(0, "STATUS")
    enviar_b("STATUS")


def enviar_digitado_b():
    enviar_b(entrada_comando_b.get())


# ============================================================
# FECHAR
# ============================================================
def fechar():
    lado_a.desconectar(logar=False)
    lado_b.desconectar(logar=False)
    janela.destroy()


# ============================================================
# INTERFACE RESPONSIVA
# ============================================================
config_inicial = carregar_config()

janela = tk.Tk()
janela.title("LineVision - Monitor Serial Arduino Lado A e Lado B")
janela.geometry("1280x820")
janela.minsize(920, 620)
janela.protocol("WM_DELETE_WINDOW", fechar)

try:
    janela.state("zoomed")
except Exception:
    pass

# Grade principal:
# linha 0 = cabeçalho/configuração compacta
# linha 1 = painel superior redimensionável
# linha 2 = log, ocupando todo o espaço restante
janela.grid_rowconfigure(0, weight=0)
janela.grid_rowconfigure(1, weight=0)
janela.grid_rowconfigure(2, weight=1)
janela.grid_columnconfigure(0, weight=1)

fonte_titulo = ("Arial", 14, "bold")
fonte_subtitulo = ("Arial", 10, "bold")
fonte_padrao = ("Arial", 9)
fonte_botao = ("Arial", 9, "bold")
fonte_log = ("Consolas", 9)

porta_a_var = tk.StringVar(value=config_inicial.get("lado_a_porta", "COM5"))
porta_b_var = tk.StringVar(value=config_inicial.get("lado_b_porta", "COM3"))
baudrate_var = tk.StringVar(value=str(config_inicial.get("baudrate", 115200)))
tempo_rejeito_var = tk.StringVar(value=str(config_inicial.get("tempo_rejeito_segundos", 1.0)))
auto_conectar_var = tk.BooleanVar(value=bool(config_inicial.get("auto_conectar", False)))

detalhes_a_var = tk.StringVar(value="Aguardando STATUS do Arduino A...")
detalhes_b_var = tk.StringVar(value="Aguardando STATUS do Arduino B...")
firmware_a_var = tk.StringVar(value="Identidade: -- | Firmware: --")
firmware_b_var = tk.StringVar(value="Identidade: -- | Firmware: --")

# ------------------------------------------------------------
# CABEÇALHO COMPACTO
# ------------------------------------------------------------
header_frame = tk.Frame(janela)
header_frame.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 2))
header_frame.grid_columnconfigure(0, weight=1)

tk.Label(
    header_frame,
    text="Comunicação Serial — Rejeito e ANDON",
    font=fonte_titulo,
).grid(row=0, column=0, sticky="w")

tk.Label(
    header_frame,
    text="Monitor dos Arduinos Lado A e Lado B",
    font=fonte_padrao,
    fg="#475569",
).grid(row=1, column=0, sticky="w")

config_frame = tk.LabelFrame(
    header_frame,
    text="Configuração",
    font=fonte_subtitulo,
    padx=6,
    pady=5,
)
config_frame.grid(row=2, column=0, sticky="ew", pady=(4, 0))

for col in range(14):
    config_frame.grid_columnconfigure(col, weight=0)
config_frame.grid_columnconfigure(13, weight=1)

tk.Label(config_frame, text="Lado A:", font=fonte_padrao).grid(row=0, column=0, padx=(2, 3))
porta_a_combo = ttk.Combobox(config_frame, textvariable=porta_a_var, width=9, state="readonly")
porta_a_combo.grid(row=0, column=1, padx=(0, 8))

tk.Label(config_frame, text="Lado B:", font=fonte_padrao).grid(row=0, column=2, padx=(2, 3))
porta_b_combo = ttk.Combobox(config_frame, textvariable=porta_b_var, width=9, state="readonly")
porta_b_combo.grid(row=0, column=3, padx=(0, 8))

tk.Label(config_frame, text="Baud:", font=fonte_padrao).grid(row=0, column=4, padx=(2, 3))
baudrate_combo = ttk.Combobox(
    config_frame,
    textvariable=baudrate_var,
    width=9,
    values=["9600", "57600", "115200", "230400"],
    state="readonly",
)
baudrate_combo.grid(row=0, column=5, padx=(0, 8))

tk.Label(config_frame, text="Braço (s):", font=fonte_padrao).grid(row=0, column=6, padx=(2, 3))
tempo_rejeito_spin = ttk.Spinbox(
    config_frame,
    textvariable=tempo_rejeito_var,
    from_=0.1,
    to=8.0,
    increment=0.1,
    width=7,
)
tempo_rejeito_spin.grid(row=0, column=7, padx=(0, 8))

tk.Checkbutton(
    config_frame,
    text="Auto conectar",
    variable=auto_conectar_var,
    font=fonte_padrao,
).grid(row=0, column=8, padx=4)

tk.Button(
    config_frame,
    text="Atualizar",
    command=atualizar_lista_portas,
    width=10,
).grid(row=0, column=9, padx=3)

tk.Button(
    config_frame,
    text="Salvar",
    command=salvar_config,
    width=10,
).grid(row=0, column=10, padx=3)

tk.Button(
    config_frame,
    text="Conectar",
    command=conectar_todos,
    width=11,
    bg="#16a34a",
    fg="white",
).grid(row=0, column=11, padx=3)

tk.Button(
    config_frame,
    text="Desconectar",
    command=desconectar_todos,
    width=11,
).grid(row=0, column=12, padx=3)

# ------------------------------------------------------------
# PAINEL SUPERIOR COMPACTO
# ------------------------------------------------------------
top_frame = tk.Frame(janela)
top_frame.grid(row=1, column=0, sticky="ew", padx=8, pady=3)
top_frame.grid_columnconfigure(0, weight=1)
top_frame.grid_columnconfigure(1, weight=1)

def criar_painel_lado(parent, coluna, nome_lado, lado_letra):
    container = tk.LabelFrame(
        parent,
        text=f"{nome_lado}",
        font=fonte_subtitulo,
        padx=6,
        pady=5,
    )
    container.grid(row=0, column=coluna, sticky="nsew", padx=(0, 4) if coluna == 0 else (4, 0))
    container.grid_columnconfigure(0, weight=1)

    status_label = tk.Label(
        container,
        text=f"{nome_lado}: aguardando conexão",
        font=fonte_padrao,
        anchor="w",
    )
    status_label.grid(row=0, column=0, sticky="ew", pady=(0, 3))

    emergencia_label = tk.Label(
        container,
        text=f"{nome_lado}: EMERGÊNCIA LIBERADA",
        font=("Arial", 10, "bold"),
        bg="#dcfce7",
        fg="#166534",
        anchor="center",
        pady=5,
    )
    emergencia_label.grid(row=1, column=0, sticky="ew", pady=(0, 4))

    firmware_var = firmware_a_var if lado_letra == "A" else firmware_b_var
    detalhes_var = detalhes_a_var if lado_letra == "A" else detalhes_b_var

    tk.Label(
        container,
        textvariable=firmware_var,
        font=("Arial", 8, "bold"),
        anchor="w",
    ).grid(row=2, column=0, sticky="ew")

    detalhes_label = tk.Label(
        container,
        textvariable=detalhes_var,
        justify="left",
        anchor="nw",
        font=("Consolas", 8),
    )
    detalhes_label.grid(row=3, column=0, sticky="ew", pady=(2, 4))

    comandos = tk.Frame(container)
    comandos.grid(row=4, column=0, sticky="ew")
    for c in range(4):
        comandos.grid_columnconfigure(c, weight=1)

    entrada = tk.Entry(comandos, font=("Arial", 9))
    entrada.grid(row=0, column=0, columnspan=4, sticky="ew", padx=2, pady=(0, 3))

    return container, status_label, emergencia_label, comandos, entrada


frame_a, status_a_label, emergencia_a_label, comandos_a, entrada_comando_a = criar_painel_lado(
    top_frame, 0, "LADO A — Esteira 1", "A"
)
frame_b, status_b_label, emergencia_b_label, comandos_b, entrada_comando_b = criar_painel_lado(
    top_frame, 1, "LADO B — Esteira 2", "B"
)

lado_a = SerialLado("LADO A", status_a_label)
lado_b = SerialLado("LADO B", status_b_label)

entrada_comando_a.bind("<Return>", lambda event: enviar_digitado_a())
entrada_comando_b.bind("<Return>", lambda event: enviar_digitado_b())

# Botões A
tk.Button(comandos_a, text="Enviar", command=enviar_digitado_a).grid(row=1, column=0, sticky="ew", padx=2, pady=2)
tk.Button(comandos_a, text="Rejeito tempo", command=teste_esteira_1, bg="#16a34a", fg="white").grid(row=1, column=1, sticky="ew", padx=2, pady=2)
tk.Button(comandos_a, text="Alarme ON", command=alarme_a_on, bg="#dc2626", fg="white").grid(row=1, column=2, sticky="ew", padx=2, pady=2)
tk.Button(comandos_a, text="Alarme OFF", command=alarme_a_off, bg="#2563eb", fg="white").grid(row=1, column=3, sticky="ew", padx=2, pady=2)

tk.Button(comandos_a, text="STATUS", command=status_a).grid(row=2, column=0, sticky="ew", padx=2, pady=2)
tk.Button(comandos_a, text="Conectar A", command=conectar_lado_a).grid(row=2, column=1, sticky="ew", padx=2, pady=2)
tk.Button(comandos_a, text="Rejeito ON", command=rejeito_a_on, bg="#f59e0b", fg="white").grid(row=2, column=2, sticky="ew", padx=2, pady=2)
tk.Button(comandos_a, text="Rejeito OFF", command=rejeito_a_off, bg="#64748b", fg="white").grid(row=2, column=3, sticky="ew", padx=2, pady=2)

# Botões B
tk.Button(comandos_b, text="Enviar", command=enviar_digitado_b).grid(row=1, column=0, sticky="ew", padx=2, pady=2)
tk.Button(comandos_b, text="Rejeito tempo", command=teste_esteira_2, bg="#16a34a", fg="white").grid(row=1, column=1, sticky="ew", padx=2, pady=2)
tk.Button(comandos_b, text="Alarme ON", command=alarme_b_on, bg="#dc2626", fg="white").grid(row=1, column=2, sticky="ew", padx=2, pady=2)
tk.Button(comandos_b, text="Alarme OFF", command=alarme_b_off, bg="#2563eb", fg="white").grid(row=1, column=3, sticky="ew", padx=2, pady=2)

tk.Button(comandos_b, text="STATUS", command=status_b).grid(row=2, column=0, sticky="ew", padx=2, pady=2)
tk.Button(comandos_b, text="Conectar B", command=conectar_lado_b).grid(row=2, column=1, sticky="ew", padx=2, pady=2)
tk.Button(comandos_b, text="Rejeito ON", command=rejeito_b_on, bg="#f59e0b", fg="white").grid(row=2, column=2, sticky="ew", padx=2, pady=2)
tk.Button(comandos_b, text="Rejeito OFF", command=rejeito_b_off, bg="#64748b", fg="white").grid(row=2, column=3, sticky="ew", padx=2, pady=2)

# ------------------------------------------------------------
# LOG — ÁREA PRINCIPAL
# ------------------------------------------------------------
log_frame = tk.LabelFrame(
    janela,
    text="Log Serial — somente eventos e mudanças importantes",
    font=fonte_subtitulo,
    padx=5,
    pady=5,
)
log_frame.grid(row=2, column=0, sticky="nsew", padx=8, pady=(2, 8))
log_frame.grid_rowconfigure(1, weight=1)
log_frame.grid_columnconfigure(0, weight=1)

log_toolbar = tk.Frame(log_frame)
log_toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
log_toolbar.grid_columnconfigure(0, weight=1)

tk.Label(
    log_toolbar,
    text="Os blocos repetitivos de STATUS atualizam os cartões acima, mas não aparecem aqui.",
    font=("Arial", 8),
    fg="#475569",
    anchor="w",
).grid(row=0, column=0, sticky="ew")

tk.Button(
    log_toolbar,
    text="Limpar log",
    command=limpar_log,
    width=12,
).grid(row=0, column=1, padx=(6, 0))

log_text = tk.Text(
    log_frame,
    font=fonte_log,
    wrap="none",
    state="disabled",
    undo=False,
)
log_text.grid(row=1, column=0, sticky="nsew")

scroll_y = ttk.Scrollbar(log_frame, orient="vertical", command=log_text.yview)
scroll_y.grid(row=1, column=1, sticky="ns")

scroll_x = ttk.Scrollbar(log_frame, orient="horizontal", command=log_text.xview)
scroll_x.grid(row=2, column=0, sticky="ew")

log_text.configure(
    yscrollcommand=scroll_y.set,
    xscrollcommand=scroll_x.set,
)

# Carrega lista de portas e configuração
atualizar_lista_portas()

atualizar_log(
    f"CONFIG CARREGADA -> Lado A: {porta_a_var.get()} | "
    f"Lado B: {porta_b_var.get()} | Baudrate: {baudrate_var.get()} | "
    f"Tempo rejeito: {tempo_rejeito_var.get()}s | "
    f"Auto conectar: {'SIM' if auto_conectar_var.get() else 'NAO'}",
    forcar=True,
)

if auto_conectar_var.get():
    atualizar_log(
        "AUTO CONECTAR -> Ativado. Tentando conectar Lado A e Lado B...",
        forcar=True,
    )
    janela.after(500, conectar_todos)
else:
    atualizar_log(
        "AUTO CONECTAR -> Desativado. Selecione as portas e clique em Conectar.",
        forcar=True,
    )

janela.mainloop()

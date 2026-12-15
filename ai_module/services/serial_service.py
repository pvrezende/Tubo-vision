from ._common import *


class SerialServiceMixin:


    # ============================================================
    # HEARTBEAT SERIAL DO EXECUTÁVEL PYTHON -> ARDUINO
    # ============================================================
    def _ensure_serial_heartbeat_state(self) -> None:
        """Inicializa os estados do heartbeat serial sem depender da ordem dos mixins."""
        if not hasattr(self, "serial_heartbeat_stop_events"):
            self.serial_heartbeat_stop_events = {"A": threading.Event(), "B": threading.Event()}
        if not hasattr(self, "serial_heartbeat_threads"):
            self.serial_heartbeat_threads = {"A": None, "B": None}
        if not hasattr(self, "serial_heartbeat_running_by_side"):
            self.serial_heartbeat_running_by_side = {"A": False, "B": False}
        if not hasattr(self, "serial_heartbeat_interval_sec"):
            self.serial_heartbeat_interval_sec = 1.0
        if not hasattr(self, "serial_heartbeat_enabled_by_side"):
            # O firmware com heartbeat recebido nesta atualização é o Lado A.
            # O Lado B permanece intacto até receber firmware equivalente.
            self.serial_heartbeat_enabled_by_side = {"A": True, "B": True}
        if not hasattr(self, "serial_heartbeat_last_ok_ts_by_side"):
            self.serial_heartbeat_last_ok_ts_by_side = {"A": 0.0, "B": 0.0}
        if not hasattr(self, "serial_heartbeat_last_error_log_ts_by_side"):
            self.serial_heartbeat_last_error_log_ts_by_side = {"A": 0.0, "B": 0.0}
        if not hasattr(self, "_application_closing"):
            self._application_closing = False

    def _serial_command_allowed_while_closing(self, command: str) -> bool:
        return str(command or "").strip().upper() == "APP_OFFLINE"

    def _write_serial_locked(
        self,
        side: str,
        command: str,
        *,
        flush: bool = True,
        allow_while_closing: bool = False,
    ) -> tuple[bool, str]:
        """Único ponto de escrita na serial já conectada.

        Usa o RLock existente para impedir mistura entre heartbeat, rejeito,
        STATUS, IDENTIFY, ANDON e encerramento.
        """
        self._ensure_serial_heartbeat_state()
        side = self._normalize_reject_side(side)
        command = str(command or "").strip().upper()
        if not command:
            return False, "comando vazio"
        if bool(getattr(self, "_application_closing", False)) and not allow_while_closing:
            return False, "aplicação encerrando"

        try:
            with self.reject_serial_lock:
                ser_obj = getattr(self, "reject_serials", {}).get(side)
                if ser_obj is None or not getattr(ser_obj, "is_open", False):
                    return False, f"Lado {side}: serial fechada"
                ser_obj.write((command + "\n").encode("utf-8"))
                if flush:
                    ser_obj.flush()
            return True, "enviado"
        except Exception as exc:
            err = str(exc)
            try:
                self.reject_serial_last_error_by_side[side] = err
                self.reject_serial_last_error = err
                self.reject_serial_connected_by_side[side] = False
            except Exception:
                pass
            return False, err

    def _serial_heartbeat_loop(self, side: str) -> None:
        """Mantém APP_HEARTBEAT em thread daemon, sem tocar em Tkinter/câmera."""
        self._ensure_serial_heartbeat_state()
        side = self._normalize_reject_side(side)
        stop_event = self.serial_heartbeat_stop_events[side]
        self.serial_heartbeat_running_by_side[side] = True
        try:
            while not stop_event.is_set():
                if bool(getattr(self, "_application_closing", False)):
                    break

                ok, msg = self._write_serial_locked(side, "APP_HEARTBEAT")
                if not ok and msg not in {"aplicação encerrando", f"Lado {side}: serial fechada"}:
                    now = time.time()
                    last = float(self.serial_heartbeat_last_error_log_ts_by_side.get(side, 0.0) or 0.0)
                    if now - last >= 10.0:
                        self.serial_heartbeat_last_error_log_ts_by_side[side] = now
                        try:
                            self._append_reject_log(
                                f"Heartbeat serial Lado {side} temporariamente indisponível: {msg}",
                                level="warning",
                            )
                        except Exception:
                            pass

                interval = max(0.25, float(getattr(self, "serial_heartbeat_interval_sec", 1.0) or 1.0))
                if stop_event.wait(interval):
                    break
        finally:
            self.serial_heartbeat_running_by_side[side] = False

    def start_serial_heartbeat(self, side: str = "A") -> bool:
        """Inicia um único heartbeat após a COM estar aberta.

        O primeiro APP_HEARTBEAT é enviado imediatamente pela própria thread.
        """
        self._ensure_serial_heartbeat_state()
        side = self._normalize_reject_side(side)
        if not bool(self.serial_heartbeat_enabled_by_side.get(side, False)):
            return False
        if bool(getattr(self, "_application_closing", False)):
            return False

        try:
            ser_obj = getattr(self, "reject_serials", {}).get(side)
            if ser_obj is None or not getattr(ser_obj, "is_open", False):
                return False
        except Exception:
            return False

        current = self.serial_heartbeat_threads.get(side)
        if current is not None and current.is_alive():
            return True

        stop_event = self.serial_heartbeat_stop_events[side]
        stop_event.clear()
        thread = threading.Thread(
            target=self._serial_heartbeat_loop,
            args=(side,),
            name=f"TuboVisionSerialHeartbeat{side}",
            daemon=True,
        )
        self.serial_heartbeat_threads[side] = thread
        thread.start()
        try:
            self._append_reject_log(
                f"Heartbeat serial Lado {side} iniciado (APP_HEARTBEAT a cada {self.serial_heartbeat_interval_sec:.1f}s).",
                level="debug",
            )
        except Exception:
            pass
        return True

    def stop_serial_heartbeat(self, side: str | None = None, timeout: float = 1.5) -> None:
        """Para heartbeat(s) sem bloquear indefinidamente o fechamento."""
        self._ensure_serial_heartbeat_state()
        sides = ("A", "B") if side is None else (self._normalize_reject_side(side),)
        current_thread = threading.current_thread()
        for item_side in sides:
            event = self.serial_heartbeat_stop_events[item_side]
            event.set()
        for item_side in sides:
            thread = self.serial_heartbeat_threads.get(item_side)
            if thread is not None and thread.is_alive() and thread is not current_thread:
                try:
                    thread.join(timeout=max(0.0, float(timeout)))
                except Exception:
                    pass
            self.serial_heartbeat_threads[item_side] = None
            self.serial_heartbeat_running_by_side[item_side] = False

    def send_app_offline_and_stop_serial(self, side: str = "A") -> bool:
        """Para heartbeat, envia APP_OFFLINE de forma síncrona e fecha a COM.

        Esta rotina é destinada ao shutdown central. Nenhum heartbeat poderá ser
        enviado depois do APP_OFFLINE porque o Event é sinalizado e a thread é
        aguardada antes da escrita final.
        """
        self._ensure_serial_heartbeat_state()
        side = self._normalize_reject_side(side)
        self.stop_serial_heartbeat(side=side, timeout=1.2)

        sent = False
        try:
            ser_obj = getattr(self, "reject_serials", {}).get(side)
            if ser_obj is not None and getattr(ser_obj, "is_open", False):
                sent, msg = self._write_serial_locked(
                    side,
                    "APP_OFFLINE",
                    allow_while_closing=True,
                )
                if sent:
                    try:
                        self._append_reject_log("APP_OFFLINE enviado ao Arduino Lado A.", force=True)
                    except Exception:
                        pass
                else:
                    try:
                        self._append_reject_log(f"APP_OFFLINE não enviado ao Lado {side}: {msg}", level="debug")
                    except Exception:
                        pass
        except Exception:
            sent = False
        finally:
            self._close_reject_serial_safely(side=side, stop_heartbeat=False)
        return sent

    def _load_ngrejeito_serial_config(self) -> dict:
        """Carrega COM/baudrate salvos pelo ngrejeito.py, quando existir.

        O ngrejeito.py foi o teste validado com os dois Arduinos.
        Por isso o app.py usa o mesmo arquivo de configuração quando ele está disponível.
        """
        defaults = {"lado_a_porta": "COM5", "lado_b_porta": "COM3", "baudrate": 115200}
        candidates = []
        try:
            root_dir = getattr(self.cfg, "root_dir", None)
            if root_dir is not None:
                candidates.append(root_dir / "ngrejeito_config.json")
                candidates.append(root_dir / "ai_module" / "ngrejeito_config.json")
                candidates.append(root_dir / "configs" / "ngrejeito_config.json")
        except Exception:
            pass
        try:
            here = os.path.dirname(os.path.abspath(__file__))
            candidates.append(Path(here) / "ngrejeito_config.json")
        except Exception:
            pass

        for path in candidates:
            try:
                if path and path.exists():
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        cfg = defaults.copy()
                        cfg.update(data)
                        cfg["lado_a_porta"] = str(cfg.get("lado_a_porta", "COM5") or "COM5").strip().upper()
                        cfg["lado_b_porta"] = str(cfg.get("lado_b_porta", "COM3") or "COM3").strip().upper()
                        cfg["baudrate"] = int(cfg.get("baudrate", 115200) or 115200)
                        return cfg
            except Exception:
                pass
        return defaults


    def _toggle_reject_hand_shortcut(self):
        """Liga/desliga o acionamento físico do braço NG direto pela tela principal."""
        if not self._require_admin():
            return
        try:
            self.reject_hand_enabled_var.set(not self._is_reject_hand_enabled())
        except Exception:
            return
        self._toggle_reject_hand_enabled()
        self._refresh_main_shortcut_labels()


    def _save_reject_delay_from_ui(self):
        """Compatibilidade do front novo: salva o tempo do braço NG."""
        return self._apply_reject_delay_from_ui()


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

        delay = max(0.0, min(60.0, delay))
        self.reject_delay_seconds = delay

        try:
            if hasattr(self, "reject_delay_var"):
                self.reject_delay_var.set(round(delay, 1))
        except Exception:
            pass

        try:
            if hasattr(self, "reject_delay_status_var"):
                self.reject_delay_status_var.set(
                    f"Atraso atual: {delay:.1f}s | Braço ligado: {self._get_reject_activation_seconds():.1f}s"
                )
        except Exception:
            pass

        return delay


    def _apply_reject_delay_from_ui(self):
        """Salva pela interface o atraso pós-NG e o tempo real do braço ligado."""
        delay = self._get_reject_delay_seconds()
        activation = self._get_reject_activation_seconds()

        self._set_line_model_operational_settings({
            "reject_delay_seconds": float(delay),
            "reject_activation_seconds": float(activation),
        })
        self._save_inspection_settings()

        msg = f"Atraso: {delay:.1f}s | Braço ligado: {activation:.1f}s | {self._get_line_storage_key()} | modelo {self._get_active_model_storage_key()}"
        self.reject_delay_status_var.set(msg)
        self.status_var.set(f"Tempos do rejeito salvos: {msg}")
        self._append_reject_log(f"Tempos do rejeito salvos pela tela: {msg}")


    def _get_reject_activation_seconds(self) -> float:
        """Tempo em que o braço fica ligado após REJEITO_ON.

        Este tempo é controlado pelo app.py/ngrejeito.py. O Arduino apenas
        executa REJEITO_ON e REJEITO_OFF, mantendo uma segurança interna de
        desligamento caso o OFF não chegue.
        """
        try:
            if hasattr(self, "reject_activation_var"):
                value = float(self.reject_activation_var.get())
            else:
                value = float(getattr(self, "reject_activation_seconds", 0.5) or 0.5)
        except Exception:
            value = 0.5

        value = max(0.1, min(8.0, value))
        self.reject_activation_seconds = value

        try:
            if hasattr(self, "reject_activation_var"):
                self.reject_activation_var.set(round(value, 1))
        except Exception:
            pass

        return value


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


    def _normalize_reject_side(self, side: str | None = None) -> str:
        """Normaliza o lado do Arduino: A ou B."""
        value = str(side or "").strip().upper()
        if value in {"A", "LADO A", "1", "ESTEIRA 1", "ESTEIRA_1"}:
            return "A"
        if value in {"B", "LADO B", "2", "ESTEIRA 2", "ESTEIRA_2"}:
            return "B"
        return self._get_active_reject_side()


    def _get_active_reject_side(self) -> str:
        """Define qual Arduino esta janela deve usar sem depender da configuração salva.

        Regra de produção:
        - Linha 1 / Esteira 1 = Lado A;
        - Linha 2 / Esteira 2 = Lado B.

        A configuração salva em inspection_settings.json pode guardar o último lado usado,
        mas ela não pode mandar a Linha 2 conectar no Lado A. Por isso a instância da
        janela sempre prevalece sobre o valor salvo.
        """
        candidates = []
        try:
            candidates.append(str(getattr(self.cfg.instance, "name", "") or ""))
        except Exception:
            pass
        try:
            candidates.append(str(getattr(self.cfg.instance, "id", "") or ""))
        except Exception:
            pass
        try:
            label_var = getattr(self, "line_label_var", None)
            if label_var is not None:
                candidates.append(str(label_var.get() or ""))
        except Exception:
            pass

        merged = " ".join(candidates).lower()

        if "esteira 2" in merged or "linha 2" in merged or "lado b" in merged or "side b" in merged:
            return "B"
        if "esteira 1" in merged or "linha 1" in merged or "lado a" in merged or "side a" in merged:
            return "A"

        try:
            line_number = int(self._get_current_line_number())
            if line_number >= 2:
                return "B"
        except Exception:
            pass

        try:
            configured = str(getattr(self, "reject_active_side", "AUTO") or "AUTO").strip().upper()
            if configured in {"A", "B"}:
                return configured
        except Exception:
            pass

        return "A"


    def _get_reject_port_for_side(self, side: str | None = None) -> str:
        side = self._normalize_reject_side(side)
        port = self.reject_serial_port_a if side == "A" else self.reject_serial_port_b
        return str(port or ("COM5" if side == "A" else "COM3")).strip().upper()


    def _get_reject_command_for_side(self, side: str | None = None) -> str:
        side = self._normalize_reject_side(side)
        return "ESTEIRA_1_NG" if side == "A" else "ESTEIRA_2_NG"


    def _get_andon_on_command_for_side(self, side: str | None = None) -> str:
        side = self._normalize_reject_side(side)
        return "ALARME_A_ON" if side == "A" else "ALARME_B_ON"


    def _get_andon_off_command_for_side(self, side: str | None = None) -> str:
        side = self._normalize_reject_side(side)
        return "ALARME_A_OFF" if side == "A" else "ALARME_B_OFF"


    def _format_reject_serial_status(self) -> str:
        try:
            active = self._get_active_reject_side()
        except Exception:
            active = "A"

        side_label = "Lado A" if active == "A" else "Lado B"
        line_label = "Linha 1" if active == "A" else "Linha 2"
        try:
            connected = bool(getattr(self, "reject_serial_connected_by_side", {}).get(active, False))
            status = "online" if connected else "offline"
        except Exception:
            status = "offline"

        port = self._get_reject_port_for_side(active)
        baud = getattr(self, "reject_serial_baudrate", 115200)
        return f"{line_label} / {side_label}: {port} @ {baud} ({status})"


    def _update_reject_serial_status_var(self) -> None:
        try:
            if hasattr(self, "reject_serial_status_var"):
                self.reject_serial_status_var.set(self._format_reject_serial_status())
        except Exception:
            pass


    def _get_available_serial_ports(self) -> list[str]:
        """Lista portas disponíveis, mantendo COM4/COM5 como opções padrão."""
        ports = []
        try:
            if serial is not None:
                import serial.tools.list_ports
                ports = [str(p.device).upper() for p in serial.tools.list_ports.comports()]
        except Exception:
            ports = []

        for fallback in ("COM5", "COM3", "COM4", "COM1", "COM2", "COM6", "COM7", "COM8", "COM9", "COM10"):
            if fallback not in ports:
                ports.append(fallback)
        return ports


    def _refresh_reject_serial_port_combos(self) -> None:
        ports = self._get_available_serial_ports()
        for attr in ("reject_port_a_combo", "reject_port_b_combo"):
            combo = getattr(self, attr, None)
            if combo is not None:
                try:
                    combo.configure(values=ports)
                except Exception:
                    pass
        try:
            self._append_reject_log(f"Portas seriais atualizadas: {', '.join(ports)}")
        except Exception:
            pass


    def _save_reject_serial_settings_from_ui(self) -> None:
        """Salva COM A, COM B, baudrate e lado ativo em configs/inspection_settings.json."""
        port_a = str(self.reject_serial_port_a_var.get() or "COM5").strip().upper().replace(" ", "")
        port_b = str(self.reject_serial_port_b_var.get() or "COM3").strip().upper().replace(" ", "")
        active_side = str(self.reject_active_side_var.get() or "AUTO").strip().upper()
        if active_side not in {"AUTO", "A", "B"}:
            active_side = "AUTO"

        try:
            baudrate = int(float(self.reject_serial_baudrate_var.get()))
        except Exception:
            messagebox.showerror(
                "Configuração serial",
                "Baudrate inválido. Use 115200.",
                parent=self.root,
            )
            return
        if baudrate <= 0:
            baudrate = 115200

        self.reject_serial_port_a = port_a or "COM5"
        self.reject_serial_port_b = port_b or "COM3"
        self.reject_serial_baudrate = int(baudrate)
        self.reject_active_side = active_side
        self.reject_auto_connect_on_startup = bool(self.reject_auto_connect_var.get())

        try:
            self.reject_serial_port = self._get_reject_port_for_side(self._get_active_reject_side())
            self.reject_serial_command = self._get_reject_command_for_side(self._get_active_reject_side())
        except Exception:
            pass

        try:
            settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
            settings["reject_serial_port_a"] = self.reject_serial_port_a
            settings["reject_serial_port_b"] = self.reject_serial_port_b
            settings["reject_serial_baudrate"] = int(self.reject_serial_baudrate)
            settings["reject_active_side"] = self.reject_active_side
            settings["reject_auto_connect_on_startup"] = bool(self.reject_auto_connect_on_startup)
            self.inspection_settings = settings
            self._save_inspection_settings()
        except Exception:
            return

        self._update_reject_serial_status_var()
        active = self._get_active_reject_side()
        active_label = "Lado A" if active == "A" else "Lado B"
        active_port = self._get_reject_port_for_side(active)
        self._append_reject_log(
            f"Config serial salva para {active_label}: {active_port} @ {self.reject_serial_baudrate}"
        )
        try:
            self.status_var.set(f"Configuração serial salva para {active_label}.")
        except Exception:
            pass


    def _connect_reject_serial_async(self, side: str | None = None):
        """Abre somente a serial pertencente à linha desta janela.

        Regra industrial obrigatória:
        - Linha 1 abre apenas o Arduino A;
        - Linha 2 abre apenas o Arduino B;
        - side=None nunca significa abrir os dois lados.
        """
        if not getattr(self, "reject_serial_enabled", True):
            return

        active_side = self._get_active_reject_side()
        requested_side = self._normalize_reject_side(side) if side is not None else active_side
        if requested_side != active_side:
            self._append_reject_log(
                f"Conexão recusada: Linha ativa usa Lado {active_side}, tentativa recebida para Lado {requested_side}.",
                level="warning",
                force=True,
            )
            return
        sides = [active_side]

        def worker():
            results = []
            for item_side in sides:
                ok, msg = self._ensure_reject_serial(side=item_side, force=True)
                results.append((item_side, ok, msg))

            def update_status():
                for item_side, ok, msg in results:
                    if ok:
                        self._append_reject_log(f"Serial Lado {item_side} conectada: {msg}")
                    else:
                        self._append_reject_log(f"Serial Lado {item_side} aguardando conexão: {msg}")
                self._update_reject_serial_status_var()

            try:
                self.root.after(0, update_status)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()


    def _connect_reject_serial_a_async(self):
        self._connect_reject_serial_async(side="A")


    def _connect_reject_serial_b_async(self):
        self._connect_reject_serial_async(side="B")


    def _connect_all_reject_serials_async(self):
        # Compatibilidade de UI: por segurança conecta somente o lado desta janela.
        self._connect_reject_serial_async(side=self._get_active_reject_side())


    def _disconnect_reject_serial_side_from_ui(self, side: str | None = None) -> None:
        side = self._normalize_reject_side(side)
        self._close_reject_serial_safely(side=side)
        label = "Lado A" if side == "A" else "Lado B"
        self._append_reject_log(f"Serial do {label} desconectada pelo operador.")
        self._update_reject_serial_status_var()


    def _disconnect_reject_serials_from_ui(self) -> None:
        self._close_reject_serial_safely(side=None)
        self._append_reject_log("Seriais dos Arduinos desconectadas pelo operador.")
        self._update_reject_serial_status_var()


    def _append_reject_log(self, message: str, *, level: str = "info", force: bool = False):
        """Registra status da mão de rejeito sem travar a interface.

        Modo produção:
        - não usa print direto, porque console intenso pode congelar a UI;
        - suprime STATUS/linhas repetitivas do Arduino;
        - mantém logs importantes de ON/OFF, emergência e falhas.
        """
        try:
            msg = str(message or "").strip()
            if not msg:
                return

            upper = msg.upper()
            noisy = (
                "===== STATUS" in upper
                or "COMANDO_RECEBIDO" in upper and "STATUS" in upper
                or "ALARME_" in upper and "_ATIVO=NAO" in upper
                or "REJEITO_LIGADO=" in upper
                or "BOTAO_EMERGENCIA=LIBERADO" in upper
                or "PINO_REJEITO_" in upper
                or "PINO_VERMELHO_BUZZER" in upper
                or "PINO_VERDE_" in upper
                or "PINO_EMERGENCY_5=HIGH" in upper
                or "=========================" in upper
            )

            now = time.time()
            if noisy and not force:
                last_noisy = float(getattr(self, "reject_serial_last_noisy_log_ts", 0.0) or 0.0)
                if (now - last_noisy) < 30.0:
                    return
                self.reject_serial_last_noisy_log_ts = now
                msg = "STATUS Arduino recebido (logs detalhados suprimidos em modo produção)"
                level = "debug"

            last_msg = getattr(self, "reject_serial_last_log_message", "")
            last_ts = float(getattr(self, "reject_serial_last_log_ts", 0.0) or 0.0)
            if msg == last_msg and (now - last_ts) < 2.0 and not force:
                return
            self.reject_serial_last_log_message = msg
            self.reject_serial_last_log_ts = now

            if logger is not None:
                lvl = str(level or "info").lower()
                if lvl in {"warning", "warn"}:
                    logger.warning("SERIAL", f"[REJEITO] {msg}")
                elif lvl in {"error", "erro"}:
                    logger.error("SERIAL", f"[REJEITO] {msg}")
                elif lvl == "debug":
                    logger.debug("SERIAL", f"[REJEITO] {msg}")
                else:
                    logger.info("SERIAL", f"[REJEITO] {msg}")
            else:
                print(f"[REJEITO] {msg}")
        except Exception:
            pass


    def _get_reject_serial_candidates(self, side: str | None = None, full_scan: bool = False) -> list[str]:
        """Retorna portas candidatas para o lado solicitado.

        Normalmente usa somente a porta salva para evitar abrir COM errada.
        Em varredura completa adiciona fallbacks, mas sempre mantendo A e B separados.
        """
        side = self._normalize_reject_side(side)
        preferred = self._get_reject_port_for_side(side)
        candidates = [preferred] if preferred else []

        # Produção: nunca abrir COMs aleatórias para tentar descobrir o lado.
        # Abrir uma CH340 reinicia o Arduino e pode piscar o ANDON.
        # A porta deve ser explicitamente configurada pelo operador.
        return candidates or [("COM5" if side == "A" else "COM3")]


    def _close_reject_serial_safely(self, side: str | None = None, stop_heartbeat: bool = True) -> None:
        """Fecha a serial NG sem derrubar a aplicação.

        side=None fecha os dois Arduinos.
        """
        sides = ["A", "B"] if side is None else [self._normalize_reject_side(side)]
        if stop_heartbeat:
            for item_side in sides:
                try:
                    self.stop_serial_heartbeat(side=item_side, timeout=0.8)
                except Exception:
                    pass
        with self.reject_serial_lock:
            for item_side in sides:
                try:
                    ser_obj = getattr(self, "reject_serials", {}).get(item_side)
                    if ser_obj is not None and getattr(ser_obj, "is_open", False):
                        ser_obj.close()
                except Exception:
                    pass
                try:
                    self.reject_serials[item_side] = None
                    self.reject_serial_connected_by_side[item_side] = False
                except Exception:
                    pass

            active = self._get_active_reject_side()
            self.reject_serial = getattr(self, "reject_serials", {}).get(active)
            self.reject_serial_connected = bool(getattr(self, "reject_serial_connected_by_side", {}).get(active, False))
        self._update_reject_serial_status_var()


    def _validate_arduino_identity(self, ser_obj, expected_side: str, timeout_sec: float = 1.2) -> tuple[bool, str]:
        """Confirma que a COM pertence ao Arduino esperado sem mandar ALARME_ON.

        O firmware informa "Arduino Lado A iniciado" ou "Arduino Lado B iniciado".
        Se a porta configurada apontar para o lado oposto, ela é fechada imediatamente.
        """
        expected_side = self._normalize_reject_side(expected_side)
        deadline = time.time() + max(0.4, float(timeout_sec))
        received = []
        while time.time() < deadline:
            try:
                raw = ser_obj.readline()
            except Exception as exc:
                return False, f"falha lendo identificação: {exc}"
            if not raw:
                time.sleep(0.02)
                continue
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line:
                continue
            received.append(line)
            upper = line.upper()
            if (
                "ARDUINO LADO A INICIADO" in upper
                or upper == "ARDUINO_LADO_A"
                or "IDENTIDADE=LADO_A" in upper
                or "FIRMWARE=LADO_A_" in upper
            ):
                return (expected_side == "A"), "A"
            if (
                "ARDUINO LADO B INICIADO" in upper
                or upper == "ARDUINO_LADO_B"
                or "IDENTIDADE=LADO_B" in upper
                or "FIRMWARE=LADO_B_" in upper
            ):
                return (expected_side == "B"), "B"
        # Firmware compatível pode não repetir banner se não houve reset.
        # Neste caso envia apenas STATUS, que não altera relés, e identifica pelo cabeçalho.
        try:
            ser_obj.write(b"STATUS\n")
            ser_obj.flush()
        except Exception as exc:
            return False, f"sem identificação e falha no STATUS: {exc}"
        deadline = time.time() + 0.8
        while time.time() < deadline:
            try:
                raw = ser_obj.readline()
            except Exception:
                break
            if not raw:
                continue
            line = raw.decode("utf-8", errors="ignore").strip()
            upper = line.upper()
            if "STATUS LADO A" in upper:
                return (expected_side == "A"), "A"
            if "STATUS LADO B" in upper:
                return (expected_side == "B"), "B"
        return False, "lado não identificado"

    def _ensure_reject_serial(self, force: bool = False, side: str | None = None) -> tuple[bool, str]:
        """Garante conexão serial aberta para o Arduino do lado A ou B."""
        if not getattr(self, "reject_serial_enabled", True):
            return False, "integração desativada"

        if serial is None:
            return False, "pyserial não instalado. Rode: pip install pyserial"

        side = self._normalize_reject_side(side)
        baudrate = int(getattr(self, "reject_serial_baudrate", 115200) or 115200)

        with self.reject_serial_lock:
            try:
                current = getattr(self, "reject_serials", {}).get(side)
                if current is not None and getattr(current, "is_open", False):
                    self.reject_serial_connected_by_side[side] = True
                    if side == self._get_active_reject_side():
                        self.reject_serial = current
                        self.reject_serial_connected = True
                    return True, f"Lado {side} {self._get_reject_port_for_side(side)} @ {baudrate}"
            except Exception:
                self._close_reject_serial_safely(side=side)

            now = time.time()
            last_ts = float(getattr(self, "reject_serial_last_connect_attempt_ts_by_side", {}).get(side, 0.0))
            if not force and (now - last_ts) < float(getattr(self, "reject_serial_reconnect_cooldown_sec", 4.0)):
                return False, f"Lado {side}: aguardando intervalo seguro para reconectar serial"

            try:
                self.reject_serial_last_connect_attempt_ts_by_side[side] = now
            except Exception:
                pass

            last_error = ""
            for port in self._get_reject_serial_candidates(side=side, full_scan=False):
                try:
                    # Fecha somente o lado que será reconectado.
                    ser_old = getattr(self, "reject_serials", {}).get(side)
                    if ser_old is not None and getattr(ser_old, "is_open", False):
                        try:
                            ser_old.close()
                        except Exception:
                            pass

                    # Abre a serial no mesmo padrão que funcionou no ngrejeito.py
                    # e no Monitor Serial do Arduino IDE.
                    # IMPORTANTE: não forçamos DTR/RTS para False aqui, pois em alguns
                    # Arduino Nano isso impede o reset/handshake correto e o comando
                    # até aparece como enviado no app, mas o Arduino não executa o relé.
                    ser_obj = serial.Serial(
                        port=port,
                        baudrate=baudrate,
                        timeout=float(getattr(self, "reject_serial_timeout", 0.20)),
                        write_timeout=float(getattr(self, "reject_serial_write_timeout", 1.0)),
                    )

                    # Ao abrir a COM, o Arduino Nano pode reiniciar. Se enviarmos
                    # ESTEIRA_NG/ALARME_ON imediatamente, o primeiro comando pode ser perdido.
                    # Por isso usamos o mesmo tempo seguro usado no monitor ngrejeito.py.
                    warmup = float(getattr(self, "reject_serial_warmup_seconds", 2.0))
                    if warmup > 0:
                        time.sleep(min(2.5, max(0.0, warmup)))

                    identity_ok, detected_side = self._validate_arduino_identity(ser_obj, side)
                    if not identity_ok:
                        try:
                            ser_obj.close()
                        except Exception:
                            pass
                        raise RuntimeError(
                            f"COM {port} pertence ao Arduino Lado {detected_side}, mas esta janela exige Lado {side}. "
                            "Corrija a COM no menu Config."
                        )

                    try:
                        ser_obj.reset_input_buffer()
                        ser_obj.reset_output_buffer()
                    except Exception:
                        pass

                    # Estado seguro ao conectar. Nunca envia comando ON automaticamente.
                    for safe_cmd in ("REJEITO_OFF", self._get_andon_off_command_for_side(side)):
                        ser_obj.write((safe_cmd + "\n").encode("utf-8"))
                        ser_obj.flush()
                        time.sleep(0.05)

                    self.reject_serials[side] = ser_obj
                    self.reject_serial_connected_by_side[side] = True
                    self.reject_serial_last_error_by_side[side] = ""
                    self.reject_serial_last_error = ""

                    if side == "A":
                        self.reject_serial_port_a = port
                        try:
                            self.reject_serial_port_a_var.set(port)
                        except Exception:
                            pass
                    else:
                        self.reject_serial_port_b = port
                        try:
                            self.reject_serial_port_b_var.set(port)
                        except Exception:
                            pass

                    if side == self._get_active_reject_side():
                        self.reject_serial = ser_obj
                        self.reject_serial_port = port
                        self.reject_serial_command = self._get_reject_command_for_side(side)
                        self.reject_serial_connected = True

                    # Firmwares dos lados A e B: primeiro heartbeat é imediato.
                    # A thread usa a mesma COM e o mesmo RLock de todas as escritas.
                    try:
                        self.start_serial_heartbeat(side=side)
                    except Exception as exc:
                        self._append_reject_log(
                            f"Falha ao iniciar heartbeat serial Lado {side}: {exc}",
                            level="warning",
                        )

                    # Solicita imediatamente o estado físico da máquina após conectar.
                    # Sem esta consulta, o Arduino só enviaria MACHINE_STATUS em uma
                    # mudança futura dos pinos e a dashboard permaneceria como
                    # "Sistema desligado" mesmo com o TuboVision aberto.
                    try:
                        ser_obj.write(b"MACHINE_STATUS\n")
                        ser_obj.flush()
                        self._append_reject_log(
                            f"Consulta inicial MACHINE_STATUS enviada ao Lado {side}.",
                            force=True,
                        )
                    except Exception as exc:
                        self._append_reject_log(
                            f"Falha ao solicitar MACHINE_STATUS inicial do Lado {side}: {exc}",
                            level="warning",
                            force=True,
                        )

                    return True, f"Lado {side} {port} @ {baudrate}"
                except Exception as exc:
                    last_error = f"Lado {side} {port}: {exc}"
                    self.reject_serial_last_error_by_side[side] = last_error
                    self.reject_serial_last_error = last_error
                    self.reject_serial_connected_by_side[side] = False
                    try:
                        self.reject_serials[side] = None
                    except Exception:
                        pass

            return False, last_error or f"Lado {side}: nenhuma porta disponível"


    def _test_reject_hand_from_config(self, side: str | None = None):
        """Aciona a mão de rejeito para teste usando REJEITO_ON/REJEITO_OFF."""
        # Se o operador mudou o combo "Lado desta janela" e ainda não clicou em Salvar,
        # o teste manual já deve respeitar o valor visível na tela.
        if side is None:
            try:
                ui_side = str(self.reject_active_side_var.get() or "AUTO").strip().upper()
                if ui_side in {"A", "B", "AUTO"}:
                    self.reject_active_side = ui_side
            except Exception:
                pass
        side = self._normalize_reject_side(side)
        delay = self._get_reject_delay_seconds()
        activation = self._get_reject_activation_seconds()

        confirm = messagebox.askyesno(
            "Teste da mão de rejeito",
            "Testar a mão de rejeito com tempo controlado pelo sistema?\n\n"
            f"Lado: {side}\n"
            f"Porta: {self._get_reject_port_for_side(side)}\n"
            f"Atraso antes de acionar: {delay:.1f}s\n"
            f"Tempo braço ligado: {activation:.1f}s\n\n"
            "O app vai enviar REJEITO_ON, aguardar o tempo configurado e depois enviar REJEITO_OFF.\n"
            "Use somente com a área segura e sem risco para o operador.",
            parent=self.root,
        )
        if not confirm:
            return

        def worker():
            self._append_reject_log(
                f"Teste manual lado {side}: aguardando {delay:.1f}s, depois REJEITO_ON por {activation:.1f}s."
            )
            try:
                self.root.after(0, lambda: self.status_var.set(
                    f"[REJEITO] Teste lado {side}: ON em {delay:.1f}s por {activation:.1f}s"
                ))
            except Exception:
                pass
            time.sleep(max(0.0, delay))
            ok = self._send_serial_command_now("REJEITO_ON", label=f"TESTE_REJEITO_ON_LADO_{side}", retry=True, side=side)
            if ok:
                time.sleep(max(0.1, activation))
                self._send_serial_command_now("REJEITO_OFF", label=f"TESTE_REJEITO_OFF_LADO_{side}", retry=True, side=side)
                try:
                    self.root.after(0, lambda: self.status_var.set(
                        f"[REJEITO] Teste manual finalizado no lado {side}: OFF enviado"
                    ))
                except Exception:
                    pass
            else:
                try:
                    erro = str(getattr(self, "reject_serial_last_error_by_side", {}).get(side, "") or getattr(self, "reject_serial_last_error", "") or "sem detalhe")
                    self.root.after(0, lambda erro=erro: messagebox.showerror(
                        "Teste da mão de rejeito",
                        f"Falha ao enviar REJEITO_ON para o lado {side}.\n\nDetalhe: {erro}",
                        parent=self.root,
                    ))
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()


    def _get_real_serial_ports_present(self) -> set[str]:
        """Lista COMs detectadas pelo Windows com fallback robusto.

        Em alguns PCs o pyserial pode falhar momentaneamente ao listar portas,
        mesmo com CH340 visível no Gerenciador de Dispositivos. Por isso usamos
        mais de uma fonte antes de considerar a porta ausente.
        """
        ports: set[str] = set()
        try:
            if serial is not None:
                import serial.tools.list_ports
                for p in serial.tools.list_ports.comports():
                    device = str(getattr(p, "device", "") or "").strip().upper().replace(" ", "")
                    if device.startswith("COM"):
                        ports.add(device)
        except Exception:
            pass

        # Fallback leve usando o comando MODE do Windows.
        # Exemplo de saída: "Status for device COM8:".
        if os.name == "nt":
            try:
                proc = subprocess.run(
                    ["cmd", "/c", "mode"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
                for match in re.findall(r"COM\d+", combined, flags=re.IGNORECASE):
                    ports.add(str(match).upper())
            except Exception:
                pass

        # Fallback por PowerShell/CIM, útil para USB-SERIAL CH340.
        if os.name == "nt":
            try:
                ps_cmd = "Get-CimInstance Win32_SerialPort | Select-Object -ExpandProperty DeviceID"
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
                for match in re.findall(r"COM\d+", combined, flags=re.IGNORECASE):
                    ports.add(str(match).upper())
            except Exception:
                pass

        # Fallback extra: Gerenciador de Dispositivos / PnP, pega nomes como "USB-SERIAL CH340 (COM9)".
        if os.name == "nt":
            try:
                ps_cmd = "Get-CimInstance Win32_PnPEntity | Select-Object -ExpandProperty Name"
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
                for match in re.findall(r"COM\d+", combined, flags=re.IGNORECASE):
                    ports.add(str(match).upper())
            except Exception:
                pass

        return ports


    def _start_reject_serial_reader_threads(self) -> None:
        """Inicia uma thread de leitura por lado para receber alertas do Arduino."""
        try:
            # Produção: desativa polling STATUS por padrão para não gerar falso emergency.
            # O alerta real deve vir do evento do Arduino ou por leituras PINO confirmadas.
            self.emergency_status_poll_enabled = False
            self.emergency_status_poll_allow_status = False
            if not isinstance(getattr(self, "emergency_pin_debounce_by_side", None), dict):
                self.emergency_pin_debounce_by_side = {
                    "A": {"key": "", "count": 0, "first_ts": 0.0},
                    "B": {"key": "", "count": 0, "first_ts": 0.0},
                }
        except Exception:
            pass
        try:
            side = self._get_active_reject_side()
            if side not in getattr(self, "reject_serial_reader_threads", {}) or not self.reject_serial_reader_threads[side].is_alive():
                t = threading.Thread(
                    target=self._reject_serial_reader_loop,
                    args=(side,),
                    name=f"TuboVisionSerialReader-{side}",
                    daemon=True,
                )
                self.reject_serial_reader_threads[side] = t
                t.start()
        except Exception as exc:
            try:
                self._append_reject_log(f"Erro ao iniciar leitura serial de emergência: {exc}")
            except Exception:
                pass


    def _reject_serial_reader_loop(self, side: str) -> None:
        """Lê mensagens espontâneas do Arduino, como EMERGENCY_A_ON/OFF.

        Compatível com os firmwares LADO_A_V3_0 e LADO_B_V3_0.
        Consulta STATUS a cada 5 segundos em estado normal e a cada 0,6 segundo
        durante emergência, sem executar nenhuma operação serial na MainThread.
        """
        side = self._normalize_reject_side(side)

        while not getattr(self, "reject_serial_reader_stop_event", threading.Event()).is_set():
            try:
                ser_obj = getattr(self, "reject_serials", {}).get(side)

                if ser_obj is None or not getattr(ser_obj, "is_open", False):
                    time.sleep(0.20)
                    continue

                # Polling de segurança: pergunta STATUS periodicamente.
                try:
                    # Produção: NÃO fica perguntando STATUS em loop.
                    # Alguns Arduinos/cabeamentos retornam PINO_EMERGENCY_5=LOW por ruído/floating
                    # durante STATUS, causando falso alerta/ANDON. Emergência deve vir do evento
                    # real do Arduino (EMERGENCY_A/B_ON/OFF) ou de leituras LOW confirmadas.
                    emergency_active = bool(
                        getattr(self, "emergency_alert_active_by_side", {}).get(side, False)
                    )
                    now_poll = time.time()
                    last_poll = float(
                        getattr(self, "emergency_status_last_poll_ts_by_side", {}).get(side, 0.0)
                        or 0.0
                    )
                    poll_interval = 0.60 if emergency_active else 5.0
                    if now_poll - last_poll >= poll_interval:
                        self.emergency_status_last_poll_ts_by_side[side] = now_poll
                        with self.reject_serial_lock:
                            ser_poll = getattr(self, "reject_serials", {}).get(side)
                            if ser_poll is not None and getattr(ser_poll, "is_open", False):
                                ser_poll.write(b"STATUS\n")
                                ser_poll.flush()
                except Exception:
                    pass

                # Lê qualquer linha disponível. Mesmo se in_waiting vier zerado,
                # readline respeita o timeout curto da serial e não trava a tela.
                try:
                    with self.reject_serial_lock:
                        ser_read = getattr(self, "reject_serials", {}).get(side)
                        if ser_read is None or not getattr(ser_read, "is_open", False):
                            time.sleep(0.05)
                            continue
                        raw = ser_read.readline()
                except Exception:
                    raw = b""

                if not raw:
                    time.sleep(0.03)
                    continue

                try:
                    line = raw.decode("utf-8", errors="ignore").strip()
                except Exception:
                    line = str(raw).strip()

                if not line:
                    continue

                self._handle_reject_serial_line(side, line)

            except Exception as exc:
                try:
                    self._append_reject_log(f"Erro na leitura serial Lado {side}: {exc}")
                except Exception:
                    pass
                time.sleep(0.20)



    def _confirm_emergency_pin_state(self, side: str, active: bool, serial_line: str = "") -> bool:
        """Debounce industrial para PINO_EMERGENCY_5 vindo de STATUS/ruído.

        EMERGENCY_A_ON/OFF e EMERGENCY_B_ON/OFF continuam valendo imediatamente.
        Já PINO_EMERGENCY_5=LOW/HIGH precisa aparecer repetido dentro de uma
        janela curta. Isso evita falso positivo quando o app roda e o Arduino
        responde STATUS com entrada flutuando/ruidosa.
        """
        side = self._normalize_reject_side(side)
        now = time.time()
        key = "LOW" if active else "HIGH"
        try:
            state = getattr(self, "emergency_pin_debounce_by_side", None)
            if not isinstance(state, dict):
                state = {"A": {"key": "", "count": 0, "first_ts": 0.0}, "B": {"key": "", "count": 0, "first_ts": 0.0}}
                self.emergency_pin_debounce_by_side = state
            item = state.setdefault(side, {"key": "", "count": 0, "first_ts": 0.0})

            # Nova sequência ou janela expirada.
            if item.get("key") != key or (now - float(item.get("first_ts", 0.0) or 0.0)) > 2.5:
                item["key"] = key
                item["count"] = 1
                item["first_ts"] = now
            else:
                item["count"] = int(item.get("count", 0) or 0) + 1

            required = 3 if active else 2
            if int(item.get("count", 0) or 0) >= required:
                item["count"] = 0
                item["first_ts"] = now
                return True

            try:
                self._append_reject_log(
                    f"Emergência Lado {side}: leitura {key} ignorada aguardando confirmação "
                    f"({item.get('count', 0)}/{required}) | {serial_line}",
                    level="debug",
                )
            except Exception:
                pass
            return False
        except Exception:
            # Em caso de falha no debounce, por segurança NÃO aciona falso alerta por PINO.
            return False

    def _ensure_machine_state_monitor(self) -> None:
        """Inicializa os estados do monitor da máquina sem depender da ordem dos mixins."""
        if not hasattr(self, "machine_signal_active_level_by_name"):
            self.machine_signal_active_level_by_name = {
                "GREEN_RUNNING": 0,
                "YELLOW_STOPPED": 0,
                "RED_MAINTENANCE": 0,
            }
        if not hasattr(self, "machine_state_lock"):
            self.machine_state_lock = threading.RLock()
        if not hasattr(self, "machine_raw_status_by_side"):
            self.machine_raw_status_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_current_state_by_side"):
            self.machine_current_state_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_previous_state_by_side"):
            self.machine_previous_state_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_state_started_at_by_side"):
            self.machine_state_started_at_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_last_update_at_by_side"):
            self.machine_last_update_at_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_elapsed_seconds_by_side"):
            self.machine_elapsed_seconds_by_side = {"A": 0.0, "B": 0.0}
        if not hasattr(self, "machine_active_period_by_side"):
            self.machine_active_period_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_period_history_by_side"):
            self.machine_period_history_by_side = {
                "A": deque(maxlen=500),
                "B": deque(maxlen=500),
            }
        if not hasattr(self, "machine_stop_reason_by_side"):
            self.machine_stop_reason_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_stop_reason_detail_by_side"):
            self.machine_stop_reason_detail_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_inconsistent_signals_by_side"):
            self.machine_inconsistent_signals_by_side = {"A": [], "B": []}
        if not hasattr(self, "machine_state_last_error_by_side"):
            self.machine_state_last_error_by_side = {"A": "", "B": ""}
        if not hasattr(self, "machine_state_last_event_by_side"):
            self.machine_state_last_event_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_status_pending_raw_by_side"):
            self.machine_status_pending_raw_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_status_pending_generation_by_side"):
            self.machine_status_pending_generation_by_side = {"A": 0, "B": 0}
        if not hasattr(self, "machine_status_debounce_thread_by_side"):
            self.machine_status_debounce_thread_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_status_debounce_seconds"):
            self.machine_status_debounce_seconds = 0.30
        if not hasattr(self, "machine_api_pending_event_by_side"):
            self.machine_api_pending_event_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_api_publish_thread_by_side"):
            self.machine_api_publish_thread_by_side = {"A": None, "B": None}
        if not hasattr(self, "machine_api_publish_lock"):
            self.machine_api_publish_lock = threading.RLock()

    def _parse_machine_status_line(self, line: str) -> dict | None:
        """Converte MACHINE_STATUS em níveis brutos validados (somente 0 ou 1)."""
        line_clean = str(line or "").strip()
        if not line_clean.upper().startswith("MACHINE_STATUS;"):
            return None

        expected = {"GREEN_RUNNING", "YELLOW_STOPPED", "RED_MAINTENANCE"}
        parsed = {}

        try:
            parts = line_clean.split(";")
            if not parts or parts[0].strip().upper() != "MACHINE_STATUS":
                return None

            for part in parts[1:]:
                if "=" not in part:
                    return None
                key, raw_value = part.split("=", 1)
                key = key.strip().upper()
                raw_value = raw_value.strip()

                if key not in expected or key in parsed or raw_value not in {"0", "1"}:
                    return None

                parsed[key] = int(raw_value)

            if set(parsed) != expected:
                return None

            return parsed
        except Exception:
            return None

    def _determine_machine_operational_state(
        self,
        raw_status: dict,
    ) -> tuple[str, list[str]]:
        """Determina o estado usando os níveis ativos configurados centralmente."""
        self._ensure_machine_state_monitor()

        active_signals = []
        for signal_name in ("GREEN_RUNNING", "YELLOW_STOPPED", "RED_MAINTENANCE"):
            active_level = int(
                self.machine_signal_active_level_by_name.get(signal_name, 0)
            )
            if int(raw_status.get(signal_name, -1)) == active_level:
                active_signals.append(signal_name)

        if not active_signals:
            return "MAQUINA_DESLIGADA", []

        if len(active_signals) > 1:
            return "ESTADO_ELETRICO_INCONSISTENTE", active_signals

        only_signal = active_signals[0]
        state_by_signal = {
            "GREEN_RUNNING": "EM_PRODUCAO",
            "YELLOW_STOPPED": "MAQUINA_PARADA",
            "RED_MAINTENANCE": "EM_MANUTENCAO",
        }
        return state_by_signal[only_signal], active_signals

    def _machine_state_label(self, state: str | None) -> str:
        labels = {
            "EM_PRODUCAO": "EM PRODUÇÃO",
            "MAQUINA_PARADA": "MÁQUINA PARADA",
            "EM_MANUTENCAO": "EM MANUTENÇÃO",
            "MAQUINA_DESLIGADA": "MÁQUINA DESLIGADA",
            "ESTADO_ELETRICO_INCONSISTENTE": "ESTADO ELÉTRICO INCONSISTENTE",
        }
        return labels.get(str(state or ""), "AGUARDANDO ESTADO")

    def _format_machine_elapsed(self, elapsed_seconds: float) -> str:
        total = max(0, int(float(elapsed_seconds or 0.0)))
        hours, remainder = divmod(total, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    def _update_machine_state_ui_safe(self, side: str, event: dict) -> None:
        """Atualiza somente variáveis Tk na MainThread; a thread serial nunca toca na UI."""
        side = self._normalize_reject_side(side)
        state = str(event.get("estado_atual") or "")
        started_at = float(event.get("inicio_estado_atual_ts") or 0.0)
        elapsed = float(event.get("tempo_decorrido_segundos") or 0.0)

        try:
            state_vars = getattr(self, "machine_state_display_var_by_side", {})
            if side in state_vars:
                state_vars[side].set(self._machine_state_label(state))
        except Exception:
            pass

        try:
            started_vars = getattr(self, "machine_state_started_display_var_by_side", {})
            if side in started_vars:
                started_text = (
                    time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(started_at))
                    if started_at > 0
                    else "--"
                )
                started_vars[side].set(f"Início: {started_text}")
        except Exception:
            pass

        try:
            elapsed_vars = getattr(self, "machine_state_elapsed_display_var_by_side", {})
            if side in elapsed_vars:
                elapsed_vars[side].set(
                    f"Tempo neste estado: {self._format_machine_elapsed(elapsed)}"
                )
        except Exception:
            pass

        try:
            reason_vars = getattr(self, "machine_stop_reason_display_var_by_side", {})
            if side in reason_vars:
                if state == "MAQUINA_PARADA":
                    reason = event.get("motivo_parada")
                    reason_vars[side].set(
                        f"Motivo: {reason}" if reason else "MOTIVO DA PARADA PENDENTE"
                    )
                else:
                    reason_vars[side].set("")
        except Exception:
            pass

        callback = getattr(self, "_on_machine_state_changed_ui", None)
        if callable(callback):
            try:
                callback(side, dict(event))
            except Exception as exc:
                try:
                    self._append_reject_log(
                        f"Falha no callback visual do estado da máquina Lado {side}: {exc}",
                        level="warning",
                    )
                except Exception:
                    pass

    def _dispatch_machine_state_ui_update(self, side: str, event: dict) -> None:
        try:
            self.root.after(
                0,
                lambda s=side, e=dict(event): self._update_machine_state_ui_safe(s, e),
            )
        except Exception:
            pass

    def _handle_machine_status_line(self, side: str, line: str) -> bool:
        """Recebe MACHINE_STATUS e consolida rajadas/ruídos antes de criar transições.

        Os pinos 6, 7 e 8 podem oscilar por alguns milissegundos durante uma mudança
        elétrica. A versão anterior processava cada linha imediatamente, alternava
        estados dezenas de vezes e abria uma thread HTTP para cada transição.
        Agora cada lado mantém somente a leitura mais recente e aplica o estado após
        uma curta janela de estabilização.
        """
        self._ensure_machine_state_monitor()
        side = self._normalize_reject_side(side)

        raw_status = self._parse_machine_status_line(line)
        if raw_status is None:
            self.machine_state_last_error_by_side[side] = str(line or "").strip()
            try:
                self._append_reject_log(
                    f"MACHINE_STATUS inválido ignorado no Lado {side}: {line}",
                    level="warning",
                )
            except Exception:
                pass
            return False

        with self.machine_state_lock:
            self.machine_status_pending_raw_by_side[side] = dict(raw_status)
            generation = int(self.machine_status_pending_generation_by_side.get(side, 0) or 0) + 1
            self.machine_status_pending_generation_by_side[side] = generation
            current_thread = self.machine_status_debounce_thread_by_side.get(side)
            if current_thread is not None and current_thread.is_alive():
                return True

            thread = threading.Thread(
                target=self._machine_status_debounce_worker,
                args=(side,),
                name=f"TuboVisionMachineStateDebounce{side}",
                daemon=True,
            )
            self.machine_status_debounce_thread_by_side[side] = thread
            thread.start()
        return True

    def _machine_status_debounce_worker(self, side: str) -> None:
        """Aplica somente a última leitura após o sinal permanecer sem novas mensagens."""
        side = self._normalize_reject_side(side)
        debounce = max(0.10, min(1.50, float(getattr(self, "machine_status_debounce_seconds", 0.30) or 0.30)))
        try:
            while True:
                with self.machine_state_lock:
                    observed_generation = int(self.machine_status_pending_generation_by_side.get(side, 0) or 0)
                time.sleep(debounce)
                with self.machine_state_lock:
                    latest_generation = int(self.machine_status_pending_generation_by_side.get(side, 0) or 0)
                    raw_status = dict(self.machine_status_pending_raw_by_side.get(side) or {})
                if latest_generation != observed_generation:
                    continue
                if raw_status:
                    self._apply_machine_status_snapshot(side, raw_status)
                break
        finally:
            with self.machine_state_lock:
                self.machine_status_debounce_thread_by_side[side] = None

    def _apply_machine_status_snapshot(self, side: str, raw_status: dict) -> bool:
        """Aplica uma leitura já estabilizada e cria, no máximo, uma transição real."""
        self._ensure_machine_state_monitor()
        side = self._normalize_reject_side(side)
        now_ts = time.time()
        new_state, active_signals = self._determine_machine_operational_state(raw_status)
        transition = False
        closed_period = None

        with self.machine_state_lock:
            previous_state = self.machine_current_state_by_side.get(side)
            started_at = self.machine_state_started_at_by_side.get(side)

            self.machine_raw_status_by_side[side] = dict(raw_status)
            self.machine_last_update_at_by_side[side] = now_ts
            self.machine_inconsistent_signals_by_side[side] = (
                list(active_signals)
                if new_state == "ESTADO_ELETRICO_INCONSISTENTE"
                else []
            )
            self.machine_state_last_error_by_side[side] = ""

            if previous_state != new_state:
                transition = True
                active_period = self.machine_active_period_by_side.get(side)

                if isinstance(active_period, dict):
                    period_start = float(active_period.get("inicio_ts") or now_ts)
                    closed_period = dict(active_period)
                    closed_period["fim_ts"] = now_ts
                    closed_period["fim"] = time.strftime(
                        "%Y-%m-%dT%H:%M:%S",
                        time.localtime(now_ts),
                    )
                    closed_period["duracao_segundos"] = max(0.0, now_ts - period_start)
                    self.machine_period_history_by_side[side].append(closed_period)

                self.machine_previous_state_by_side[side] = previous_state
                self.machine_current_state_by_side[side] = new_state
                self.machine_state_started_at_by_side[side] = now_ts
                self.machine_elapsed_seconds_by_side[side] = 0.0

                if new_state == "MAQUINA_PARADA":
                    self.machine_stop_reason_by_side[side] = None
                    self.machine_stop_reason_detail_by_side[side] = None

                new_period = {
                    "lado": side,
                    "estado": new_state,
                    "inicio_ts": now_ts,
                    "inicio": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now_ts)),
                    "fim_ts": None,
                    "fim": None,
                    "duracao_segundos": None,
                    "motivo": self.machine_stop_reason_by_side.get(side) if new_state == "MAQUINA_PARADA" else None,
                    "motivo_detalhado": self.machine_stop_reason_detail_by_side.get(side) if new_state == "MAQUINA_PARADA" else None,
                    "sinais_brutos": dict(raw_status),
                    "sinais_ativos": list(active_signals),
                }
                self.machine_active_period_by_side[side] = new_period
                started_at = now_ts
            else:
                if started_at is None:
                    started_at = now_ts
                    self.machine_state_started_at_by_side[side] = now_ts
                self.machine_elapsed_seconds_by_side[side] = max(0.0, now_ts - float(started_at))

            elapsed = max(0.0, now_ts - float(started_at or now_ts))
            self.machine_elapsed_seconds_by_side[side] = elapsed
            event = {
                "lado": side,
                "estado_anterior": previous_state,
                "estado_atual": new_state,
                "transicao": transition,
                "inicio_estado_atual_ts": float(started_at or now_ts),
                "ultima_atualizacao_ts": now_ts,
                "tempo_decorrido_segundos": elapsed,
                "sinais_brutos": dict(raw_status),
                "sinais_ativos": list(active_signals),
                "motivo_parada": self.machine_stop_reason_by_side.get(side),
                "motivo_detalhado": self.machine_stop_reason_detail_by_side.get(side),
                "periodo_encerrado": closed_period,
            }
            self.machine_state_last_event_by_side[side] = dict(event)

        if transition:
            if new_state == "ESTADO_ELETRICO_INCONSISTENTE":
                signals_text = " e ".join(active_signals)
                self._append_reject_log(
                    f"Estado elétrico inconsistente no Lado {side}: {signals_text} ativos simultaneamente.",
                    level="error",
                    force=True,
                )
            else:
                self._append_reject_log(
                    f"Estado da máquina Lado {side}: {self._machine_state_label(new_state)}.",
                    force=True,
                )

        self._dispatch_machine_state_ui_update(side, event)
        callback = getattr(self, "_on_machine_state_event", None)
        if callable(callback):
            try:
                callback(side, dict(event))
            except Exception as exc:
                try:
                    self._append_reject_log(
                        f"Falha ao encaminhar evento de máquina Lado {side}: {exc}",
                        level="warning",
                    )
                except Exception:
                    pass

        self._publish_machine_state_event_to_api(side, event)
        return True


    def _publish_machine_state_event_to_api(self, side: str, event: dict) -> None:
        """Publica transições com uma única thread por lado e evento mais recente."""
        if not bool(event.get("transicao")):
            return
        self._ensure_machine_state_monitor()
        side = self._normalize_reject_side(side)

        with self.machine_api_publish_lock:
            self.machine_api_pending_event_by_side[side] = dict(event)
            current = self.machine_api_publish_thread_by_side.get(side)
            if current is not None and current.is_alive():
                return
            thread = threading.Thread(
                target=self._machine_api_publish_worker,
                args=(side,),
                name=f"TuboVisionMachineStatePublish{side}",
                daemon=True,
            )
            self.machine_api_publish_thread_by_side[side] = thread
            thread.start()

    def _machine_api_publish_worker(self, side: str) -> None:
        side = self._normalize_reject_side(side)
        try:
            while True:
                with self.machine_api_publish_lock:
                    event = self.machine_api_pending_event_by_side.get(side)
                    self.machine_api_pending_event_by_side[side] = None
                if not event:
                    break
                try:
                    instance = getattr(getattr(self, "cfg", None), "instance", None)
                    instance_id = str(getattr(instance, "id", "") or f"linha_{1 if side == 'A' else 2}")
                    line_name = str(getattr(instance, "name", "") or f"Linha {1 if side == 'A' else 2}")
                    line_number = 1 if side == "A" else 2
                    try:
                        line_number = int(self._get_current_line_number())
                    except Exception:
                        pass
                    turno = None
                    try:
                        turno = str(self.selected_turno.get() or "")
                    except Exception:
                        pass
                    raw = event.get("sinais_brutos") or {}
                    body = {
                        "instance_id": instance_id,
                        "line_number": line_number,
                        "line_name": line_name,
                        "side": side,
                        "state": event.get("estado_atual"),
                        "green_running": int(raw.get("GREEN_RUNNING", 1)),
                        "yellow_stopped": int(raw.get("YELLOW_STOPPED", 1)),
                        "red_maintenance": int(raw.get("RED_MAINTENANCE", 1)),
                        "occurred_at": time.strftime(
                            "%Y-%m-%dT%H:%M:%S",
                            time.localtime(float(event.get("inicio_estado_atual_ts") or time.time())),
                        ),
                        "turno": turno or None,
                    }
                    api_base = str(os.getenv("TUBOVISION_API_BASE_URL", "http://localhost:8000")).rstrip("/")
                    request = urllib.request.Request(
                        f"{api_base}/api/machine-time/state",
                        data=json.dumps(body).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(request, timeout=3.0) as response:
                        response.read()
                except Exception as exc:
                    try:
                        self._append_reject_log(
                            f"Controle de tempo: falha leve ao publicar estado do Lado {side}: {exc}",
                            level="warning",
                        )
                    except Exception:
                        pass
                time.sleep(0.05)
        finally:
            with self.machine_api_publish_lock:
                self.machine_api_publish_thread_by_side[side] = None
                pending = self.machine_api_pending_event_by_side.get(side)
            if pending:
                self._publish_machine_state_event_to_api(side, pending)

    def set_machine_stop_reason(
        self,
        side: str,
        reason: str,
        detail: str | None = None,
    ) -> bool:
        """Associa o motivo ao período de parada atual sem alterar seu horário inicial."""
        self._ensure_machine_state_monitor()
        side = self._normalize_reject_side(side)
        reason = str(reason or "").strip()
        detail = str(detail or "").strip() or None

        allowed_reasons = {
            "Troca de modelo",
            "Pausa para almoço",
            "Falta de matéria-prima",
            "Setup ou ajuste da máquina",
            "Reunião",
            "Limpeza",
            "Aguardando qualidade",
            "Aguardando manutenção",
            "Pausa operacional",
            "Outro motivo",
        }

        if reason not in allowed_reasons:
            return False
        if reason == "Outro motivo" and not detail:
            return False

        with self.machine_state_lock:
            if self.machine_current_state_by_side.get(side) != "MAQUINA_PARADA":
                return False

            self.machine_stop_reason_by_side[side] = reason
            self.machine_stop_reason_detail_by_side[side] = detail

            active_period = self.machine_active_period_by_side.get(side)
            if isinstance(active_period, dict):
                active_period["motivo"] = reason
                active_period["motivo_detalhado"] = detail

            event = dict(self.machine_state_last_event_by_side.get(side) or {})
            event["motivo_parada"] = reason
            event["motivo_detalhado"] = detail
            self.machine_state_last_event_by_side[side] = dict(event)

        self._dispatch_machine_state_ui_update(side, event)
        return True

    def _handle_reject_serial_line(self, side: str, line: str) -> None:
        """Processa mensagens recebidas do Arduino da mão de rejeito/ANDON."""
        side = self._normalize_reject_side(side)
        line_clean = str(line or "").strip()
        line_upper = line_clean.upper()

        if not line_upper:
            return

        # O estado da máquina usa a mesma conexão e a mesma thread serial já existentes.
        # A mensagem é consumida aqui antes dos logs genéricos de STATUS.
        if line_upper.startswith("MACHINE_STATUS;"):
            self._handle_machine_status_line(side, line_clean)
            return

        # Respostas do contrato de heartbeat dos firmwares dos lados A e B.
        # ACK por segundo fica em DEBUG/suprimido para não poluir produção.
        if line_upper == "APP_HEARTBEAT_OK":
            self._ensure_serial_heartbeat_state()
            self.serial_heartbeat_last_ok_ts_by_side[side] = time.time()
            return
        if line_upper == "APP_OFFLINE_OK":
            try:
                self._append_reject_log(f"Arduino Lado {side} confirmou APP_OFFLINE.", level="debug")
            except Exception:
                pass
            return
        if line_upper == "APP_PYTHON_OFFLINE":
            try:
                self._append_reject_log(
                    f"Arduino Lado {side}: executável Python considerado offline por perda de heartbeat.",
                    level="warning",
                    force=True,
                )
            except Exception:
                pass
            return
        if line_upper == "ANDON_NORMAL_PROGRAMA_INATIVO":
            try:
                self._append_reject_log(
                    f"Arduino Lado {side}: ANDON normal porque o programa está inativo.",
                    level="debug",
                )
            except Exception:
                pass
            return
        if line_upper == "SONORO_EMERGENCIA_BLOQUEADO":
            try:
                self._append_reject_log(
                    f"Arduino Lado {side}: emergência física detectada, sonoro bloqueado sem heartbeat do programa.",
                    level="warning",
                )
            except Exception:
                pass
            return
        if line_upper == "ALARME_A_ON_IGNORADO_PROGRAMA_INATIVO":
            try:
                self._append_reject_log(
                    "Arduino Lado A ignorou ALARME_A_ON porque o executável está inativo.",
                    level="warning",
                )
            except Exception:
                pass
            return

        try:
            self.emergency_last_line_by_side[side] = line_clean
        except Exception:
            pass

        # Em produção, não loga todas as linhas de STATUS/OK. Console intenso
        # pode travar a renderização do Tkinter. Emergência e ACK de ON/OFF ficam.
        try:
            is_noisy_status = (
                "STATUS" in line_upper
                or line_upper.startswith("ALARME_")
                or line_upper.startswith("REJEITO_LIGADO=")
                or line_upper.startswith("BOTAO_EMERGENCIA=LIBERADO")
                or line_upper.startswith("PINO_REJEITO_")
                or line_upper.startswith("PINO_VERMELHO_BUZZER")
                or line_upper.startswith("PINO_VERDE_")
                or line_upper.startswith("PINO_EMERGENCY_5=HIGH")
                or line_upper.startswith("=")
            )
            if not is_noisy_status:
                self._append_reject_log(f"RX Lado {side}: {line_clean}")
            elif "PINO_EMERGENCY_5=HIGH" in line_upper:
                self._append_reject_log(f"RX Lado {side}: {line_clean}", level="debug")
        except Exception:
            pass

        # Firmware/identidade e STATUS detalhado dos Arduinos V3.
        try:
            if line_upper == "ARDUINO_LADO_A":
                self.arduino_identity_by_side[side] = "LADO_A"
            elif line_upper == "ARDUINO_LADO_B":
                self.arduino_identity_by_side[side] = "LADO_B"
            elif line_upper.startswith("IDENTIDADE="):
                self.arduino_identity_by_side[side] = line_clean.split("=", 1)[1].strip()
            elif line_upper.startswith("FIRMWARE="):
                firmware = line_clean.split("=", 1)[1].strip()
                self.arduino_firmware_by_side[side] = firmware
                self._append_reject_log(
                    f"Arduino Lado {side} identificado com firmware {firmware}",
                    force=True,
                )
            elif line_upper.startswith(f"ALARME_{side}_ATIVO="):
                self.arduino_alarm_active_by_side[side] = (
                    line_upper.split("=", 1)[1].strip() == "SIM"
                )
            elif line_upper.startswith(f"ALARME_SERIAL_{side}_ATIVO="):
                self.arduino_serial_alarm_active_by_side[side] = (
                    line_upper.split("=", 1)[1].strip() == "SIM"
                )
            elif line_upper.startswith(f"EMERGENCIA_FISICA_{side}="):
                physical_active = (
                    line_upper.split("=", 1)[1].strip()
                    in {"ACIONADA", "ACIONADO", "SIM", "ON", "1"}
                )
                self.arduino_physical_emergency_by_side[side] = physical_active
                self.arduino_last_status_ts_by_side[side] = time.time()
                try:
                    self.root.after(
                        0,
                        lambda s=side, active=physical_active, l=line_clean:
                            self._set_emergency_alert_state(s, active, l),
                    )
                except Exception:
                    pass
                return
            elif line_upper.startswith("REJEITO_LIGADO="):
                self.arduino_reject_active_by_side[side] = (
                    line_upper.split("=", 1)[1].strip() == "SIM"
                )
            elif line_upper.startswith("PINO_VERMELHO_BUZZER_2="):
                self.arduino_pin_red_buzzer_by_side[side] = (
                    line_clean.split("=", 1)[1].strip()
                )
            elif line_upper.startswith("PINO_VERDE_3="):
                self.arduino_pin_green_by_side[side] = (
                    line_clean.split("=", 1)[1].strip()
                )
            elif line_upper.startswith("PINO_EMERGENCY_5="):
                self.arduino_pin_emergency_by_side[side] = (
                    line_clean.split("=", 1)[1].strip()
                )
                self.arduino_last_status_ts_by_side[side] = time.time()
        except Exception:
            pass

        # Botão de emergência acionado/liberado.
        # Regra importante:
        # - EMERGENCY_A_ON/OFF e EMERGENCY_B_ON/OFF são eventos reais e imediatos.
        # - PINO_EMERGENCY_5=LOW/HIGH vindo de STATUS precisa de debounce.
        # - Nunca aceitar EMERGENCY_A_* como evento do lado B, nem EMERGENCY_B_* como evento do lado A.
        side_on_tokens = {
            f"EMERGENCY_{side}_ON",
            f"EMERGENCY_{side}_ACIONADO",
            f"BOTAO_EMERGENCIA_{side}_ACIONADO",
            f"EMERGENCY_{side}_ACIONADO=SIM",
            "BOTAO_EMERGENCIA_ACIONADO",
            "SONORO_EMERGENCIA_ON",
        }
        side_off_tokens = {
            f"EMERGENCY_{side}_OFF",
            f"EMERGENCY_{side}_LIBERADO",
            f"BOTAO_EMERGENCIA_{side}_LIBERADO",
            f"EMERGENCY_{side}_ACIONADO=NAO",
            "BOTAO_EMERGENCIA_LIBERADO",
            "SONORO_EMERGENCIA_OFF",
        }

        explicit_on = line_upper in side_on_tokens
        explicit_off = line_upper in side_off_tokens

        pin_low = (
            line_upper.startswith("PINO_EMERGENCY_5=")
            and ("LOW" in line_upper or line_upper.endswith("=0"))
        )
        pin_high = (
            line_upper.startswith("PINO_EMERGENCY_5=")
            and ("HIGH" in line_upper or line_upper.endswith("=1"))
        )

        if explicit_on or (
            pin_low and self._confirm_emergency_pin_state(side, True, line_clean)
        ):
            try:
                self.arduino_physical_emergency_by_side[side] = True
                self.arduino_alarm_active_by_side[side] = True
                self.arduino_last_status_ts_by_side[side] = time.time()
            except Exception:
                pass
            try:
                self.root.after(
                    0,
                    lambda s=side, l=line_clean: self._set_emergency_alert_state(
                        s, True, l
                    ),
                )
            except Exception:
                pass
            return

        emergency_was_active = bool(
            getattr(self, "emergency_alert_active_by_side", {}).get(side, False)
        )
        high_confirmed = (
            pin_high
            and (
                emergency_was_active
                or self._confirm_emergency_pin_state(side, False, line_clean)
            )
        )

        if explicit_off or high_confirmed:
            try:
                self.arduino_physical_emergency_by_side[side] = False
                self.arduino_last_status_ts_by_side[side] = time.time()
            except Exception:
                pass
            try:
                debounce = getattr(self, "emergency_pin_debounce_by_side", {})
                debounce[side] = {
                    "key": "HIGH",
                    "count": 0,
                    "first_ts": time.time(),
                }
            except Exception:
                pass

            try:
                self.root.after(
                    0,
                    lambda s=side, l=line_clean: self._set_emergency_alert_state(
                        s, False, l
                    ),
                )
            except Exception:
                pass
            return


    def _set_emergency_alert_state(self, side: str, active: bool, serial_line: str = "") -> None:
        """Atualiza a UI quando o Arduino informa emergência acionada/liberada."""
        side = self._normalize_reject_side(side)

        try:
            previous_active = bool(getattr(self, "emergency_alert_active_by_side", {}).get(side, False))
        except Exception:
            previous_active = False

        try:
            self.emergency_alert_active_by_side[side] = bool(active)
            self.emergency_last_change_ts_by_side[side] = time.time()
        except Exception:
            pass

        # Intertravamento somente na instância correspondente:
        # Linha 1 reage ao Lado A; Linha 2 reage ao Lado B.
        try:
            if side == self._get_active_reject_side():
                self._set_emergency_inspection_interlock(
                    bool(active),
                    side=side,
                    reason=serial_line,
                )
        except Exception as exc:
            try:
                self._append_reject_log(
                    f"Falha ao aplicar intertravamento da emergência Lado {side}: {exc}",
                    level="error",
                    force=True,
                )
            except Exception:
                pass

        if active:
            alert_text = f"🚨 BOTÃO DE EMERGÊNCIA ACIONADO - LADO {side} 🚨"
            try:
                self.status_var.set(alert_text)
                self.result_var.set(f"🚨 EMERGÊNCIA LADO {side}\nBotão de emergência acionado")
                self._update_result_style("ng")
            except Exception:
                pass

            # Faixa vermelha fixa no topo do software.
            try:
                if hasattr(self, "emergency_banner_var"):
                    self.emergency_banner_var.set(alert_text)
                banner = getattr(self, "emergency_banner_frame", None)
                if banner is not None:
                    banner.grid()
                    try:
                        banner.lift()
                    except Exception:
                        pass
            except Exception:
                pass

            try:
                self._show_emergency_alert_window(side=side, serial_line=serial_line)
            except Exception as exc:
                try:
                    self._append_reject_log(f"Falha ao abrir alerta de emergência: {exc}")
                except Exception:
                    pass

            # Alerta padrão do Tkinter apenas na primeira mudança para acionado.
            # O Toplevel vermelho continua persistente enquanto estiver acionado.
            if not previous_active:
                try:
                    self._append_reject_log(
                        f"🚨 Emergência física Lado {side} ACIONADA: {serial_line}",
                        level="warning",
                        force=True,
                    )
                except Exception:
                    pass
                try:
                    self.root.bell()
                except Exception:
                    pass
            return

        # Emergência liberada
        try:
            self.emergency_alert_active_by_side[side] = False
            self.emergency_last_change_ts_by_side[side] = time.time()
            self.emergency_last_line_by_side[side] = serial_line
        except Exception:
            pass

        try:
            self.status_var.set(
                f"✅ Emergência física Lado {side} LIBERADA. "
                "Inspeção permanece DESLIGADA; rearme manual necessário."
            )
            self.result_var.set("Emergência liberada — inspeção desligada")
            self._update_result_style("neutral")
        except Exception:
            pass

        try:
            # Cada instância controla apenas o Arduino correspondente à sua linha.
            # Mesmo assim, só oculta a faixa quando não há emergência ativa no lado da janela.
            active_side = self._get_active_reject_side()
            active_for_window = bool(
                getattr(self, "emergency_alert_active_by_side", {}).get(active_side, False)
            )
            if not active_for_window:
                banner = getattr(self, "emergency_banner_frame", None)
                if banner is not None:
                    banner.grid_remove()
                if hasattr(self, "emergency_banner_var"):
                    self.emergency_banner_var.set("")
        except Exception:
            pass

        try:
            self._close_emergency_alert_window(side=side)
        except Exception:
            pass

        try:
            stale = getattr(self, "emergency_alert_window_by_side", {}).get(side)
            if stale is not None:
                try:
                    stale.grab_release()
                except Exception:
                    pass
                try:
                    if stale.winfo_exists():
                        stale.destroy()
                except Exception:
                    pass
            self.emergency_alert_window_by_side[side] = None
        except Exception:
            pass

        try:
            self._append_reject_log(
                f"Emergência Lado {side} LIBERADA pela serial: {serial_line}",
                force=True,
            )
        except Exception:
            pass


    def _show_emergency_alert_window(self, side: str = "A", serial_line: str = "") -> None:
        """Mostra alerta visual persistente enquanto o botão de emergência estiver acionado."""
        side = self._normalize_reject_side(side)

        try:
            current = getattr(self, "emergency_alert_window_by_side", {}).get(side)
            if current is not None and current.winfo_exists():
                current.lift()
                current.focus_force()
                return
        except Exception:
            pass

        win = tk.Toplevel(self.root)
        self.emergency_alert_window_by_side[side] = win
        win.title(f"EMERGÊNCIA LADO {side}")
        win.configure(bg="#7f1d1d")
        win.resizable(False, False)

        try:
            win.attributes("-topmost", True)
            win.transient(self.root)
        except Exception:
            pass

        frame = tk.Frame(win, bg="#7f1d1d", padx=34, pady=28)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text="🚨 BOTÃO DE EMERGÊNCIA ACIONADO",
            bg="#7f1d1d",
            fg="#ffffff",
            font=("Segoe UI", 22, "bold"),
            justify="center",
            anchor="center",
        ).pack(fill="x", pady=(0, 18))

        tk.Label(
            frame,
            text=(
                f"Lado {side}: o botão de emergência está acionado.\n\n"
                "Verifique a máquina e libere o botão físico de emergência para continuar."
            ),
            bg="#7f1d1d",
            fg="#fee2e2",
            font=("Segoe UI", 13, "bold"),
            wraplength=620,
            justify="center",
            anchor="center",
        ).pack(fill="x", pady=(0, 14))

        if serial_line:
            tk.Label(
                frame,
                text=f"Sinal recebido do Arduino: {serial_line}",
                bg="#7f1d1d",
                fg="#fecaca",
                font=("Consolas", 10, "bold"),
                justify="center",
                anchor="center",
            ).pack(fill="x", pady=(0, 14))

        tk.Label(
            frame,
            text=f"Este alerta fecha automaticamente quando o Arduino enviar EMERGENCY_{side}_OFF.",
            bg="#7f1d1d",
            fg="#ffffff",
            font=("Segoe UI", 10),
            wraplength=620,
            justify="center",
            anchor="center",
        ).pack(fill="x", pady=(0, 0))

        try:
            self._center_andon_alarm_window(win, 760, 340)
        except Exception:
            try:
                win.geometry("760x340")
            except Exception:
                pass

        # Não fecha pelo X enquanto o botão continuar acionado.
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

        def _keep_emergency_alert_on_top():
            try:
                if bool(getattr(self, "emergency_alert_active_by_side", {}).get(side, False)) and win.winfo_exists():
                    win.attributes("-topmost", True)
                    win.lift()
                    win.after(1000, _keep_emergency_alert_on_top)
            except Exception:
                pass

        try:
            win.after(1000, _keep_emergency_alert_on_top)
        except Exception:
            pass


    def _close_emergency_alert_window(self, side: str = "A") -> None:
        """Fecha o alerta de emergência quando o Arduino informar liberação."""
        side = self._normalize_reject_side(side)
        try:
            win = getattr(self, "emergency_alert_window_by_side", {}).get(side)
            if win is not None and win.winfo_exists():
                try:
                    win.grab_release()
                except Exception:
                    pass
                win.destroy()
        except Exception:
            pass
        try:
            self.emergency_alert_window_by_side[side] = None
        except Exception:
            pass


    def _start_reject_serial_writer_threads(self) -> None:
        """Inicia uma thread de envio por lado para não travar câmera/inspeção."""
        try:
            for side in ("A", "B"):
                if side in getattr(self, "reject_serial_writer_threads", {}) and self.reject_serial_writer_threads[side].is_alive():
                    continue
                t = threading.Thread(target=self._reject_serial_writer_loop, args=(side,), daemon=True)
                self.reject_serial_writer_threads[side] = t
                t.start()
        except Exception as exc:
            try:
                self._append_reject_log(f"Erro ao iniciar fila serial: {exc}")
            except Exception:
                pass


    def _reject_serial_writer_loop(self, side: str) -> None:
        """Consome a fila serial do lado informado.

        Esta thread pode esperar COM/Arduino se necessário, mas a tela e a câmera
        continuam livres para reconhecer a próxima peça.
        """
        side = self._normalize_reject_side(side)
        q = getattr(self, "reject_serial_queues", {}).get(side)
        if q is None:
            return

        while not getattr(self, "reject_serial_writer_stop_event", threading.Event()).is_set():
            try:
                command, label, retry = q.get(timeout=0.2)
            except queue.Empty:
                continue
            except Exception:
                time.sleep(0.05)
                continue

            try:
                self._send_serial_command_direct(command, label=label, retry=retry, side=side)
            except Exception as exc:
                try:
                    self._append_reject_log(f"ERRO FILA SERIAL Lado {side} {label}: {exc}")
                except Exception:
                    pass
            finally:
                try:
                    q.task_done()
                except Exception:
                    pass


    def _send_serial_command_direct(self, command: str, label: str = "SERIAL", retry: bool = True, side: str | None = None) -> bool:
        """Envia de fato pela serial. Usado somente pela thread da fila."""
        command = str(command or "").strip().upper()
        if not command:
            return False

        side = self._normalize_reject_side(side)

        def try_write_once(force_connect: bool = False) -> tuple[bool, str]:
            ok, msg = self._ensure_reject_serial(side=side, force=force_connect)
            if not ok:
                return False, msg

            try:
                write_ok, write_msg = self._write_serial_locked(
                    side,
                    command,
                    allow_while_closing=self._serial_command_allowed_while_closing(command),
                )
                if not write_ok:
                    return False, write_msg
                return True, msg
            except Exception as exc:
                err = str(exc)
                self.reject_serial_last_error_by_side[side] = err
                self.reject_serial_last_error = err
                try:
                    ser_obj = getattr(self, "reject_serials", {}).get(side)
                    if ser_obj is not None:
                        ser_obj.close()
                except Exception:
                    pass
                try:
                    self.reject_serials[side] = None
                    self.reject_serial_connected_by_side[side] = False
                except Exception:
                    pass
                self._update_reject_serial_status_var()
                return False, err

        ok, msg = try_write_once(force_connect=False)
        if not ok and retry:
            # Reconexão somente na thread da fila, nunca na thread da câmera/UI.
            self._append_reject_log(f"{label} Lado {side}: falhou ({msg}). Reconectando em segundo plano...")
            try:
                self.reject_serial_last_connect_attempt_ts_by_side[side] = 0.0
            except Exception:
                pass
            ok, msg = try_write_once(force_connect=True)

        if ok:
            self._append_reject_log(f"TX Lado {side} {label} -> {command} | {msg}")
            self._update_reject_serial_status_var()
            return True

        self._append_reject_log(f"Falha TX Lado {side} {label} -> {command}: {msg}")
        self._update_reject_serial_status_var()
        return False


    def _send_serial_command_now(self, command: str, label: str = "SERIAL", retry: bool = True, side: str | None = None) -> bool:
        """Coloca comando serial na fila e retorna imediatamente.

        Esse método foi alterado para evitar travamento durante produção:
        a câmera/inspeção nunca espera Arduino, flush, COM ocupada ou reconnect.
        """
        command = str(command or "").strip().upper()
        if not command:
            self._append_reject_log(f"{label}: comando vazio. Nada enviado.")
            return False
        if bool(getattr(self, "_application_closing", False)) and not self._serial_command_allowed_while_closing(command):
            return False

        side = self._normalize_reject_side(side)
        try:
            self._start_reject_serial_writer_threads()
        except Exception:
            pass

        try:
            q = getattr(self, "reject_serial_queues", {}).get(side)
            if q is None:
                raise RuntimeError(f"Fila serial do lado {side} indisponível")
            if q.full():
                try:
                    q.get_nowait()
                    q.task_done()
                    self._append_reject_log(f"Fila Lado {side} cheia: comando antigo descartado para manter tempo real.")
                except Exception:
                    pass
            q.put_nowait((command, label, bool(retry)))
            self._append_reject_log(f"FILA Lado {side} {label} -> {command}")
            return True
        except Exception as exc:
            self.reject_serial_last_error_by_side[side] = str(exc)
            self.reject_serial_last_error = str(exc)
            self._append_reject_log(f"Falha ao enfileirar Lado {side} {label} -> {command}: {exc}")
            return False


    def _start_reject_scheduler_thread(self) -> None:
        """Inicia um agendador único para REJEITO_ON/OFF.

        Antes era criada uma thread para cada ON e outra para cada OFF. Em teste
        rápido isso gerava centenas de threads e podia congelar a tela. Agora
        existe apenas uma thread agendadora usando fila por horário.
        """
        try:
            if getattr(self, "reject_scheduler_thread", None) is not None and self.reject_scheduler_thread.is_alive():
                return

            import heapq

            if not hasattr(self, "reject_scheduler_heap") or self.reject_scheduler_heap is None:
                self.reject_scheduler_heap = []
            if not hasattr(self, "reject_scheduler_lock") or self.reject_scheduler_lock is None:
                self.reject_scheduler_lock = threading.Lock()
            if not hasattr(self, "reject_scheduler_wakeup") or self.reject_scheduler_wakeup is None:
                self.reject_scheduler_wakeup = threading.Event()
            if not hasattr(self, "reject_scheduler_stop_event") or self.reject_scheduler_stop_event is None:
                self.reject_scheduler_stop_event = threading.Event()
            if not hasattr(self, "reject_scheduler_seq"):
                self.reject_scheduler_seq = 0

            self.reject_scheduler_thread = threading.Thread(
                target=self._reject_scheduler_loop,
                name="TuboVisionRejectScheduler",
                daemon=True,
            )
            self.reject_scheduler_thread.start()
            self._append_reject_log("Agendador único de rejeito iniciado.", level="debug")
        except Exception as exc:
            self._append_reject_log(f"Erro ao iniciar agendador de rejeito: {exc}", level="warning", force=True)


    def _schedule_reject_serial_action(
        self,
        due_ts: float,
        side: str,
        command: str,
        label: str,
        retry: bool = True,
    ) -> None:
        """Agenda comando serial sem criar thread por peça."""
        try:
            import heapq
            self._start_reject_scheduler_thread()
            with self.reject_scheduler_lock:
                self.reject_scheduler_seq = int(getattr(self, "reject_scheduler_seq", 0) or 0) + 1
                heapq.heappush(
                    self.reject_scheduler_heap,
                    (float(due_ts), int(self.reject_scheduler_seq), self._normalize_reject_side(side), str(command).upper(), str(label), bool(retry)),
                )
            self.reject_scheduler_wakeup.set()
        except Exception as exc:
            self._append_reject_log(f"Falha ao agendar {label}: {exc}", level="warning", force=True)


    def _reject_scheduler_loop(self) -> None:
        """Thread única que dispara REJEITO_ON/OFF no momento certo."""
        import heapq
        while not getattr(self, "reject_scheduler_stop_event", threading.Event()).is_set():
            wait_time = 0.5
            item = None
            try:
                with self.reject_scheduler_lock:
                    if self.reject_scheduler_heap:
                        due_ts, seq, side, command, label, retry = self.reject_scheduler_heap[0]
                        now = time.time()
                        if due_ts <= now:
                            item = heapq.heappop(self.reject_scheduler_heap)
                        else:
                            wait_time = max(0.01, min(0.5, due_ts - now))

                if item is not None:
                    _due_ts, _seq, side, command, label, retry = item
                    atraso_ms = int(max(0.0, (time.time() - float(_due_ts)) * 1000.0))
                    if atraso_ms > 120:
                        self._append_reject_log(
                            f"{label}: disparo atrasou {atraso_ms}ms no agendador",
                            level="warning",
                            force=True,
                        )
                    self._send_serial_command_now(command, label=label, retry=retry, side=side)
                    continue

                self.reject_scheduler_wakeup.wait(wait_time)
                self.reject_scheduler_wakeup.clear()
            except Exception as exc:
                self._append_reject_log(f"Erro no agendador de rejeito: {exc}", level="warning", force=True)
                time.sleep(0.05)


    def _send_reject_command_now(self, piece_id: int | str | None = None):
        """Aciona a mão de rejeito pelo padrão REJEITO_ON/REJEITO_OFF.

        Sem criar thread por peça. Usado para teste manual e compatibilidade.
        Para produção automática, _schedule_reject_command_if_needed() já agenda ON/OFF.
        """
        if not self._is_reject_hand_enabled():
            self._append_reject_log(
                "Envio bloqueado: mão de rejeito está DESATIVADA. Comando NG não enviado.",
                level="warning",
                force=True,
            )
            return

        side = self._get_active_reject_side()
        activation = self._get_reject_activation_seconds()
        label_id = f" ID {piece_id}" if piece_id is not None else ""

        ok = self._send_serial_command_now("REJEITO_ON", label=f"REJEITO_ON{label_id}", retry=True, side=side)

        if ok:
            self._append_reject_log(
                f"REJEITO_ON enviado para o lado {side}{label_id}. Braço ficará ligado por {activation:.1f}s.",
                force=True,
            )
            try:
                mensagem = f"[REJEITO] Lado {side}{label_id}: ON por {activation:.1f}s"
                self.root.after(0, lambda msg=mensagem: self.status_var.set(msg))
            except Exception:
                pass

            off_ts = time.time() + max(0.1, float(activation))
            self._schedule_reject_serial_action(
                off_ts,
                side,
                "REJEITO_OFF",
                f"REJEITO_OFF{label_id}",
                retry=True,
            )
        else:
            try:
                self.root.after(0, lambda: self.status_var.set(
                    self.status_var.get() + f"\n[REJEITO] USB/Serial indisponível para acionar NG do lado {side}"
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


    def _send_andon_command_sequence_async(self, commands: list[tuple[str, str]], delay_sec: float = 0.15, side: str | None = None) -> None:
        """Envia uma sequência curta de comandos ANDON sem travar a interface."""
        send_side = self._normalize_reject_side(side)

        def worker():
            for idx, (cmd, lbl) in enumerate(commands):
                try:
                    self._send_serial_command_now(cmd, label=lbl, retry=True, side=send_side)
                except Exception as exc:
                    try:
                        self._append_reject_log(f"Falha ao enviar {lbl} para lado {send_side}: {exc}")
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

        # Aciona o ANDON no Arduino do lado ativo desta janela.
        # Agora cada lado possui seu próprio comando:
        # Lado A -> ALARME_A_ON | Lado B -> ALARME_B_ON
        andon_side = self._get_active_reject_side()
        self._send_andon_command_sequence_async(
            [
                (self._get_andon_on_command_for_side(andon_side), f"ANDON_{andon_side}_ON"),
            ],
            delay_sec=0.15,
            side=andon_side,
        )

        self._show_andon_alarm_window(
            rejected_total,
            reason=reason,
            consecutive_count=consecutive_ng,
            consecutive_threshold=consecutive_threshold,
            total_threshold=total_threshold,
        )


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

        # Libera o ANDON no Arduino do lado ativo desta janela.
        andon_side = self._get_active_reject_side()
        self._send_andon_command_sequence_async(
            [
                (self._get_andon_off_command_for_side(andon_side), f"ANDON_{andon_side}_OFF"),
            ],
            delay_sec=0.15,
            side=andon_side,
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
                "NG ignorado: resultado reprovado sem ID de peça confirmado. Braço NG não acionado."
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
        side = self._get_active_reject_side()
        activation = self._get_reject_activation_seconds()

        self._append_reject_log(
            f"NG confirmado. Agendando REJEITO_ON/OFF no lado {side} em {delay:.1f}s para ID {final_piece_id}. "
            f"Braço ligado por {activation:.1f}s."
        )

        try:
            self.status_var.set(
                self.status_var.get() + f"\n[REJEITO] Lado {side} agendado em {delay:.1f}s | ON por {activation:.1f}s | ID {final_piece_id}"
            )
        except Exception:
            pass

        # Produção sem delay de UI:
        # agenda ON/OFF em uma única thread agendadora, sem criar uma thread por peça.
        now = time.time()
        on_ts = now + max(0.0, float(delay))
        off_ts = on_ts + max(0.1, float(activation))
        label_id = f"ID {final_piece_id}"
        self._schedule_reject_serial_action(on_ts, side, "REJEITO_ON", f"REJEITO_ON {label_id}", retry=True)
        self._schedule_reject_serial_action(off_ts, side, "REJEITO_OFF", f"REJEITO_OFF {label_id}", retry=True)


from ._common import *


class USBMonitorServiceMixin:

    def _register_usb_monitor_state(self, key: str, ok: bool, message: str) -> tuple[bool, str]:
        """Atualiza contadores anti-falso-positivo do monitor USB."""
        try:
            fail_counts = getattr(self, "usb_monitor_fail_counts", {})
            ok_counts = getattr(self, "usb_monitor_ok_counts", {})
            active = getattr(self, "usb_monitor_alert_active", {})
            ever_ok = getattr(self, "usb_monitor_ever_ok", {})
            fail_threshold = int(getattr(self, "usb_monitor_fail_threshold", 8) or 8)
            recover_threshold = int(getattr(self, "usb_monitor_recover_threshold", 2) or 2)
            if ok:
                ever_ok[key] = True
                ok_counts[key] = int(ok_counts.get(key, 0)) + 1
                fail_counts[key] = 0
                # Se a leitura atual está OK, não pode continuar como ALERTA.
                # Antes o painel podia mostrar "ALERTA: ... OK - porta detectada"
                # porque aguardava 2 leituras de recuperação. Isso gerava falso erro,
                # principalmente quando a Linha 2 abria e a Linha 1 já segurava uma COM.
                if bool(active.get(key, False)):
                    active[key] = False
                    self._append_reject_log(f"USB recuperado: {message}")
                return False, message

            fail_counts[key] = int(fail_counts.get(key, 0)) + 1
            ok_counts[key] = 0

            # Antes do primeiro OK real, não abrimos popup: mostramos só VERIFICANDO.
            # Isso evita falso alerta quando o Windows ainda está montando as COMs/câmeras.
            if bool(ever_ok.get(key, False)) and fail_counts[key] >= fail_threshold:
                active[key] = True
            return bool(active.get(key, False)), message
        except Exception:
            return (not ok), message


    def _notify_usb_monitor_alert(self, key: str, title: str, message: str) -> None:
        """Mostra alerta USB somente na Linha 1, com cooldown para não repetir popup."""
        try:
            if int(self._get_current_line_number()) != 1:
                return
        except Exception:
            pass
        now = time.time()
        cooldown = float(getattr(self, "usb_monitor_alert_cooldown_sec", 45.0) or 45.0)
        last = float(getattr(self, "usb_monitor_last_alert_ts", {}).get(key, 0.0) or 0.0)
        if (now - last) < cooldown:
            return
        try:
            self.usb_monitor_last_alert_ts[key] = now
        except Exception:
            pass
        try:
            self._safe_set_status(message)
        except Exception:
            pass
        try:
            self.root.after(0, lambda: messagebox.showwarning(title, message, parent=self.root))
        except Exception:
            pass


    def _get_windows_camera_devices(self) -> list[str]:
        """Lista câmeras reconhecidas pelo Windows sem abrir a captura.

        Esse método é usado pelo Monitor USB para evitar falso negativo.
        O OpenCV pode falhar ao abrir um índice quando a câmera já está em uso
        por outra linha, mas o Gerenciador de Dispositivos continua mostrando
        a câmera conectada. Por isso, para presença física USB, a fonte mais
        segura é a listagem do Windows.
        """
        devices: list[str] = []
        if os.name != "nt":
            return devices
        try:
            ps_cmd = (
                "Get-CimInstance Win32_PnPEntity | "
                "Where-Object { "
                "$_.Name -match 'camera|webcam|intelbras|usb video' -or "
                "$_.PNPClass -eq 'Camera' -or $_.ClassGuid -eq '{ca3e7ab9-b4c3-4ae6-8251-579ef933890f}' "
                "} | Select-Object -ExpandProperty Name"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=2,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for line in (proc.stdout or "").splitlines():
                name = line.strip()
                if not name:
                    continue

                # O Windows pode listar dispositivos de áudio associados à câmera,
                # como "Microfone (Intelbras FHD...)". O TuboVision não usa
                # microfone, então esses itens não devem aparecer no Monitor USB.
                lower_name = name.lower()
                if any(term in lower_name for term in (
                    "microfone",
                    "microphone",
                    "audio",
                    "áudio",
                    "som",
                    "speaker",
                    "alto-falante",
                )):
                    continue

                # Não remover duplicados: duas câmeras iguais aparecem com o mesmo nome
                # no Windows (ex.: duas Intelbras FHD WC1080P). Se deduplicar pelo nome,
                # o sistema acha que só existe uma câmera e gera falso alerta para a Câmera 1.
                if name:
                    devices.append(name)
        except Exception:
            pass
        return devices


    def _check_camera_index_usb_health(self, camera_index: int, windows_camera_devices: list[str] | None = None) -> tuple[bool, str]:
        """Verifica uma câmera específica sem abrir outra captura OpenCV.

        Regra de produção lisa:
        - a câmera da janela atual usa o frame já recebido pela thread da câmera;
        - a câmera da Linha 2 usa o heartbeat/PID da Linha 2;
        - câmera em espera usa apenas a listagem do Windows.

        Importante: este monitor NÃO chama cv2.VideoCapture para testar índices,
        porque isso disputa USB/driver com a câmera ao vivo e causa travadinhas.
        """
        try:
            idx = int(camera_index)
        except Exception:
            idx = -1

        windows_camera_devices = windows_camera_devices if windows_camera_devices is not None else self._get_windows_camera_devices()
        windows_count = len(windows_camera_devices or [])

        try:
            current_idx = int(self.selected_camera.get())
        except Exception:
            current_idx = -1

        line2_idx = self._get_line_2_camera_index_if_running()

        if idx == current_idx:
            ok, msg = self._check_camera_usb_health()
            if ok:
                return True, f"Câmera {idx}: OK - em uso nesta linha"
            if idx >= 0 and windows_count > idx:
                return False, f"Câmera {idx}: detectada no Windows, mas sem frame no app"
            return False, msg

        if line2_idx is not None and idx == int(line2_idx):
            return True, f"Câmera {idx}: OK - em uso pela Linha 2"

        if idx >= 0 and windows_count > idx:
            return True, f"Câmera {idx}: OK - detectada no Windows"

        if idx >= 0:
            return False, f"Câmera {idx}: não detectada no Windows"
        return False, "Câmera: índice inválido"


    def _check_camera_usb_health(self) -> tuple[bool, str]:
        """Verifica se a câmera da janela atual ainda está entregando frames."""
        try:
            selected = int(self.selected_camera.get())
        except Exception:
            selected = -1
        now = time.time()
        ts = float(getattr(self, "camera_latest_frame_ts", 0.0) or 0.0)
        age = now - ts if ts > 0 else 999.0
        last_error = str(getattr(self, "camera_last_error", "") or "").strip()
        try:
            with self.camera_io_lock:
                cam_mgr = getattr(self.inspector, "camera", None)
                cap = getattr(cam_mgr, "cap", None)
                is_open = bool(cap is not None and getattr(cap, "isOpened", lambda: False)())
        except Exception:
            is_open = False
        if not is_open:
            return False, f"Câmera {selected}: não está aberta no Windows/OpenCV"
        if age > 8.0:
            detail = f"último frame há {age:.1f}s"
            if last_error:
                detail += f" | {last_error}"
            return False, f"Câmera {selected}: sem resposta ({detail})"
        if last_error and ("desconect" in last_error.lower() or "falha" in last_error.lower() or "preto" in last_error.lower()):
            return False, f"Câmera {selected}: instável ({last_error})"
        return True, f"Câmera {selected}: OK"


    def _check_arduino_usb_health(self, side: str, real_ports: set[str] | None = None) -> tuple[bool, str]:
        """Verifica se a COM configurada para o Arduino está saudável.

        Regra anti-falso-falha:
        - se a serial já está aberta no próprio app, considera OK mesmo que a listagem do Windows oscile;
        - se a COM aparece no Windows, considera OK mesmo que a linha atual não esteja usando essa serial;
        - só considera falha quando a COM não aparece e não existe conexão serial aberta.
        """
        side = self._normalize_reject_side(side)
        key = "A" if side == "A" else "B"
        port = str(self._get_reject_port_for_side(key) or "").strip().upper().replace(" ", "")
        real_ports = real_ports if real_ports is not None else self._get_real_serial_ports_present()

        try:
            ser_obj = getattr(self, "reject_serials", {}).get(key)
            is_open = bool(ser_obj is not None and getattr(ser_obj, "is_open", False))
        except Exception:
            is_open = False

        if is_open:
            return True, f"Arduino {key} ({port}): OK - serial aberta"

        if port and port in real_ports:
            return True, f"Arduino {key} ({port}): OK - porta detectada"

        # Se estava marcado como conectado recentemente, não acusa queda imediata.
        # Deixa os contadores do monitor confirmarem antes de mostrar alerta.
        try:
            if bool(getattr(self, "reject_serial_connected_by_side", {}).get(key, False)):
                return True, f"Arduino {key} ({port}): OK - conexão recente ativa"
        except Exception:
            pass

        if not port:
            return False, f"Arduino {key}: COM não configurada"
        return False, f"Arduino {key} ({port}): COM não apareceu na leitura do Windows"


    def _build_usb_device_checks(self) -> list[tuple[str, str, bool, str]]:
        """Monta a lista dos 4 dispositivos críticos sem atualizar UI.

        Dispositivos esperados no projeto:
        - Câmera 0
        - Câmera 1
        - Arduino Lado A
        - Arduino Lado B
        """
        real_ports = self._get_real_serial_ports_present()
        windows_cameras = self._get_windows_camera_devices()

        checks: list[tuple[str, str, bool, str]] = []

        camera_indices = [0, 1]
        try:
            current_idx = int(self.selected_camera.get())
            if current_idx not in camera_indices:
                camera_indices.append(current_idx)
        except Exception:
            pass

        line2_idx = self._get_line_2_camera_index_if_running()
        if line2_idx is not None and int(line2_idx) not in camera_indices:
            camera_indices.append(int(line2_idx))

        for idx in sorted(set(camera_indices)):
            cam_ok, cam_msg = self._check_camera_index_usb_health(idx, windows_camera_devices=windows_cameras)
            checks.append((f"camera_{idx}", f"Câmera {idx} USB", cam_ok, cam_msg))

        arduino_a_ok, arduino_a_msg = self._check_arduino_usb_health("A", real_ports=real_ports)
        checks.append(("arduino_a", "Arduino Lado A", arduino_a_ok, arduino_a_msg))

        arduino_b_ok, arduino_b_msg = self._check_arduino_usb_health("B", real_ports=real_ports)
        checks.append(("arduino_b", "Arduino Lado B", arduino_b_ok, arduino_b_msg))

        if windows_cameras:
            # Linha informativa, sem participar dos alertas.
            checks.append(("info_windows_cameras", "Câmeras Windows", True, "USB câmeras Windows: " + ", ".join(windows_cameras[:3])))

        return checks


    def _format_usb_monitor_lines(self, checks: list[tuple[str, str, bool, str]], manual: bool) -> tuple[str, list[tuple[str, str, str]]]:
        """Formata o painel USB.

        manual=True: mostra resultado imediato, sem ficar preso em VERIFICANDO.
        manual=False: usa contadores anti-falso-positivo para alertas reais.
        """
        visible_lines: list[str] = []
        active_alerts: list[tuple[str, str, str]] = []

        for key, label, ok, msg in checks:
            if key == "info_windows_cameras":
                visible_lines.append(msg)
                continue

            if manual:
                # Clique manual deve trazer diagnóstico claro na hora: OK ou ALERTA.
                if ok:
                    prefix = "OK"
                    try:
                        self.usb_monitor_ever_ok[key] = True
                        self.usb_monitor_alert_active[key] = False
                        self.usb_monitor_fail_counts[key] = 0
                        self.usb_monitor_ok_counts[key] = max(1, int(self.usb_monitor_ok_counts.get(key, 0)))
                    except Exception:
                        pass
                else:
                    prefix = "ALERTA"
                    active_alerts.append((key, label, msg))
                visible_lines.append(f"{prefix}: {msg}")
                continue

            alert_active, stable_msg = self._register_usb_monitor_state(key, ok, msg)
            if ok:
                # Leitura atual OK sempre vence qualquer alerta antigo.
                prefix = "OK"
            elif alert_active:
                prefix = "ALERTA"
                active_alerts.append((key, label, stable_msg))
            else:
                # Falha ainda não confirmada: mantém como verificando, mas só no ciclo automático.
                prefix = "VERIFICANDO"
            visible_lines.append(f"{prefix}: {stable_msg}")

        return "\n".join(visible_lines), active_alerts


    def _run_usb_device_monitor_manual_async(self) -> None:
        """Executa a verificação USB ao clicar no botão, sem travar a interface."""
        try:
            self._safe_set_tk_var(self.usb_monitor_status_var, "Verificando conexões USB agora...")
        except Exception:
            pass

        def worker():
            self._run_usb_device_monitor_once(manual=True)

        threading.Thread(target=worker, daemon=True).start()


    def _run_usb_device_monitor_once(self, manual: bool = False) -> None:
        """Verifica câmeras e Arduinos.

        - manual=True: resultado imediato no painel quando o operador clicar.
        - manual=False: monitoramento silencioso; só interrompe com alerta se a queda for confirmada.
        """
        if not bool(getattr(self, "usb_monitor_enabled", True)):
            return
        try:
            checks = self._build_usb_device_checks()
            status_text, active_alerts = self._format_usb_monitor_lines(checks, manual=manual)

            if manual:
                try:
                    self._append_reject_log("USB verificação manual resultado: " + status_text.replace("\n", " | "))
                except Exception:
                    pass
                # No clique, sempre mostra o resultado final imediatamente.
                self._safe_set_tk_var(self.usb_monitor_status_var, status_text)
                if active_alerts:
                    self._safe_set_status("ALERTA USB: há dispositivo sem resposta")
                    resumo = "\n".join(f"- {msg}" for _key, _label, msg in active_alerts)
                    self._append_reject_log("USB verificação manual com alerta: " + resumo.replace("\n", " | "))
                    # Pop-up de falha USB fica centralizado na Linha 1, que é a tela principal.
                    # Na Linha 2, o painel mostra o diagnóstico, mas não interrompe o operador.
                    try:
                        if int(self._get_current_line_number()) == 1:
                            self.root.after(0, lambda resumo=resumo: messagebox.showwarning(
                                "Alerta USB - verificação manual",
                                "Um ou mais dispositivos USB críticos não responderam.\n\n"
                                f"{resumo}\n\n"
                                "Verifique cabo USB, porta USB, energia do hub e se outro programa não está usando a câmera ou COM.",
                                parent=self.root,
                            ))
                    except Exception:
                        pass
                else:
                    self._append_reject_log("USB verificação manual: todos os dispositivos críticos OK")
                    self._safe_set_status("Conexões USB verificadas: câmeras e Arduinos OK")
                return

            # No automático, não precisa ficar mudando o painel para VERIFICANDO.
            # Só atualiza o painel quando houver alerta confirmado ou quando ainda não há resultado manual.
            current_text = ""
            try:
                current_text = str(self.usb_monitor_status_var.get() or "")
            except Exception:
                current_text = ""

            if active_alerts or not current_text or "Clique" in current_text or "aguardando" in current_text.lower():
                self._safe_set_tk_var(self.usb_monitor_status_var, status_text)

            if active_alerts:
                self._safe_set_status("ALERTA USB: câmera ou Arduino sem resposta")
                for key, label, msg in active_alerts:
                    self._notify_usb_monitor_alert(
                        key,
                        f"Alerta USB - {label}",
                        "Dispositivo USB crítico sem resposta.\n\n"
                        f"{msg}\n\n"
                        "Verifique cabo USB, porta USB, energia do hub, Arduino/câmera e se outro programa não está usando a COM."
                    )
        except Exception as exc:
            try:
                self._safe_set_tk_var(self.usb_monitor_status_var, f"Monitor USB: erro ao verificar conexões: {exc}")
            except Exception:
                pass


    def _start_usb_device_monitor_loop(self) -> None:
        """Loop de monitor USB em thread separada para não travar a tela/câmera."""
        try:
            if bool(getattr(self, "usb_monitor_worker_running", False)):
                interval = int(getattr(self, "usb_monitor_interval_ms", 12000) or 12000)
                self.root.after(max(5000, interval), self._start_usb_device_monitor_loop)
                return
            self.usb_monitor_worker_running = True

            def worker():
                try:
                    self._run_usb_device_monitor_once()
                except Exception:
                    pass
                finally:
                    try:
                        self.usb_monitor_worker_running = False
                    except Exception:
                        pass

            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            try:
                self.usb_monitor_worker_running = False
            except Exception:
                pass
        try:
            interval = int(getattr(self, "usb_monitor_interval_ms", 12000) or 12000)
            self.root.after(max(5000, interval), self._start_usb_device_monitor_loop)
        except Exception:
            pass


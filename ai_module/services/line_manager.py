from ._common import *


class LineManagerMixin:

    def _acquire_single_instance_guard(self) -> bool:
        """Impede duas janelas da mesma linha/instância ao mesmo tempo.

        Exemplo:
        - Linha 1 / linha_1: só pode existir uma janela.
        - Linha 2 / linha_2: pode abrir junto, mas também só uma por linha.

        No Windows usamos Mutex nomeado, que é mais confiável que arquivo .lock.
        """
        try:
            instance_id = str(getattr(self.cfg.instance, "id", "") or "linha_1").strip().lower()
        except Exception:
            instance_id = "linha_1"

        safe_instance = re.sub(r"[^a-zA-Z0-9_\-]", "_", instance_id or "linha_1")
        mutex_name = f"Global\\TuboVision_{safe_instance}_single_instance"

        if os.name == "nt":
            try:
                import ctypes

                kernel32 = ctypes.windll.kernel32
                kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
                kernel32.CreateMutexW.restype = ctypes.c_void_p
                handle = kernel32.CreateMutexW(None, True, mutex_name)
                last_error = kernel32.GetLastError()

                # ERROR_ALREADY_EXISTS = 183
                if last_error == 183:
                    try:
                        kernel32.CloseHandle(handle)
                    except Exception:
                        pass
                    return False

                self._single_instance_mutex_handle = handle
                return True
            except Exception:
                pass

        # Fallback simples fora do Windows.
        try:
            lock_dir = Path(os.environ.get("TEMP") or str(self.cfg.root_dir / "logs"))
            lock_dir.mkdir(parents=True, exist_ok=True)
            lock_file = lock_dir / f"tubovision_{safe_instance}.lock"
            if lock_file.exists():
                try:
                    old_pid = int(lock_file.read_text(encoding="utf-8").strip() or "0")
                    if old_pid and old_pid != os.getpid():
                        return False
                except Exception:
                    return False
            lock_file.write_text(str(os.getpid()), encoding="utf-8")
            self._single_instance_lock_file = lock_file
            return True
        except Exception:
            return True


    def _get_system_monitors(self) -> list[dict]:
        """Retorna os monitores físicos do Windows com posição e tamanho.

        O Tkinter normalmente informa apenas a tela principal em winfo_screenwidth().
        Para abrir a Linha 2 no segundo monitor, usamos a API do Windows quando
        disponível. Se falhar, retorna somente o monitor atual como fallback.
        """
        try:
            import ctypes
            from ctypes import wintypes

            monitors: list[dict] = []

            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", wintypes.LONG),
                    ("top", wintypes.LONG),
                    ("right", wintypes.LONG),
                    ("bottom", wintypes.LONG),
                ]

            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", RECT),
                    ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD),
                ]

            MonitorEnumProc = ctypes.WINFUNCTYPE(
                wintypes.BOOL,
                wintypes.HMONITOR,
                wintypes.HDC,
                ctypes.POINTER(RECT),
                wintypes.LPARAM,
            )

            def _callback(hmonitor, _hdc, _lprect, _lparam):
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if ctypes.windll.user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                    rect = info.rcMonitor
                    monitors.append(
                        {
                            "x": int(rect.left),
                            "y": int(rect.top),
                            "width": int(rect.right - rect.left),
                            "height": int(rect.bottom - rect.top),
                            "primary": bool(info.dwFlags & 1),
                        }
                    )
                return True

            ctypes.windll.user32.EnumDisplayMonitors(0, 0, MonitorEnumProc(_callback), 0)

            if monitors:
                # Mantém o monitor principal primeiro e depois os demais da esquerda para direita.
                monitors.sort(key=lambda m: (0 if m.get("primary") else 1, m.get("x", 0), m.get("y", 0)))
                return monitors
        except Exception:
            pass

        try:
            return [
                {
                    "x": 0,
                    "y": 0,
                    "width": int(self.root.winfo_screenwidth()),
                    "height": int(self.root.winfo_screenheight()),
                    "primary": True,
                }
            ]
        except Exception:
            return [{"x": 0, "y": 0, "width": 1366, "height": 768, "primary": True}]


    def _configure_window(self):
        self.root.update_idletasks()

        monitors = self._get_system_monitors()
        current_line = self._get_current_line_number()

        # Regra de monitores da estação TuboVision:
        # - Linha 1 / Lado A permanece no monitor principal (Tela 2 no posto atual);
        # - Linha 2 / Lado B deve abrir no monitor físico mais à direita
        #   (Tela 1 no posto atual);
        # - o monitor intermediário fica reservado para a Dashboard.
        #
        # Importante: não usamos o índice da lista para a Linha 2, porque a lista
        # coloca o monitor principal primeiro. Em um arranjo 2 | 3 | 1 isso fazia
        # a Linha 2 cair na Tela 3.
        target_monitor = monitors[0]

        if current_line > 1 and len(monitors) > 1:
            primary_monitor = next(
                (monitor for monitor in monitors if monitor.get("primary")),
                monitors[0],
            )
            non_primary = [
                monitor
                for monitor in monitors
                if monitor is not primary_monitor
            ]

            if non_primary:
                # A Linha 2 é destinada à tela mais à direita do desktop virtual.
                target_monitor = max(
                    non_primary,
                    key=lambda monitor: (
                        int(monitor.get("x", 0)),
                        int(monitor.get("y", 0)),
                    ),
                )
            else:
                target_monitor = primary_monitor
        else:
            target_monitor = next(
                (monitor for monitor in monitors if monitor.get("primary")),
                monitors[0],
            )
        screen_width = int(target_monitor.get("width") or self.root.winfo_screenwidth())
        screen_height = int(target_monitor.get("height") or self.root.winfo_screenheight())
        monitor_x = int(target_monitor.get("x") or 0)
        monitor_y = int(target_monitor.get("y") or 0)

        self._target_monitor_geometry = (monitor_x, monitor_y, screen_width, screen_height)

        # Tela cheia real no monitor correto.
        # No Windows, attributes('-fullscreen') pode jogar a janela para o monitor principal.
        # Por isso usamos overrideredirect + geometria exata do monitor.
        try:
            self.root.state("normal")
        except Exception:
            pass

        try:
            self.root.overrideredirect(False)
        except Exception:
            pass

        self.root.geometry(f"{screen_width}x{screen_height}+{monitor_x}+{monitor_y}")
        self.root.minsize(900, 560)
        self.root.update_idletasks()

        try:
            self.root.overrideredirect(True)
            self.root.geometry(f"{screen_width}x{screen_height}+{monitor_x}+{monitor_y}")
        except Exception:
            try:
                self.root.attributes("-fullscreen", True)
            except Exception:
                try:
                    self.root.state("zoomed")
                except Exception:
                    pass

        # Modo produção com duas telas:
        # cada janela precisa permanecer acima do terminal/VSCode que abriu o sistema.
        # Mantemos topmost ativo para evitar que o terminal fique por cima da Linha 1
        # ou da Linha 2 depois de abrir uma nova instância.
        try:
            self.root.lift()
            self.root.focus_force()
            self.root.attributes("-topmost", True)
        except Exception:
            pass

        self.root.bind("<F11>", self._toggle_fullscreen)
        self.root.bind("<Escape>", self._exit_fullscreen)


    def _toggle_fullscreen(self, event=None):
        try:
            is_full = bool(self.root.overrideredirect())
        except Exception:
            is_full = False

        if is_full:
            try:
                self.root.overrideredirect(False)
                self.root.state("zoomed")
            except Exception:
                pass
            return

        try:
            x, y, w, h = getattr(self, "_target_monitor_geometry", (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()))
            self.root.state("normal")
            self.root.geometry(f"{w}x{h}+{x}+{y}")
            self.root.update_idletasks()
            self.root.overrideredirect(True)
            self.root.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            try:
                self.root.attributes("-fullscreen", True)
            except Exception:
                pass


    def _exit_fullscreen(self, event=None):
        try:
            self.root.overrideredirect(False)
        except Exception:
            pass
        try:
            self.root.attributes("-fullscreen", False)
            self.root.state("zoomed")
        except Exception:
            pass


    def _force_window_on_own_monitor(self):
        """Reaplica a tela cheia da janela atual no monitor correto.

        Usado depois de abrir uma nova linha para evitar que o terminal/VSCode
        fique por cima da Linha 1 ou que a janela atual perca a posição de tela cheia.
        """
        try:
            x, y, w, h = getattr(
                self,
                "_target_monitor_geometry",
                (0, 0, int(self.root.winfo_screenwidth()), int(self.root.winfo_screenheight())),
            )
            try:
                self.root.state("normal")
            except Exception:
                pass
            try:
                self.root.overrideredirect(False)
            except Exception:
                pass
            self.root.geometry(f"{int(w)}x{int(h)}+{int(x)}+{int(y)}")
            self.root.update_idletasks()
            try:
                self.root.overrideredirect(True)
            except Exception:
                pass
            self.root.geometry(f"{int(w)}x{int(h)}+{int(x)}+{int(y)}")
            self.root.lift()
            self.root.focus_force()
            self.root.attributes("-topmost", True)
        except Exception:
            pass


    def _get_line_2_camera_index_if_running(self) -> int | None:
        """Retorna a câmera usada pela Linha 2, quando a Linha 2 está viva."""
        try:
            running_file = self._get_line_running_file(2)
            if not running_file.exists():
                return None
            data = json.loads(running_file.read_text(encoding="utf-8"))
            pid = data.get("pid")
            if pid and not self._is_pid_alive(pid):
                return None
            cam = data.get("camera_index")
            if cam is None:
                return None
            return int(cam)
        except Exception:
            return None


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


    def _build_line_subprocess_env(self) -> dict:
        """Cria ambiente limpo para abrir a Linha 2 fora do PyInstaller.

        Quando a Linha 1 está dentro do Abrir_TuboVision.exe, o PyInstaller injeta
        variáveis temporárias de Tcl/Tk (pasta _MEI...). Se a Linha 2 for aberta
        usando o python.exe da .venv herdando essas variáveis, o Tkinter tenta
        carregar Tcl/Tk do executável empacotado e falha com erro de init.tcl.
        Por isso limpamos essas variáveis antes de chamar run_app.py.
        """
        env = os.environ.copy()
        for key in (
            "TCL_LIBRARY",
            "TK_LIBRARY",
            "TCLLIBPATH",
            "PYTHONHOME",
            "PYTHONPATH",
            "PYTHONEXECUTABLE",
            "PYTHONNOUSERSITE",
            "PYINSTALLER_STRICT_UNPACK_MODE",
            "_MEIPASS",
            "_PYI_APPLICATION_HOME_DIR",
            "_PYI_ARCHIVE_FILE",
            "_PYI_PARENT_PROCESS_LEVEL",
            "_PYI_SPLASH_IPC",
        ):
            env.pop(key, None)

        try:
            project_root = str(Path(self.cfg.root_dir).resolve().parent)
            env["TUBOVISION_PROJECT_ROOT"] = project_root
        except Exception:
            pass

        return env


    def _build_line_launch_command(self, line_number: int, instance_id: str, line_name: str, camera_index: int) -> list[str]:
        """Monta comando confiável para abrir outra instância da visão.

        O problema observado foi: abrindo pelo VSCode funcionava, mas abrindo pelo
        Abrir_TuboVision.exe a Linha 2 não subia. Para evitar depender de qual
        executável está rodando, a prioridade agora é abrir sempre o run_app.py
        real do projeto usando o Python da .venv quando ele existir. Assim a Linha 2
        usa exatamente o mesmo código atualizado que a Linha 1.
        """
        ai_module_dir = Path(self.cfg.root_dir).resolve()
        project_root = Path(os.environ.get("TUBOVISION_PROJECT_ROOT") or ai_module_dir.parent).resolve()
        run_app_path = ai_module_dir / "run_app.py"

        def _python_candidates() -> list[Path]:
            if os.name == "nt":
                return [
                    project_root / ".venv" / "Scripts" / "python.exe",
                    project_root / "venv" / "Scripts" / "python.exe",
                    ai_module_dir / ".venv" / "Scripts" / "python.exe",
                    ai_module_dir / "venv" / "Scripts" / "python.exe",
                ]
            return [
                project_root / ".venv" / "bin" / "python",
                project_root / "venv" / "bin" / "python",
                ai_module_dir / ".venv" / "bin" / "python",
                ai_module_dir / "venv" / "bin" / "python",
            ]

        args = [
            "--line", str(line_number),
            "--instance-id", instance_id,
            "--name", line_name,
            "--camera", str(camera_index),
        ]

        # Melhor caminho: fonte atual + Python da venv do projeto.
        if run_app_path.exists():
            for py in _python_candidates():
                try:
                    if py.exists():
                        return [str(py.resolve()), str(run_app_path), *args]
                except Exception:
                    pass

            # Durante desenvolvimento, usa o próprio Python atual.
            if not getattr(sys, "frozen", False):
                return [sys.executable, str(run_app_path), *args]

        # Fallback: se estiver empacotado como TuboVision.exe e aceitar argumentos.
        if getattr(sys, "frozen", False):
            return [sys.executable, *args]

        return [sys.executable, str(run_app_path), *args]


    def _choose_camera_for_new_line(self) -> int | None:
        """Escolhe a câmera da Linha 2 sem varredura pesada.

        Linha 1 usa a câmera escolhida pelo operador. Ao abrir a Linha 2,
        usamos a outra câmera principal (0 ou 1). Não abrimos várias câmeras
        para testar, porque isso trava o USB e a imagem ao vivo. A própria Linha 2
        confirma a abertura e, se falhar, a Linha 1 mostra a mensagem de erro.
        """
        try:
            current_camera = int(self.selected_camera.get())
        except Exception:
            try:
                current_camera = int(self.camera_manager.load_selected_index())
            except Exception:
                current_camera = 0

        try:
            self._refresh_camera_combo_from_indices([0, 1, current_camera])
        except Exception:
            pass

        return 1 if int(current_camera) == 0 else 0


    def _get_line_running_file(self, line_number: int = 2) -> Path:
        """Arquivo usado para indicar que uma linha está aberta/ativa."""
        try:
            config_dir = self.cfg.root_dir / "configs"
            config_dir.mkdir(parents=True, exist_ok=True)
            return config_dir / f"linha_{int(line_number)}.running.json"
        except Exception:
            return Path(f"linha_{int(line_number)}.running.json")


    def _write_current_line_running_marker(self):
        """Mantém um heartbeat simples para a Linha 2 aparecer como ativa na Linha 1."""
        try:
            current_line = self._get_current_line_number()
            if current_line != 2:
                return

            running_file = self._get_line_running_file(2)
            payload = {
                "line": 2,
                "instance_id": str(getattr(self.cfg.instance, "id", "linha_2")),
                "pid": os.getpid(),
                "updated_at": time.time(),
                "status": "running",
                "camera_index": int(self.selected_camera.get()) if hasattr(self, "selected_camera") else None,
            }
            running_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass


    def _remove_current_line_running_marker(self):
        """Remove o indicador da Linha 2 ao fechar a janela."""
        try:
            current_line = self._get_current_line_number()
            if current_line != 2:
                return

            running_file = self._get_line_running_file(2)
            if running_file.exists():
                running_file.unlink()
        except Exception:
            pass


    def _is_pid_alive(self, pid) -> bool:
        """Confirma se um processo ainda existe, sem depender do heartbeat da janela."""
        try:
            pid = int(pid or 0)
            if pid <= 0:
                return False
        except Exception:
            return False

        if os.name == "nt":
            try:
                import ctypes
                kernel32 = ctypes.windll.kernel32
                SYNCHRONIZE = 0x00100000
                PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                handle = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if not handle:
                    return False
                try:
                    WAIT_TIMEOUT = 258
                    return kernel32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
                finally:
                    kernel32.CloseHandle(handle)
            except Exception:
                pass

        try:
            os.kill(pid, 0)
            return True
        except Exception:
            return False


    def _is_line_2_running(self) -> bool:
        """Verifica se a Linha 2 está ativa para controlar o botão da Linha 1.

        Antes dependia apenas do heartbeat gravado pela Linha 2. Quando a janela
        era minimizada, trocada de tela ou ficava em outro monitor, o heartbeat
        podia atrasar e o botão sumia mesmo com a Linha 2 aberta. Agora o sistema
        também valida o PID do processo da Linha 2.
        """
        try:
            running_file = self._get_line_running_file(2)
            if not running_file.exists():
                return False

            data = json.loads(running_file.read_text(encoding="utf-8") or "{}")
            updated_at = float(data.get("updated_at") or 0.0)
            pid = data.get("pid")

            # Heartbeat recente: Linha 2 está ativa.
            if updated_at > 0 and (time.time() - updated_at) <= 20.0:
                return True

            # Heartbeat atrasado, mas processo ainda existe: Linha 2 continua aberta.
            if self._is_pid_alive(pid):
                return True

            # Processo não existe mais: remove marcador antigo para o botão sumir corretamente.
            try:
                running_file.unlink()
            except Exception:
                pass
            return False
        except Exception:
            return False


    def _refresh_close_line_2_button_visibility(self):
        """Mostra o botão Fechar Linha 2 somente quando a Linha 2 estiver ativa."""
        try:
            current_line = self._get_current_line_number()
            should_show = current_line == 1 and self._is_line_2_running()

            button_sets = (
                ("sidebar_buttons", "_close_line_2_nav_grid_info"),
            )

            for buttons_attr, info_attr in button_sets:
                try:
                    btn = getattr(self, buttons_attr, {}).get("fechar_linha_2")
                    if btn is None:
                        continue

                    if should_show:
                        info = getattr(self, info_attr, None)
                        if info:
                            btn.grid(**info)
                        else:
                            btn.grid(sticky="ew", padx=12, pady=5)
                    else:
                        btn.grid_remove()
                except Exception:
                    pass
        except Exception:
            pass


    def _get_line_close_request_file(self, line_number: int = 2) -> Path:
        """Arquivo usado para a Linha 1 pedir o fechamento remoto da Linha 2."""
        try:
            config_dir = self.cfg.root_dir / "configs"
            config_dir.mkdir(parents=True, exist_ok=True)
            return config_dir / f"fechar_linha_{int(line_number)}.request.json"
        except Exception:
            return Path(f"fechar_linha_{int(line_number)}.request.json")


    def _request_close_line_2_from_line_1(self):
        """Permite fechar a Linha 2 pela tela da Linha 1.

        A Linha 2 fica em outro monitor/tela. Para o operador não precisar ir até
        essa tela, a Linha 1 grava um pequeno pedido de fechamento em configs/.
        A Linha 2 verifica esse arquivo periodicamente e fecha com segurança.
        """
        current_line = self._get_current_line_number()

        # Se o operador clicar no botão dentro da própria Linha 2, fecha a janela atual.
        if current_line == 2:
            self.status_var.set("Fechando Linha 2...")
            try:
                self.root.after(50, self._on_close)
            except Exception:
                self._on_close()
            return

        if current_line != 1:
            messagebox.showwarning(
                "Fechar Linha 2",
                "Use este comando a partir da Linha 1.",
                parent=self.root,
            )
            return

        try:
            request_file = self._get_line_close_request_file(2)
            payload = {
                "action": "close",
                "line": 2,
                "requested_at": time.time(),
                "requested_by_pid": os.getpid(),
                "requested_by": "linha_1",
            }
            request_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            self.status_var.set("Pedido enviado para fechar a Linha 2")
            try:
                self.root.after(2500, self._refresh_close_line_2_button_visibility)
            except Exception:
                pass
            messagebox.showinfo(
                "Fechar Linha 2",
                "Pedido enviado. A Linha 2 será fechada automaticamente em alguns segundos.",
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror(
                "Fechar Linha 2",
                f"Não foi possível enviar o pedido para fechar a Linha 2.\n\nDetalhes: {exc}",
                parent=self.root,
            )


    def _start_remote_line_close_watchdog(self):
        """Inicia monitoramento para a Linha 2 fechar quando a Linha 1 solicitar."""
        self._last_line_close_request_seen_ts = 0.0
        try:
            self.root.after(900, self._check_remote_line_close_request)
        except Exception:
            pass


    def _check_remote_line_close_request(self):
        try:
            current_line = self._get_current_line_number()
            if current_line == 2:
                request_file = self._get_line_close_request_file(2)
                if request_file.exists():
                    data = json.loads(request_file.read_text(encoding="utf-8") or "{}")
                    requested_at = float(data.get("requested_at") or 0.0)
                    action = str(data.get("action") or "").strip().lower()

                    # Só aceita pedido recente para evitar que uma Linha 2 aberta depois
                    # feche por causa de arquivo antigo.
                    if (
                        action == "close"
                        and requested_at > float(getattr(self, "_last_line_close_request_seen_ts", 0.0) or 0.0)
                        and 0 <= (time.time() - requested_at) <= 20
                    ):
                        self._last_line_close_request_seen_ts = requested_at
                        self.status_var.set("Linha 2 recebeu pedido de fechamento pela Linha 1")
                        try:
                            request_file.unlink()
                        except Exception:
                            pass
                        try:
                            self._remove_current_line_running_marker()
                        except Exception:
                            pass
                        try:
                            self.root.after(50, self._on_close)
                        except Exception:
                            self._on_close()
                        return
        except Exception:
            pass

        try:
            self.root.after(900, self._check_remote_line_close_request)
        except Exception:
            pass


    def _read_last_log_lines(self, path: Path | None, max_chars: int = 2500) -> str:
        try:
            if path is None or not Path(path).exists():
                return ""
            text = Path(path).read_text(encoding="utf-8", errors="ignore")
            return text[-int(max_chars):].strip()
        except Exception:
            return ""


    def _verify_new_line_launch(self, proc, line_number: int, camera_index: int, log_path: Path | None, attempt: int = 1) -> None:
        """Confirma pela Linha 1 se a Linha 2 abriu de verdade.

        Não basta o Popen funcionar: o processo pode fechar logo em seguida por erro
        de argumento, câmera ocupada, venv ausente ou problema de importação. A Linha 2
        só é considerada aberta quando escreve o arquivo de heartbeat running.json.
        """
        try:
            running_file = self._get_line_running_file(line_number)
            if running_file.exists():
                try:
                    data = json.loads(running_file.read_text(encoding="utf-8") or "{}")
                except Exception:
                    data = {}
                updated_at = float(data.get("updated_at") or 0.0)
                pid = data.get("pid") or getattr(proc, "pid", None)
                status = str(data.get("status") or "").lower()

                if status == "running" and updated_at > 0 and (time.time() - updated_at) <= 12.0 and self._is_pid_alive(pid):
                    try:
                        self._append_reject_log(f"LINHA{line_number} confirmada: pid={pid} camera={camera_index} status={status}")
                    except Exception:
                        pass
                    self.status_var.set(f"Linha {line_number} aberta com sucesso | Câmera {camera_index}")
                    self._refresh_close_line_2_button_visibility()
                    try:
                        messagebox.showinfo(
                            f"Linha {line_number} aberta",
                            f"Linha {line_number} abriu com sucesso.\n\nCâmera usada: {camera_index}\nPID: {pid}",
                            parent=self.root,
                        )
                    except Exception:
                        pass
                    return

            # Se o processo fechou antes de confirmar, mostra motivo provável com log.
            if proc is not None and proc.poll() is not None:
                try:
                    self._append_reject_log(f"LINHA{line_number} falhou: processo fechou returncode={proc.returncode} camera={camera_index}")
                except Exception:
                    pass
                log_tail = self._read_last_log_lines(log_path)
                msg = (
                    f"A Linha {line_number} foi solicitada, mas o processo fechou antes de confirmar abertura.\n\n"
                    f"Câmera tentada: {camera_index}\n"
                    f"Código de saída: {proc.returncode}\n\n"
                )
                if log_tail:
                    msg += f"Últimas mensagens do log:\n{log_tail}"
                else:
                    msg += "Nenhum detalhe foi gravado no log. Verifique se a .venv existe e se a câmera está conectada."
                self.status_var.set(f"Falha ao abrir Linha {line_number}")
                try:
                    messagebox.showerror(f"Erro ao abrir Linha {line_number}", msg, parent=self.root)
                except Exception:
                    pass
                return

            # Aguarda mais algumas tentativas antes de considerar falha.
            if attempt < 8:
                try:
                    self._append_reject_log(f"LINHA{line_number} aguardando confirmação tentativa={attempt} pid={getattr(proc, 'pid', None)} camera={camera_index}")
                except Exception:
                    pass
                try:
                    self.root.after(1000, lambda: self._verify_new_line_launch(proc, line_number, camera_index, log_path, attempt + 1))
                except Exception:
                    pass
                return

            log_tail = self._read_last_log_lines(log_path)
            msg = (
                f"A Linha {line_number} foi iniciada, mas não confirmou abertura no tempo esperado.\n\n"
                f"Câmera tentada: {camera_index}\n"
                f"PID solicitado: {getattr(proc, 'pid', None)}\n\n"
                "Possíveis causas:\n"
                "- câmera ocupada ou desconectada;\n"
                "- arquivo app.py diferente do executável;\n"
                "- .venv/Python não encontrado;\n"
                "- erro interno ao abrir a segunda janela.\n"
            )
            if log_tail:
                msg += f"\nÚltimas mensagens do log:\n{log_tail}"
            self.status_var.set(f"Linha {line_number} sem confirmação de abertura")
            try:
                messagebox.showwarning(f"Linha {line_number} não confirmou abertura", msg, parent=self.root)
            except Exception:
                pass
        except Exception as exc:
            try:
                messagebox.showerror("Erro ao verificar nova linha", str(exc), parent=self.root)
            except Exception:
                pass


    def _open_new_line_window(self):
        """Abre a Linha 2 / Esteira 2 e confirma na Linha 1 se abriu de verdade."""
        current_line = self._get_current_line_number()
        if current_line != 1:
            messagebox.showwarning(
                "Nova linha",
                "A nova linha deve ser aberta a partir da Linha 1.\n\nEsta janela já não é a Linha 1.",
                parent=self.root,
            )
            return

        line_number = 2
        instance_id = "linha_2"
        line_name = "Linha 2 - Esteira 2"

        if self._is_line_2_running():
            messagebox.showinfo(
                "Linha 2 já está aberta",
                "A Linha 2 já está aberta.\n\nUse o botão 'Fechar linha 2' na Linha 1 antes de abrir novamente.",
                parent=self.root,
            )
            self._refresh_close_line_2_button_visibility()
            return

        camera_index = self._choose_camera_for_new_line()
        if camera_index is None:
            messagebox.showwarning(
                "Câmera da Linha 2",
                "Não consegui escolher uma câmera para a Linha 2.\n\n"
                "Conecte a segunda câmera USB, clique em Config > Escanear câmeras e tente novamente.",
                parent=self.root,
            )
            return

        log_path = None
        log_file = None
        try:
            # Remove pedido antigo de fechamento e marcador antigo.
            try:
                close_request_file = self._get_line_close_request_file(2)
                if close_request_file.exists():
                    close_request_file.unlink()
            except Exception:
                pass
            try:
                running_file = self._get_line_running_file(2)
                if running_file.exists():
                    running_file.unlink()
            except Exception:
                pass

            cmd = self._build_line_launch_command(line_number, instance_id, line_name, camera_index)
            creationflags = 0
            startupinfo = None
            stdout_target = None
            stderr_target = None

            try:
                log_dir = self.cfg.root_dir / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                log_path = log_dir / f"nova_linha_{line_number}.log"
                with open(log_path, "a", encoding="utf-8", errors="ignore") as lf:
                    lf.write("\n" + "=" * 80 + "\n")
                    lf.write(time.strftime("%Y-%m-%d %H:%M:%S") + " - Solicitando abertura da Linha 2\n")
                    lf.write("Comando: " + " ".join(str(x) for x in cmd) + "\n")
                    lf.write(f"Câmera solicitada: {camera_index}\n")
                log_file = open(log_path, "a", encoding="utf-8", errors="ignore")
                stdout_target = log_file
                stderr_target = log_file
            except Exception:
                stdout_target = subprocess.DEVNULL
                stderr_target = subprocess.DEVNULL

            if sys.platform.startswith("win"):
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                try:
                    startupinfo = subprocess.STARTUPINFO()
                    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    startupinfo.wShowWindow = 0
                except Exception:
                    startupinfo = None

            clean_env = self._build_line_subprocess_env()
            try:
                if log_path is not None:
                    with open(log_path, "a", encoding="utf-8", errors="ignore") as lf:
                        lf.write("Ambiente Linha 2: Tcl/Tk limpo para não herdar _MEI do executável.\n")
            except Exception:
                pass

            try:
                self._append_reject_log(
                    f"LINHA2 abrir: camera={camera_index} comando={' '.join(str(x) for x in cmd)}"
                )
                if log_path is not None:
                    self._append_reject_log(f"LINHA2 log: {log_path}")
            except Exception:
                pass

            proc = subprocess.Popen(
                cmd,
                cwd=str(self.cfg.root_dir),
                creationflags=creationflags,
                startupinfo=startupinfo,
                stdout=stdout_target,
                stderr=stderr_target,
                stdin=subprocess.DEVNULL,
                env=clean_env,
            )
            try:
                self._append_reject_log(f"LINHA2 processo iniciado: pid={getattr(proc, 'pid', None)}")
            except Exception:
                pass
            self._line_2_process = proc
            self._line_2_log_path = log_path
            self._line_2_requested_camera = camera_index

            # Marcador inicial apenas para mostrar o botão enquanto a linha confirma.
            try:
                running_file = self._get_line_running_file(2)
                running_payload = {
                    "line": 2,
                    "instance_id": instance_id,
                    "pid": getattr(proc, "pid", None),
                    "updated_at": time.time(),
                    "status": "starting",
                    "camera_index": camera_index,
                }
                running_file.write_text(json.dumps(running_payload, indent=2, ensure_ascii=False), encoding="utf-8")
                self._refresh_close_line_2_button_visibility()
            except Exception:
                pass

            self.status_var.set(f"Abrindo Linha 2... aguardando confirmação | Câmera {camera_index}")

            try:
                self.root.after(400, self._force_window_on_own_monitor)
                self.root.after(1500, self._force_window_on_own_monitor)
                self.root.after(900, lambda: self._verify_new_line_launch(proc, line_number, camera_index, log_path, 1))
            except Exception:
                pass
        except Exception as exc:
            try:
                if log_file is not None:
                    log_file.close()
            except Exception:
                pass
            messagebox.showerror(
                "Erro ao abrir Linha 2",
                f"Não foi possível abrir a Linha 2.\n\nDetalhes: {exc}",
                parent=self.root,
            )


    def _fast_shutdown_cleanup_worker(self):
        """Limpeza final não bloqueante.

        Em produção, o fechamento não pode ficar preso em cap.release(), serial.close()
        ou heartbeat HTTP. Por isso esta rotina apenas sinaliza parada e dispara
        liberações em threads daemon, sem esperar driver USB/Windows.
        """
        try:
            print("[SISTEMA] Fechamento: limpeza em segundo plano iniciada.", flush=True)
        except Exception:
            pass

        try:
            self.reject_serial_writer_stop_event.set()
        except Exception:
            pass
        try:
            self.reject_serial_reader_stop_event.set()
        except Exception:
            pass
        try:
            self.camera_worker_stop_event.set()
        except Exception:
            pass
        try:
            self.heartbeat_stop_event.set()
        except Exception:
            pass
        try:
            self.andon_alarm_stop_event.set()
        except Exception:
            pass

        def _safe_release_camera():
            try:
                cam = getattr(self.inspector, "camera", None)
                if cam is not None:
                    cam.release()
            except Exception:
                pass

        def _safe_close_serials():
            try:
                serials = dict(getattr(self, "reject_serials", {}) or {})
                for item_side, ser_obj in serials.items():
                    try:
                        if ser_obj is not None and getattr(ser_obj, "is_open", False):
                            ser_obj.close()
                    except Exception:
                        pass
                    try:
                        self.reject_serials[item_side] = None
                        self.reject_serial_connected_by_side[item_side] = False
                    except Exception:
                        pass
            except Exception:
                pass

        try:
            threading.Thread(target=_safe_release_camera, name="TuboVisionCameraRelease", daemon=True).start()
        except Exception:
            pass
        try:
            threading.Thread(target=_safe_close_serials, name="TuboVisionSerialClose", daemon=True).start()
        except Exception:
            pass

        # Não envia heartbeat offline aqui: quando a API está fora, isso segura o fechamento.
        try:
            print("[SISTEMA] Fechamento: limpeza em segundo plano finalizada.", flush=True)
        except Exception:
            pass


    def _release_instance_and_line_markers_fast(self):
        """Libera marcadores de instância sem depender da limpeza pesada."""
        try:
            if os.name == "nt" and getattr(self, "_single_instance_mutex_handle", None):
                import ctypes
                ctypes.windll.kernel32.ReleaseMutex(self._single_instance_mutex_handle)
                ctypes.windll.kernel32.CloseHandle(self._single_instance_mutex_handle)
                self._single_instance_mutex_handle = None
        except Exception:
            pass

        try:
            self._remove_current_line_running_marker()
        except Exception:
            pass

        try:
            lock_file = getattr(self, "_single_instance_lock_file", None)
            if lock_file is not None and Path(lock_file).exists():
                Path(lock_file).unlink()
        except Exception:
            pass


    def _on_close(self):
        """Fecha a aplicação com desligamento serial seguro.

        Ordem de produção:
        1. bloqueia novos comandos e novas rotinas;
        2. para o heartbeat serial;
        3. envia APP_OFFLINE aos Arduinos dos lados A e B e fecha as COMs;
        4. normaliza e fecha o Lado B sem alterar seu firmware atual;
        5. sinaliza as demais threads e fecha a interface.

        O APP_OFFLINE é enviado de forma síncrona antes de destruir a janela.
        Assim não existe a sequência inválida APP_OFFLINE seguida de APP_HEARTBEAT.
        """
        if bool(getattr(self, "_closing_in_progress", False)):
            return

        self._closing_in_progress = True
        self._application_closing = True

        try:
            logger.info("APP", "Fechamento solicitado. Encerrando serviços com segurança...")
        except Exception:
            pass
        try:
            print("[SISTEMA] Fechamento solicitado. Encerrando serviços com segurança...", flush=True)
        except Exception:
            pass

        # Impede novas inspeções/agendamentos antes de tocar na serial.
        try:
            self.running = False
        except Exception:
            pass
        try:
            self.inspection_running = False
        except Exception:
            pass
        try:
            self.auto_inspection_enabled = False
        except Exception:
            pass

        try:
            if hasattr(self, "thread_monitor") and self.thread_monitor is not None:
                self.thread_monitor.stop(timeout=0.5)
        except Exception:
            pass

        # Para primeiro o heartbeat HTTP. Ele é independente do heartbeat serial.
        try:
            self.heartbeat_stop_event.set()
        except Exception:
            pass

        # Desligamento serial prioritário dos dois lados:
        # stop heartbeat -> APP_OFFLINE -> flush -> close.
        for serial_side in ("A", "B"):
            try:
                if hasattr(self, "send_app_offline_and_stop_serial"):
                    self.send_app_offline_and_stop_serial(side=serial_side)
            except Exception as exc:
                try:
                    logger.warning(
                        "SERIAL",
                        f"Falha no APP_OFFLINE do Lado {serial_side} durante fechamento: {exc}",
                    )
                except Exception:
                    pass

        # Agora nenhuma escrita serial nova deve ocorrer.
        try:
            self.reject_serial_writer_stop_event.set()
        except Exception:
            pass
        try:
            self.reject_serial_reader_stop_event.set()
        except Exception:
            pass

        # Para os demais loops da aplicação.
        try:
            self.andon_alarm_stop_event.set()
        except Exception:
            pass
        try:
            self.camera_worker_stop_event.set()
        except Exception:
            pass

        try:
            if self.preview_after_id:
                self.root.after_cancel(self.preview_after_id)
                self.preview_after_id = None
        except Exception:
            pass

        # Libera mutex/marcadores para permitir reabertura imediata.
        self._release_instance_and_line_markers_fast()

        # Limpeza pesada restante em segundo plano. As portas seriais já foram
        # normalizadas e fechadas acima, portanto esta etapa é apenas defensiva.
        try:
            t = threading.Thread(
                target=self._fast_shutdown_cleanup_worker,
                name="TuboVisionShutdownCleanup",
                daemon=True,
            )
            t.start()
        except Exception:
            pass

        try:
            print("[SISTEMA] APP_OFFLINE processado. Fechando interface.", flush=True)
        except Exception:
            pass

        try:
            self.root.withdraw()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


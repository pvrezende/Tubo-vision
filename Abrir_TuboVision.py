from __future__ import annotations

import os
import sys
import time
import socket
import shutil
import threading
import subprocess
import webbrowser
import urllib.request
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox


APP_NAME = "TuboVision"
DASHBOARD_URL = "http://localhost:8082/"
DOCKER_READY_TIMEOUT_SEC = 150
CONTAINERS_READY_TIMEOUT_SEC = 240
DASHBOARD_READY_TIMEOUT_SEC = 240

# False = mais rápido, usa imagens/cache existentes.
# True = força rebuild dos containers sempre que iniciar pelo launcher.
DOCKER_BUILD_ON_START = False

# Se for True, o launcher abre primeiro o código-fonte atual:
#   ai_module/run_app.py
# usando a .venv/venv do projeto.
# Isso evita abrir um TuboVision.exe antigo/desatualizado que tenha ficado em dist/.
PREFER_SOURCE_RUN_APP = True


def is_windows() -> bool:
    return os.name == "nt"


def creation_flags() -> int:
    if is_windows():
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _get_windows_monitors() -> list[dict]:
    """Obtém monitores do desktop virtual do Windows com área útil e posição."""
    if not is_windows():
        return []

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

        def callback(hmonitor, _hdc, _rect, _lparam):
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if ctypes.windll.user32.GetMonitorInfoW(
                hmonitor, ctypes.byref(info)
            ):
                monitor = info.rcMonitor
                work = info.rcWork
                monitors.append(
                    {
                        "x": int(monitor.left),
                        "y": int(monitor.top),
                        "width": int(monitor.right - monitor.left),
                        "height": int(monitor.bottom - monitor.top),
                        "work_x": int(work.left),
                        "work_y": int(work.top),
                        "work_width": int(work.right - work.left),
                        "work_height": int(work.bottom - work.top),
                        "primary": bool(info.dwFlags & 1),
                    }
                )
            return True

        ctypes.windll.user32.EnumDisplayMonitors(
            0, 0, MonitorEnumProc(callback), 0
        )

        return monitors
    except Exception:
        return []


def _dashboard_target_monitor() -> dict | None:
    """Escolhe a tela reservada para Dashboard.

    No posto de três telas atual:
      Tela 2 = Linha 1 (principal)
      Tela 3 = Dashboard
      Tela 1 = Linha 2 (mais à direita)

    A seleção é baseada na geometria física do desktop virtual, e não no índice
    retornado pelo Windows, evitando o problema de a Linha 2 ocupar a Tela 3.
    """
    monitors = _get_windows_monitors()
    if not monitors:
        return None

    primary = next(
        (monitor for monitor in monitors if monitor.get("primary")),
        monitors[0],
    )

    if len(monitors) == 1:
        return primary

    non_primary = [monitor for monitor in monitors if monitor is not primary]

    if len(monitors) >= 3 and len(non_primary) >= 2:
        # Reserva a tela não-principal mais à direita para a Linha 2.
        line2_monitor = max(
            non_primary,
            key=lambda monitor: (
                int(monitor.get("x", 0)),
                int(monitor.get("y", 0)),
            ),
        )
        dashboard_candidates = [
            monitor for monitor in non_primary
            if monitor is not line2_monitor
        ]
        if dashboard_candidates:
            # Dashboard fica na tela livre mais próxima da principal.
            primary_center_x = (
                int(primary.get("x", 0))
                + int(primary.get("width", 0)) / 2.0
            )
            return min(
                dashboard_candidates,
                key=lambda monitor: abs(
                    (
                        int(monitor.get("x", 0))
                        + int(monitor.get("width", 0)) / 2.0
                    )
                    - primary_center_x
                ),
            )

    # Com apenas duas telas, usa a não-principal para Dashboard.
    return non_primary[0] if non_primary else primary


def _find_browser_executable() -> Path | None:
    """Localiza Chrome primeiro e Edge como fallback."""
    if not is_windows():
        return None

    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]

    for candidate in candidates:
        try:
            if candidate and candidate.exists():
                return candidate.resolve()
        except Exception:
            pass
    return None


def open_dashboard_on_reserved_monitor(url: str) -> tuple[bool, str]:
    """Abre uma NOVA janela do navegador na tela reservada da Dashboard."""
    monitor = _dashboard_target_monitor()
    browser = _find_browser_executable()

    if not monitor or not browser:
        webbrowser.open(url)
        return False, "fallback para navegador padrão"

    x = int(monitor.get("work_x", monitor.get("x", 0)))
    y = int(monitor.get("work_y", monitor.get("y", 0)))
    width = max(
        900,
        int(monitor.get("work_width", monitor.get("width", 1366))),
    )
    height = max(
        560,
        int(monitor.get("work_height", monitor.get("height", 768))),
    )

    try:
        # IMPORTANTE:
        # Chrome/Edge normalmente reaproveitam um processo já aberto. Quando isso
        # acontece, os parâmetros --window-position/--window-size podem ser
        # ignorados e o Windows abre a Dashboard no monitor da janela existente.
        #
        # Para a estação industrial usamos um perfil exclusivo da Dashboard.
        # Isso força um processo/janela independente e faz o navegador respeitar
        # a posição calculada para a Tela 3.
        try:
            project_root = Path(
                os.environ.get("TUBOVISION_PROJECT_ROOT")
                or app_base_dir()
            ).resolve()
        except Exception:
            project_root = app_base_dir()

        dashboard_profile = (
            project_root
            / "runtime"
            / "dashboard_browser_profile"
        )
        dashboard_profile.mkdir(parents=True, exist_ok=True)

        browser_args = [
            str(browser),
            f"--user-data-dir={dashboard_profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-session-crashed-bubble",
            "--new-window",
            f"--window-position={x},{y}",
            f"--window-size={width},{height}",
            url,
        ]

        subprocess.Popen(
            browser_args,
            creationflags=creation_flags(),
        )

        # Segunda garantia: após a criação da janela, procura a janela da
        # Dashboard e reaplica a geometria pelo Win32. Isso cobre versões do
        # Chrome/Edge que ainda reposicionem a janela após o startup.
        if is_windows():
            def _force_dashboard_window_position():
                try:
                    import ctypes
                    from ctypes import wintypes

                    time.sleep(1.8)

                    user32 = ctypes.windll.user32
                    EnumWindowsProc = ctypes.WINFUNCTYPE(
                        wintypes.BOOL,
                        wintypes.HWND,
                        wintypes.LPARAM,
                    )

                    found = {"hwnd": None}

                    def enum_callback(hwnd, _lparam):
                        try:
                            if not user32.IsWindowVisible(hwnd):
                                return True

                            length = user32.GetWindowTextLengthW(hwnd)
                            if length <= 0:
                                return True

                            title_buffer = ctypes.create_unicode_buffer(
                                length + 1
                            )
                            user32.GetWindowTextW(
                                hwnd,
                                title_buffer,
                                length + 1,
                            )
                            title = title_buffer.value.strip().lower()

                            # O index.html atual usa "Dashboard" no título.
                            # Mantemos também termos do próprio TuboVision para
                            # tolerar alterações futuras de título.
                            if (
                                "dashboard" in title
                                or "inspeção capilar" in title
                                or "inspecao capilar" in title
                            ):
                                found["hwnd"] = hwnd
                                return False
                        except Exception:
                            pass
                        return True

                    user32.EnumWindows(
                        EnumWindowsProc(enum_callback),
                        0,
                    )

                    hwnd = found.get("hwnd")
                    if hwnd:
                        SW_RESTORE = 9
                        HWND_TOP = 0
                        SWP_SHOWWINDOW = 0x0040

                        try:
                            user32.ShowWindow(hwnd, SW_RESTORE)
                        except Exception:
                            pass

                        user32.SetWindowPos(
                            hwnd,
                            HWND_TOP,
                            x,
                            y,
                            width,
                            height,
                            SWP_SHOWWINDOW,
                        )
                except Exception:
                    pass

            threading.Thread(
                target=_force_dashboard_window_position,
                daemon=True,
                name="TuboVisionDashboardPosition",
            ).start()

        return True, (
            f"dashboard dedicada aberta em x={x}, y={y}, "
            f"{width}x{height} usando {browser.name}"
        )
    except Exception as exc:
        webbrowser.open(url)
        return False, f"fallback após falha ao posicionar navegador: {exc}"


def app_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def has_compose(folder: Path) -> bool:
    return (folder / "docker-compose.yml").exists() or (folder / "docker-compose.yaml").exists()


def has_ai_module(folder: Path) -> bool:
    return (folder / "ai_module" / "run_app.py").exists()


def is_project_root(folder: Path) -> bool:
    return has_compose(folder) or has_ai_module(folder)


def _add_candidate(candidates: list[Path], candidate: Path | str | None) -> None:
    if not candidate:
        return
    try:
        p = Path(candidate).expanduser()
        if p not in candidates:
            candidates.append(p)
    except Exception:
        pass


def find_project_root(start: Path) -> Path:
    """
    Localiza a raiz real do projeto.

    A versão anterior localizava o projeto, mas depois abria TuboVision.exe
    antigo em ai_module/dist. Esta versão prioriza a raiz que contém
    ai_module/run_app.py para executar sempre o código atualizado.
    """
    candidates: list[Path] = []

    start = start.resolve()
    for candidate in [
        start,
        start.parent,
        start.parent.parent,
        start.parent.parent.parent,
        Path.cwd(),
        Path.cwd().parent,
    ]:
        _add_candidate(candidates, candidate)

    # Caminhos comuns do Paulo e também do usuário genérico.
    desktop_locations = [
        Path.home() / "Desktop",
        Path.home() / "OneDrive" / "Área de Trabalho",
        Path.home() / "OneDrive" / "Desktop",
        Path.home() / "Área de Trabalho",
    ]

    project_names = [
        "Tubovision-Elgin/tubo-vision-capilar",
        "TUBOVISION-CAPILAR",
        "TUBO-VISION-CAPILAR",
        "tubo-vision-capilar/tubo-vision-capilar",
        "tubo-vision-capilar",
    ]

    for desktop in desktop_locations:
        for name in project_names:
            _add_candidate(candidates, desktop / name)

    # Hints legados: mantidos por compatibilidade.
    for hint in [
        r"C:\Users\Paulo Rezende\OneDrive\Área de Trabalho\Tubovision-Elgin\tubo-vision-capilar",
        r"C:\Users\User\Desktop\tubo-vision-capilar\tubo-vision-capilar",
        r"C:\Users\User\Desktop\TUBO-VISION-CAPILAR",
        r"C:\Users\User\Desktop\tubo-vision-capilar",
    ]:
        _add_candidate(candidates, hint)

    # Preferir pasta que tenha ai_module/run_app.py e docker-compose.
    for candidate in candidates:
        try:
            if has_ai_module(candidate) and has_compose(candidate):
                return candidate.resolve()
        except Exception:
            pass

    # Depois aceitar pasta que tenha ai_module/run_app.py.
    for candidate in candidates:
        try:
            if has_ai_module(candidate):
                return candidate.resolve()
        except Exception:
            pass

    # Depois aceitar pasta que tenha docker-compose.
    for candidate in candidates:
        try:
            if has_compose(candidate):
                return candidate.resolve()
        except Exception:
            pass

    # Busca controlada nas áreas de trabalho.
    for desktop in desktop_locations:
        try:
            if not desktop.exists():
                continue
            for found in desktop.glob("**/ai_module/run_app.py"):
                try:
                    parent = found.parent.parent.resolve()
                    relative_parts = parent.relative_to(desktop).parts
                    if len(relative_parts) <= 4:
                        return parent
                except Exception:
                    continue
        except Exception:
            pass

    for desktop in desktop_locations:
        try:
            if not desktop.exists():
                continue
            for found in desktop.glob("**/docker-compose.yml"):
                try:
                    parent = found.parent.resolve()
                    relative_parts = parent.relative_to(desktop).parts
                    if len(relative_parts) <= 4:
                        return parent
                except Exception:
                    continue
        except Exception:
            pass

    return start.resolve()


def compose_filename(project_root: Path) -> str:
    if (project_root / "docker-compose.yml").exists():
        return "docker-compose.yml"
    if (project_root / "docker-compose.yaml").exists():
        return "docker-compose.yaml"
    return "docker-compose.yml"


def find_source_run_app(project_root: Path) -> Path | None:
    candidates = [
        project_root / "ai_module" / "run_app.py",
        project_root / "run_app.py",
        app_base_dir() / "ai_module" / "run_app.py",
    ]
    for candidate in candidates:
        try:
            if candidate.exists():
                return candidate.resolve()
        except Exception:
            pass
    return None


def find_project_python_command(project_root: Path) -> list[str] | None:
    candidates = []
    if is_windows():
        candidates.extend([
            project_root / ".venv-notebook" / "Scripts" / "python.exe",
            project_root / ".venv" / "Scripts" / "python.exe",
            project_root / "venv" / "Scripts" / "python.exe",
            project_root / "ai_module" / ".venv" / "Scripts" / "python.exe",
            project_root / "ai_module" / "venv" / "Scripts" / "python.exe",
        ])
    else:
        candidates.extend([
            project_root / ".venv" / "bin" / "python",
            project_root / "venv" / "bin" / "python",
            project_root / "ai_module" / ".venv" / "bin" / "python",
            project_root / "ai_module" / "venv" / "bin" / "python",
        ])

    for candidate in candidates:
        try:
            if candidate.exists():
                return [str(candidate.resolve())]
        except Exception:
            pass

    # Durante desenvolvimento, se não estiver congelado, o próprio Python atual é seguro.
    if not getattr(sys, "frozen", False):
        return [sys.executable]

    # Fallback do Windows.
    if is_windows() and shutil.which("py"):
        return ["py", "-3"]

    if shutil.which("python"):
        return ["python"]

    if shutil.which("python3"):
        return ["python3"]

    return None


def find_tubovision_exe(project_root: Path) -> Path | None:
    """
    Fallback apenas.

    O launcher agora prefere executar ai_module/run_app.py com a .venv atual.
    Só usa TuboVision.exe se o código-fonte não existir no projeto.
    """
    candidates = [
        project_root / "ai_module" / "dist" / "TuboVision.exe",
        project_root / "ai_module" / "TuboVision.exe",
        project_root / "TuboVision.exe",
        app_base_dir() / "TuboVision.exe",
        app_base_dir() / "dist" / "TuboVision.exe",
    ]

    for candidate in candidates:
        try:
            if candidate.exists():
                return candidate.resolve()
        except Exception:
            pass

    for pattern in ["ai_module/**/TuboVision.exe", "**/TuboVision.exe"]:
        try:
            for found in project_root.glob(pattern):
                if found.is_file() and found.name.lower() == "tubovision.exe":
                    return found.resolve()
        except Exception:
            pass

    return None


def find_docker_desktop_exe() -> Path | None:
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Docker" / "Docker" / "Docker Desktop.exe",
        Path.home() / "AppData" / "Local" / "Docker" / "Docker Desktop.exe",
    ]
    for candidate in candidates:
        try:
            if candidate.exists():
                return candidate.resolve()
        except Exception:
            pass
    return None


def command_exists(command: str) -> bool:
    return shutil.which(command) is not None


def run_command(args: list[str], cwd: Path | None = None, timeout: int | float | None = None) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=creation_flags(),
        )
        output = (completed.stdout or "") + ("\n" + completed.stderr if completed.stderr else "")
        return completed.returncode == 0, output.strip()
    except subprocess.TimeoutExpired:
        return False, f"Tempo excedido executando: {' '.join(args)}"
    except Exception as exc:
        return False, str(exc)


def http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return 200 <= int(response.status) < 500
    except Exception:
        return False


def port_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


class TuboVisionLauncher(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("Abrir TuboVision")
        self.geometry("720x500")
        self.resizable(False, False)
        self.configure(bg="#f5f8fc")

        self.project_root = find_project_root(app_base_dir())
        self.source_run_app = find_source_run_app(self.project_root)
        self.tubovision_exe = find_tubovision_exe(self.project_root)
        self.worker_running = False
        self.success = False

        self._build_ui()
        self.after(600, self.start_system)

    def _build_ui(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("TFrame", background="#f5f8fc")
        style.configure("Title.TLabel", background="#f5f8fc", foreground="#111827", font=("Segoe UI", 18, "bold"))
        style.configure("Sub.TLabel", background="#f5f8fc", foreground="#64748b", font=("Segoe UI", 10))
        style.configure("Status.TLabel", background="#f5f8fc", foreground="#2563eb", font=("Segoe UI", 10, "bold"))
        style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=(10, 6))

        root = ttk.Frame(self, padding=18)
        root.pack(fill="both", expand=True)

        ttk.Label(root, text="TuboVision", style="Title.TLabel").pack(anchor="w")
        ttk.Label(root, text="Inicializador automático do Docker, dashboard web e sistema de inspeção.", style="Sub.TLabel").pack(anchor="w", pady=(2, 14))

        self.status_var = tk.StringVar(value="Preparando inicialização...")
        ttk.Label(root, textvariable=self.status_var, style="Status.TLabel").pack(anchor="w", pady=(0, 8))

        self.progress = ttk.Progressbar(root, mode="indeterminate")
        self.progress.pack(fill="x", pady=(0, 10))
        self.progress.start(12)

        log_frame = ttk.Frame(root)
        log_frame.pack(fill="both", expand=True)

        self.log_text = tk.Text(
            log_frame,
            height=16,
            bg="#0f172a",
            fg="#e5e7eb",
            insertbackground="#e5e7eb",
            relief="flat",
            font=("Consolas", 9),
            padx=10,
            pady=10,
            wrap="word",
        )
        self.log_text.pack(side="left", fill="both", expand=True)

        scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        scroll.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=scroll.set)

        buttons = ttk.Frame(root)
        buttons.pack(fill="x", pady=(12, 0))

        self.start_button = ttk.Button(buttons, text="Iniciar novamente", command=self.start_system)
        self.start_button.pack(side="left")

        ttk.Button(buttons, text="Abrir dashboard", command=lambda: webbrowser.open(DASHBOARD_URL)).pack(side="left", padx=8)
        ttk.Button(buttons, text="Abrir TuboVision", command=self.open_tubovision_manual).pack(side="left")
        ttk.Button(buttons, text="Fechar", command=self.destroy).pack(side="right")

        self.log(f"Pasta do launcher: {app_base_dir()}")
        self.log(f"Pasta do projeto encontrada: {self.project_root}")

        if has_compose(self.project_root):
            self.log(f"Docker compose encontrado: {self.project_root / compose_filename(self.project_root)}")
        else:
            self.log("Atenção: docker-compose.yml ainda não foi encontrado.")

        if self.source_run_app:
            self.log(f"Modo preferencial: código-fonte atual encontrado em {self.source_run_app}")
        elif self.tubovision_exe:
            self.log(f"Fallback: TuboVision.exe encontrado em {self.tubovision_exe}")
        else:
            self.log("Atenção: nem ai_module/run_app.py nem TuboVision.exe foram encontrados.")

    def set_status(self, text: str):
        self.status_var.set(text)
        self.update_idletasks()

    def log(self, text: str):
        timestamp = time.strftime("%H:%M:%S")
        self.log_text.insert("end", f"[{timestamp}] {text}\n")
        self.log_text.see("end")
        self.update_idletasks()

    def start_system(self):
        if self.worker_running:
            return

        self.worker_running = True
        self.success = False
        self.start_button.configure(state="disabled")
        self.progress.start(12)

        thread = threading.Thread(target=self._start_system_worker, daemon=True)
        thread.start()

    def finish(self, ok: bool, message: str):
        self.worker_running = False
        self.success = ok
        self.start_button.configure(state="normal")
        self.progress.stop()
        self.set_status(message)
        self.log(message)

        if ok:
            self.after(15000, self._close_if_success)

    def _close_if_success(self):
        if self.success and not self.worker_running:
            try:
                self.destroy()
            except Exception:
                pass

    def _start_system_worker(self):
        try:
            self._safe_start()
            self.after(0, lambda: self.finish(True, "Sistema iniciado com sucesso."))
        except Exception as exc:
            error_msg = str(exc)
            self.after(0, lambda: self.finish(False, f"Falha ao iniciar: {error_msg}"))
            self.after(0, lambda: messagebox.showerror(
                "TuboVision - Falha na inicialização",
                f"Não foi possível iniciar o sistema automaticamente.\n\nDetalhes:\n{error_msg}\n\nChame o responsável técnico.",
                parent=self,
            ))

    def _safe_start(self):
        self.project_root = find_project_root(app_base_dir())
        self.source_run_app = find_source_run_app(self.project_root)
        self.tubovision_exe = find_tubovision_exe(self.project_root)

        if not has_compose(self.project_root):
            self.log("Atenção: docker-compose.yml não encontrado. Vou tentar abrir a visão mesmo assim.")
        else:
            self.set_status("Verificando Docker...")
            self.log("Verificando se o Docker está disponível.")

            if not command_exists("docker"):
                docker_exe = find_docker_desktop_exe()
                if docker_exe:
                    self.log(f"Abrindo Docker Desktop: {docker_exe}")
                    subprocess.Popen([str(docker_exe)], creationflags=creation_flags())
                    time.sleep(4)
                else:
                    self.log("Docker não encontrado no PATH. Pulando dashboard e tentando abrir a visão.")

            if command_exists("docker"):
                if not self._docker_ready():
                    docker_exe = find_docker_desktop_exe()
                    if docker_exe:
                        self.set_status("Abrindo Docker Desktop...")
                        self.log(f"Docker ainda não está pronto. Abrindo Docker Desktop: {docker_exe}")
                        subprocess.Popen([str(docker_exe)], creationflags=creation_flags())
                    else:
                        self.log("Docker Desktop.exe não encontrado. Aguardando Docker mesmo assim.")

                try:
                    self.set_status("Aguardando Docker ficar pronto...")
                    self._wait_for_docker_ready()

                    self.set_status("Subindo containers do TuboVision...")
                    self._compose_up()

                    self.set_status("Aguardando dashboard web...")
                    self._wait_for_services()

                    self.set_status("Abrindo dashboard web...")
                    self.log(f"Abrindo site da dashboard: {DASHBOARD_URL}")
                    positioned, monitor_msg = open_dashboard_on_reserved_monitor(
                        DASHBOARD_URL
                    )
                    self.log(
                        "Dashboard posicionada automaticamente: "
                        f"{'SIM' if positioned else 'FALLBACK'} | {monitor_msg}"
                    )
                except Exception as exc:
                    self.log(f"Dashboard/Docker não iniciou completamente: {exc}")
                    self.log("Continuando para abrir a visão local.")

        self.set_status("Abrindo TuboVision...")
        self._open_tubovision()

    def _docker_ready(self) -> bool:
        ok, _ = run_command(["docker", "info"], timeout=8)
        return ok

    def _wait_for_docker_ready(self):
        start = time.time()
        while time.time() - start < DOCKER_READY_TIMEOUT_SEC:
            if self._docker_ready():
                self.log("Docker pronto.")
                return
            time.sleep(2)

        raise RuntimeError("Docker não ficou pronto dentro do tempo limite. Abra o Docker Desktop manualmente e tente novamente.")

    def _compose_up(self):
        args = ["docker", "compose", "up", "-d"]
        if DOCKER_BUILD_ON_START:
            args.append("--build")

        self.log(f"Executando na pasta: {self.project_root}")
        self.log(f"Comando: {' '.join(args)}")

        ok, output = run_command(args, cwd=self.project_root, timeout=CONTAINERS_READY_TIMEOUT_SEC)

        if output:
            visible = output[-3500:] if len(output) > 3500 else output
            self.log(visible)

        if not ok:
            raise RuntimeError("Falha ao executar docker compose up -d. Verifique o Docker Desktop e o docker-compose.yml.")

        self.log("Containers solicitados com sucesso.")

    def _wait_for_services(self):
        start = time.time()
        last_log = 0.0

        while time.time() - start < DASHBOARD_READY_TIMEOUT_SEC:
            dashboard_ready = http_ok(DASHBOARD_URL, timeout=2.0) or port_open("localhost", 8082, timeout=1.0)
            api_ready = port_open("localhost", 8002, timeout=1.0)
            middleware_ready = port_open("localhost", 8001, timeout=1.0)

            if dashboard_ready:
                self.log(
                    f"Serviços detectados: dashboard=OK, api={'OK' if api_ready else 'aguardando'}, middleware={'OK' if middleware_ready else 'aguardando'}"
                )
                return

            if time.time() - last_log >= 8:
                self.log("Aguardando dashboard responder em http://localhost:8082/ ...")
                last_log = time.time()

            time.sleep(2)

        raise RuntimeError("A dashboard não respondeu em http://localhost:8082/ dentro do tempo limite.")

    def _open_tubovision(self):
        self.source_run_app = find_source_run_app(self.project_root)

        if PREFER_SOURCE_RUN_APP and self.source_run_app:
            python_cmd = find_project_python_command(self.project_root)
            if not python_cmd:
                raise RuntimeError(
                    "Python do projeto não encontrado.\n\n"
                    "Crie/ative a .venv ou instale Python no PATH.\n"
                    "Caminhos procurados: .venv, venv e ai_module\\.venv."
                )

            ai_module_dir = self.source_run_app.parent
            env = os.environ.copy()
            env["PYTHONPATH"] = str(ai_module_dir)
            env["TUBOVISION_PROJECT_ROOT"] = str(self.project_root)
            env["TUBOVISION_LAUNCHED_FROM"] = "Abrir_TuboVision"

            self.log(f"Abrindo código-fonte atual: {self.source_run_app}")
            self.log(f"Python usado: {' '.join(python_cmd)}")
            self.log("Esse modo evita abrir TuboVision.exe antigo em dist/.")

            subprocess.Popen(
                python_cmd + [str(self.source_run_app)],
                cwd=str(ai_module_dir),
                env=env,
                creationflags=creation_flags(),
            )
            return

        self.tubovision_exe = find_tubovision_exe(self.project_root)
        if not self.tubovision_exe:
            raise RuntimeError(
                "Não encontrei ai_module/run_app.py nem TuboVision.exe.\n\n"
                f"Pasta verificada: {self.project_root}"
            )

        self.log(f"Abrindo executável principal como fallback: {self.tubovision_exe}")
        self.log("Atenção: se esse TuboVision.exe estiver antigo, gere o executável principal novamente.")
        subprocess.Popen(
            [str(self.tubovision_exe)],
            cwd=str(self.tubovision_exe.parent),
            creationflags=creation_flags(),
        )

    def open_tubovision_manual(self):
        try:
            self._open_tubovision()
        except Exception as exc:
            messagebox.showerror("TuboVision", str(exc), parent=self)


def main():
    app = TuboVisionLauncher()
    app.mainloop()


if __name__ == "__main__":
    main()

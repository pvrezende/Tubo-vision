from ._common import *
from .vision_admin import VisionAdminMixin


class UIServiceMixin(VisionAdminMixin):

    def _ui_slow_log(
        self,
        function_name: str,
        elapsed_ms: float,
        *,
        key: str = "",
        source_thread: str = "",
        queue_wait_ms: float | None = None,
        threshold_ms: float = 40.0,
        force: bool = False,
    ) -> None:
        """Registra operações lentas da UI sem alterar o comportamento da tela."""
        try:
            elapsed_ms = float(elapsed_ms)
        except Exception:
            return

        if not force and elapsed_ms < float(threshold_ms):
            return

        parts = [f"SLOW UI {function_name} -> {elapsed_ms:.1f} ms"]
        if key:
            parts.append(f"chave={key}")
        if source_thread:
            parts.append(f"origem={source_thread}")
        if queue_wait_ms is not None:
            try:
                parts.append(f"fila={float(queue_wait_ms):.1f} ms")
            except Exception:
                pass
        parts.append(f"thread={threading.current_thread().name}")
        message = " | ".join(parts)

        try:
            if elapsed_ms >= 1000.0:
                logger.error("UI", message)
            elif elapsed_ms >= 250.0:
                logger.warning("UI", message)
            else:
                logger.info("UI", message)
        except Exception:
            pass


    def _ui_callback_name(self, callback) -> str:
        """Retorna nome legível da função agendada no dispatcher."""
        try:
            owner = getattr(callback, "__self__", None)
            name = getattr(callback, "__qualname__", None) or getattr(
                callback,
                "__name__",
                None,
            )
            if name:
                return str(name)
            if owner is not None:
                return f"{type(owner).__name__}.callback"
            return type(callback).__name__
        except Exception:
            return "callback"


    def _init_ui_dispatcher(self) -> None:
        """Inicializa a fila única de atualização do Tkinter.

        Regras:
        - nenhuma thread de câmera/serial/API altera widget diretamente;
        - tarefas com a mesma chave são agrupadas, mantendo apenas a mais recente;
        - a MainThread processa um lote pequeno por ciclo;
        - evita centenas de root.after(0, ...) acumulados.
        """
        self.ui_dispatch_lock = threading.Lock()
        self.ui_dispatch_pending = {}
        self.ui_dispatch_order = deque()
        self.ui_dispatch_running = True
        self.ui_dispatch_after_id = None
        self.ui_dispatch_interval_ms = 16
        self.ui_dispatch_max_batch = 24
        self.ui_dispatch_total_received = 0
        self.ui_dispatch_total_executed = 0
        self.ui_dispatch_total_coalesced = 0
        self.ui_dispatch_last_warn_ts = 0.0

        # Atualização 018.3.2 — diagnóstico fino da MainThread.
        self.ui_slow_direct_threshold_ms = 40.0
        self.ui_slow_task_threshold_ms = 40.0
        self.ui_slow_batch_threshold_ms = 80.0
        self.ui_slow_queue_wait_threshold_ms = 120.0
        self.ui_dispatch_max_queue_wait_ms = 0.0
        self.ui_dispatch_max_callback_ms = 0.0
        self.ui_dispatch_last_slow_key = ""

        try:
            self.ui_dispatch_after_id = self.root.after(
                self.ui_dispatch_interval_ms,
                self._drain_ui_dispatcher,
            )
        except Exception:
            self.ui_dispatch_running = False


    def _is_tk_main_thread(self) -> bool:
        try:
            return threading.current_thread() is threading.main_thread()
        except Exception:
            return threading.current_thread().name == "MainThread"


    def _ui_submit(self, key: str, callback, *args, **kwargs) -> bool:
        """Agenda atualização de UI sem bloquear e sem duplicar eventos.

        Quando chamada pela MainThread, executa imediatamente.
        Quando chamada por worker, guarda apenas a atualização mais recente
        para a mesma chave.
        """
        if callback is None:
            return False

        if self._is_tk_main_thread():
            direct_started = time.perf_counter()
            callback_name = self._ui_callback_name(callback)
            try:
                callback(*args, **kwargs)
                elapsed_ms = (time.perf_counter() - direct_started) * 1000.0
                self._ui_slow_log(
                    callback_name,
                    elapsed_ms,
                    key=str(key or ""),
                    source_thread="MainThread-direto",
                    threshold_ms=float(
                        getattr(self, "ui_slow_direct_threshold_ms", 40.0)
                        or 40.0
                    ),
                )
                return True
            except Exception as exc:
                try:
                    logger.exception("UI", f"Falha em atualização direta da UI: {key}", exc)
                except Exception:
                    pass
                return False

        try:
            task_key = str(key or f"task:{id(callback)}")
            with self.ui_dispatch_lock:
                self.ui_dispatch_total_received += 1
                if task_key in self.ui_dispatch_pending:
                    self.ui_dispatch_total_coalesced += 1
                else:
                    self.ui_dispatch_order.append(task_key)

                self.ui_dispatch_pending[task_key] = (
                    callback,
                    args,
                    kwargs,
                    time.perf_counter(),
                    threading.current_thread().name,
                )
            return True
        except Exception:
            return False


    def _drain_ui_dispatcher(self) -> None:
        """Executa um lote curto de tarefas na MainThread."""
        if not bool(getattr(self, "ui_dispatch_running", False)):
            return

        started = time.perf_counter()
        executed = 0

        while executed < int(getattr(self, "ui_dispatch_max_batch", 24) or 24):
            task = None
            task_key = None

            try:
                with self.ui_dispatch_lock:
                    while self.ui_dispatch_order:
                        candidate = self.ui_dispatch_order.popleft()
                        if candidate in self.ui_dispatch_pending:
                            task_key = candidate
                            task = self.ui_dispatch_pending.pop(candidate)
                            break
            except Exception:
                task = None

            if task is None:
                break

            callback, args, kwargs, queued_at, source_thread = task
            callback_name = self._ui_callback_name(callback)
            callback_started = time.perf_counter()
            queue_wait_ms = max(
                0.0,
                (callback_started - float(queued_at)) * 1000.0,
            )

            try:
                self.ui_dispatch_max_queue_wait_ms = max(
                    float(
                        getattr(
                            self,
                            "ui_dispatch_max_queue_wait_ms",
                            0.0,
                        )
                        or 0.0
                    ),
                    queue_wait_ms,
                )
            except Exception:
                pass

            if queue_wait_ms >= float(
                getattr(
                    self,
                    "ui_slow_queue_wait_threshold_ms",
                    120.0,
                )
                or 120.0
            ):
                self._ui_slow_log(
                    "dispatcher_queue_wait",
                    queue_wait_ms,
                    key=str(task_key or ""),
                    source_thread=str(source_thread or ""),
                    queue_wait_ms=queue_wait_ms,
                    threshold_ms=0.0,
                    force=True,
                )

            try:
                callback(*args, **kwargs)

                callback_ms = (
                    time.perf_counter() - callback_started
                ) * 1000.0

                try:
                    previous_max = float(
                        getattr(
                            self,
                            "ui_dispatch_max_callback_ms",
                            0.0,
                        )
                        or 0.0
                    )
                    if callback_ms > previous_max:
                        self.ui_dispatch_max_callback_ms = callback_ms
                        self.ui_dispatch_last_slow_key = str(task_key or "")
                except Exception:
                    pass

                self._ui_slow_log(
                    callback_name,
                    callback_ms,
                    key=str(task_key or ""),
                    source_thread=str(source_thread or ""),
                    queue_wait_ms=queue_wait_ms,
                    threshold_ms=float(
                        getattr(
                            self,
                            "ui_slow_task_threshold_ms",
                            40.0,
                        )
                        or 40.0
                    ),
                )
            except Exception as exc:
                try:
                    logger.exception(
                        "UI",
                        f"Falha ao processar tarefa UI '{task_key}' de {source_thread}",
                        exc,
                    )
                except Exception:
                    pass

            executed += 1
            self.ui_dispatch_total_executed = int(
                getattr(self, "ui_dispatch_total_executed", 0) or 0
            ) + 1

            # Não deixa um lote monopolizar o event loop.
            if (time.perf_counter() - started) >= 0.008:
                break

        elapsed_ms = (time.perf_counter() - started) * 1000.0

        self._ui_slow_log(
            "_drain_ui_dispatcher",
            elapsed_ms,
            key=f"lote={executed}",
            source_thread="MainThread",
            threshold_ms=float(
                getattr(
                    self,
                    "ui_slow_batch_threshold_ms",
                    80.0,
                )
                or 80.0
            ),
        )

        try:
            with self.ui_dispatch_lock:
                pending_count = len(self.ui_dispatch_pending)
        except Exception:
            pending_count = 0

        if pending_count >= 80:
            now = time.time()
            last_warn = float(getattr(self, "ui_dispatch_last_warn_ts", 0.0) or 0.0)
            if now - last_warn >= 2.0:
                self.ui_dispatch_last_warn_ts = now
                try:
                    logger.warning(
                        "UI",
                        (
                            f"Fila de UI acumulada: pendentes={pending_count} "
                            f"lote={executed} tempo={elapsed_ms:.1f}ms "
                            f"agrupadas={getattr(self, 'ui_dispatch_total_coalesced', 0)}"
                        ),
                    )
                except Exception:
                    pass

        delay = 1 if pending_count else int(
            getattr(self, "ui_dispatch_interval_ms", 16) or 16
        )

        try:
            self.ui_dispatch_after_id = self.root.after(
                delay,
                self._drain_ui_dispatcher,
            )
        except Exception:
            self.ui_dispatch_running = False


    def _stop_ui_dispatcher(self) -> None:
        self.ui_dispatch_running = False
        try:
            after_id = getattr(self, "ui_dispatch_after_id", None)
            if after_id is not None:
                self.root.after_cancel(after_id)
        except Exception:
            pass

        try:
            with self.ui_dispatch_lock:
                self.ui_dispatch_pending.clear()
                self.ui_dispatch_order.clear()
        except Exception:
            pass


    def _ui_set_var(self, key: str, variable, value) -> bool:
        if variable is None:
            return False

        def apply_value():
            started = time.perf_counter()
            variable.set(value)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self._ui_slow_log(
                "tk_variable.set",
                elapsed_ms,
                key=f"var:{key}",
                source_thread=threading.current_thread().name,
                threshold_ms=25.0,
            )

        return self._ui_submit(
            f"var:{key}",
            apply_value,
        )


    def _ui_configure(self, key: str, widget, **kwargs) -> bool:
        if widget is None:
            return False

        def apply_configure():
            started = time.perf_counter()
            widget.configure(**kwargs)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self._ui_slow_log(
                "widget.configure",
                elapsed_ms,
                key=f"widget:{key}",
                source_thread=threading.current_thread().name,
                threshold_ms=25.0,
            )

        return self._ui_submit(
            f"widget:{key}",
            apply_configure,
        )



    def _configure_professional_theme(self):
        """Tema claro totalmente novo para o Plano B do sistema Visão."""
        self.ui_colors = {
            "bg": "#f5f8fc",
            "surface": "#ffffff",
            "surface_2": "#f8fafc",
            "surface_3": "#eef6ff",
            "sidebar": "#ffffff",
            "border": "#d8e3ee",
            "text": "#111827",
            "muted": "#64748b",
            "accent": "#0ea5e9",
            "accent_2": "#2563eb",
            "success": "#16a34a",
            "warning": "#f59e0b",
            "danger": "#dc2626",
            "yellow": "#eab308",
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
        section_font = ("Segoe UI", 8, "bold")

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
        style.configure("Card.TFrame", background=c["surface"], relief="flat")
        style.configure("CardInner.TFrame", background=c["surface_2"], relief="flat")
        style.configure("Metric.TFrame", background=c["surface"], relief="flat")
        style.configure("Soft.TFrame", background=c["surface_3"], relief="flat")

        style.configure("TLabel", background=c["surface"], foreground=c["text"], font=base_font)
        style.configure("App.TLabel", background=c["bg"], foreground=c["text"], font=base_font)
        style.configure("Sidebar.TLabel", background=c["sidebar"], foreground=c["muted"], font=small_font)
        style.configure("SidebarActive.TLabel", background=c["surface_3"], foreground=c["accent_2"], font=("Segoe UI", 9, "bold"))
        style.configure("Sidebar.TButton", background=c["sidebar"], foreground=c["text"], borderwidth=0, focusthickness=0, padding=(8, 13), font=("Segoe UI", 9, "bold"))
        style.map("Sidebar.TButton", background=[("active", c["surface_3"])], foreground=[("active", c["accent_2"])])
        style.configure("SidebarActive.TButton", background=c["surface_3"], foreground=c["accent_2"], borderwidth=0, focusthickness=0, padding=(8, 13), font=("Segoe UI", 9, "bold"))
        style.map("SidebarActive.TButton", background=[("active", "#dbeafe")], foreground=[("active", c["accent_2"])])

        style.configure("Title.TLabel", background=c["surface"], foreground=c["text"], font=("Segoe UI", 13, "bold"))
        style.configure("Subtitle.TLabel", background=c["surface"], foreground=c["muted"], font=("Segoe UI", 9))
        style.configure("TopMeta.TLabel", background=c["surface"], foreground=c["text"], font=("Segoe UI", 9, "bold"))
        style.configure("HeaderValue.TLabel", background=c["surface"], foreground=c["accent_2"], font=("Segoe UI", 10, "bold"))
        style.configure("CardTitle.TLabel", background=c["surface"], foreground=c["accent_2"], font=("Segoe UI", 9, "bold"))
        style.configure("CardMuted.TLabel", background=c["surface"], foreground=c["muted"], font=small_font)
        style.configure("Accent.TLabel", background=c["surface"], foreground=c["accent"], font=("Segoe UI", 9, "bold"))
        style.configure("Success.TLabel", background=c["surface"], foreground=c["success"], font=("Segoe UI", 9, "bold"))
        style.configure("Danger.TLabel", background=c["surface"], foreground=c["danger"], font=("Segoe UI", 9, "bold"))
        style.configure("Warning.TLabel", background=c["surface"], foreground=c["warning"], font=("Segoe UI", 9, "bold"))
        style.configure("MetricNumber.TLabel", background=c["surface"], foreground=c["text"], font=("Segoe UI", 20, "bold"))
        style.configure("MetricLabel.TLabel", background=c["surface"], foreground=c["muted"], font=("Segoe UI", 8, "bold"))
        style.configure("GreenMetric.TLabel", background=c["surface"], foreground=c["success"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultOk.TLabel", background=c["surface"], foreground=c["success"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultNg.TLabel", background=c["surface"], foreground=c["danger"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultProcessing.TLabel", background=c["surface"], foreground=c["warning"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultNeutral.TLabel", background=c["surface"], foreground=c["muted"], font=("Segoe UI", 17, "bold"))
        style.configure("ResultSmallOk.TLabel", background=c["surface"], foreground=c["success"], font=("Segoe UI", 9, "bold"))
        style.configure("ResultSmallNg.TLabel", background=c["surface"], foreground=c["danger"], font=("Segoe UI", 9, "bold"))
        style.configure("ResultSmallProcessing.TLabel", background=c["surface"], foreground=c["warning"], font=("Segoe UI", 9, "bold"))
        style.configure("ResultSmallNeutral.TLabel", background=c["surface"], foreground=c["muted"], font=("Segoe UI", 9, "bold"))
        style.configure("RedMetric.TLabel", background=c["surface"], foreground=c["danger"], font=("Segoe UI", 17, "bold"))
        style.configure("Mono.TLabel", background=c["surface"], foreground=c["text"], font=("Consolas", 8))

        style.configure("TButton", background=c["surface_2"], foreground=c["text"], borderwidth=1, bordercolor=c["border"], focusthickness=0, padding=(10, 6), font=("Segoe UI", 8, "bold"))
        style.map("TButton", background=[("active", c["surface_3"])], foreground=[("active", c["accent_2"])])
        style.configure("Accent.TButton", background="#e0f2fe", foreground=c["accent_2"], bordercolor="#7dd3fc", padding=(10, 6), font=("Segoe UI", 8, "bold"))
        style.map("Accent.TButton", background=[("active", "#bae6fd")])
        style.configure("Danger.TButton", background="#fef2f2", foreground=c["danger"], bordercolor="#fecaca", padding=(10, 6), font=("Segoe UI", 8, "bold"))
        style.map("Danger.TButton", background=[("active", "#fee2e2")])
        style.configure("Success.TButton", background="#dcfce7", foreground=c["success"], bordercolor="#86efac", padding=(10, 6), font=("Segoe UI", 8, "bold"))

        style.configure("TCheckbutton", background=c["surface"], foreground=c["text"], font=small_font)
        style.configure("TCombobox", fieldbackground=c["surface"], background=c["surface"], foreground=c["text"], arrowcolor=c["accent"], bordercolor=c["border"], padding=4)
        style.map("TCombobox", fieldbackground=[("readonly", c["surface"])], foreground=[("readonly", c["text"])])
        style.configure("TSpinbox", fieldbackground=c["surface"], background=c["surface"], foreground=c["text"], bordercolor=c["border"], arrowcolor=c["accent"], padding=4)
        style.configure("Vertical.TScrollbar", background=c["surface_2"], troughcolor=c["bg"], bordercolor=c["bg"], arrowcolor=c["muted"])
        style.configure("TSeparator", background=c["border"])


    def _make_card(self, parent, title: str | None = None, padding: int = 12):
        """Cria um card visual padrão usado no front profissional."""
        c = getattr(self, "ui_colors", {})
        card = ttk.Frame(parent, style="Card.TFrame", padding=padding)
        card.columnconfigure(0, weight=1)
        if title:
            ttk.Label(card, text=title.upper(), style="CardTitle.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        return card


    def _style_switch_button(self, btn):
        try:
            on = bool(btn._switch_var.get())
            text = btn._switch_text_on if on else btn._switch_text_off
            bg = "#16a34a" if on else "#dc2626"
            active_bg = "#15803d" if on else "#b91c1c"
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


    def _build_ui(self):
        """Plano B claro: layout novo para Visão, mantendo a lógica existente."""
        build_started = time.perf_counter()
        self._configure_professional_theme()
        c = self.ui_colors

        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.notebook = ttk.Notebook(self.root, style="Hidden.TNotebook")
        self.notebook.grid(row=0, column=0, sticky="nsew")

        self.vision_tab = ttk.Frame(self.notebook, style="App.TFrame")
        self.notebook.add(self.vision_tab, text="Visão")

        self.vision_tab.columnconfigure(0, weight=1)
        self.vision_tab.rowconfigure(0, weight=1)

        shell = ttk.Frame(self.vision_tab, style="App.TFrame")
        shell.grid(row=0, column=0, sticky="nsew")
        shell.columnconfigure(1, weight=1)
        shell.rowconfigure(0, weight=1)

        # Menu lateral claro, diferente da versão escura.
        sidebar = ttk.Frame(shell, style="Sidebar.TFrame", width=145)
        sidebar.grid(row=0, column=0, sticky="ns")
        sidebar.grid_propagate(False)
        sidebar.columnconfigure(0, weight=1)

        ttk.Label(sidebar, text="TuboVision", style="SidebarActive.TLabel", anchor="center", font=("Segoe UI", 12, "bold")).grid(row=0, column=0, sticky="ew", pady=(18, 6), padx=8)
        ttk.Label(sidebar, text="Inspeção Industrial", style="Sidebar.TLabel", anchor="center").grid(row=1, column=0, sticky="ew", pady=(0, 18), padx=10)

        self.sidebar_buttons = {}
        nav_items = [
            ("visao", "▣  Visão", "SidebarActive.TButton", lambda: self._sidebar_go_to("visao")),
            ("nova_linha", "+  Nova linha", "Sidebar.TButton", lambda: self._sidebar_go_to("nova_linha")),
            ("fechar_linha_2", "×  Fechar linha 2", "Sidebar.TButton", lambda: self._sidebar_go_to("fechar_linha_2")),
            ("ajuste_imagem", "☼  Ajuste imagem", "Sidebar.TButton", lambda: self._sidebar_go_to("ajuste_imagem")),
            ("modelos", "▱  Modelos", "Sidebar.TButton", lambda: self._sidebar_go_to("modelos")),
            ("relatorios", "▤  Relatórios", "Sidebar.TButton", lambda: self._sidebar_go_to("relatorios")),
            ("config", "⚙  Config", "Sidebar.TButton", lambda: self._sidebar_go_to("config")),
        ]
        for idx, (key, label, style_name, command) in enumerate(nav_items, start=2):
            btn = ttk.Button(sidebar, text=label, style=style_name, command=command)
            btn.grid(row=idx, column=0, sticky="ew", padx=12, pady=5)
            self.sidebar_buttons[key] = btn

        # O botão "Fechar linha 2" só deve aparecer na Linha 1 quando a Linha 2 estiver aberta.
        # Quando a Linha 2 não estiver ativa, o botão fica oculto para não confundir o operador.
        self._close_line_2_nav_grid_info = None
        try:
            close_line_2_btn = self.sidebar_buttons.get("fechar_linha_2")
            if close_line_2_btn is not None:
                self._close_line_2_nav_grid_info = dict(close_line_2_btn.grid_info())
                close_line_2_btn.grid_remove()
        except Exception:
            pass

        sidebar.rowconfigure(99, weight=1)
        ttk.Button(sidebar, text="?  Ajuda", style="Sidebar.TButton", command=self._show_help_dialog).grid(row=100, column=0, sticky="ew", padx=12, pady=(8, 4))
        ttk.Button(sidebar, text="↩  Sair", style="Sidebar.TButton", command=self._on_close).grid(row=101, column=0, sticky="ew", padx=12, pady=(4, 16))

        content = ttk.Frame(shell, style="App.TFrame", padding=(8, 6, 8, 8))
        content.grid(row=0, column=1, sticky="nsew")
        content.columnconfigure(0, weight=1, minsize=0)
        content.columnconfigure(1, weight=0, minsize=320)
        content.rowconfigure(1, weight=0)
        content.rowconfigure(2, weight=1)

        self.content_frame = content

        # Header em faixa clara, compactado para monitores menores.
        # Antes o cabeçalho usava 7 colunas largas e, em tela cheia com menu lateral,
        # textos como "Modelo ativo" e "Sistema online" ficavam cortados.
        # Agora as informações ficam em blocos compactos com wrap/anchoring fixo.
        header = ttk.Frame(content, style="Header.TFrame", padding=(8, 5))
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        header.columnconfigure(0, weight=0, minsize=120)
        header.columnconfigure(1, weight=3, minsize=300)
        header.columnconfigure(2, weight=0, minsize=155)
        header.columnconfigure(3, weight=1, minsize=180)

        title_box = ttk.Frame(header, style="Header.TFrame")
        title_box.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 12))
        ttk.Label(title_box, text="TuboVision", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(title_box, text="Inspeção Industrial", style="Subtitle.TLabel").grid(row=1, column=0, sticky="w")

        meta_box = ttk.Frame(header, style="Header.TFrame")
        meta_box.grid(row=0, column=1, rowspan=2, sticky="ew", padx=(0, 10))
        meta_box.columnconfigure(0, weight=1)
        meta_box.columnconfigure(1, weight=1)

        self.line_label_var = tk.StringVar(value=f"{self.cfg.instance.name}  •  ID: {self.cfg.instance.id}")
        ttk.Label(meta_box, text="LINHA", style="CardMuted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            meta_box,
            textvariable=self.line_label_var,
            style="TopMeta.TLabel",
            wraplength=260,
            justify=tk.LEFT,
        ).grid(row=1, column=0, sticky="w", padx=(0, 12))

        ttk.Label(meta_box, text="MODELO ATIVO", style="CardMuted.TLabel").grid(row=0, column=1, sticky="w")
        self.active_model_label = ttk.Label(
            meta_box,
            textvariable=self.active_model_display,
            style="HeaderValue.TLabel",
            wraplength=260,
            justify=tk.LEFT,
        )
        self.active_model_label.grid(row=1, column=1, sticky="w")

        self.header_reference_preview_label = tk.Label(
            header,
            text="Sem referência",
            bg="#ffffff",
            fg="#64748b",
            relief="solid",
            bd=1,
            width=18,
            height=4,
            anchor="center",
            justify="center",
            font=("Segoe UI", 7, "bold"),
        )
        # Miniatura compacta para não empurrar/ocultar textos do cabeçalho.
        self.header_reference_preview_label.grid(row=0, column=2, rowspan=2, sticky="nsew", padx=(0, 12), pady=(0, 0))

        status_box = ttk.Frame(header, style="Header.TFrame")
        status_box.grid(row=0, column=3, rowspan=2, sticky="e")
        status_box.columnconfigure(0, weight=1)
        status_box.columnconfigure(1, weight=1)
        ttk.Label(status_box, text="MODO", style="CardMuted.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 12))
        ttk.Label(status_box, text="● Sistema online", style="Success.TLabel").grid(row=0, column=1, sticky="e")
        ttk.Label(status_box, text="Produção", style="Success.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 12))
        ttk.Label(status_box, text="Operador", style="Subtitle.TLabel", justify=tk.RIGHT).grid(row=1, column=1, sticky="e")

        # Faixa de emergência: aparece em vermelho no topo do software quando
        # o botão físico de emergência da máquina estiver acionado.
        self.emergency_banner_frame = tk.Frame(content, bg="#b91c1c", bd=0, height=56)
        self.emergency_banner_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.emergency_banner_frame.grid_propagate(False)
        self.emergency_banner_frame.columnconfigure(0, weight=1)
        self.emergency_banner_label = tk.Label(
            self.emergency_banner_frame,
            textvariable=self.emergency_banner_var,
            bg="#b91c1c",
            fg="#ffffff",
            font=("Segoe UI", 18, "bold"),
            anchor="center",
            justify="center",
        )
        self.emergency_banner_label.grid(row=0, column=0, sticky="nsew", padx=10, pady=6)
        self.emergency_banner_frame.grid_remove()

        # Área de trabalho nova: câmera grande + cards operacionais na direita.
        workspace = ttk.Frame(content, style="App.TFrame")
        workspace.grid(row=2, column=0, sticky="nsew", padx=(0, 12))
        workspace.columnconfigure(0, weight=1)
        workspace.rowconfigure(0, weight=1)
        self.main_camera_area = workspace

        # Navegação Visão fica somente no menu lateral esquerdo.
        # Removidos os botões duplicados do topo da área de trabalho.
        camera_card = ttk.Frame(workspace, style="Card.TFrame", padding=6)
        camera_card.grid(row=0, column=0, sticky="nsew")
        camera_card.columnconfigure(0, weight=1)
        camera_card.rowconfigure(1, weight=1, minsize=320)

        cam_top = ttk.Frame(camera_card, style="Card.TFrame")
        cam_top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        cam_top.columnconfigure(1, weight=1)
        ttk.Label(cam_top, text="INSPEÇÃO VISUAL E GEOMÉTRICA DO CAPILAR", style="Title.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 6)
        )
        ttk.Label(
            cam_top,
            text="Comparação com o gabarito para aprovação ou reprovação da peça.",
            style="CardMuted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 6))
        ttk.Label(cam_top, text="● AO VIVO", style="Success.TLabel").grid(row=2, column=0, sticky="w")
        ttk.Label(cam_top, text="ROI ativa • inspeção por peça", style="CardMuted.TLabel").grid(row=2, column=1, sticky="w", padx=(12, 0))
        ttk.Label(cam_top, text="Câmera 0", style="Accent.TLabel").grid(row=2, column=2, sticky="e")

        # Viewport independente da imagem.
        #
        # Antes o PhotoImage colocado diretamente no Label alterava o tamanho
        # solicitado pelo widget. Quando o texto do resultado crescia, o grid
        # recalculava a tela, a câmera diminuía e depois voltava.
        #
        # Agora o frame externo ocupa a área da câmera e não permite que a imagem
        # ou os cards inferiores alterem suas dimensões.
        self.preview_viewport = tk.Frame(
            camera_card,
            bg="#0b1624",
            bd=0,
            highlightthickness=0,
        )
        self.preview_viewport.grid(row=1, column=0, sticky="nsew")
        self.preview_viewport.grid_propagate(False)

        self.preview_label = ttk.Label(
            self.preview_viewport,
            anchor="center",
            background="#0b1624",
        )
        self.preview_label.place(
            x=0,
            y=0,
            relwidth=1.0,
            relheight=1.0,
        )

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
        # Painel inferior com altura reservada.
        #
        # O conteúdo do resultado pode mudar de uma para várias linhas, mas não
        # pode empurrar a câmera nem alterar o tamanho do preview.
        bottom = ttk.Frame(
            workspace,
            style="App.TFrame",
            height=168,
        )
        bottom.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        bottom.grid_propagate(False)
        self.bottom_summary_panel = bottom

        workspace.rowconfigure(2, weight=0, minsize=168)
        bottom.rowconfigure(0, weight=1)
        bottom.columnconfigure(0, weight=1, minsize=105)
        bottom.columnconfigure(1, weight=1, minsize=105)
        bottom.columnconfigure(2, weight=1, minsize=105)
        bottom.columnconfigure(3, weight=5, minsize=380)

        auto_card = self._make_card(bottom, None, padding=8)
        auto_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ttk.Label(auto_card, text="Esteira automática", style="MetricLabel.TLabel", wraplength=120).grid(row=0, column=0, sticky="w")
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
        ttk.Label(braco_card, text="Braço NG", style="MetricLabel.TLabel", wraplength=120).grid(row=0, column=0, sticky="w")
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
        ttk.Label(stats_card, text="Estatísticas", style="MetricLabel.TLabel", wraplength=130).grid(row=0, column=0, sticky="w")
        ttk.Label(stats_card, textvariable=self.counts_var, style="Accent.TLabel", justify=tk.LEFT, wraplength=130).grid(row=1, column=0, sticky="w", pady=(4, 0))

        result_card = self._make_card(bottom, None, padding=8)
        result_card.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        result_card.grid_propagate(False)
        result_card.columnconfigure(0, weight=1)
        result_card.rowconfigure(1, weight=1, minsize=92)

        ttk.Label(
            result_card,
            text="Último teste / Resultado atual",
            style="MetricLabel.TLabel",
            wraplength=470,
        ).grid(row=0, column=0, sticky="w")

        self.result_confidence_label = ttk.Label(
            result_card,
            textvariable=self.confidence_var,
            style="CardMuted.TLabel",
            justify=tk.LEFT,
            wraplength=470,
            anchor="nw",
            font=("Segoe UI", 8),
        )
        self.result_confidence_label.grid(
            row=1,
            column=0,
            sticky="nw",
            pady=(4, 0),
        )

        self.result_summary_label = ttk.Label(
            result_card,
            textvariable=self.result_var,
            style="ResultSmallNeutral.TLabel",
            justify=tk.LEFT,
            wraplength=360,
            anchor="w",
        )
        self.result_summary_label.grid(
            row=2,
            column=0,
            sticky="w",
            pady=(2, 0),
        )

        # Lateral direita compacta: resultado, inspeção, rejeição, ferramentas.
        right = ttk.Frame(content, style="App.TFrame", width=340)
        right.grid(row=2, column=1, sticky="nsew")
        right.grid_propagate(False)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self.controls_drawer = right
        self.controls_drawer_visible = True

        # Painel direito rolável.
        # Nenhum parâmetro fica oculto: Câmera, Inspeção, Rejeição NG,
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

        result_panel = self._make_card(controls_panel, "Resultado atual", padding=10)
        result_panel.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        result_panel.columnconfigure(0, weight=1)
        self.result_status_label = ttk.Label(result_panel, textvariable=self.result_var, style="ResultNeutral.TLabel", wraplength=320)
        self.result_status_label.grid(row=1, column=0, sticky="w")
        ttk.Label(result_panel, textvariable=self.confidence_var, style="CardMuted.TLabel", justify=tk.LEFT, wraplength=320).grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.result_controls_card = result_panel

        camera_controls = self._make_card(controls_panel, "Câmera", padding=9)
        camera_controls.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.camera_controls_card = camera_controls
        self._admin_fields = {}
        ttk.Button(camera_controls, text="Alterar senha de administrador",
                   command=self._change_admin_password).grid(row=9, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(camera_controls, text="Bloquear e voltar à visão",
                   command=lambda: self._sidebar_go_to("visao")).grid(row=10, column=0, sticky="ew", pady=(4, 0))
        ttk.Label(camera_controls, text="Câmera de inspeção", style="CardMuted.TLabel").grid(row=1, column=0, sticky="w")
        self.camera_combo = ttk.Combobox(camera_controls, state="readonly")
        self.camera_combo.grid(row=2, column=0, sticky="ew", pady=(6, 6))
        ttk.Button(camera_controls, text="Escanear câmeras", command=self._leader_action(self._scan_cameras)).grid(row=3, column=0, sticky="ew", pady=(0, 4))
        ttk.Button(camera_controls, text="Usar câmera selecionada", style="Accent.TButton", command=self._leader_action(self._apply_selected_camera)).grid(row=4, column=0, sticky="ew")
        ttk.Button(camera_controls, text="Reiniciar câmera e buscar foco", style="Accent.TButton", command=self._leader_action(self._search_camera_focus_now_from_ui)).grid(row=5, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(camera_controls, text="Foco está bom — fixar", style="Success.TButton", command=self._leader_action(self._lock_camera_focus_now_from_ui)).grid(row=6, column=0, sticky="ew", pady=(6, 0))
        ttk.Label(camera_controls, textvariable=self.camera_focus_status_var,
                  style="CardMuted.TLabel", wraplength=280).grid(row=8, column=0, sticky="w", pady=(6, 0))

        roi_controls = ttk.LabelFrame(camera_controls, text="Área de inspeção (ROI)", padding=8)
        roi_controls.grid(row=7, column=0, sticky="ew", pady=(10, 0))
        roi_controls.columnconfigure(0, weight=1)
        roi_side = 'A' if int(self.cfg.instance.line_number) == 1 else 'B'
        ttk.Label(roi_controls, text='Mova a área ou arraste os quatro cantos.\nA posição é salva apenas para este lado.',
                  wraplength=280).grid(row=0, column=0, sticky='w', pady=(0, 6))
        ttk.Button(roi_controls, text=f'Ajustar ROI — Lado {roi_side}',
                   command=self._show_roi_editor).grid(row=1, column=0, sticky='ew')

        model_controls = self._make_card(controls_panel, "Modelo ativo", padding=10)
        model_controls.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.model_controls_card = model_controls
        self.model_combo = ttk.Combobox(model_controls, state="readonly")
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
            bg="#ffffff",
            fg="#64748b",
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
        ttk.Button(btns_model, text="Atualizar", command=self._leader_action(self._load_models)).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ttk.Button(btns_model, text="Criar", command=self._leader_action(self._create_model)).grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ttk.Button(model_controls, text="Salvar referência deste frame", style="Accent.TButton", command=self._leader_action(self._save_reference)).grid(row=8, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(model_controls, text="Excluir modelo ativo", style="Danger.TButton", command=self._leader_action(self._delete_selected_model)).grid(row=9, column=0, sticky="ew", pady=(6, 0))

        inspection_controls = self._make_card(controls_panel, "Inspeção", padding=9)
        inspection_controls.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        self.inspection_controls_card = inspection_controls
        ttk.Label(inspection_controls, text="Turno do teste", style="CardMuted.TLabel").grid(row=1, column=0, sticky="w")
        self.turno_combo = ttk.Combobox(inspection_controls, textvariable=self.selected_turno, state="disabled", values=["1", "2", "3"])
        self.turno_combo.grid(row=2, column=0, sticky="ew", pady=(5, 8))
        self.turno_combo.set("1")
        ttk.Label(inspection_controls, textvariable=self.shift_status_var, wraplength=280).grid(row=30, column=0, sticky="ew", pady=8)
        ttk.Button(inspection_controls, text="Configurar turnos de expediente", command=self._configure_shifts).grid(row=31, column=0, sticky="ew")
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
            textvariable=self._admin_draft("capture", self.inspection_capture_delay_var),
            width=8,
        )
        self.inspection_capture_delay_spinbox.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(
            capture_delay_frame,
            text="Salvar captura",
            style="Accent.TButton",
            command=self._leader_action(self._save_inspection_capture_delay_from_ui, "capture"),
        ).grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ttk.Label(
            inspection_controls,
            textvariable=self.inspection_capture_delay_status_var,
            style="Accent.TLabel",
            wraplength=300,
        ).grid(row=7, column=0, sticky="w", pady=(0, 6))

        ttk.Button(inspection_controls, text="Zerar contadores", command=self._leader_action(self._reset_counters)).grid(row=8, column=0, sticky="ew", pady=(0, 6))
        ttk.Button(inspection_controls, text="Excluir evidências", style="Danger.TButton", command=self._leader_action(self._delete_evidences_by_day)).grid(row=9, column=0, sticky="ew")

        # ============================================================
        # ARDUINO / PORTA COM DA LINHA ATUAL
        # ============================================================
        # Organização por linha:
        # - Linha 1 / Lado A: mostra e configura somente a COM do Lado A.
        # - Linha 2 / Lado B: mostra e configura somente a COM do Lado B.
        # O monitor USB continua mostrando os 4 dispositivos para diagnóstico geral.
        current_serial_side = self._get_active_reject_side()
        current_line_number = self._get_current_line_number()
        current_side_label = "Lado A" if current_serial_side == "A" else "Lado B"
        current_line_label = f"Linha {current_line_number} / {current_side_label}"

        serial_controls = self._make_card(controls_panel, f"Arduino / Porta COM - {current_line_label}", padding=9)
        serial_controls.grid(row=4, column=0, sticky="ew", pady=(0, 10))
        self.serial_controls_card = serial_controls
        serial_controls.columnconfigure(0, weight=1)
        serial_controls.columnconfigure(1, weight=1)

        ttk.Label(serial_controls, text=f"Porta {current_side_label}", style="CardMuted.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 6))
        ttk.Label(serial_controls, text="Baudrate", style="CardMuted.TLabel").grid(row=1, column=1, sticky="w", padx=(6, 0))

        # Mantém as variáveis A/B internas para salvar cada lado separadamente,
        # mas exibe somente a variável do lado da janela atual.
        current_port_var = self.reject_serial_port_a_var if current_serial_side == "A" else self.reject_serial_port_b_var
        self.reject_current_port_combo = ttk.Combobox(
            serial_controls,
            textvariable=self._admin_draft("serial", current_port_var),
            values=self._get_available_serial_ports(),
            width=10,
        )
        self.reject_current_port_combo.grid(row=2, column=0, sticky="ew", padx=(0, 6), pady=(3, 6))

        # Compatibilidade com métodos antigos de atualização de combos.
        if current_serial_side == "A":
            self.reject_port_a_combo = self.reject_current_port_combo
            self.reject_port_b_combo = None
        else:
            self.reject_port_a_combo = None
            self.reject_port_b_combo = self.reject_current_port_combo

        self.reject_baudrate_combo = ttk.Combobox(
            serial_controls,
            textvariable=self._admin_draft("serial", self.reject_serial_baudrate_var),
            values=["9600", "57600", "115200", "230400"],
            width=10,
        )
        self.reject_baudrate_combo.grid(row=2, column=1, sticky="ew", padx=(6, 0), pady=(3, 6))

        # Fixa o lado desta janela de acordo com a instância atual.
        # O operador não precisa escolher A/B manualmente; isso evita erro de operação.
        try:
            self.reject_active_side_var.set(current_serial_side)
            self.reject_active_side = current_serial_side
        except Exception:
            pass

        self.reject_auto_connect_check = ttk.Checkbutton(
            serial_controls,
            text="Conectar este lado ao abrir",
            variable=self._admin_draft("serial", self.reject_auto_connect_var),
        )
        self.reject_auto_connect_check.grid(row=3, column=0, columnspan=2, sticky="w", padx=(0, 0), pady=(3, 6))

        ttk.Button(
            serial_controls,
            text="Atualizar portas",
            command=self._refresh_reject_serial_port_combos,
        ).grid(row=4, column=0, sticky="ew", padx=(0, 6), pady=(0, 6))
        ttk.Button(
            serial_controls,
            text=f"Salvar COM {current_side_label}",
            style="Accent.TButton",
            command=self._leader_action(self._save_reject_serial_settings_from_ui, "serial"),
        ).grid(row=4, column=1, sticky="ew", padx=(6, 0), pady=(0, 6))

        ttk.Button(
            serial_controls,
            text=f"Conectar {current_side_label}",
            style="Success.TButton",
            command=self._leader_action(lambda: self._connect_reject_serial_async(side=current_serial_side), "serial"),
        ).grid(row=5, column=0, sticky="ew", padx=(0, 6), pady=(0, 6))
        ttk.Button(
            serial_controls,
            text=f"Desconectar {current_side_label}",
            style="Danger.TButton",
            command=self._leader_action(lambda: self._disconnect_reject_serial_side_from_ui(current_serial_side)),
        ).grid(row=5, column=1, sticky="ew", padx=(6, 0), pady=(0, 6))

        ttk.Label(
            serial_controls,
            textvariable=self.reject_serial_status_var,
            style="Accent.TLabel",
            wraplength=300,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(2, 0))

        usb_monitor_card = self._make_card(controls_panel, "Monitor USB / Conexões", padding=9)
        usb_monitor_card.grid(row=5, column=0, sticky="ew", pady=(0, 10))
        self.usb_monitor_card = usb_monitor_card
        usb_monitor_card.columnconfigure(0, weight=1)
        ttk.Label(
            usb_monitor_card,
            text="Alerta para câmera e Arduinos USB quando pararem de responder.",
            style="CardMuted.TLabel",
            wraplength=300,
        ).grid(row=1, column=0, sticky="w", pady=(0, 6))
        ttk.Label(
            usb_monitor_card,
            textvariable=self.usb_monitor_status_var,
            style="Accent.TLabel",
            wraplength=300,
            justify=tk.LEFT,
        ).grid(row=2, column=0, sticky="w", pady=(0, 6))
        ttk.Button(
            usb_monitor_card,
            text="Verificar conexões agora",
            command=self._run_usb_device_monitor_manual_async,
        ).grid(row=3, column=0, sticky="ew")

        reject_controls = self._make_card(controls_panel, "Rejeição NG", padding=9)
        reject_controls.grid(row=6, column=0, sticky="ew", pady=(0, 10))
        self.reject_controls_card = reject_controls
        reject_controls.columnconfigure(0, weight=1)
        reject_controls.columnconfigure(1, weight=1)
        reject_time_frame = ttk.Frame(reject_controls, style="Card.TFrame")
        reject_time_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        reject_time_frame.columnconfigure(0, weight=1)
        reject_time_frame.columnconfigure(1, weight=1)
        ttk.Label(reject_time_frame, text="Atraso após NG (s)", style="CardMuted.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 6))
        ttk.Label(reject_time_frame, text="Braço ligado (s)", style="CardMuted.TLabel").grid(row=0, column=1, sticky="w", padx=(6, 0))
        self.reject_delay_spinbox = ttk.Spinbox(reject_time_frame, from_=0.0, to=60.0, increment=0.1, textvariable=self._admin_draft("times", self.reject_delay_var), width=8)
        self.reject_delay_spinbox.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(3, 0))
        self.reject_activation_spinbox = ttk.Spinbox(reject_time_frame, from_=0.1, to=8.0, increment=0.1, textvariable=self._admin_draft("times", self.reject_activation_var), width=8)
        self.reject_activation_spinbox.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(3, 0))
        ttk.Button(reject_controls, text="Salvar tempos", style="Accent.TButton", command=self._leader_action(self._save_reject_delay_from_ui, "times")).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.reject_state_button = tk.Button(reject_controls, text="BRAÇO NG", command=self._toggle_reject_hand_shortcut, relief="flat", bd=0, padx=12, pady=7, font=("Segoe UI", 8, "bold"), cursor="hand2")
        self.reject_state_button.grid(row=3, column=0, columnspan=2, sticky="ew")

        # Range de confiança visível dentro do próprio card de Rejeição NG.
        # Compacto para caber em telas 1366x768.
        ttk.Separator(reject_controls, orient="horizontal").grid(row=4, column=0, columnspan=2, sticky="ew", pady=(5, 4))
        ttk.Label(reject_controls, text="Range de confiança", style="CardMuted.TLabel").grid(row=5, column=0, columnspan=2, sticky="w")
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
        ttk.Label(reject_controls, text="Alarme ANDON por rejeitos", style="CardMuted.TLabel").grid(row=12, column=0, columnspan=2, sticky="w")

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
            textvariable=self._admin_draft("andon", self.andon_consecutive_reject_threshold_var),
            width=8,
        ).grid(row=1, column=0, sticky="ew", padx=(0, 6))
        ttk.Spinbox(
            andon_threshold_frame,
            from_=1,
            to=999,
            increment=1,
            textvariable=self._admin_draft("andon", self.andon_total_reject_threshold_var),
            width=8,
        ).grid(row=1, column=1, sticky="ew", padx=(6, 6))
        ttk.Button(
            andon_threshold_frame,
            text="Salvar limites",
            style="Accent.TButton",
            command=self._leader_action(self._save_andon_threshold_from_ui, "andon"),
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
            command=self._leader_action(self._test_reject_hand_from_config),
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
        ttk.Button(tools_card, text="Ajuste de imagem", command=lambda: self._sidebar_go_to("ajuste_imagem")).grid(row=1, column=0, sticky="ew", padx=(0, 5))
        ttk.Button(tools_card, text="Relatório rápido", command=self._show_reports_dialog).grid(row=1, column=1, sticky="ew", padx=(5, 0))

        self.tips_controls_card = ttk.Frame(controls_panel, style="Card.TFrame")

        self._refresh_state_buttons()
        self._hide_controls_drawer()
        for event in ("<ButtonPress>", "<KeyPress>", "<MouseWheel>"):
            self.root.bind(event, self._renew_admin_timeout, add="+")
        try:
            self.root.after_idle(self._hide_controls_drawer)
        except Exception:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        build_ms = (time.perf_counter() - build_started) * 1000.0
        self._ui_slow_log(
            "_build_ui",
            build_ms,
            key="startup",
            source_thread="MainThread",
            threshold_ms=250.0,
        )


    def _hide_controls_drawer(self) -> None:
        if getattr(self, "_admin_timer", None):
            self.root.after_cancel(self._admin_timer)
            self._admin_timer = None
        if getattr(self, "controls_drawer_visible", False):
            self.root.focus_set()
        """Restaura a tela inicial de Visão.

        Sempre que o operador clicar em Visão, a tela precisa voltar ao mesmo
        estado de abertura: câmera grande + barra de status + cards inferiores.
        O painel direito de configuração não deve ocupar espaço nem deixar
        coluna vazia.
        """
        layout_started = time.perf_counter()
        try:
            if hasattr(self, "controls_drawer"):
                self.controls_drawer.grid_remove()

            if hasattr(self, "main_camera_area"):
                # A área da câmera pertence à row=2 do content_frame.
                # Usar row=1 fazia a tela/menu Config ficar cortado na parte inferior
                # porque row=1 é reservada para a faixa de emergência e não tem peso vertical.
                self.main_camera_area.grid_configure(row=2, column=0, columnspan=2, sticky="nsew", padx=(0, 0))

            if hasattr(self, "content_frame"):
                self.content_frame.columnconfigure(0, weight=1, minsize=0)
                self.content_frame.columnconfigure(1, weight=0, minsize=0)

            # Mantém os cards inferiores visíveis na tela inicial:
            # Esteira automática, Braço NG, Último teste e Resultado atual.
            self.controls_drawer_visible = False
        except Exception:
            pass

        layout_ms = (time.perf_counter() - layout_started) * 1000.0
        self._ui_slow_log(
            "_hide_controls_drawer",
            layout_ms,
            key="layout",
            source_thread="MainThread",
            threshold_ms=80.0,
        )


    def _show_controls_drawer(self, target: str = "config") -> None:
        """Mostra o drawer correto conforme o menu lateral selecionado.

        target:
        - modelos: somente controles de modelo
        - config: câmera, inspeção, rejeito e range
        """
        layout_started = time.perf_counter()
        try:
            if hasattr(self, "main_camera_area"):
                # Mantém a câmera na row=2, que é a linha expansível do layout.
                # Isso evita cortar o drawer Config/Modelos em monitores menores.
                self.main_camera_area.grid_configure(row=2, column=0, columnspan=1, sticky="nsew", padx=(0, 8))

            if hasattr(self, "content_frame"):
                self.content_frame.columnconfigure(0, weight=1, minsize=0)
                self.content_frame.columnconfigure(1, weight=0, minsize=320)

            if hasattr(self, "controls_drawer"):
                # O drawer também precisa ficar na row=2, junto da câmera.
                # Antes estava indo para row=1 e ficava espremido/cortado.
                self.controls_drawer.grid(row=2, column=1, sticky="nsew")
                self.controls_drawer_visible = True
        except Exception:
            pass

        try:
            if hasattr(self, "controls_canvas"):
                self.controls_canvas.yview_moveto(0.0)
        except Exception:
            pass

        self._reset_admin_drafts()
        self._sync_confidence_range_ui_for_model(self.selected_model.get())
        self._apply_controls_drawer_mode(target)
        self._renew_admin_timeout()

        try:
            self.controls_canvas.yview_moveto(0.0)
        except Exception:
            pass

        layout_ms = (time.perf_counter() - layout_started) * 1000.0
        self._ui_slow_log(
            "_show_controls_drawer",
            layout_ms,
            key="layout",
            source_thread="MainThread",
            threshold_ms=80.0,
        )


    def _apply_controls_drawer_mode(self, target: str) -> None:
        """Filtra os cards do painel direito para não misturar menus.

        Antes o menu Modelos abria o mesmo painel completo usado em Config,
        então apareciam câmera, inspeção, rejeito e range junto com modelo.
        Agora cada menu mostra apenas o que pertence a ele.
        """
        layout_started = time.perf_counter()
        target = (target or "config").lower()

        model_cards = ["model_controls_card"]
        config_cards = [
            "camera_controls_card",
            "inspection_controls_card",
            "serial_controls_card",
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

        layout_ms = (time.perf_counter() - layout_started) * 1000.0
        self._ui_slow_log(
            "_apply_controls_drawer_mode",
            layout_ms,
            key="layout",
            source_thread="MainThread",
            threshold_ms=80.0,
        )


    def _set_sidebar_active(self, active_key: str) -> None:
        """Atualiza destaque visual do menu lateral em todas as telas."""
        for attr_name in ("sidebar_buttons",):
            try:
                for key, btn in getattr(self, attr_name, {}).items():
                    btn.configure(style="SidebarActive.TButton" if key == active_key else "Sidebar.TButton")
            except Exception:
                pass

        # Mantém o botão remoto da Linha 2 consistente ao trocar de menu,
        # principalmente quando o operador minimiza/restaura janelas ou abre Config.
        try:
            self._refresh_close_line_2_button_visibility()
        except Exception:
            pass


    def _sidebar_go_to(self, target: str) -> None:
        """Ações reais do menu lateral profissional."""
        target = (target or "visao").strip().lower()
        if target in {"config", "modelos", "ajuste_imagem"}:
            self._hide_controls_drawer()
            self._set_sidebar_active("visao")
            if not self._require_admin():
                return

        if target == "visao":
            try:
                self.notebook.select(self.vision_tab)
            except Exception:
                pass
            self._set_sidebar_active("visao")
            self._hide_controls_drawer()
            return


        if target == "nova_linha":
            self._set_sidebar_active("nova_linha")
            self._open_new_line_window()
            # Depois de tentar abrir a nova linha, volta o destaque para a tela atual.
            try:
                self._set_sidebar_active("visao")
            except Exception:
                pass
            return

        if target == "fechar_linha_2":
            self._set_sidebar_active("fechar_linha_2")
            self._request_close_line_2_from_line_1()
            try:
                self._set_sidebar_active("visao")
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
                f"Modelo ativo: {model}\n"
                f"Turno: {self.selected_turno.get()}\n"
                f"Total testado: {total}\n"
                f"Aprovados: {ok}\n"
                f"Reprovados: {ng}\n"
                f"Aproveitamento: {aproveitamento:.1f}%\n\n"
                "Os dados são os mesmos contadores da tela atual."
            )
            messagebox.showinfo("Relatórios", msg, parent=self.root)
        except Exception as exc:
            messagebox.showerror("Relatórios", str(exc), parent=self.root)


    def _show_help_dialog(self) -> None:
        """Ajuda rápida funcional do sistema."""
        messagebox.showinfo(
            "Ajuda - TuboVision",
            "Fluxo recomendado:\n\n"
            "1. Escolha a câmera correta.\n"
            "2. Selecione o modelo ativo.\n"
            "3. Cadastre referências boas do capilar.\n"
            "4. Ajuste o tempo da mão de rejeito.\n"
            "5. Configure o range de confiança.\n"
            "6. Ative o teste automático da esteira.\n\n"
            "No modo Visão, a tela fica limpa e prioriza a câmera. Use Modelos ou Config para abrir o painel lateral somente quando precisar alterar algo.",
            parent=self.root,
        )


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


    def _safe_set_tk_var(self, tk_var, value):
        """Define StringVar/IntVar/DoubleVar sem acessar Tkinter por thread secundária."""
        def _apply():
            try:
                tk_var.set(value)
            except Exception:
                pass
        try:
            if threading.current_thread() is threading.main_thread():
                _apply()
            else:
                self.root.after(0, _apply)
        except Exception:
            try:
                _apply()
            except Exception:
                pass


    def _safe_set_status(self, text: str):
        """Atualiza status_var sem travar quando chamado por worker thread."""
        try:
            self._safe_set_tk_var(self.status_var, str(text))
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


    def _inspect_once(self):
        if not self._current_shift_allowed():
            return
        if getattr(self, 'roi_editor_active', False):
            return
        if self._is_emergency_inspection_blocked():
            self._set_status_text(
                "[SEGURANÇA] Inspeção manual bloqueada enquanto a emergência estiver acionada."
            )
            try:
                messagebox.showwarning(
                    "Emergência acionada",
                    "A inspeção está bloqueada pelo botão físico de emergência.\n\n"
                    "Libere a emergência e rearme o teste manualmente.",
                    parent=self.root,
                )
            except Exception:
                pass
            return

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


    def _distance_between_points(self, a, b) -> float:
        ax, ay = a
        bx, by = b
        return float(((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5)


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

    def _start_main_thread_watchdog(self) -> None:
        """Mede atrasos reais do event loop do Tkinter.

        O callback não evita o bloqueio, mas informa exatamente quando e por
        quanto tempo a interface deixou de responder.
        """
        self.main_thread_watchdog_interval_ms = 100
        self.main_thread_watchdog_warn_ms = 180.0
        self.main_thread_watchdog_last_tick = time.perf_counter()
        self.main_thread_watchdog_last_log_ts = 0.0

        try:
            self.root.after(
                self.main_thread_watchdog_interval_ms,
                self._main_thread_watchdog_tick,
            )
        except Exception:
            pass


    def _main_thread_watchdog_tick(self) -> None:
        now_perf = time.perf_counter()
        previous = float(
            getattr(self, "main_thread_watchdog_last_tick", now_perf) or now_perf
        )
        interval_ms = float(
            getattr(self, "main_thread_watchdog_interval_ms", 100) or 100
        )
        elapsed_ms = (now_perf - previous) * 1000.0
        delay_ms = max(0.0, elapsed_ms - interval_ms)
        self.main_thread_watchdog_last_tick = now_perf

        if delay_ms >= float(
            getattr(self, "main_thread_watchdog_warn_ms", 180.0) or 180.0
        ):
            now = time.time()
            last_log = float(
                getattr(self, "main_thread_watchdog_last_log_ts", 0.0) or 0.0
            )
            if (now - last_log) >= 1.0:
                self.main_thread_watchdog_last_log_ts = now
                try:
                    logger.warning(
                        "UI",
                        f"MainThread atrasou {delay_ms:.0f} ms "
                        f"(intervalo total {elapsed_ms:.0f} ms)",
                    )
                except Exception:
                    pass

        try:
            self.root.after(
                int(interval_ms),
                self._main_thread_watchdog_tick,
            )
        except Exception:
            pass


from ._common import *
from vision.coil_capture import capture_angle, edge_quality

try:
    from utils.logger import logger
    from utils.performance import PerformanceTimer
except Exception:
    logger = None
    PerformanceTimer = None



class CameraServiceMixin:

    def _camera_log(self, level: str, message: str) -> None:
        """Log seguro da câmera sem risco de derrubar a UI."""
        try:
            if logger is None:
                print(f"[CAMERA][{level.upper()}] {message}")
                return
            level = str(level or "info").lower()
            if level in ("ok", "success"):
                logger.ok("CAMERA", message)
            elif level in ("warn", "warning"):
                logger.warning("CAMERA", message)
            elif level in ("error", "erro"):
                logger.error("CAMERA", message)
            elif level in ("debug",):
                logger.debug("CAMERA", message)
            else:
                logger.info("CAMERA", message)
        except Exception:
            pass



    def _slow_detector_log(
        self,
        function_name: str,
        elapsed_ms: float,
        *,
        piece_id=None,
        stage: str = "",
        threshold_ms: float = 80.0,
        force: bool = False,
    ) -> None:
        """Registra somente funções lentas, sem poluir o log normal."""
        try:
            elapsed_ms = float(elapsed_ms)
        except Exception:
            return

        if not force and elapsed_ms < float(threshold_ms):
            return

        piece_text = f" | ID={piece_id}" if piece_id is not None else ""
        stage_text = f" | etapa={stage}" if stage else ""
        thread_name = threading.current_thread().name

        message = (
            f"SLOW {function_name} -> {elapsed_ms:.1f} ms"
            f"{piece_text}{stage_text} | thread={thread_name}"
        )

        try:
            if elapsed_ms >= 1000.0:
                self._camera_log("error", message)
            elif elapsed_ms >= 250.0:
                self._camera_log("warning", message)
            else:
                self._camera_log("info", message)
        except Exception:
            pass


    def _slow_piece_stage(
        self,
        piece_id,
        stage: str,
        elapsed_ms: float,
    ) -> None:
        """Armazena tempos por peça para gerar um resumo no fim do ciclo."""
        if piece_id is None:
            return

        try:
            if not hasattr(self, "slow_piece_lock"):
                self.slow_piece_lock = threading.Lock()
            if not hasattr(self, "slow_piece_timings"):
                self.slow_piece_timings = {}

            key = str(piece_id)
            with self.slow_piece_lock:
                item = self.slow_piece_timings.setdefault(
                    key,
                    {
                        "started_at": time.perf_counter(),
                        "stages": {},
                    },
                )
                item["stages"][str(stage)] = float(elapsed_ms)
        except Exception:
            pass


    def _slow_piece_report(self, piece_id) -> None:
        """Mostra o resumo completo do ciclo somente quando houver lentidão."""
        if piece_id is None:
            return

        try:
            key = str(piece_id)
            with self.slow_piece_lock:
                item = self.slow_piece_timings.pop(key, None)

            if not item:
                return

            stages = dict(item.get("stages", {}) or {})
            total_ms = (
                time.perf_counter()
                - float(item.get("started_at", time.perf_counter()))
            ) * 1000.0

            slowest_stage = "-"
            slowest_ms = 0.0
            for stage_name, stage_ms in stages.items():
                if float(stage_ms) > slowest_ms:
                    slowest_stage = str(stage_name)
                    slowest_ms = float(stage_ms)

            if total_ms < 250.0 and slowest_ms < 120.0:
                return

            ordered = " | ".join(
                f"{name}={float(value):.1f}ms"
                for name, value in stages.items()
            )

            self._camera_log(
                "warning" if total_ms < 1000.0 else "error",
                (
                    f"SLOW RESUMO ID {piece_id} | total={total_ms:.1f}ms | "
                    f"mais_lenta={slowest_stage}:{slowest_ms:.1f}ms"
                    + (f" | {ordered}" if ordered else "")
                ),
            )
        except Exception:
            pass


    def _ensure_camera_recovery_state(self) -> None:
        """Inicializa os estados da recuperação industrial quando necessário."""
        try:
            if not hasattr(self, "camera_recovery_lock"):
                self.camera_recovery_lock = threading.Lock()
            if not hasattr(self, "camera_recovery_cancel_event"):
                self.camera_recovery_cancel_event = threading.Event()
            if not hasattr(self, "camera_recovery_generation"):
                self.camera_recovery_generation = 0
            if not hasattr(self, "camera_recovery_thread"):
                self.camera_recovery_thread = None
            if not hasattr(self, "camera_reconnect_in_progress"):
                self.camera_reconnect_in_progress = False
            if not hasattr(self, "camera_last_reopen_ts"):
                self.camera_last_reopen_ts = 0.0
            if not hasattr(self, "camera_reconnect_cooldown_sec"):
                self.camera_reconnect_cooldown_sec = 2.0
            if not hasattr(self, "camera_recovery_max_attempts"):
                self.camera_recovery_max_attempts = 5
            if not hasattr(self, "camera_recovery_reason"):
                self.camera_recovery_reason = ""
            if not hasattr(self, "camera_runtime_status"):
                self.camera_runtime_status = "OFFLINE"
            if not hasattr(self, "camera_runtime_reason"):
                self.camera_runtime_reason = "camera_service_inicializado"
            if not hasattr(self, "camera_runtime_status_changed_ts"):
                self.camera_runtime_status_changed_ts = time.time()
            if not hasattr(self, "camera_service_reconnect_count"):
                self.camera_service_reconnect_count = 0
            if not hasattr(self, "camera_service_recovery_failures"):
                self.camera_service_recovery_failures = 0
            if not hasattr(self, "camera_service_read_failures"):
                self.camera_service_read_failures = 0
            if not hasattr(self, "camera_service_consecutive_failures"):
                self.camera_service_consecutive_failures = 0
            if not hasattr(self, "camera_service_last_frame_at"):
                self.camera_service_last_frame_at = None
            if not hasattr(self, "camera_service_last_frame_ts"):
                self.camera_service_last_frame_ts = 0.0
            if not hasattr(self, "camera_service_last_read_ms"):
                self.camera_service_last_read_ms = 0.0
            if not hasattr(self, "camera_service_read_ms_ema"):
                self.camera_service_read_ms_ema = 0.0
            if not hasattr(self, "camera_service_started_at"):
                self.camera_service_started_at = time.time()
        except Exception:
            pass


    def _cancel_camera_recovery(self) -> None:
        """Cancela tentativas antigas sem bloquear a interface."""
        self._ensure_camera_recovery_state()
        try:
            self.camera_recovery_generation = int(
                getattr(self, "camera_recovery_generation", 0) or 0
            ) + 1
            self.camera_recovery_cancel_event.set()
        except Exception:
            pass


    def _set_camera_runtime_status(self, status: str, reason: str = "") -> None:
        self._ensure_camera_recovery_state()
        normalized = str(status or "OFFLINE").strip().upper()
        if normalized not in {"ONLINE", "OFFLINE", "SEM_FRAME", "INSTAVEL", "RECONECTANDO"}:
            normalized = "OFFLINE"
        previous = str(getattr(self, "camera_runtime_status", "OFFLINE") or "OFFLINE").upper()
        self.camera_runtime_status = normalized
        if reason:
            self.camera_runtime_reason = str(reason)[:240]
        if normalized != previous:
            self.camera_runtime_status_changed_ts = time.time()
            level = "ok" if normalized == "ONLINE" else ("warning" if normalized in {"INSTAVEL", "SEM_FRAME", "RECONECTANDO"} else "error")
            self._camera_log(level, f"Estado da câmera alterado: {previous} -> {normalized}" + (f" | motivo={reason}" if reason else ""))

    def _sync_camera_manager_runtime_state(self) -> dict:
        try:
            cam_mgr = getattr(self.inspector, "camera", None)
            getter = getattr(cam_mgr, "get_runtime_state", None)
            state = getter() if callable(getter) else {}
            return state if isinstance(state, dict) else {}
        except Exception as exc:
            self._camera_log("debug", f"Falha leve ao ler runtime do CameraManager: {exc}")
            return {}

    def _derive_camera_service_status(self, latest_age_sec: float, *, opened: bool, reconnecting: bool, consecutive_failures: int) -> str:
        if reconnecting:
            return "RECONECTANDO"
        if not opened:
            return "OFFLINE"
        if latest_age_sec >= 3.0 or consecutive_failures >= 8:
            return "SEM_FRAME"
        if latest_age_sec >= 1.2 or consecutive_failures >= 3:
            return "INSTAVEL"
        return "ONLINE"

    def _reset_camera_frame_buffer(self, first_frame=None) -> None:
        """Inicializa buffer circular de frames da câmera.

        O preview e a inspeção passam a consumir sempre o frame mais recente,
        enquanto a thread de captura continua lendo sem esperar Tkinter/OpenCV.
        """
        try:
            maxlen = int(getattr(self, "camera_frame_buffer_size", 5) or 5)
        except Exception:
            maxlen = 5
        maxlen = max(2, min(12, maxlen))
        try:
            self.camera_frame_buffer_size = maxlen
            self.camera_frame_buffer = deque(maxlen=maxlen)
            self.camera_frame_sequence = 0
            self.camera_dropped_frames = 0
            self.camera_last_consumed_sequence = -1
            self.camera_capture_fps = 0.0
            self.camera_preview_fps = 0.0
            self.camera_preview_counter = 0
            self.camera_preview_fps_last_ts = time.time()
            self.camera_reader_last_frame_ts = 0.0
            self.camera_service_consecutive_failures = 0

            # Força a primeira atualização visual após troca/reconexão da câmera.
            self.preview_render_last_sequence = -1
            self.preview_render_last_ts = 0.0

            if first_frame is not None and getattr(first_frame, "size", 0) > 0:
                ts = time.time()
                self.camera_frame_sequence = 1
                self.camera_frame_buffer.append((1, ts, first_frame))
                self.camera_latest_raw_frame = first_frame
                self.camera_latest_frame_ts = ts
                self.camera_reader_last_frame_ts = ts
                self.camera_service_last_frame_ts = ts
                self.camera_service_last_frame_at = ts
                self._set_camera_runtime_status("ONLINE", "primeiro_frame_valido")
        except Exception as exc:
            self._camera_log("debug", f"Falha ao resetar buffer circular da câmera: {exc}")

    def _push_camera_frame_to_buffer(self, frame) -> None:
        """Publica frame no buffer circular com lock curto.

        Não faz cópia aqui para reduzir CPU. Quando uma inspeção precisar guardar
        snapshot, ela deve copiar no ponto de uso.
        """
        if frame is None or getattr(frame, "size", 0) == 0:
            return
        try:
            ts = time.time()
            with self.camera_frame_lock:
                if not hasattr(self, "camera_frame_buffer") or self.camera_frame_buffer is None:
                    self.camera_frame_buffer = deque(maxlen=int(getattr(self, "camera_frame_buffer_size", 5) or 5))
                before_len = len(self.camera_frame_buffer)
                max_len = int(getattr(self.camera_frame_buffer, "maxlen", 5) or 5)
                self.camera_frame_sequence = int(getattr(self, "camera_frame_sequence", 0) or 0) + 1
                seq = int(self.camera_frame_sequence)
                if before_len >= max_len:
                    self.camera_dropped_frames = int(getattr(self, "camera_dropped_frames", 0) or 0) + 1
                self.camera_frame_buffer.append((seq, ts, frame))
                self.camera_latest_raw_frame = frame
                self.camera_latest_frame_ts = ts
                self.camera_reader_last_frame_ts = ts
                self.camera_service_last_frame_ts = ts
                self.camera_service_last_frame_at = ts
                self.camera_service_consecutive_failures = 0
            self._set_camera_runtime_status("ONLINE", "frame_publicado")
        except Exception as exc:
            self._camera_log("debug", f"Falha ao publicar frame no buffer: {exc}")

    def _get_camera_runtime_stats(self) -> dict:
        self._ensure_camera_recovery_state()
        try:
            with self.camera_frame_lock:
                buffer_len = len(getattr(self, "camera_frame_buffer", []) or [])
                latest_ts = float(getattr(self, "camera_latest_frame_ts", 0.0) or 0.0)
                sequence = int(getattr(self, "camera_frame_sequence", 0) or 0)
                dropped_frames = int(getattr(self, "camera_dropped_frames", 0) or 0)
        except Exception:
            buffer_len, latest_ts, sequence, dropped_frames = 0, 0.0, 0, 0

        age = time.time() - latest_ts if latest_ts else 999.0
        manager_state = self._sync_camera_manager_runtime_state()
        opened = bool(manager_state.get("opened") or manager_state.get("is_open") or manager_state.get("is_opened") or manager_state.get("connected") or manager_state.get("is_connected"))
        reconnecting = bool(getattr(self, "camera_reconnect_in_progress", False) or manager_state.get("is_reconnecting") or manager_state.get("reconnecting"))
        consecutive_failures = max(int(getattr(self, "camera_service_consecutive_failures", 0) or 0), int(manager_state.get("consecutive_read_failures", 0) or 0))
        status = self._derive_camera_service_status(age, opened=opened, reconnecting=reconnecting, consecutive_failures=consecutive_failures)
        manager_status = str(manager_state.get("camera_status") or manager_state.get("status") or "").upper()
        if manager_status in {"OFFLINE", "SEM_FRAME", "INSTAVEL", "RECONECTANDO"}:
            status = manager_status
        self._set_camera_runtime_status(status, str(manager_state.get("last_status_reason") or getattr(self, "camera_runtime_reason", "") or ""))

        try:
            manager_fps = float(manager_state.get("camera_fps", manager_state.get("current_fps", manager_state.get("measured_fps", 0.0))) or 0.0)
        except Exception:
            manager_fps = 0.0
        capture_fps = float(getattr(self, "camera_capture_fps", 0.0) or 0.0)
        official_fps = capture_fps if capture_fps > 0.0 else manager_fps
        reconnect_count = max(int(getattr(self, "camera_service_reconnect_count", 0) or 0), int(manager_state.get("reconnect_count", manager_state.get("camera_reconnect_count", 0)) or 0))
        last_frame_at = latest_ts or manager_state.get("last_frame_at") or manager_state.get("last_frame_timestamp") or None

        return {
            "camera_status": status, "status": status, "camera_state": status,
            "camera_index": manager_state.get("camera_index", getattr(getattr(self.inspector, "camera", None), "current_index", None)),
            "camera_id": manager_state.get("camera_id"), "backend": manager_state.get("backend", ""),
            "opened": opened, "is_open": opened, "is_opened": opened, "connected": opened, "is_connected": opened,
            "is_reconnecting": reconnecting, "reconnecting": reconnecting,
            "camera_fps": official_fps, "current_fps": official_fps, "measured_fps": official_fps,
            "capture_fps": capture_fps, "preview_fps": float(getattr(self, "camera_preview_fps", 0.0) or 0.0),
            "buffer_len": buffer_len, "dropped_frames": dropped_frames, "latest_age_sec": age,
            "last_valid_frame_age_sec": age, "last_frame_at": last_frame_at, "last_frame_timestamp": last_frame_at,
            "sequence": sequence, "last_read_elapsed_ms": float(getattr(self, "camera_service_last_read_ms", manager_state.get("last_read_elapsed_ms", 0.0)) or 0.0),
            "average_read_elapsed_ms": float(getattr(self, "camera_service_read_ms_ema", manager_state.get("average_read_elapsed_ms", 0.0)) or 0.0),
            "read_failure_count": max(int(getattr(self, "camera_service_read_failures", 0) or 0), int(manager_state.get("read_failure_count", 0) or 0)),
            "consecutive_read_failures": consecutive_failures, "reconnect_count": reconnect_count, "camera_reconnect_count": reconnect_count,
            "recovery_attempts": int(manager_state.get("recovery_attempts", 0) or 0),
            "recovery_failure_count": max(int(getattr(self, "camera_service_recovery_failures", 0) or 0), int(manager_state.get("recovery_failure_count", 0) or 0)),
            "last_recovery_ts": manager_state.get("last_recovery_ts", 0.0),
            "last_open_error": manager_state.get("last_open_error", getattr(self, "camera_last_error", "")),
            "started_at": manager_state.get("started_at", getattr(self, "camera_service_started_at", None)),
            "last_status_change_ts": float(getattr(self, "camera_runtime_status_changed_ts", 0.0) or 0.0),
            "last_status_reason": str(getattr(self, "camera_runtime_reason", "") or ""),
        }

    @property
    def camera_status(self) -> str:
        try:
            return str(self._get_camera_runtime_stats().get("camera_status", "OFFLINE"))
        except Exception:
            return "OFFLINE"

    @property
    def current_fps(self) -> float:
        return float(getattr(self, "camera_capture_fps", 0.0) or 0.0)

    @property
    def measured_fps(self) -> float:
        return self.current_fps

    @property
    def reconnect_count(self) -> int:
        try:
            return int(self._get_camera_runtime_stats().get("reconnect_count", 0) or 0)
        except Exception:
            return 0

    @property
    def last_frame_at(self):
        return getattr(self, "camera_service_last_frame_at", None)

    @property
    def is_reconnecting(self) -> bool:
        return bool(getattr(self, "camera_reconnect_in_progress", False))

    def _get_active_model_storage_key(self, model_name: str | None = None) -> str:
        """Modelo ativo usado para salvar configuração por linha + modelo."""
        try:
            model = str(model_name or getattr(self, "selected_model_cached", "") or "").strip()
        except Exception:
            model = ""
        if not model:
            try:
                if hasattr(self, "selected_model"):
                    model = str(self.selected_model.get() or "").strip()
            except Exception:
                model = ""
        if not model:
            try:
                model = str(self.registry.get_selected_model() or "").strip()
            except Exception:
                model = ""
        return model or "__sem_modelo__"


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
            "camera_image_settings_by_line_model": {},
        }


    def _load_camera_image_settings(self, model_name: str | None = None) -> dict:
        settings = self._default_camera_image_settings()
        try:
            path = getattr(self, "image_settings_file", None)
            if path is not None and path.exists():
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    settings.update(loaded)
                    scoped = self._get_line_model_bucket(loaded, "camera_image_settings_by_line_model", model_name)
                    if scoped:
                        settings.update(scoped)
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
            data = {}
            if self.image_settings_file.exists():
                try:
                    loaded = json.loads(self.image_settings_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        data = loaded
                except Exception:
                    data = {}

            # Mantém top-level como último valor salvo para compatibilidade,
            # mas a configuração real usada em produção fica por linha + modelo.
            data.update(settings)
            data = self._set_line_model_bucket(
                data,
                "camera_image_settings_by_line_model",
                settings,
            )
            self.image_settings_file.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            self.image_settings = dict(settings)
            self._set_status_text(
                f"Ajustes da imagem salvos para {self._get_line_storage_key()} | modelo {self._get_active_model_storage_key()}."
            )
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
        for live, draft in self._admin_fields.get("image", ()):
            draft.set(live.get())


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
        """Liga/desliga o autofocus da câmera sem travar a interface.

        Algumas webcams USB aceitam CAP_PROP_AUTOFOCUS apenas por DirectShow,
        outras retornam False mesmo aplicando o comando. Por isso tentamos
        mais de uma forma e registramos o último estado solicitado.
        """
        ok_values = []
        try:
            cap = self._get_camera_capture()
            if cap is None:
                return False

            value = 1 if enabled else 0
            with self.camera_io_lock:
                for v in (value, float(value), bool(value)):
                    try:
                        ok_values.append(bool(cap.set(cv2.CAP_PROP_AUTOFOCUS, v)))
                    except Exception:
                        pass

            self.camera_last_autofocus_apply_ts = time.time()
            self.camera_last_autofocus_requested = bool(enabled)
            return any(ok_values)
        except Exception:
            return False


    def _kick_camera_autofocus_async(self, duration: float, reason: str = "") -> None:
        """Força uma busca de foco sem travar a tela.

        O botão "Buscar foco automático" precisa fazer algo perceptível na produção.
        Então esta rotina:
        - dá um "kick" no autofocus da webcam;
        - mantém o autofocus ligado por alguns segundos;
        - não segura o loop da câmera nem a interface;
        - ao final, tenta travar o foco novamente.
        """
        try:
            duration = max(2.0, min(15.0, float(duration)))
        except Exception:
            duration = 8.0

        def ui_set(text: str) -> None:
            try:
                self.camera_focus_status_var.set(text)
                self._set_status_text(text)
            except Exception:
                pass

        def worker():
            ok_any = False
            started = time.time()
            try:
                # Liga o autofocus uma única vez e deixa a própria câmera estabilizar.
                # A versão anterior ficava reenviando CAP_PROP_AUTOFOCUS em loop;
                # em algumas webcams isso faz a lente ficar oscilando sem parar.
                try:
                    cap = self._get_camera_capture()
                    if cap is not None:
                        with self.camera_io_lock:
                            ok_any = bool(cap.set(cv2.CAP_PROP_AUTOFOCUS, 1)) or ok_any
                except Exception:
                    pass

                while (time.time() - started) < duration and bool(getattr(self, "camera_autofocus_active", False)):
                    time.sleep(0.25)

                # Ao final, trava novamente para a lente não ficar caçando foco.
                try:
                    self.root.after(0, lambda: self._apply_camera_focus_lock(force=True))
                except Exception:
                    pass

                if not ok_any:
                    try:
                        self.root.after(
                            0,
                            lambda: ui_set(
                                "Comando de foco enviado, mas a câmera não confirmou autofocus. "
                                "Se continuar embasado, ajuste o foco físico da lente/webcam."
                            ),
                        )
                    except Exception:
                        pass
            except Exception as exc:
                try:
                    self.root.after(0, lambda e=str(exc): ui_set(f"Falha ao buscar foco automático: {e}"))
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()


    def _start_camera_autofocus_search(self, seconds: float | None = None, reason: str = "") -> None:
        """Força a câmera a procurar foco por alguns segundos.

        Diferente da versão anterior, este comando não trava o foco cedo demais.
        Ele mantém o autofocus ativo por tempo suficiente para a câmera ajustar
        e só depois tenta travar novamente.
        """
        try:
            duration = float(seconds if seconds is not None else self.camera_focus_startup_seconds)
            duration = max(2.0, min(15.0, duration))
            self.camera_autofocus_until_ts = time.time() + duration
            self.camera_autofocus_active = True
            self.camera_focus_good_frames = 0
            self.camera_blurry_consecutive_frames = 0
            self._set_camera_autofocus_enabled(True)
            self._kick_camera_autofocus_async(duration=duration, reason=reason)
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
            # Busca manual curta e controlada: liga uma vez e trava depois.
            # Tempo menor reduz a sensação de oscilação da câmera.
            self._start_camera_autofocus_search(seconds=4.0, reason="manual")
            self._save_camera_image_settings()
            messagebox.showinfo(
                "Foco da câmera",
                "Busca de foco iniciada. Aguarde alguns segundos olhando a imagem ao vivo.\n\n"
                "Se a imagem não mudar, essa webcam pode não aceitar controle de autofocus pelo sistema; "
                "nesse caso será necessário ajustar o foco físico da lente/câmera.",
                parent=self.root,
            )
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
        if getattr(self, 'camera_focus_cycle_active', False):
            return
        try:
            if not bool(self.camera_focus_lock_enabled_var.get()):
                self.camera_blurry_consecutive_frames = 0
                return

            now = time.time()

            # Durante a janela de busca, NÃO fica reenviando autofocus em loop.
            # Algumas webcams oscilam quando recebem CAP_PROP_AUTOFOCUS repetidamente.
            # A busca manual liga uma vez, aguarda o tempo e depois trava.
            if self.camera_autofocus_active or now < float(getattr(self, "camera_autofocus_until_ts", 0.0)):
                if frame_blurry:
                    self.camera_focus_good_frames = 0
                    self.camera_focus_status_var.set(
                        f"Buscando foco automático | nitidez {self.last_focus_score:.1f}"
                    )
                    # Não trava imediatamente em imagem ruim. Mantém a busca até o tempo final;
                    # ao terminar, tenta travar, mas informa o operador caso a câmera não tenha focado.
                    if now >= float(getattr(self, "camera_autofocus_until_ts", 0.0)):
                        self.camera_autofocus_active = False
                        self.camera_autofocus_until_ts = 0.0
                        self._apply_camera_focus_lock(force=True)
                        self._set_status_text(
                            "Busca de foco finalizada. Se a imagem continuar embasada, ajuste o foco físico da câmera."
                        )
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

            # Produção normal: não religar autofocus por um frame ruim isolado.
            if frame_blurry:
                self.camera_blurry_consecutive_frames = int(getattr(self, "camera_blurry_consecutive_frames", 0)) + 1
                self.camera_focus_status_var.set(
                    f"Foco travado | nitidez baixa {self.last_focus_score:.1f} | frames {self.camera_blurry_consecutive_frames}"
                )

                # Em produção, não religamos autofocus automaticamente.
                # Se a imagem estiver ruim, o operador usa o botão "Buscar foco automático"
                # ou ajusta fisicamente a lente. Isso evita oscilação durante a produção.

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
                return 0.0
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
            dialog.title("Ajustar imagem da câmera — Salvar ajustes para aplicar")
            dialog.transient(self.root)
            dialog.grab_set()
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

            self._admin_fields["image"] = []
            def add_scale(row: int, label: str, var: tk.DoubleVar, from_: float, to: float, suffix: str = ""):
                var = self._admin_draft("image", var)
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

            tk.Checkbutton(container, text="Usar estes ajustes também na inspeção/detecção", variable=self._admin_draft("image", self.image_apply_to_inspection_var), bg="#f8fafc", fg="#111827", activebackground="#f8fafc", activeforeground="#0ea5e9", selectcolor="#ffffff", font=("Segoe UI", 9)).grid(row=7, column=0, columnspan=3, sticky="w", pady=(10, 3))
            tk.Checkbutton(container, text="Travar foco da câmera e evitar autofocus", variable=self._admin_draft("image", self.camera_focus_lock_enabled_var), bg="#f8fafc", fg="#111827", activebackground="#f8fafc", activeforeground="#0ea5e9", selectcolor="#ffffff", font=("Segoe UI", 9)).grid(row=8, column=0, columnspan=3, sticky="w", pady=(3, 3))
            tk.Checkbutton(container, text="Pausar inspeção automática quando a imagem estiver embasada", variable=self._admin_draft("image", self.camera_blur_guard_enabled_var), bg="#f8fafc", fg="#111827", activebackground="#f8fafc", activeforeground="#0ea5e9", selectcolor="#ffffff", font=("Segoe UI", 9)).grid(row=9, column=0, columnspan=3, sticky="w", pady=(3, 8))
            add_scale(10, "Foco mín.", self.camera_blur_min_score_var, 1, 120, "")
            tk.Label(container, textvariable=self.camera_focus_status_var, bg="#f8fafc", fg="#0ea5e9", font=("Segoe UI", 9, "bold"), anchor="w").grid(row=11, column=0, columnspan=3, sticky="ew", pady=(0, 8))

            actions = tk.Frame(container, bg="#f8fafc")
            actions.grid(row=12, column=0, columnspan=3, sticky="ew", pady=(8, 0))
            actions.columnconfigure(0, weight=1)
            tk.Button(actions, text="Buscar foco", command=self._leader_action(self._search_camera_focus_now_from_ui), bg="#2563eb", fg="#ffffff", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=0, padx=4)
            tk.Button(actions, text="Foco está bom — fixar", command=self._leader_action(self._lock_camera_focus_now_from_ui), bg="#16a34a", fg="#ffffff", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=1, padx=4)
            tk.Button(actions, text="Resetar", command=self._leader_action(self._reset_camera_image_settings), bg="#f1f5f9", fg="#111827", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=2, padx=4)
            tk.Button(actions, text="Salvar ajustes", command=self._leader_action(self._save_camera_image_settings, "image"), bg="#0ea5e9", fg="#ffffff", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).grid(row=0, column=3, padx=4)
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
            # Tempo real em que o braço fica acionado depois do REJEITO_ON.
            # Esse tempo agora é controlado pelo Python/app.py, não pelo delay do Arduino.
            "reject_activation_seconds": 0.5,
            "inspection_capture_delay_seconds": 0.0,
            # Fallback global para compatibilidade com arquivos antigos.
            # A calibração correta agora é por modelo em confidence_ranges_by_model.
            "confidence_range_enabled": False,
            "confidence_min_pct": 80.0,
            "confidence_max_pct": 90.0,
            "confidence_ranges_by_model": {},
            # Novas configurações separadas por linha + modelo.
            # Ex.: operational_settings_by_line_model["linha_1"]["2500"]
            #      confidence_ranges_by_line_model["linha_2"]["2500"]
            "operational_settings_by_line_model": {},
            "confidence_ranges_by_line_model": {},
            # ANDON por NG seguidos e por NG total acumulado.
            # Ex.: alerta com 3 NG seguidos OU 10 NG no total do lote/turno.
            "andon_reject_threshold": 3,  # compatibilidade com versões antigas
            "andon_consecutive_reject_threshold": 3,
            "andon_total_reject_threshold": 10,
            # Comunicação serial dos dois Arduinos de rejeito/ANDON.
            # A porta COM real é escolhida no Windows/Python, não no Arduino.
            "reject_serial_port_a": "COM5",
            "reject_serial_port_b": "COM3",
            "reject_serial_baudrate": 115200,
            # AUTO tenta decidir pelo nome da instância/linha. Também pode ser A ou B.
            "reject_active_side": "AUTO",
            "reject_auto_connect_on_startup": True,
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
            clean["reject_delay_seconds"] = max(0.0, min(60.0, float(settings.get("reject_delay_seconds", 1.0))))
        except Exception:
            clean["reject_delay_seconds"] = 1.0

        try:
            clean["reject_activation_seconds"] = max(0.1, min(8.0, float(settings.get("reject_activation_seconds", 0.5))))
        except Exception:
            clean["reject_activation_seconds"] = 0.5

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

        # Preserva/normaliza ranges por linha + modelo.
        clean_line_ranges = {}
        line_ranges = settings.get("confidence_ranges_by_line_model", {})
        if isinstance(line_ranges, dict):
            for line_key, by_model in line_ranges.items():
                line = str(line_key or "").strip() or "linha_1"
                if not isinstance(by_model, dict):
                    continue
                clean_line_ranges[line] = {}
                for model_name, item in by_model.items():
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
                    clean_line_ranges[line][model_key] = {
                        "enabled": bool(item.get("enabled", clean["confidence_range_enabled"])),
                        "min_pct": float(item_min),
                        "max_pct": float(item_max),
                    }
        clean["confidence_ranges_by_line_model"] = clean_line_ranges

        # Preserva/normaliza tempos por linha + modelo.
        clean_line_ops = {}
        line_ops = settings.get("operational_settings_by_line_model", {})
        if isinstance(line_ops, dict):
            for line_key, by_model in line_ops.items():
                line = str(line_key or "").strip() or "linha_1"
                if not isinstance(by_model, dict):
                    continue
                clean_line_ops[line] = {}
                for model_name, item in by_model.items():
                    model_key = str(model_name or "").strip()
                    if not model_key or not isinstance(item, dict):
                        continue
                    row = {}
                    try:
                        row["reject_delay_seconds"] = max(0.0, min(60.0, float(item.get("reject_delay_seconds", clean["reject_delay_seconds"]))))
                    except Exception:
                        row["reject_delay_seconds"] = clean["reject_delay_seconds"]
                    try:
                        row["reject_activation_seconds"] = max(0.1, min(8.0, float(item.get("reject_activation_seconds", clean["reject_activation_seconds"]))))
                    except Exception:
                        row["reject_activation_seconds"] = clean["reject_activation_seconds"]
                    try:
                        row["inspection_capture_delay_seconds"] = max(0.0, min(10.0, float(item.get("inspection_capture_delay_seconds", clean["inspection_capture_delay_seconds"]))))
                    except Exception:
                        row["inspection_capture_delay_seconds"] = clean["inspection_capture_delay_seconds"]
                    clean_line_ops[line][model_key] = row
        clean["operational_settings_by_line_model"] = clean_line_ops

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


        # Configuração serial dos dois Arduinos.
        def _clean_port(value, fallback):
            port = str(value or fallback or "").strip().upper()
            port = port.replace(" ", "")
            return port or str(fallback or "COM4").strip().upper()

        clean["reject_serial_port_a"] = _clean_port(settings.get("reject_serial_port_a", "COM5"), "COM5")
        clean["reject_serial_port_b"] = _clean_port(settings.get("reject_serial_port_b", "COM3"), "COM3")

        try:
            baudrate = int(float(settings.get("reject_serial_baudrate", 115200)))
        except Exception:
            baudrate = 115200
        if baudrate <= 0:
            baudrate = 115200
        clean["reject_serial_baudrate"] = int(baudrate)

        side = str(settings.get("reject_active_side", "AUTO") or "AUTO").strip().upper()
        if side not in {"AUTO", "A", "B"}:
            side = "AUTO"
        clean["reject_active_side"] = side

        clean["reject_auto_connect_on_startup"] = bool(settings.get("reject_auto_connect_on_startup", True))

        return clean


    def _get_model_confidence_range(self, model_name: str | None = None) -> dict:
        """Retorna a calibração de confiança por linha + modelo.

        Prioridade:
        1. Linha atual + modelo atual;
        2. Modelo global antigo;
        3. Fallback global.
        """
        settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
        model = self._get_active_model_storage_key(model_name)
        line_key = self._get_line_storage_key()

        line_ranges = settings.get("confidence_ranges_by_line_model", {}) if isinstance(settings, dict) else {}
        if model and isinstance(line_ranges, dict):
            by_model = line_ranges.get(line_key, {})
            if isinstance(by_model, dict) and model in by_model:
                item = by_model.get(model) or {}
                return {
                    "enabled": bool(item.get("enabled", False)),
                    "min_pct": float(item.get("min_pct", 0.0)),
                    "max_pct": float(item.get("max_pct", 100.0)),
                }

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
        """Salva a faixa de aprovação separada por linha + modelo."""
        model = self._get_active_model_storage_key(model_name)
        if not model or model == "__sem_modelo__":
            return
        settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
        min_pct = max(0.0, min(100.0, float(min_pct)))
        max_pct = max(0.0, min(100.0, float(max_pct)))
        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct
        item = {
            "enabled": bool(enabled),
            "min_pct": float(min_pct),
            "max_pct": float(max_pct),
        }
        self.inspection_settings = self._set_line_model_bucket(
            settings,
            "confidence_ranges_by_line_model",
            item,
            model,
        )
        # Mantém fallback por modelo/global para compatibilidade com módulos antigos.
        ranges = dict(self.inspection_settings.get("confidence_ranges_by_model", {}) or {})
        ranges[model] = item
        self.inspection_settings["confidence_ranges_by_model"] = ranges
        self.inspection_settings["confidence_range_enabled"] = bool(enabled)
        self.inspection_settings["confidence_min_pct"] = float(min_pct)
        self.inspection_settings["confidence_max_pct"] = float(max_pct)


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
        if getattr(result, "geometry_veto", ""):
            result.approved = False
            return result
        model_name = str(getattr(result, "model_name", None) or self.selected_model.get() or "").strip()
        enabled, min_pct, max_pct = self._get_confidence_range_settings(model_name)
        confidence_pct = self._get_result_confidence_pct(result)

        if not enabled:
            return result

        result.approved = bool(min_pct <= confidence_pct <= max_pct)
        status = "OK" if result.approved else "NG_FORA_DO_INTERVALO"
        reason = (
            f"range_modelo_{model_name}:{status}:{confidence_pct:.1f}% "
            f"intervalo {min_pct:.1f}% a {max_pct:.1f}%"
        )
        try:
            if reason not in result.reasons:
                result.reasons.append(reason)
        except Exception:
            pass

        return result


    def _is_emergency_inspection_blocked(self) -> bool:
        """Retorna True quando a emergência física bloqueia qualquer inspeção."""
        try:
            return bool(getattr(self, "emergency_inspection_interlock_active", False))
        except Exception:
            return False


    def _set_emergency_inspection_interlock(
        self,
        active: bool,
        side: str = "",
        reason: str = "",
    ) -> None:
        """Ativa/desativa o intertravamento industrial de inspeção.

        Ao ATIVAR:
        - desliga o modo automático;
        - impede novos IDs e novas inspeções;
        - invalida jobs que já estavam executando;
        - limpa captura atrasada, fila local e fila do worker;
        - não contabiliza, não salva resultado e não agenda rejeito dos jobs cancelados.

        Ao LIBERAR:
        - remove somente o bloqueio físico;
        - mantém o modo automático DESLIGADO;
        - exige rearme manual pelo operador.
        """
        active = bool(active)
        side = str(side or "").strip().upper()
        reason = str(reason or "").strip()

        previous = bool(getattr(self, "emergency_inspection_interlock_active", False))

        self.emergency_inspection_interlock_active = active
        self.emergency_inspection_interlock_side = side if active else ""
        self.emergency_inspection_last_reason = reason
        self.emergency_inspection_generation = int(
            getattr(self, "emergency_inspection_generation", 0) or 0
        ) + 1

        if active:
            # Desarme manual obrigatório depois da emergência.
            try:
                self.auto_mode.set(False)
            except Exception:
                pass

            # Invalida e limpa tudo que ainda não terminou.
            try:
                self.inspection_queue.clear()
            except Exception:
                pass

            try:
                while True:
                    self.inspection_worker_queue.get_nowait()
                    try:
                        self.inspection_worker_queue.task_done()
                    except Exception:
                        pass
            except queue.Empty:
                pass
            except Exception:
                pass

            try:
                self.queued_track_ids.clear()
                self.processing_track_ids.clear()
            except Exception:
                pass

            try:
                for track in getattr(self, "object_tracks", {}).values():
                    if not isinstance(track, dict):
                        continue
                    if track.get("queued") or track.get("processing"):
                        track["queued"] = False
                        track["processing"] = False
                        track["tested"] = False
                        track["result_text"] = None
                        track["approved"] = None
            except Exception:
                pass

            try:
                with self.processing_lock:
                    self.is_processing = False
            except Exception:
                pass

            try:
                self.active_track_id = None
                self.auto_item_present = False
            except Exception:
                pass

            try:
                self._refresh_main_shortcut_labels()
            except Exception:
                pass

            try:
                self._set_final_result_status("EMERGÊNCIA — INSPEÇÃO BLOQUEADA")
            except Exception:
                pass

            try:
                self._set_status_text(
                    f"[SEGURANÇA] Emergência física Lado {side} acionada. "
                    "Esteira automática DESLIGADA e inspeções bloqueadas."
                )
            except Exception:
                pass

            if not previous:
                try:
                    self._append_reject_log(
                        f"[SAFETY] Emergência física Lado {side} acionada. "
                        "Inspeção automática desativada; filas e resultados pendentes cancelados.",
                        level="warning",
                        force=True,
                    )
                except Exception:
                    pass
            return

        # Emergência liberada: permanece desligado até rearme manual.
        try:
            self.auto_mode.set(False)
            self._refresh_main_shortcut_labels()
        except Exception:
            pass

        try:
            self._set_final_result_status("Emergência liberada — rearme manual necessário")
        except Exception:
            pass

        try:
            self._set_status_text(
                f"[SEGURANÇA] Emergência física Lado {side or '?'} liberada. "
                "Inspeção continua DESLIGADA; clique em LIGAR para rearmar."
            )
        except Exception:
            pass

        if previous:
            try:
                self._append_reject_log(
                    f"[SAFETY] Emergência física Lado {side or '?'} liberada. "
                    "Aguardando rearme manual do operador.",
                    force=True,
                )
            except Exception:
                pass


    def _toggle_auto_mode_shortcut(self):
        """Liga/desliga o teste automático direto pela tela principal."""
        if self._is_emergency_inspection_blocked():
            try:
                self.auto_mode.set(False)
                self._refresh_main_shortcut_labels()
                self._set_status_text(
                    "[SEGURANÇA] Não é possível ligar a esteira automática com a emergência acionada."
                )
            except Exception:
                pass
            return

        try:
            self.auto_mode.set(not bool(self.auto_mode.get()))
        except Exception:
            return
        self._toggle_auto_mode()
        self._refresh_main_shortcut_labels()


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
        self._set_line_model_operational_settings({"inspection_capture_delay_seconds": float(delay)})
        self._save_inspection_settings()

        msg = f"Captura salva: {delay:.1f}s após ID | {self._get_line_storage_key()} | modelo {self._get_active_model_storage_key()}"
        try:
            self.inspection_capture_delay_status_var.set(msg)
        except Exception:
            pass
        self._set_status_text(f"Tempo de captura da inspeção salvo: {delay:.1f}s após ID.")


    def _on_selected_model_changed_safe(self):
        """Atualiza cache/modelo ativo sempre pela thread principal do Tkinter.

        O trace do StringVar roda no Tkinter. Mantemos um cache em string para
        threads de dashboard/heartbeat não precisarem acessar selected_model.get()
        fora da main thread, evitando RuntimeError e travamentos.
        """
        try:
            model = str(self.selected_model.get() or "").strip()
        except Exception:
            model = str(getattr(self, "selected_model_cached", "") or "").strip()
        try:
            self.selected_model_cached = model
        except Exception:
            pass
        try:
            self._refresh_active_model_display()
        except Exception:
            try:
                self.active_model_display.set(f"Modelo ativo: {model or 'Nenhum'}")
            except Exception:
                pass
        # Ao trocar modelo, recarrega configurações específicas desta linha + modelo.
        try:
            if hasattr(self, "image_brightness_var"):
                self._sync_line_model_camera_image_settings_to_ui(model)
        except Exception:
            pass
        try:
            if hasattr(self, "reject_delay_var"):
                self._sync_line_model_operational_settings_to_ui(model)
        except Exception:
            pass


    def _probe_camera_index(self, index: int, read_frame: bool = True) -> bool:
        """Testa rapidamente se uma câmera pode ser aberta.

        Esse teste é usado somente para escolher câmera disponível para outra linha.
        A câmera da janela atual pode estar ocupada, então ela é considerada válida
        pela própria janela mesmo que o probe separado não consiga abrir.
        """
        cap = None
        try:
            if sys.platform.startswith("win"):
                cap = cv2.VideoCapture(int(index), cv2.CAP_DSHOW)
            else:
                cap = cv2.VideoCapture(int(index))
            if cap is None or not cap.isOpened():
                return False
            if not read_frame:
                return True
            ok, frame = cap.read()
            return bool(ok and frame is not None and getattr(frame, "size", 0) > 0)
        except Exception:
            return False
        finally:
            try:
                if cap is not None:
                    cap.release()
            except Exception:
                pass


    def _discover_camera_indices(self, include_current: bool = True, max_index: int = 2) -> list[int]:
        """Lista câmeras de forma leve, sem abrir VideoCapture em vários índices.

        Abrir várias capturas para procurar câmera (0..9) causa travamentos,
        avisos do OpenCV e disputa com a câmera em produção. Para o TuboVision
        atual, trabalhamos com as duas câmeras esperadas: 0 e 1. A presença física
        é confirmada pelo Monitor USB via Windows, sem roubar a câmera da linha.
        """
        indices: list[int] = []

        def add(idx):
            try:
                idx = int(idx)
                if idx >= 0 and idx not in indices:
                    indices.append(idx)
            except Exception:
                pass

        try:
            current_camera = int(self.selected_camera.get())
            if include_current:
                add(current_camera)
        except Exception:
            pass

        # Sempre mantém as duas opções principais visíveis para o operador.
        add(0)
        add(1)

        # Se o Windows indicar mais câmeras, adiciona sem abrir captura.
        try:
            count = len(self._get_windows_camera_devices())
            for idx in range(min(max(count, 2), max(2, int(max_index)))):
                add(idx)
        except Exception:
            pass

        return sorted(indices)


    def _refresh_camera_combo_from_indices(self, indices: list[int] | None = None) -> None:
        try:
            if indices is None:
                indices = self._discover_camera_indices(include_current=True)
            self.cameras = [type("CameraInfoLocal", (), {"index": int(idx), "label": f"Câmera {int(idx)}"})() for idx in indices]
            labels = [f"{int(c.index)} - {c.label}" for c in self.cameras]
            self.camera_combo["values"] = labels
            current_index = int(self.selected_camera.get())
            selected_pos = 0
            for i, cam in enumerate(self.cameras):
                if int(cam.index) == current_index:
                    selected_pos = i
                    break
            if labels:
                self.camera_combo.current(selected_pos)
        except Exception:
            pass


    def _get_available_model_names(self) -> list[str]:
        """Lista modelos com cache para não pesar no heartbeat/dashboard."""
        now = time.time()
        try:
            if getattr(self, "available_models_cache", None) and (now - float(getattr(self, "available_models_cache_ts", 0.0) or 0.0)) < 60.0:
                return list(self.available_models_cache)
        except Exception:
            pass
        try:
            models = sorted(
                [m for m in self.registry.list_models() if m and m != ".keep"],
                key=lambda x: str(x).lower(),
            )
            self.available_models_cache = list(models)
            self.available_models_cache_ts = now
            return models
        except Exception:
            try:
                return list(getattr(self, "available_models_cache", []) or [])
            except Exception:
                return []


    def _get_piece_id_side(self) -> str:
        """Retorna o lado industrial da janela para compor IDs únicos."""
        try:
            side = str(self._get_active_reject_side() or "").strip().upper()
            if side in {"A", "B"}:
                return side
        except Exception:
            pass

        try:
            instance_cfg = getattr(self.cfg, "instance", None)
            configured_side = (
                getattr(instance_cfg, "side", None)
                or getattr(instance_cfg, "line_side", None)
                or getattr(instance_cfg, "lado", None)
            )
            if configured_side:
                side = str(configured_side).strip().upper()
                if side in {"A", "B"}:
                    return side

            line_number = int(getattr(instance_cfg, "line_number", 1) or 1)
            return "A" if line_number == 1 else "B"
        except Exception:
            return "A"


    def _get_daily_piece_id_file_for_side(self, side: str | None = None) -> Path:
        """Usa um contador separado por lado para evitar disputa entre as linhas."""
        normalized_side = str(side or self._get_piece_id_side()).strip().upper()
        if normalized_side not in {"A", "B"}:
            normalized_side = "A"

        base_path = Path(self.daily_piece_id_file)
        return base_path.with_name(
            f"{base_path.stem}_{normalized_side}{base_path.suffix}"
        )


    def _extract_piece_id_from_filename(
        self,
        filename: str,
        expected_side: str | None = None,
    ) -> int | None:
        """Extrai IDs legados e industriais completos.

        Formatos aceitos:
        - Evidencia_ID_54_...
        - Evidencia_ID_A_54_...
        - Evidencia_ID_2504_A_54_...
        """
        try:
            text = str(filename or "")
            expected = str(expected_side or "").strip().upper()

            # Formato industrial atual: ID_MODELO_LADO_NUMERO.
            industrial = re.search(
                r"(?:^|[_\-\s])ID[_\-\s]+[^_\-\s]+[_\-\s]+(A|B)[_\-\s]+(\d+)(?:[_\-\s]|\.|$)",
                text,
                flags=re.IGNORECASE,
            )
            if industrial:
                file_side = str(industrial.group(1) or "").upper()
                if expected in {"A", "B"} and file_side != expected:
                    return None
                return int(industrial.group(2))

            # Formato intermediário: ID_LADO_NUMERO.
            sided = re.search(
                r"(?:^|[_\-\s])ID[_\-\s]+(A|B)[_\-\s]+(\d+)(?:[_\-\s]|\.|$)",
                text,
                flags=re.IGNORECASE,
            )
            if sided:
                file_side = str(sided.group(1) or "").upper()
                if expected in {"A", "B"} and file_side != expected:
                    return None
                return int(sided.group(2))

            # Formato legado sem lado.
            legacy = re.search(
                r"(?:^|[_\-\s])ID[_\-\s]+(\d+)(?:[_\-\s]|\.|$)",
                text,
                flags=re.IGNORECASE,
            )
            if legacy:
                return int(legacy.group(1))
        except Exception:
            pass
        return None


    def _next_piece_id_from_evidences(self, day: str | None = None) -> int:
        """Obtém o próximo número apenas dentro do dia atual e do lado atual."""
        day = day or date.today().isoformat()
        evidences_root = self.cfg.root_dir / self.cfg.runtime.evidences_dir
        day_root = evidences_root / day
        current_side = self._get_piece_id_side()
        highest = 0

        try:
            if day_root.exists():
                for item in day_root.rglob("*"):
                    if not item.is_file():
                        continue

                    text = str(item.name or "")

                    # Formato novo:
                    # Evidencia_ID_2504_A_20260728_12_...
                    match_new = re.search(
                        r"(?:^|[_\-\s])ID[_\-\s]+[^_\-\s]+"
                        r"[_\-\s]+(A|B)[_\-\s]+(\d{8})[_\-\s]+(\d+)"
                        r"(?:[_\-\s]|\.|$)",
                        text,
                        flags=re.IGNORECASE,
                    )
                    if match_new:
                        file_side = str(match_new.group(1) or "").upper()
                        file_day = str(match_new.group(2) or "")
                        if file_side == current_side and file_day == day.replace("-", ""):
                            highest = max(highest, int(match_new.group(3)))
                        continue

                    # Formato anterior do mesmo dia:
                    # Evidencia_ID_2504_A_12_...
                    piece_id = self._extract_piece_id_from_filename(
                        text,
                        expected_side=current_side,
                    )
                    if piece_id is not None:
                        highest = max(highest, int(piece_id))
        except Exception:
            pass

        return max(1, int(highest + 1))


    def _load_daily_piece_next_id(self) -> int:
        """Carrega o contador do dia atual, começando em 1."""
        today = date.today().isoformat()
        side = self._get_piece_id_side()
        side_file = self._get_daily_piece_id_file_for_side(side)
        evidence_next_id = self._next_piece_id_from_evidences(today)
        saved_next_id = 1
        saved_day = ""

        try:
            if side_file.exists():
                data = json.loads(side_file.read_text(encoding="utf-8"))
                saved_day = str(
                    data.get("date")
                    or data.get("date_last_update")
                    or ""
                )
                if saved_day == today:
                    saved_next_id = max(1, int(data.get("next_id", 1) or 1))
        except Exception:
            saved_next_id = 1
            saved_day = ""

        # Em um novo dia, o contador reinicia em 1.
        if saved_day != today:
            saved_next_id = 1

        next_id = max(1, int(saved_next_id), int(evidence_next_id))
        self.daily_piece_id_date = today
        self._save_daily_piece_next_id(today, next_id)
        return next_id


    def _save_daily_piece_next_id(
        self,
        day: str | None = None,
        next_id: int | None = None,
    ) -> None:
        """Salva atomicamente o próximo número do dia e do lado."""
        day = day or date.today().isoformat()
        next_id = max(
            1,
            int(
                next_id
                if next_id is not None
                else getattr(self, "daily_piece_next_id", 1)
            ),
        )
        side = self._get_piece_id_side()
        side_file = self._get_daily_piece_id_file_for_side(side)

        try:
            side_file.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 7,
                "date": day,
                "side": side,
                "next_id": next_id,
                "counter_policy": "daily_reset_with_date_in_external_id",
            }
            temp_file = side_file.with_suffix(side_file.suffix + ".tmp")
            temp_file.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            temp_file.replace(side_file)
        except Exception as exc:
            self._camera_log(
                "warning",
                f"Não foi possível persistir contador diário do lado {side}: {exc}",
            )


    def _allocate_daily_piece_id(self) -> int:
        """Reserva um número único dentro do dia, começando em 1."""
        if not hasattr(self, "daily_piece_id_lock"):
            self.daily_piece_id_lock = threading.Lock()

        with self.daily_piece_id_lock:
            today = date.today().isoformat()

            # Mudou o dia: reinicia o contador.
            if str(getattr(self, "daily_piece_id_date", "") or "") != today:
                self.daily_piece_id_date = today
                self.daily_piece_next_id = self._load_daily_piece_next_id()

            evidence_next_id = self._next_piece_id_from_evidences(today)
            current_next = max(
                1,
                int(getattr(self, "daily_piece_next_id", 1) or 1),
            )
            reserved_id = max(current_next, evidence_next_id)
            self.daily_piece_next_id = reserved_id + 1

            # Reserva persistida imediatamente para nunca repetir no mesmo dia.
            self._save_daily_piece_next_id(
                today,
                self.daily_piece_next_id,
            )
            return reserved_id


    def _commit_daily_piece_id_result(
        self,
        piece_id: int | str | None,
    ) -> None:
        """Confirma a inspeção sem permitir repetição dentro do dia."""
        try:
            if piece_id is None:
                return
            finished_id = int(piece_id)
        except Exception:
            return

        if not hasattr(self, "daily_piece_id_lock"):
            self.daily_piece_id_lock = threading.Lock()

        with self.daily_piece_id_lock:
            today = date.today().isoformat()
            evidence_next_id = self._next_piece_id_from_evidences(today)
            current_next = max(
                1,
                int(getattr(self, "daily_piece_next_id", 1) or 1),
            )
            self.daily_piece_next_id = max(
                current_next,
                finished_id + 1,
                evidence_next_id,
            )
            self.daily_piece_id_date = today
            self._save_daily_piece_next_id(
                today,
                self.daily_piece_next_id,
            )


    def _assign_daily_id_to_track(self, track_id: int) -> int:
        """Mantém o mesmo número durante toda a vida do track."""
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
        """Atualiza status por uma fila única e ignora texto repetido."""
        text = str(text or "").strip()
        if not text:
            return
        if text == getattr(self, "last_status_text", ""):
            return
        self.last_status_text = text

        try:
            self._ui_set_var("status", self.status_var, text)
        except Exception:
            pass


    def _set_result_text(self, text: str) -> None:
        """Atualiza resultado sem permitir acesso Tkinter por worker."""
        text = str(text or "").strip() or "Sem inspeção"
        if text == getattr(self, "last_result_panel_text", ""):
            return
        self.last_result_panel_text = text

        def apply_result():
            try:
                self.result_var.set(text)
                self._apply_result_label_style(text)
            except Exception:
                pass

        try:
            self._ui_submit("result:text", apply_result)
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
            self._ui_set_var("confidence", self.confidence_var, text)
        except Exception:
            pass


    def _set_parameters_text(self, text: str) -> None:
        text = str(text or "")
        if text == getattr(self, "last_parameters_text", ""):
            return
        self.last_parameters_text = text
        try:
            self._ui_set_var("parameters", self.parameters_var, text)
        except Exception:
            pass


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
        Isso impede que a prévia do menu Modelos vire uma faixa fina quando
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
        self.active_model_display.set(f"Modelo ativo: {model}")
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


    def _scan_cameras(self, initial: bool = False):
        """Atualiza a lista de câmeras disponíveis.

        A Linha 1 não fica presa em uma câmera fixa: ela abre com a câmera configurada
        quando possível, mas o operador pode escanear e trocar para qualquer câmera
        disponível. Na inicialização fazemos uma atualização leve em segundo plano
        para preencher o combo sem travar a tela.
        """
        try:
            current_index = int(self.selected_camera.get())
        except Exception:
            current_index = int(getattr(self.cfg.camera, "index", 0) or 0)

        if initial:
            # Abertura leve: não escaneia OpenCV automaticamente para não travar.
            # Mostra opções comuns e deixa o operador clicar em "Escanear câmeras" quando precisar.
            try:
                indices = sorted(set([0, 1, int(current_index)]))
                self._refresh_camera_combo_from_indices(indices)
                self.status_var.set(f"Câmera {current_index} carregada. Use Escanear câmeras apenas se precisar trocar.")
            except Exception:
                pass
            return

        self.status_var.set("Escaneando câmeras USB sob demanda...")

        def worker():
            indices = self._discover_camera_indices(include_current=True, max_index=2)

            def finish():
                try:
                    self._refresh_camera_combo_from_indices(indices)
                    self.status_var.set(f"{len(indices)} câmera(s) disponível(is): " + ", ".join(str(i) for i in indices))
                except Exception:
                    pass

            try:
                self.root.after(0, finish)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()


    def _apply_selected_camera(self):
        if getattr(self, 'camera_focus_cycle_active', False):
            self._set_status_text('Aguarde a busca de foco terminar antes de trocar a câmera.')
            return
        if not getattr(self, "cameras", None):
            self._refresh_camera_combo_from_indices(self._discover_camera_indices(include_current=True))

        if not getattr(self, "cameras", None):
            messagebox.showwarning("Câmera", "Nenhuma câmera encontrada.", parent=self.root)
            return

        pos = self.camera_combo.current()
        if pos < 0:
            messagebox.showwarning("Câmera", "Selecione uma câmera.", parent=self.root)
            return

        cam = self.cameras[pos]
        index = int(cam.index)
        ok = self._open_camera(index)
        if ok:
            self.status_var.set(f"Câmera {index} selecionada para esta linha")
        else:
            messagebox.showwarning(
                "Câmera indisponível",
                f"Não consegui abrir a câmera {index}.\n\n"
                "Ela pode estar em uso por outra linha ou desconectada.",
                parent=self.root,
            )


    def _tune_camera_capture_for_production(self) -> None:
        """Aplica ajustes leves no VideoCapture para produção contínua.

        Objetivo:
        - reduzir buffer atrasado;
        - respeitar FPS configurado;
        - não forçar FOURCC em runtime para evitar tela preta;
        - registrar o que foi tentado para diagnóstico.
        """
        try:
            cap = self._get_camera_capture()
            if cap is None:
                self._camera_log("debug", "Ajuste de captura ignorado: cap=None")
                return

            with self.camera_io_lock:
                for prop_name, prop, value in (
                    ("BUFFERSIZE", cv2.CAP_PROP_BUFFERSIZE, 1),
                    ("FPS", cv2.CAP_PROP_FPS, int(getattr(self.cfg.camera, "fps", 30) or 30)),
                ):
                    try:
                        cap.set(prop, value)
                    except Exception as exc:
                        self._camera_log("debug", f"Driver não aceitou CAP_PROP_{prop_name}: {exc}")

            self._camera_log("debug", "Ajustes de captura aplicados: buffer=1, fps=configurado")
            restored = self._restore_saved_camera_focus(self.inspector.camera.current_index)
            if restored is not None:
                message = ('Foco salvo restaurado para esta câmera.' if restored
                           else 'O driver não confirmou a restauração do foco salvo.')
                self._ui_submit('focus:restored', lambda: self._focus_status(message))
            self._disable_camera_automatic_controls()
        except Exception as exc:
            self._camera_log("warning", f"Falha ao aplicar ajustes de captura: {exc}")


    def _is_effectively_black_frame(self, frame) -> bool:
        """Retorna True quando o driver entregou um quadro praticamente preto.

        Isso normalmente indica backend/câmera presa, não peça na esteira. A esteira
        azul/iluminada nunca deveria ficar com média tão baixa na área inteira.
        """
        try:
            if frame is None or getattr(frame, "size", 0) == 0:
                return True
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            return float(np.mean(gray)) < 6.0 and float(np.std(gray)) < 4.0
        except Exception:
            return False


    def _open_camera_capture_validated(self, index: int):
        """Abre a câmera validando frame real para evitar tela preta.

        Só considera a câmera aberta quando:
        - o backend abre;
        - cap.read() retorna frame;
        - o frame tem tamanho válido;
        - o frame não é efetivamente preto;
        - pelo menos 2 frames válidos são recebidos em sequência.
        """
        width = int(getattr(self.cfg.camera, "width", 1920) or 1920)
        height = int(getattr(self.cfg.camera, "height", 1080) or 1080)
        fps = int(getattr(self.cfg.camera, "fps", 30) or 30)

        backends = []
        try:
            backends.append((cv2.CAP_DSHOW, "DSHOW"))
        except Exception:
            pass
        try:
            backends.append((cv2.CAP_MSMF, "MSMF"))
        except Exception:
            pass
        backends.append((cv2.CAP_ANY, "AUTO"))

        last_error = ""
        self._camera_log("info", f"Abrindo câmera {int(index)} com validação de frame real")

        for backend, backend_name in backends:
            cap = None
            started = time.perf_counter()
            try:
                self._camera_log("info", f"Tentando câmera {int(index)} backend={backend_name}")
                cap = cv2.VideoCapture(int(index), backend)
                if cap is None or not cap.isOpened():
                    last_error = f"backend {backend_name} não abriu"
                    self._camera_log("warning", f"Câmera {int(index)} backend={backend_name} não abriu")
                    try:
                        if cap is not None:
                            cap.release()
                    except Exception:
                        pass
                    continue

                for prop, value in (
                    (cv2.CAP_PROP_FRAME_WIDTH, width),
                    (cv2.CAP_PROP_FRAME_HEIGHT, height),
                    (cv2.CAP_PROP_FPS, fps),
                    (cv2.CAP_PROP_BUFFERSIZE, 1),
                ):
                    try:
                        cap.set(prop, value)
                    except Exception:
                        pass

                valid_frame = None
                valid_count = 0
                read_errors = 0
                black_count = 0

                # Até ~1,8s de validação, sem travar a UI porque isso roda fora do loop principal.
                for attempt in range(36):
                    ok, frame = cap.read()
                    if ok and frame is not None and getattr(frame, "size", 0) > 0:
                        if self._is_effectively_black_frame(frame):
                            black_count += 1
                            valid_count = 0
                        else:
                            valid_count += 1
                            valid_frame = frame.copy()
                            if valid_count >= 2:
                                elapsed_ms = (time.perf_counter() - started) * 1000.0
                                self._camera_log(
                                    "ok",
                                    f"Câmera {int(index)} backend={backend_name} validada em {elapsed_ms:.0f} ms"
                                )
                                return cap, valid_frame, backend_name
                    else:
                        read_errors += 1
                        valid_count = 0
                    time.sleep(0.05)

                last_error = (
                    f"backend {backend_name} abriu, mas não validou frame "
                    f"(read_errors={read_errors}, black={black_count})"
                )
                self._camera_log("warning", f"Câmera {int(index)} {last_error}")
                try:
                    cap.release()
                except Exception:
                    pass
            except Exception as exc:
                last_error = f"backend {backend_name}: {exc}"
                self._camera_log("warning", f"Erro abrindo câmera {int(index)} backend={backend_name}: {exc}")
                try:
                    if cap is not None:
                        cap.release()
                except Exception:
                    pass

        raise RuntimeError(f"Não foi possível obter imagem válida da câmera {index}. {last_error}")


    def _install_validated_camera_capture(self, index: int) -> tuple[bool, str]:
        """Abre e instala a câmera usando o CameraManager industrial 018.2.

        A troca é atômica: a captura anterior só é liberada depois que a nova
        câmera entrega frames válidos.
        """
        cam_mgr = getattr(self.inspector, "camera", None)
        if cam_mgr is None:
            raise RuntimeError("CameraManager não disponível no inspector")

        first_frame = cam_mgr.open(int(index))
        if first_frame is None or getattr(first_frame, "size", 0) == 0:
            raise RuntimeError("CameraManager abriu, mas não retornou frame inicial válido")

        backend_name = str(
            getattr(cam_mgr, "last_backend_name", "") or "DESCONHECIDO"
        )

        self._reset_camera_frame_buffer(first_frame)
        self.current_frame = first_frame

        self._camera_log(
            "ok",
            f"Captura instalada: câmera {int(index)} backend={backend_name}",
        )
        return True, backend_name

    def _open_camera(self, index: int | None = None):
        """Abre a câmera selecionada com validação real e troca atômica.

        Não muda automaticamente para outro índice. Cada linha mantém a câmera
        que foi configurada pelo operador.
        """
        self._ensure_camera_recovery_state()

        try:
            if index is None:
                index = int(self.selected_camera.get())
            index = int(index)

            self._camera_log("info", f"Solicitada abertura da câmera {index}")

            # Uma seleção manual invalida qualquer recovery antigo.
            self._cancel_camera_recovery()
            self.camera_recovery_cancel_event = threading.Event()

            self._stop_camera_reader_worker(join_timeout=0.8)

            with self.camera_io_lock:
                _ok, backend_name = self._install_validated_camera_capture(index)
                self._tune_camera_capture_for_production()

            self.selected_camera.set(index)
            self.camera_failure_count = 0
            self.camera_reopen_failures = 0
            self.camera_black_frame_count = 0
            self.camera_blank_start_ts = 0.0
            self.camera_reconnect_in_progress = False
            self.camera_last_error = ""
            self.camera_service_consecutive_failures = 0
            self.camera_service_last_frame_ts = time.time()
            self.camera_service_last_frame_at = self.camera_service_last_frame_ts
            self._set_camera_runtime_status("ONLINE", f"camera_aberta_backend_{backend_name}")
            self.camera_fps_counter = 0
            self.camera_fps_last_ts = time.time()
            self.camera_last_reported_fps = 0.0
            self.camera_frozen_same_frames = 0
            self.camera_frozen_last_small_gray = None

            self._set_status_text(
                f"Câmera {index} aberta com imagem válida ({backend_name})"
            )
            self._camera_log(
                "ok",
                f"Câmera {index} aberta com sucesso ({backend_name})",
            )
            self._start_camera_reader_worker(force=True)
            return True

        except Exception as exc:
            self.camera_failure_count = int(
                getattr(self, "camera_failure_count", 0) or 0
            ) + 1
            self.camera_last_error = str(exc)
            self.camera_reconnect_in_progress = False
            self.camera_service_read_failures = int(getattr(self, "camera_service_read_failures", 0) or 0) + 1
            self.camera_service_consecutive_failures = int(getattr(self, "camera_service_consecutive_failures", 0) or 0) + 1
            self._set_camera_runtime_status("OFFLINE", f"falha_abertura:{exc}")

            self._camera_log(
                "warning",
                f"Falha ao abrir câmera {index}: {exc}",
            )
            self._set_status_text(
                f"Câmera {index} sem imagem válida. "
                f"A recuperação automática será iniciada. {exc}"
            )

            # Mantém o último frame na tela e inicia recovery em background.
            self._recover_camera_async(reason=f"abertura inicial: {exc}")
            return False

    def _stop_camera_reader_worker(self, join_timeout: float = 0.3) -> None:
        try:
            self.camera_worker_stop_event.set()
            worker = getattr(self, "camera_worker_thread", None)
            if worker is not None and worker.is_alive() and threading.current_thread() is not worker:
                self._camera_log("debug", f"Parando thread da câmera: {worker.name}")
                worker.join(timeout=max(0.05, float(join_timeout)))
                if worker.is_alive():
                    self._camera_log("warning", f"Thread da câmera não finalizou em {join_timeout:.1f}s")
        except Exception as exc:
            self._camera_log("warning", f"Falha ao parar thread da câmera: {exc}")
        finally:
            self.camera_reader_started = False


    def _check_camera_frozen_watchdog(self, frame) -> None:
        """Detecta câmera congelada mesmo quando cap.read() retorna sucesso."""
        if not bool(getattr(self, "camera_frozen_watchdog_enabled", True)):
            return
        try:
            if frame is None or getattr(frame, "size", 0) == 0:
                return

            small = cv2.resize(frame, (64, 36), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            last = getattr(self, "camera_frozen_last_small_gray", None)

            if last is None or getattr(last, "shape", None) != gray.shape:
                self.camera_frozen_last_small_gray = gray
                self.camera_frozen_same_frames = 0
                return

            diff = float(np.mean(cv2.absdiff(gray, last)))
            self.camera_frozen_last_small_gray = gray

            if diff <= float(getattr(self, "camera_frozen_diff_threshold", 0.02)):
                self.camera_frozen_same_frames = int(getattr(self, "camera_frozen_same_frames", 0) or 0) + 1
            else:
                if int(getattr(self, "camera_frozen_same_frames", 0) or 0) > 0:
                    self._camera_log("debug", f"Watchdog congelamento resetado: diff={diff:.4f}")
                self.camera_frozen_same_frames = 0

            limit = int(getattr(self, "camera_frozen_frames_to_recover", 90) or 90)
            same_count = int(getattr(self, "camera_frozen_same_frames", 0) or 0)
            if same_count < limit:
                return

            now = time.time()
            last_recover = float(getattr(self, "camera_frozen_last_recover_ts", 0.0) or 0.0)
            cooldown = float(getattr(self, "camera_frozen_recover_cooldown_sec", 6.0) or 6.0)
            if (now - last_recover) < cooldown:
                return

            self.camera_frozen_last_recover_ts = now
            self.camera_frozen_same_frames = 0
            self.camera_last_error = "imagem congelada detectada pelo watchdog"
            self._camera_log("warning", f"Frame congelado detectado por {same_count} frames. Reabrindo câmera...")
            try:
                self._ui_submit("camera:frozen_status", self._set_status_text, "Câmera aparenta estar congelada. Reabrindo em segundo plano...")
                self._ui_submit("camera:recover_request", self._recover_camera_async)
            except Exception:
                pass
        except Exception as exc:
            self._camera_log("debug", f"Watchdog da câmera ignorou erro interno: {exc}")


    def _start_camera_reader_worker(self, force: bool = False) -> None:
        """Leitor dedicado e independente da interface.

        O worker usa CameraManager.read_once(), não tenta reabrir a câmera por
        conta própria e solicita apenas um recovery quando a falha persiste.
        """
        self._ensure_camera_recovery_state()

        worker = getattr(self, "camera_worker_thread", None)
        if worker is not None and worker.is_alive() and not force:
            return

        if force:
            try:
                self.camera_worker_stop_event.set()
            except Exception:
                pass

        self.camera_worker_stop_event = threading.Event()
        stop_event = self.camera_worker_stop_event
        self.camera_reader_started = True
        self.camera_reader_generation = int(
            getattr(self, "camera_reader_generation", 0) or 0
        ) + 1
        generation = int(self.camera_reader_generation)

        self._camera_log(
            "info",
            f"Iniciando thread de captura geração={generation}",
        )

        try:
            if not hasattr(self, "camera_frame_buffer"):
                self._reset_camera_frame_buffer(None)
        except Exception:
            pass

        def worker_loop():
            local_failures = 0
            fps_counter = 0
            fps_last_ts = time.time()
            stats_last_ts = time.time()
            last_error_report = ""

            while (
                not stop_event.is_set()
                and int(getattr(self, "camera_reader_generation", 0) or 0)
                == generation
            ):
                error = ""

                try:
                    cam_mgr = getattr(self.inspector, "camera", None)
                    if cam_mgr is None:
                        raise RuntimeError("CameraManager indisponível")

                    read_started = time.perf_counter()
                    with self.camera_io_lock:
                        frame = cam_mgr.read_once()
                    read_ms = (time.perf_counter() - read_started) * 1000.0
                    self.camera_service_last_read_ms = float(read_ms)
                    previous_read_ema = float(getattr(self, "camera_service_read_ms_ema", 0.0) or 0.0)
                    self.camera_service_read_ms_ema = float(read_ms) if previous_read_ema <= 0.0 else (previous_read_ema * 0.85 + float(read_ms) * 0.15)

                    if read_ms > 750.0:
                        self._camera_log(
                            "warning",
                            f"cap.read() demorou {read_ms:.0f} ms",
                        )

                    if frame is None or getattr(frame, "size", 0) == 0:
                        raise RuntimeError("falha ao capturar frame")

                    if self._is_effectively_black_frame(frame):
                        self.camera_black_frame_count = int(
                            getattr(self, "camera_black_frame_count", 0) or 0
                        ) + 1
                        if not float(
                            getattr(self, "camera_blank_start_ts", 0.0) or 0.0
                        ):
                            self.camera_blank_start_ts = time.time()
                        if self.camera_black_frame_count >= 8:
                            raise RuntimeError("câmera entregando tela preta")
                    else:
                        self.camera_black_frame_count = 0
                        self.camera_blank_start_ts = 0.0

                    self._check_camera_frozen_watchdog(frame)
                    self._push_camera_frame_to_buffer(frame)

                    fps_counter += 1
                    now = time.time()

                    if (now - fps_last_ts) >= 5.0:
                        fps = fps_counter / max(0.001, now - fps_last_ts)
                        self.camera_capture_fps = float(fps)
                        self.camera_last_reported_fps = float(fps)
                        fps_counter = 0
                        fps_last_ts = now

                        if fps < 12.0:
                            self._camera_log(
                                "warning",
                                f"FPS real baixo: {fps:.1f}",
                            )
                        else:
                            self._camera_log(
                                "debug",
                                f"FPS real câmera: {fps:.1f}",
                            )

                    if (now - stats_last_ts) >= 20.0:
                        stats_last_ts = now
                        stats = self._get_camera_runtime_stats()
                        self._camera_log(
                            "debug",
                            "Buffer câmera: "
                            f"seq={stats.get('sequence', 0)} "
                            f"buf={stats.get('buffer_len', 0)} "
                            f"drop={stats.get('dropped_frames', 0)} "
                            f"cap_fps={stats.get('capture_fps', 0.0):.1f} "
                            f"prev_fps={stats.get('preview_fps', 0.0):.1f}",
                        )

                    if local_failures > 0:
                        self._camera_log(
                            "ok",
                            f"Captura recuperada após {local_failures} falhas",
                        )

                    local_failures = 0
                    last_error_report = ""
                    self.camera_last_error = ""
                    self.camera_service_consecutive_failures = 0
                    self._set_camera_runtime_status("ONLINE", "captura_estavel")

                    # Se já voltou a entregar frames, zera falhas da interface.
                    self.camera_failure_count = 0
                    time.sleep(0.001)
                    continue

                except Exception as exc:
                    error = str(exc)
                    local_failures += 1
                    self.camera_last_error = error
                    self.camera_service_read_failures = int(getattr(self, "camera_service_read_failures", 0) or 0) + 1
                    self.camera_service_consecutive_failures = int(local_failures)
                    self._set_camera_runtime_status("SEM_FRAME" if local_failures >= 8 else "INSTAVEL", error)

                    if (
                        error != last_error_report
                        or local_failures in (1, 4, 8)
                        or local_failures % 20 == 0
                    ):
                        last_error_report = error
                        self._camera_log(
                            "warning",
                            f"Falha na captura ({local_failures}): {error}",
                        )

                    # Falhas curtas são toleradas. Depois, um único recovery assume.
                    if local_failures >= 4:
                        try:
                            self._ui_submit(
                                "camera:reader_failure",
                                self._on_camera_reader_failure,
                                error,
                            )
                        except Exception:
                            pass

                    if local_failures >= 8:
                        break

                    stop_event.wait(
                        0.03 if local_failures < 4 else 0.12
                    )

            self.camera_reader_started = False
            if not stop_event.is_set() and int(getattr(self, "camera_service_consecutive_failures", 0) or 0) >= 8:
                self._set_camera_runtime_status("SEM_FRAME", self.camera_last_error or "thread_sem_frame")
            self._camera_log(
                "info",
                f"Thread de captura encerrada geração={generation}",
            )

        self.camera_worker_thread = threading.Thread(
            target=worker_loop,
            name=f"TuboVisionCameraReader-{generation}",
            daemon=True,
        )
        self.camera_worker_thread.start()

    def _get_latest_camera_frame(self, max_age_sec: float = 1.5, *, copy_frame: bool = True, with_meta: bool = False):
        """Obtém o frame mais recente do buffer circular.

        copy_frame=False é usado pelo preview para reduzir CPU. Para snapshot de
        inspeção ou qualquer uso que precise congelar imagem, use copy_frame=True.
        """
        try:
            with self.camera_frame_lock:
                buffer = getattr(self, "camera_frame_buffer", None)
                if buffer:
                    seq, ts, frame = buffer[-1]
                else:
                    seq = int(getattr(self, "camera_frame_sequence", 0) or 0)
                    frame = self.camera_latest_raw_frame
                    ts = float(self.camera_latest_frame_ts or 0.0)

                if frame is None:
                    return (None, None) if with_meta else None
                age = time.time() - float(ts or 0.0)
                if age > max_age_sec:
                    if age > max_age_sec * 2:
                        self._camera_log("warning", f"Último frame velho: {age:.1f}s sem atualização")
                    return (None, None) if with_meta else None

                out = frame.copy() if copy_frame else frame
                meta = {"sequence": int(seq), "timestamp": float(ts), "age_sec": float(age)}
                return (out, meta) if with_meta else out
        except Exception as exc:
            self._camera_log("debug", f"Falha ao obter último frame: {exc}")
            return (None, None) if with_meta else None


    def _on_camera_reader_failure(self, error: str) -> None:
        self.camera_failure_count = int(
            getattr(self, "camera_failure_count", 0) or 0
        ) + 1

        now = time.time()
        if (
            now
            - float(getattr(self, "camera_last_status_update_ts", 0.0) or 0.0)
        ) > 2.0:
            self.camera_last_status_update_ts = now
            self._camera_log("warning", f"Câmera instável: {error}")
            self._set_status_text(
                f"Câmera instável. Recuperando em segundo plano: {error}"
            )

        if self.camera_failure_count >= 4:
            self._recover_camera_async(reason=error)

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
        if event is not None:
            chosen = self.model_combo.get().strip()
            self.model_combo.set(self.selected_model.get())
            if not chosen or not self._require_admin(purpose=f"Ativar modelo {chosen}"):
                return
            self.selected_model.set(chosen)
            self.model_combo.set(chosen)
        model = self.selected_model.get().strip()
        if model:
            self.registry.set_selected_model(model)
            self._sync_confidence_range_ui_for_model(model)
            self._sync_line_model_camera_image_settings_to_ui(model)
            self._sync_line_model_operational_settings_to_ui(model)
            self._refresh_active_model_display()
            self._request_dashboard_publish("online")
            self.status_var.set(f"Modelo ativo alterado para: {model} | {self._format_confidence_range_status(model)}")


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
        self._sync_line_model_camera_image_settings_to_ui(self.selected_model.get())
        self._sync_line_model_operational_settings_to_ui(self.selected_model.get())
        self._refresh_active_model_display()
        self._refresh_reference_count()
        self.status_var.set(f"{len(models)} modelo(s) disponível(is) | {self.reference_count_var.get()} | {self._format_confidence_range_status(self.selected_model.get())}")
        self._request_dashboard_publish("online")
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
        self._request_dashboard_publish("online")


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
                self.status_var.set(f"Modelo '{model}' excluído. Modelo ativo agora: {next_model}")
            else:
                self.selected_model.set("")
                self.model_combo["values"] = []
                self.model_combo.set("")
                self.registry.set_selected_model("")
                self._refresh_active_model_display()
                self.status_var.set(f"Modelo '{model}' excluído. Nenhum modelo disponível.")

            self._refresh_reference_count()
            self._request_dashboard_publish("online")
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
            reference_frame = self._build_single_piece_frame(self.current_frame, reference_object, model)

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


    def _toggle_auto_mode(self):
        if getattr(self, 'camera_focus_cycle_active', False):
            self.auto_mode.set(False)
            self._refresh_main_shortcut_labels()
            self._set_status_text('Aguarde a câmera terminar de buscar foco antes de ligar o automático.')
            return
        if self._is_emergency_inspection_blocked():
            try:
                self.auto_mode.set(False)
            except Exception:
                pass
            self._reset_auto_state()
            self._set_status_text(
                "[SEGURANÇA] Teste automático bloqueado enquanto a emergência estiver acionada."
            )
            self._refresh_main_shortcut_labels()
            return

        self._reset_auto_state()
        if self.auto_mode.get():
            self.status_var.set(f"Teste automático da esteira ativado | Turno {self.selected_turno.get()}")
        else:
            self.status_var.set("Teste automático da esteira desativado")
            # Mantém o último resultado visível; não volta para "Sem inspeção" automaticamente.
        self._refresh_main_shortcut_labels()


    def _try_begin_processing(self, cooldown: float) -> bool:
        if getattr(self, 'roi_editor_active', False) or getattr(self, 'camera_focus_cycle_active', False):
            return False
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
        ui_started = time.perf_counter()
        piece_id_for_log = getattr(result, "item_id", None)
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

        # Resumo compacto e completo para o card principal.
        # A ordem prioriza primeiro a configuração usada na decisão,
        # evitando que o range fique escondido por falta de altura.
        if enabled:
            range_line = (
                f"Range configurado: {min_pct:.1f}% a {max_pct:.1f}% "
                f"({'DENTRO' if min_pct <= confidence_pct <= max_pct else 'FORA'})"
            )
        else:
            range_line = (
                f"Range configurado: DESATIVADO "
                f"(salvo {min_pct:.1f}% a {max_pct:.1f}%)"
            )

        self._set_confidence_text(
            f"Resultado: {text} | Confiança: {confidence_pct:.1f}%\n"
            f"{range_line}\n"
            f"Forma: {iou_pct:.1f}% | Área: {area_pct:.1f}% | Hu: {hu_pct:.1f}%\n"
            f"Tempo: {elapsed_sec:.2f}s ({elapsed_ms:.0f} ms) | Motivo: {motivo_principal}"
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

        parameters_started = time.perf_counter()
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
        parameters_ms = (time.perf_counter() - parameters_started) * 1000.0
        self._slow_piece_stage(
            piece_id_for_log,
            "parameters_var.set",
            parameters_ms,
        )
        self._slow_detector_log(
            "parameters_var.set",
            parameters_ms,
            piece_id=piece_id_for_log,
            threshold_ms=40.0,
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

        status_started = time.perf_counter()
        self.status_var.set(base)
        status_ms = (time.perf_counter() - status_started) * 1000.0
        self._slow_piece_stage(piece_id_for_log, "status_var.set", status_ms)

        ui_total_ms = (time.perf_counter() - ui_started) * 1000.0
        self._slow_piece_stage(piece_id_for_log, "apply_result_ui_total", ui_total_ms)
        self._slow_detector_log(
            "_apply_result_to_ui",
            ui_total_ms,
            piece_id=piece_id_for_log,
            threshold_ms=80.0,
        )


    def _ensure_inspection_worker(self) -> None:
        """Mantém uma única thread de inspeção durante toda a execução."""
        worker = getattr(self, "inspection_worker_thread", None)
        if worker is not None and worker.is_alive():
            return

        if not hasattr(self, "inspection_worker_queue") or self.inspection_worker_queue is None:
            self.inspection_worker_queue = queue.Queue(maxsize=16)

        if not hasattr(self, "inspection_worker_stop_event") or self.inspection_worker_stop_event is None:
            self.inspection_worker_stop_event = threading.Event()

        self.inspection_worker_stop_event.clear()
        self.inspection_worker_thread = threading.Thread(
            target=self._inspection_worker_loop,
            name="TuboVisionInspectionWorker",
            daemon=True,
        )
        self.inspection_worker_thread.start()
        self._camera_log("info", "Worker único de inspeção iniciado")


    def _inspection_worker_loop(self) -> None:
        """Executa visão computacional fora da MainThread e sem criar thread por peça."""
        while not self.inspection_worker_stop_event.is_set():
            try:
                job = self.inspection_worker_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            except Exception:
                time.sleep(0.05)
                continue

            started = time.perf_counter()
            piece_id = job.get("piece_id")

            try:
                queued_at_perf = float(job.get("queued_at_perf", started) or started)
                queue_wait_ms = max(0.0, (started - queued_at_perf) * 1000.0)
                self._slow_piece_stage(piece_id, "fila_worker", queue_wait_ms)
                self._slow_detector_log(
                    "inspection_worker_queue_wait",
                    queue_wait_ms,
                    piece_id=piece_id,
                    threshold_ms=80.0,
                )
            except Exception:
                pass

            try:
                job_generation = int(job.get("safety_generation", -1))
                current_generation = int(
                    getattr(self, "emergency_inspection_generation", 0) or 0
                )

                if (
                    self._is_emergency_inspection_blocked()
                    or job_generation != current_generation
                ):
                    self._camera_log(
                        "warning",
                        f"Inspeção ID {job.get('piece_id')} cancelada antes do processamento por segurança",
                    )
                    continue

                from vision.shift_schedule import shift_access
                shift, setting = shift_access(self.cfg.root_dir)
                if not setting['enabled']:
                    self._ui_submit('shift:blocked', self._cancel_shift_job, job.get('track_id'),
                                    f'Testes bloqueados — Turno {shift}: {setting["reason"]}')
                    continue
                job['turno'] = shift

                result = self.inspector.inspect_frame(
                    job["model"],
                    job["frame"],
                    turno=job["turno"],
                    item_id=job["piece_id"],
                )
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                self._slow_piece_stage(piece_id, "inspector.inspect_frame", elapsed_ms)
                self._slow_detector_log(
                    "inspector.inspect_frame",
                    elapsed_ms,
                    piece_id=piece_id,
                    threshold_ms=250.0,
                )

                current_generation = int(
                    getattr(self, "emergency_inspection_generation", 0) or 0
                )
                if (
                    self._is_emergency_inspection_blocked()
                    or int(job.get("safety_generation", -1)) != current_generation
                ):
                    self._camera_log(
                        "warning",
                        f"Resultado ID {job.get('piece_id')} descartado porque a emergência foi acionada",
                    )
                    continue

                if elapsed_ms >= 250.0:
                    self._camera_log(
                        "warning",
                        f"Inspeção ID {job['piece_id']} demorou {elapsed_ms:.0f} ms no worker",
                    )

                try:
                    self.root.after(
                        0,
                        lambda result=result, job=job: self._complete_inspection_success(result, job),
                    )
                except Exception:
                    pass
            except Exception as exc:
                error_message = str(exc)
                try:
                    self.root.after(
                        0,
                        lambda error_message=error_message, job=job: self._complete_inspection_error(
                            error_message, job
                        ),
                    )
                except Exception:
                    pass
            finally:
                try:
                    self.inspection_worker_queue.task_done()
                except Exception:
                    pass


    def _complete_inspection_success(self, result, job: dict) -> None:
        """Aplica resultado somente na MainThread do Tkinter."""
        main_started = time.perf_counter()
        track_id = job.get("track_id")
        piece_id = job.get("piece_id")
        prefix = job.get("prefix", "")
        count_result = bool(job.get("count_result", True))

        current_generation = int(
            getattr(self, "emergency_inspection_generation", 0) or 0
        )
        if (
            self._is_emergency_inspection_blocked()
            or int(job.get("safety_generation", -1)) != current_generation
        ):
            try:
                self._camera_log(
                    "warning",
                    f"Resultado ID {piece_id} ignorado por intertravamento de emergência",
                )
                if track_id is not None:
                    self.processing_track_ids.discard(track_id)
                    self.queued_track_ids.discard(track_id)
                    if track_id in self.object_tracks:
                        track = self.object_tracks[track_id]
                        track["processing"] = False
                        track["queued"] = False
                        track["tested"] = False
            finally:
                self._finish_processing()
            return

        try:
            inconclusive_capture = any(
                str(reason).startswith("captura_inconclusiva_segmentacao:")
                for reason in (getattr(result, "reasons", None) or [])
            )
            if inconclusive_capture:
                if track_id is not None:
                    self.processing_track_ids.discard(track_id)
                    self.queued_track_ids.discard(track_id)
                    if track_id in self.object_tracks:
                        track = self.object_tracks[track_id]
                        track["processing"] = False
                        track["queued"] = False
                        track["tested"] = True
                        track["result_text"] = "REPETIR"
                        track["approved"] = None
                self._set_status_text(
                    f"[{prefix}] ID {piece_id}: captura inconclusiva; peça não contabilizada e rejeito não acionado."
                )
                return

            self.auto_last_result = result

            stage_started = time.perf_counter()
            result = self._apply_confidence_range_to_result(result)
            stage_ms = (time.perf_counter() - stage_started) * 1000.0
            self._slow_piece_stage(piece_id, "confidence_range", stage_ms)
            self._slow_detector_log(
                "_apply_confidence_range_to_result",
                stage_ms,
                piece_id=piece_id,
                threshold_ms=40.0,
            )

            stage_started = time.perf_counter()
            self._apply_result_to_ui(result, prefix=prefix)
            stage_ms = (time.perf_counter() - stage_started) * 1000.0
            self._slow_piece_stage(piece_id, "apply_result_to_ui", stage_ms)
            self._slow_detector_log(
                "_apply_result_to_ui",
                stage_ms,
                piece_id=piece_id,
                threshold_ms=80.0,
            )

            if track_id is not None:
                self.processing_track_ids.discard(track_id)

            if track_id is not None and track_id in self.object_tracks:
                track = self.object_tracks[track_id]
                track["processing"] = False
                track["queued"] = False
                result_text = "OK" if result.approved else "NG"
                track["result_text"] = result_text
                track["approved"] = bool(result.approved)
                track["elapsed_sec"] = float(getattr(result, "elapsed_ms", 0.0) or 0.0) / 1000.0
                track.pop("error_message", None)
                try:
                    track["confidence_pct"] = max(
                        0.0,
                        min(100.0, float(self.inspector._rank(result)) * 100.0),
                    )
                except Exception:
                    track["confidence_pct"] = 0.0
                self.track_results[track_id] = result_text

            if count_result:
                stage_started = time.perf_counter()
                self._register_auto_result(result)
                stage_ms = (time.perf_counter() - stage_started) * 1000.0
                self._slow_piece_stage(piece_id, "register_auto_result", stage_ms)
                self._slow_detector_log(
                    "_register_auto_result",
                    stage_ms,
                    piece_id=piece_id,
                    threshold_ms=80.0,
                )

                stage_started = time.perf_counter()
                self._commit_daily_piece_id_result(piece_id)
                stage_ms = (time.perf_counter() - stage_started) * 1000.0
                self._slow_piece_stage(piece_id, "commit_daily_id", stage_ms)
                self._slow_detector_log(
                    "_commit_daily_piece_id_result",
                    stage_ms,
                    piece_id=piece_id,
                    threshold_ms=80.0,
                )

                stage_started = time.perf_counter()
                self._schedule_reject_command_if_needed(
                    result,
                    piece_id=piece_id,
                    track_id=track_id,
                )
                stage_ms = (time.perf_counter() - stage_started) * 1000.0
                self._slow_piece_stage(piece_id, "schedule_reject", stage_ms)
                self._slow_detector_log(
                    "_schedule_reject_command_if_needed",
                    stage_ms,
                    piece_id=piece_id,
                    threshold_ms=80.0,
                )
        finally:
            finish_started = time.perf_counter()
            self._finish_processing()
            finish_ms = (time.perf_counter() - finish_started) * 1000.0
            self._slow_piece_stage(piece_id, "finish_processing", finish_ms)

            main_total_ms = (time.perf_counter() - main_started) * 1000.0
            self._slow_piece_stage(piece_id, "complete_mainthread_total", main_total_ms)
            self._slow_detector_log(
                "_complete_inspection_success",
                main_total_ms,
                piece_id=piece_id,
                threshold_ms=80.0,
            )
            self._slow_piece_report(piece_id)

            self.root.after_idle(self._process_next_inspection_from_queue)


    def _complete_inspection_error(self, error_message: str, job: dict) -> None:
        """Mostra falha sem deixar a fila ou o estado de processamento presos."""
        track_id = job.get("track_id")
        piece_id = job.get("piece_id")
        prefix = job.get("prefix", "")

        current_generation = int(
            getattr(self, "emergency_inspection_generation", 0) or 0
        )
        if (
            self._is_emergency_inspection_blocked()
            or int(job.get("safety_generation", -1)) != current_generation
        ):
            try:
                if track_id is not None:
                    self.processing_track_ids.discard(track_id)
                    self.queued_track_ids.discard(track_id)
                    if track_id in self.object_tracks:
                        track = self.object_tracks[track_id]
                        track["processing"] = False
                        track["queued"] = False
                        track["tested"] = False
            finally:
                self._finish_processing()
            return

        try:
            self.auto_last_result = None
            error_piece_id = piece_id if piece_id is not None else self.last_result_panel_piece_id
            error_panel_text = (
                f"ID {error_piece_id}: ERRO"
                if error_piece_id is not None
                else "Último teste: ERRO"
            )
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
                track = self.object_tracks[track_id]
                track["processing"] = False
                track["queued"] = False
                track["tested"] = True
                track["result_text"] = "ERRO"
                track["approved"] = None
                track["elapsed_sec"] = 0.0
                track["confidence_pct"] = 0.0
                track["error_message"] = error_message[:80]
        finally:
            self._finish_processing()
            self.root.after_idle(self._process_next_inspection_from_queue)


    def _run_inspection_async(
        self,
        frame,
        model: str,
        turno: str,
        prefix: str,
        count_result: bool,
        track_id: int | None = None,
        piece_id: int | str | None = None,
    ):
        """Enfileira no worker permanente; nunca cria uma thread por peça."""
        if not self._current_shift_allowed():
            self._cancel_shift_job(track_id, self.status_var.get())
            return
        turno = self.selected_turno.get()
        if self._is_emergency_inspection_blocked():
            self._set_status_text(
                f"[SEGURANÇA] ID {piece_id}: inspeção não iniciada por emergência."
            )
            self._finish_processing()
            return

        self._ensure_inspection_worker()

        job = {
            "frame": frame,
            "model": model,
            "turno": turno,
            "prefix": prefix,
            "count_result": bool(count_result),
            "track_id": track_id,
            "piece_id": piece_id,
            "queued_at_perf": time.perf_counter(),
            "safety_generation": int(
                getattr(self, "emergency_inspection_generation", 0) or 0
            ),
        }

        try:
            self.inspection_worker_queue.put_nowait(job)
        except queue.Full:
            self._camera_log(
                "error",
                f"Fila interna do worker cheia; ID {piece_id} não pôde iniciar imediatamente",
            )
            self._complete_inspection_error(
                "Fila interna de inspeção cheia",
                job,
            )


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

            previous_area = float(track.get("last_mask_pixels", 0.0) or 0.0)
            previous_bbox = tuple(track.get("last_stability_bbox", obj_bbox) or obj_bbox)
            current_area = float(obj.get("mask_pixels", obj.get("area_px", 0.0)) or 0.0)

            area_change_ratio = (
                abs(current_area - previous_area) / max(1.0, previous_area)
                if previous_area > 0.0 else 1.0
            )
            try:
                _, _, pw, ph = [float(v) for v in previous_bbox]
                _, _, cw, ch = [float(v) for v in obj_bbox]
                bbox_change_ratio = max(
                    abs(cw - pw) / max(1.0, pw),
                    abs(ch - ph) / max(1.0, ph),
                )
            except Exception:
                bbox_change_ratio = 1.0

            physically_stable = (
                previous_area > 0.0
                and area_change_ratio <= 0.18
                and bbox_change_ratio <= 0.16
                and bool(obj.get("strong_presence", False))
                and bool(obj.get("inside_roi_margin", False))
            )

            track["centroid"] = centroid
            track["bbox"] = obj_bbox
            track["smoothed_bbox"] = display_bbox
            track["last_raw_bbox"] = obj_bbox
            track["rotated_box"] = display_rotated_box
            track["seen"] = int(track.get("seen", 0)) + 1
            track["inside_seen"] = int(track.get("inside_seen", 0)) + 1 if obj.get("inside_roi_margin", False) else 0
            track["bbox_stable_seen"] = int(track.get("bbox_stable_seen", 0)) + 1 if physically_stable else 0
            track["last_mask_pixels"] = current_area
            track["last_stability_bbox"] = obj_bbox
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


    def _build_single_piece_frame(self, frame, piece_object: dict, model=None):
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
            angle = capture_angle(contour, angle, model)
            rot_mat = cv2.getRotationMatrix2D((float(cx), float(cy)), float(angle), 1.0)
            # Centralizar na mesma transformação evita cortar pontas junto à borda.
            rot_mat[:, 2] += (w / 2 - cx, h / 2 - cy)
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


    def _get_expected_model_area_px(self, model_name: str) -> float:
        """Retorna a área mediana do gabarito já cacheado."""
        try:
            refs = self.inspector._get_reference_cache(str(model_name or "").strip())
            if refs:
                stats = refs[0].get("model_stats", {}) or {}
                area = float(stats.get("area", 0.0) or 0.0)
                if area > 0.0:
                    return area
        except Exception:
            pass
        return 0.0


    def _is_complete_capture_candidate(self, obj: dict, track: dict, model_name: str) -> bool:
        """Valida se a máscara atual representa uma peça completa."""
        if not obj or not track:
            return False
        if not bool(obj.get("strong_presence", False)):
            return False
        if not bool(obj.get("inside_roi_margin", False)):
            return False
        if int(track.get("seen", 0) or 0) < 5:
            return False
        if int(track.get("inside_seen", 0) or 0) < 4:
            return False
        if int(track.get("bbox_stable_seen", 0) or 0) < 3:
            return False

        current_area = float(obj.get("mask_pixels", obj.get("area_px", 0.0)) or 0.0)
        expected_area = self._get_expected_model_area_px(model_name)
        if expected_area > 0.0:
            area_ratio = current_area / expected_area
            # Uma curva ou ponta isolada costuma ficar abaixo de 40% do gabarito.
            # Mantemos margem ampla para reflexos e variações reais.
            if area_ratio < 0.55 or area_ratio > 1.65:
                return False
        return current_area > 0.0


    def _enqueue_inspection_job(self, frame, obj: dict, model: str, turno: str, mode_label: str = "AUTO") -> bool:
        """Cria ID, salva snapshot imediato e coloca a peça na fila de inspeção."""
        if getattr(self, 'roi_editor_active', False) or getattr(self, 'camera_focus_cycle_active', False):
            return False
        if not self._current_shift_allowed():
            return False
        if self._is_emergency_inspection_blocked():
            return False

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

        if not self._is_complete_capture_candidate(obj, track, model):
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
        if not self._current_shift_allowed():
            self.queued_track_ids.discard(track_id)
            track = self.object_tracks.get(track_id)
            if track is not None:
                track["queued"] = False
            return
        turno = self.selected_turno.get()
        if self._is_emergency_inspection_blocked():
            try:
                self.queued_track_ids.discard(track_id)
                track = self.object_tracks.get(track_id)
                if track is not None:
                    track["queued"] = False
                    track["processing"] = False
                    track["tested"] = False
            except Exception:
                pass
            self._set_status_text(
                f"[SEGURANÇA] ID {piece_id}: captura cancelada por emergência."
            )
            return

        frame = getattr(self, "current_frame", None)
        track = self.object_tracks.get(track_id) if track_id is not None else None

        if frame is None or track is None:
            self.queued_track_ids.discard(track_id)
            if track is not None:
                track["queued"] = False
            self._set_status_text(f"[{mode_label}] ID {piece_id}: captura cancelada sem frame válido.")
            return

        obj = track.get("best_capture_object") or track.get("last_object")
        best_frame = track.get("best_capture_frame")
        missing = int(track.get("missing", 0) or 0)
        if obj is None or best_frame is None or missing > max(1, int(getattr(self, "track_max_missing_frames", 1))):
            self.queued_track_ids.discard(track_id)
            track["queued"] = False
            track["processing"] = False
            track["tested"] = False
            self._set_status_text(f"[{mode_label}] ID {piece_id}: captura completa não encontrada; resultado ignorado.")
            return

        expected_area = self._get_expected_model_area_px(model)
        best_area = float(track.get("best_capture_area", 0.0) or 0.0)
        if expected_area > 0.0 and not (0.55 <= best_area / expected_area <= 1.65):
            self.queued_track_ids.discard(track_id)
            track["queued"] = False
            track["processing"] = False
            track["tested"] = False
            self._set_status_text(f"[{mode_label}] ID {piece_id}: máscara parcial ignorada; aguardando peça completa.")
            return

        try:
            snapshot = self._build_single_piece_frame(best_frame.copy(), obj, model)
        except Exception:
            snapshot = best_frame.copy()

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
        if self._is_emergency_inspection_blocked():
            try:
                self.inspection_queue.clear()
            except Exception:
                pass
            return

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
        if self._is_emergency_inspection_blocked():
            try:
                self.auto_mode.set(False)
                self._refresh_main_shortcut_labels()
            except Exception:
                pass
            return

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
                # Guarda o melhor frame completo de cada track e só então inspeciona.
                objects.sort(key=lambda obj: obj.get("bbox", (0, 0, 0, 0))[0])
                queued_any = False
                for obj in objects:
                    track_id = obj.get("track_id")
                    if track_id is None:
                        continue
                    track = self.object_tracks.get(track_id)
                    if not track:
                        continue

                    current_area = float(obj.get("mask_pixels", obj.get("area_px", 0.0)) or 0.0)
                    if track.get("processing") or (track.get("tested") and not track.get("queued")):
                        continue
                    if not self._is_complete_capture_candidate(obj, track, model):
                        continue
                    roi = self.cfg.roi
                    quality = edge_quality(frame[max(0, roi.y1):roi.y2, max(0, roi.x1):roi.x2], obj.get("mask"))
                    if quality is not None and quality > track.get("best_edge_quality", -1):
                        try:
                            track["best_capture_frame"] = frame.copy()
                            track["best_capture_object"] = dict(obj)
                            if obj.get("mask") is not None:
                                track["best_capture_object"]["mask"] = obj["mask"].copy()
                            track["best_capture_area"] = current_area
                            track["best_edge_quality"] = quality
                        except Exception:
                            pass

                    if track.get("best_capture_frame") is None:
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
        """Retorna o tamanho real e estável do viewport da câmera.

        O tamanho não depende do Label, do PhotoImage, do resultado da inspeção
        nem da quantidade de linhas exibidas nos cards inferiores.

        A dimensão só muda quando:
        - a janela realmente é redimensionada;
        - o drawer lateral é aberto/fechado;
        - o viewport recebe uma alteração física de tamanho.
        """
        fallback = (960, 540)

        try:
            viewport = getattr(self, "preview_viewport", None)
            if viewport is not None:
                viewport_w = int(viewport.winfo_width() or 0)
                viewport_h = int(viewport.winfo_height() or 0)
            else:
                viewport_w = 0
                viewport_h = 0
        except Exception:
            viewport_w = 0
            viewport_h = 0

        # Durante os primeiros ciclos do Tkinter o widget pode reportar 1x1.
        if viewport_w < 200 or viewport_h < 160:
            cached = getattr(self, "preview_size_cache", None)
            if cached:
                return cached

            try:
                root_w = int(self.root.winfo_width() or 1366)
                root_h = int(self.root.winfo_height() or 768)
                drawer_w = 340 if bool(
                    getattr(self, "controls_drawer_visible", False)
                ) else 0

                viewport_w = max(640, root_w - 145 - drawer_w - 48)
                viewport_h = max(300, root_h - 82 - 64 - 168 - 40)
            except Exception:
                return fallback

        # Pequena margem para a imagem não tocar as bordas.
        target_w = max(320, viewport_w - 2)
        target_h = max(180, viewport_h - 2)

        current = (int(target_w), int(target_h))
        cached = getattr(self, "preview_size_cache", None)

        # Ignora oscilações mínimas de geometria causadas pelo próprio Tkinter.
        if cached:
            if (
                abs(int(cached[0]) - current[0]) < 8
                and abs(int(cached[1]) - current[1]) < 8
            ):
                return cached

        self.preview_size_cache = current
        self.preview_size_cache_ts = time.time()
        return current


    def _resize_keep_aspect(self, image, max_width, max_height):
        img_h, img_w = image.shape[:2]
        if img_w == 0 or img_h == 0:
            return image

        scale = min(max_width / img_w, max_height / img_h)
        scale = max(scale, 0.1)

        new_w = max(1, int(img_w * scale))
        new_h = max(1, int(img_h * scale))

        return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)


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


    def _recover_camera_async(self, reason: str = ""):
        if getattr(self, 'camera_focus_cycle_active', False):
            return
        """Recupera a câmera em segundo plano com backoff progressivo.

        Garantias:
        - somente um recovery ativo;
        - não muda o índice configurado;
        - mantém o último frame visível;
        - usa o último backend válido primeiro;
        - invalida tentativas antigas por geração;
        - não bloqueia a MainThread.
        """
        self._ensure_camera_recovery_state()

        now = time.time()
        if bool(getattr(self, "camera_reconnect_in_progress", False)):
            return

        cooldown = float(
            getattr(self, "camera_reconnect_cooldown_sec", 2.0) or 2.0
        )
        failures = int(getattr(self, "camera_reopen_failures", 0) or 0)
        if failures >= 3:
            cooldown = max(cooldown, 6.0)

        if (
            now - float(getattr(self, "camera_last_reopen_ts", 0.0) or 0.0)
        ) < cooldown:
            return

        lock = getattr(self, "camera_recovery_lock", None)
        if lock is not None and not lock.acquire(blocking=False):
            return

        self.camera_reconnect_in_progress = True
        self._set_camera_runtime_status("RECONECTANDO", reason or self.camera_last_error or "recovery_iniciado")
        self.camera_last_reopen_ts = now
        self.camera_recovery_reason = str(reason or self.camera_last_error or "")
        self.camera_recovery_generation = int(
            getattr(self, "camera_recovery_generation", 0) or 0
        ) + 1
        generation = int(self.camera_recovery_generation)

        cancel_event = threading.Event()
        self.camera_recovery_cancel_event = cancel_event

        try:
            self.camera_worker_stop_event.set()
        except Exception:
            pass

        try:
            index = int(self.selected_camera.get())
        except Exception:
            index = int(
                getattr(getattr(self.inspector, "camera", None), "current_index", 0)
                or 0
            )

        self._camera_log(
            "warning",
            (
                f"Recovery industrial iniciado: câmera {index} "
                f"geração={generation}"
                + (
                    f" | motivo={self.camera_recovery_reason}"
                    if self.camera_recovery_reason
                    else ""
                )
            ),
        )
        self._set_status_text(
            f"RECUPERANDO CÂMERA {index}... último frame mantido na tela."
        )

        def worker():
            ok = False
            msg = ""
            backend_name = ""
            first_frame = None
            started = time.perf_counter()

            try:
                cam_mgr = getattr(self.inspector, "camera", None)
                if cam_mgr is None:
                    raise RuntimeError("CameraManager não disponível")

                max_attempts = int(
                    getattr(self, "camera_recovery_max_attempts", 5) or 5
                )

                # O CameraManager controla backend preferido, troca atômica e backoff.
                first_frame = cam_mgr.recover(
                    index,
                    max_attempts=max_attempts,
                    stop_event=cancel_event,
                    reason=self.camera_recovery_reason,
                )

                if (
                    generation
                    != int(getattr(self, "camera_recovery_generation", 0) or 0)
                ):
                    raise RuntimeError("recovery antigo invalidado")

                if first_frame is None or getattr(first_frame, "size", 0) == 0:
                    raise RuntimeError("recovery não retornou frame válido")

                backend_name = str(
                    getattr(cam_mgr, "last_backend_name", "") or "DESCONHECIDO"
                )

                # Só substitui o buffer depois de recuperação bem-sucedida.
                self._reset_camera_frame_buffer(first_frame)
                self.current_frame = first_frame
                self._tune_camera_capture_for_production()

                elapsed_ms = (time.perf_counter() - started) * 1000.0
                msg = (
                    f"Câmera {index} recuperada ({backend_name}) "
                    f"em {elapsed_ms:.0f} ms"
                )
                ok = True
                self._camera_log("ok", msg)

            except Exception as exc:
                msg = f"Câmera {index} ainda indisponível: {exc}"
                self._camera_log("warning", msg)

            def finish():
                try:
                    if (
                        generation
                        != int(
                            getattr(
                                self,
                                "camera_recovery_generation",
                                0,
                            )
                            or 0
                        )
                    ):
                        return

                    self.camera_reconnect_in_progress = False

                    if ok:
                        self.camera_failure_count = 0
                        self.camera_reopen_failures = 0
                        self.camera_service_consecutive_failures = 0
                        self.camera_service_reconnect_count = int(getattr(self, "camera_service_reconnect_count", 0) or 0) + 1
                        self._set_camera_runtime_status("ONLINE", "recovery_concluido")
                        self.camera_black_frame_count = 0
                        self.camera_blank_start_ts = 0.0
                        self.camera_frozen_same_frames = 0
                        self.camera_frozen_last_small_gray = None
                        self.camera_last_error = ""
                        self._start_camera_reader_worker(force=True)
                    else:
                        self.camera_reopen_failures = int(
                            getattr(self, "camera_reopen_failures", 0) or 0
                        ) + 1
                        self.camera_service_recovery_failures = int(getattr(self, "camera_service_recovery_failures", 0) or 0) + 1
                        self._set_camera_runtime_status("OFFLINE", msg)

                    self._set_status_text(msg)

                except Exception as exc:
                    self._camera_log(
                        "warning",
                        f"Falha ao finalizar recovery de câmera: {exc}",
                    )
                finally:
                    try:
                        if lock is not None and lock.locked():
                            lock.release()
                    except Exception:
                        pass

            try:
                self._ui_submit(
                    "camera:recovery_finish",
                    finish,
                )
            except Exception:
                finish()

        self.camera_recovery_thread = threading.Thread(
            target=worker,
            name=f"TuboVisionCameraRecover-{generation}",
            daemon=True,
        )
        self.camera_recovery_thread.start()

    def _ensure_preview_render_state(self) -> None:
        """Inicializa o renderizador persistente do preview.

        A versão anterior criava um ImageTk.PhotoImage novo para cada frame.
        Em alguns ciclos do Tk/Pillow isso bloqueava a MainThread por cerca de
        cinco segundos. Agora um único PhotoImage é reutilizado com paste().
        """
        if not hasattr(self, "preview_render_photo"):
            self.preview_render_photo = None
        if not hasattr(self, "preview_render_back_photo"):
            self.preview_render_back_photo = None
        if not hasattr(self, "preview_render_front_index"):
            self.preview_render_front_index = 0
        if not hasattr(self, "preview_render_size"):
            self.preview_render_size = None
        if not hasattr(self, "preview_render_last_sequence"):
            self.preview_render_last_sequence = -1
        if not hasattr(self, "preview_render_last_ts"):
            self.preview_render_last_ts = 0.0
        if not hasattr(self, "preview_render_min_interval_sec"):
            self.preview_render_min_interval_sec = 0.080
        if not hasattr(self, "preview_render_degraded_until_ts"):
            self.preview_render_degraded_until_ts = 0.0
        if not hasattr(self, "preview_render_slow_count"):
            self.preview_render_slow_count = 0
        if not hasattr(self, "preview_render_skipped_frames"):
            self.preview_render_skipped_frames = 0
        if not hasattr(self, "preview_render_max_width"):
            # Limite equilibrado para manter boa visualização sem sobrecarregar o Tcl/Tk.
            self.preview_render_max_width = 1280
        if not hasattr(self, "preview_render_max_height"):
            self.preview_render_max_height = 720


    def _get_safe_preview_render_size(self) -> tuple[int, int]:
        """Obtém tamanho estável e limitado para o Tkinter renderizar."""
        self._ensure_preview_render_state()

        target_w, target_h = self._get_preview_size()
        try:
            target_w = max(160, int(target_w))
            target_h = max(120, int(target_h))
        except Exception:
            target_w, target_h = 900, 520

        now = time.time()
        degraded = now < float(
            getattr(self, "preview_render_degraded_until_ts", 0.0) or 0.0
        )

        # Em funcionamento normal, usa o espaço real disponível no viewport,
        # limitado a 1600x900 para manter estabilidade no Tkinter/Pillow.
        # Em modo degradado, reduz temporariamente a imagem para proteger a UI.
        max_w = 960 if degraded else int(
            getattr(self, "preview_render_max_width", 1600) or 1600
        )
        max_h = 540 if degraded else int(
            getattr(self, "preview_render_max_height", 900) or 900
        )

        scale = min(
            1.0,
            max_w / max(1, target_w),
            max_h / max(1, target_h),
        )
        return (
            max(160, int(target_w * scale)),
            max(120, int(target_h * scale)),
        )


    def _apply_preview_pil_image(self, image, sequence: int) -> float:
        """Aplica o preview com buffer duplo e mede cada operação do Tcl/Tk."""
        self._ensure_preview_render_state()
        started = time.perf_counter()
        image_size = tuple(getattr(image, "size", ()) or ())

        if self.preview_render_size != image_size:
            self.preview_render_photo = None
            self.preview_render_back_photo = None
            self.preview_render_front_index = 0
            self.preview_render_size = image_size

        stage_started = time.perf_counter()
        new_photo = ImageTk.PhotoImage(image=image)
        photo_create_ms = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        if int(getattr(self, "preview_render_front_index", 0) or 0) == 0:
            old_photo = self.preview_render_back_photo
            self.preview_render_back_photo = new_photo
            self.preview_render_front_index = 1
        else:
            old_photo = self.preview_render_photo
            self.preview_render_photo = new_photo
            self.preview_render_front_index = 0
        buffer_swap_ms = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        old_photo = None
        photo_release_ms = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        self.preview_label.configure(image=new_photo)
        label_configure_ms = (time.perf_counter() - stage_started) * 1000.0

        stage_started = time.perf_counter()
        self.preview_label.image = new_photo
        self.preview_photo = new_photo
        reference_update_ms = (time.perf_counter() - stage_started) * 1000.0

        self.preview_render_last_sequence = int(sequence)
        self.preview_render_last_ts = time.time()

        elapsed_ms = (time.perf_counter() - started) * 1000.0

        self._slow_detector_log(
            "preview_photo_create", photo_create_ms,
            piece_id=getattr(self, "last_result_panel_piece_id", None),
            threshold_ms=80.0,
        )
        self._slow_detector_log(
            "preview_buffer_swap", buffer_swap_ms,
            piece_id=getattr(self, "last_result_panel_piece_id", None),
            threshold_ms=80.0,
        )
        self._slow_detector_log(
            "preview_photo_release", photo_release_ms,
            piece_id=getattr(self, "last_result_panel_piece_id", None),
            threshold_ms=80.0,
        )
        self._slow_detector_log(
            "preview_label_configure", label_configure_ms,
            piece_id=getattr(self, "last_result_panel_piece_id", None),
            threshold_ms=80.0,
        )
        self._slow_detector_log(
            "preview_reference_update", reference_update_ms,
            piece_id=getattr(self, "last_result_panel_piece_id", None),
            threshold_ms=80.0,
        )
        if elapsed_ms >= 200.0:
            self.preview_render_slow_count = int(
                getattr(self, "preview_render_slow_count", 0) or 0
            ) + 1
            # Reduz temporariamente a imagem renderizada quando o driver Tk/Pillow
            # demonstra lentidão. A inspeção continua usando o frame original.
            self.preview_render_degraded_until_ts = time.time() + 10.0
            self._camera_log(
                "warning",
                (
                    f"Render do preview lento: {elapsed_ms:.1f} ms. "
                    "Modo leve ativado por 10s."
                ),
            )
        elif time.time() >= float(
            getattr(self, "preview_render_degraded_until_ts", 0.0) or 0.0
        ):
            self.preview_render_slow_count = 0

        return elapsed_ms


    def _update_preview(self):
        if getattr(self, 'camera_focus_restart_in_progress', False):
            self.preview_after_id = self.root.after(100, self._update_preview)
            return
        preview_started = time.perf_counter()
        preview_stage_name = "inicio"
        preview_piece_id = getattr(self, "last_result_panel_piece_id", None)
        self._ensure_preview_render_state()

        next_delay_ms = (
            self.preview_interval_processing_ms
            if bool(getattr(self, "is_processing", False))
            else self.preview_interval_idle_ms
        )

        try:
            # Mantém tolerância maior para evitar tela preta durante processamento,
            # envio serial ou abertura do alerta ANDON. A câmera pode atrasar alguns
            # frames sem estar realmente desconectada.
            raw_frame, frame_meta = self._get_latest_camera_frame(max_age_sec=3.0, copy_frame=False, with_meta=True)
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

            # Evita processar a mesma imagem 2 vezes em 1920x1080.
            # Quando os ajustes também valem para inspeção, um único frame ajustado
            # alimenta preview, detecção e snapshot.
            try:
                apply_to_inspection = bool(self.image_apply_to_inspection_var.get())
            except Exception:
                apply_to_inspection = True

            preview_stage_name = "ajustes_imagem"
            display_frame = self._apply_camera_image_adjustments(raw_frame, for_inspection=False)
            frame = display_frame if apply_to_inspection else raw_frame

            # Não faz cópia 1080p desnecessária a cada frame. O raw_frame já veio
            # como cópia da thread da câmera; quando for capturar a peça, aí sim
            # o snapshot faz copy().
            self.current_frame = frame
            display = draw_roi(display_frame, self.cfg.roi)
            now = time.time()

            # Checagem de foco é cara. Em produção ela não deve rodar em todos
            # os frames, senão causa engasgos exatamente quando a esteira está rodando.
            frame_blurry = False
            if (now - float(getattr(self, "last_focus_manage_ts", 0.0) or 0.0)) >= float(getattr(self, "focus_manage_interval_sec", 1.5) or 1.5):
                self.last_focus_manage_ts = now
                frame_blurry = self._is_frame_too_blurry(frame)
                self._manage_camera_focus_during_preview(frame, frame_blurry)
            # Detecção pesada com throttle: a tela continua em ~30 FPS, mas a
            # segmentação/contornos roda em frequência controlada para evitar travamento.
            if (now - float(getattr(self, "last_presence_detection_ts", 0.0) or 0.0)) >= float(getattr(self, "auto_detection_interval_sec", 0.045) or 0.045) or getattr(self, "cached_presence", None) is None:
                preview_stage_name = "presence_detection"
                presence_started = time.perf_counter()
                presence = self._get_presence_info(frame)
                presence_ms = (time.perf_counter() - presence_started) * 1000.0
                self._slow_detector_log(
                    "_get_presence_info",
                    presence_ms,
                    piece_id=preview_piece_id,
                    threshold_ms=80.0,
                )
                self.last_presence_detection_ts = now
            else:
                presence = getattr(self, "cached_presence", None) or self._empty_presence_info(self.inspector.get_roi(frame))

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

            preview_stage_name = "preview_render_persistent"

            frame_sequence = int(
                (frame_meta or {}).get(
                    "sequence",
                    getattr(self, "camera_frame_sequence", 0),
                )
                or 0
            )
            render_now = time.time()
            min_render_interval = float(
                getattr(self, "preview_render_min_interval_sec", 0.050)
                or 0.050
            )

            # Não redesenha a mesma sequência e não força o Tcl/Tk acima de 20 FPS.
            # A detecção e a inspeção continuam rodando com o frame mais recente.
            should_render = (
                frame_sequence
                != int(
                    getattr(
                        self,
                        "preview_render_last_sequence",
                        -1,
                    )
                    or -1
                )
                and (
                    render_now
                    - float(
                        getattr(
                            self,
                            "preview_render_last_ts",
                            0.0,
                        )
                        or 0.0
                    )
                )
                >= min_render_interval
            )

            if should_render:
                render_started = time.perf_counter()

                stage_started = time.perf_counter()
                target_w, target_h = self._get_safe_preview_render_size()
                preview_size_ms = (time.perf_counter() - stage_started) * 1000.0

                stage_started = time.perf_counter()
                resized = self._resize_keep_aspect(
                    display,
                    target_w,
                    target_h,
                )
                preview_resize_ms = (time.perf_counter() - stage_started) * 1000.0

                stage_started = time.perf_counter()
                rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                preview_cvtcolor_ms = (time.perf_counter() - stage_started) * 1000.0

                stage_started = time.perf_counter()
                image = Image.fromarray(rgb)
                preview_pil_fromarray_ms = (time.perf_counter() - stage_started) * 1000.0

                prepare_ms = (time.perf_counter() - render_started) * 1000.0

                self._slow_detector_log("preview_size_calc", preview_size_ms, piece_id=preview_piece_id, threshold_ms=80.0)
                self._slow_detector_log("preview_resize", preview_resize_ms, piece_id=preview_piece_id, threshold_ms=80.0)
                self._slow_detector_log("preview_cvtcolor", preview_cvtcolor_ms, piece_id=preview_piece_id, threshold_ms=80.0)
                self._slow_detector_log("preview_pil_fromarray", preview_pil_fromarray_ms, piece_id=preview_piece_id, threshold_ms=80.0)

                paste_ms = self._apply_preview_pil_image(
                    image,
                    frame_sequence,
                )
                render_ms = (
                    time.perf_counter() - render_started
                ) * 1000.0

                self._slow_detector_log(
                    "preview_prepare",
                    prepare_ms,
                    piece_id=preview_piece_id,
                    threshold_ms=80.0,
                )
                self._slow_detector_log(
                    "preview_photo_paste",
                    paste_ms,
                    piece_id=preview_piece_id,
                    threshold_ms=80.0,
                )
                self._slow_detector_log(
                    "preview_render_total",
                    render_ms,
                    piece_id=preview_piece_id,
                    threshold_ms=120.0,
                )
            else:
                self.preview_render_skipped_frames = int(
                    getattr(
                        self,
                        "preview_render_skipped_frames",
                        0,
                    )
                    or 0
                ) + 1

            # FPS do preview independente do FPS da captura.
            try:
                self.camera_preview_counter = int(getattr(self, "camera_preview_counter", 0) or 0) + 1
                pnow = time.time()
                plast = float(getattr(self, "camera_preview_fps_last_ts", 0.0) or 0.0)
                if not plast:
                    self.camera_preview_fps_last_ts = pnow
                elif (pnow - plast) >= 5.0:
                    self.camera_preview_fps = self.camera_preview_counter / max(0.001, pnow - plast)
                    self.camera_preview_counter = 0
                    self.camera_preview_fps_last_ts = pnow
            except Exception:
                pass

        except Exception as exc:
            # Não trava a aplicação se a câmera/USB cair.
            self.camera_failure_count += 1
            next_delay_ms = 250

            if self.camera_failure_count == 1 or self.camera_failure_count % 15 == 0:
                self._camera_log("warning", f"Preview sem frame válido ({self.camera_failure_count}): {exc}")
                self._set_status_text(f"Câmera instável/desconectada. Tentando reconectar... {exc}")

            if self.camera_failure_count >= 3:
                self._recover_camera_async()

        preview_total_ms = (time.perf_counter() - preview_started) * 1000.0
        self._slow_detector_log(
            "_update_preview",
            preview_total_ms,
            piece_id=preview_piece_id,
            stage=preview_stage_name,
            threshold_ms=120.0,
        )

        self.preview_after_id = self.root.after(next_delay_ms, self._update_preview)


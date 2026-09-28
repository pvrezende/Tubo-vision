from ._common import *


class HeartbeatServiceMixin:
    """
    Publica o estado operacional da linha sem bloquear a interface ou a inspeção.

    Esta versão mantém compatibilidade com o middleware legado, envia
    o contrato completo da Etapa 2 para a API principal e publica a
    telemetria industrial de saúde da câmera implementada na Etapa 4.
    """

    def _start_line_running_heartbeat(self):
        """Atualiza o marcador local da linha e os controles relacionados."""
        try:
            self._write_current_line_running_marker()
            self._refresh_close_line_2_button_visibility()
        except Exception as exc:
            try:
                logger.debug(
                    "HEARTBEAT",
                    f"Falha leve no marcador de linha: {exc}",
                )
            except Exception:
                pass

        try:
            self.root.after(1200, self._start_line_running_heartbeat)
        except Exception:
            pass

    def _dashboard_middleware_in_cooldown(self) -> bool:
        try:
            offline_until = float(
                getattr(
                    self,
                    "dashboard_middleware_offline_until_ts",
                    0.0,
                )
                or 0.0
            )
            return time.time() < offline_until
        except Exception:
            return False

    def _mark_dashboard_middleware_failure(self, msg: str) -> None:
        try:
            count = (
                int(
                    getattr(
                        self,
                        "dashboard_middleware_fail_count",
                        0,
                    )
                    or 0
                )
                + 1
            )
            self.dashboard_middleware_fail_count = count

            cooldown = (
                60.0
                if count <= 1
                else (120.0 if count <= 3 else 300.0)
            )
            self.dashboard_middleware_offline_until_ts = (
                time.time() + cooldown
            )

            last_log = float(
                getattr(
                    self,
                    "dashboard_middleware_last_log_ts",
                    0.0,
                )
                or 0.0
            )
            now = time.time()

            if count in (1, 2, 3) or (now - last_log) > 60.0:
                logger.warning(
                    "DASHBOARD",
                    (
                        f"Middleware offline: {str(msg)[:180]}. "
                        f"Nova tentativa em {cooldown:.0f}s"
                    ),
                )
                self.dashboard_middleware_last_log_ts = now
        except Exception:
            pass

    def _mark_dashboard_middleware_success(
        self,
        model: str,
        line_name: str,
        status: str,
    ) -> None:
        try:
            was_offline = (
                int(
                    getattr(
                        self,
                        "dashboard_middleware_fail_count",
                        0,
                    )
                    or 0
                )
                > 0
            )
            self.dashboard_middleware_fail_count = 0
            self.dashboard_middleware_offline_until_ts = 0.0

            publish_key = f"{model}|{line_name}|{status}"
            if publish_key != getattr(
                self,
                "last_dashboard_publish_key",
                "",
            ):
                logger.ok(
                    "DASHBOARD",
                    (
                        f"Modelo ativo publicado: "
                        f"{model or '-'} | {line_name}"
                    ),
                )
                self.last_dashboard_publish_key = publish_key
            elif was_offline:
                logger.ok(
                    "DASHBOARD",
                    "Middleware voltou a responder",
                )
        except Exception:
            pass

    def _heartbeat_datetime_value(self, *names):
        """
        Procura uma data/hora em atributos conhecidos da UI, Inspector ou câmera.
        """
        objects = [
            self,
            getattr(self, "inspector", None),
            getattr(getattr(self, "inspector", None), "camera", None),
            getattr(self, "camera_service", None),
        ]

        for obj in objects:
            if obj is None:
                continue
            for name in names:
                try:
                    value = getattr(obj, name, None)
                    if value:
                        return value
                except Exception:
                    continue
        return None

    def _heartbeat_numeric_value(
        self,
        names,
        default=None,
        integer=False,
    ):
        """
        Procura uma métrica numérica sem assumir uma implementação específica
        do CameraManager.
        """
        objects = [
            self,
            getattr(self, "inspector", None),
            getattr(getattr(self, "inspector", None), "camera", None),
            getattr(self, "camera_service", None),
        ]

        for obj in objects:
            if obj is None:
                continue
            for name in names:
                try:
                    value = getattr(obj, name, None)
                    if callable(value):
                        value = value()
                    if value is None:
                        continue
                    return int(value) if integer else float(value)
                except Exception:
                    continue
        return default

    def _heartbeat_text_value(self, names, default=None):
        objects = [
            self,
            getattr(self, "inspector", None),
            getattr(getattr(self, "inspector", None), "camera", None),
            getattr(self, "camera_service", None),
        ]

        for obj in objects:
            if obj is None:
                continue
            for name in names:
                try:
                    value = getattr(obj, name, None)
                    if callable(value):
                        value = value()
                    text = str(value or "").strip()
                    if text:
                        return text
                except Exception:
                    continue
        return default

    def _camera_runtime_state_from_sources(self) -> dict:
        """Obtém o contrato oficial da câmera usando CameraService ou CameraManager."""
        sources = [
            getattr(self, "camera_service", None),
            self,
            getattr(getattr(self, "inspector", None), "camera", None),
        ]

        for source in sources:
            if source is None:
                continue

            for method_name in (
                "_get_camera_runtime_stats",
                "get_runtime_state",
            ):
                try:
                    method = getattr(source, method_name, None)
                    if not callable(method):
                        continue

                    state = method()
                    if isinstance(state, dict) and state:
                        return state
                except Exception:
                    continue

        return {}

    def _camera_is_open_for_heartbeat(self) -> bool:
        """Verifica a câmera de forma tolerante às implementações existentes."""
        camera_objects = [
            getattr(getattr(self, "inspector", None), "camera", None),
            getattr(self, "camera_service", None),
        ]

        for camera in camera_objects:
            if camera is None:
                continue

            for name in (
                "is_open",
                "is_opened",
                "opened",
                "connected",
                "is_connected",
            ):
                try:
                    value = getattr(camera, name, None)
                    if callable(value):
                        value = value()
                    if isinstance(value, bool):
                        return value
                except Exception:
                    continue

            try:
                capture = getattr(camera, "cap", None)
                if capture is not None and hasattr(capture, "isOpened"):
                    return bool(capture.isOpened())
            except Exception:
                pass

        # Fallback baseado no estado visual já usado pela aplicação.
        text = self._heartbeat_text_value(
            (
                "camera_status",
                "camera_state",
                "status_camera",
            ),
            default="",
        )
        if text:
            normalized = text.upper()
            if normalized in {"ONLINE", "OK", "ABERTA", "CONNECTED"}:
                return True
            if normalized in {
                "OFFLINE",
                "ERRO",
                "FECHADA",
                "DISCONNECTED",
                "SEM_FRAME",
            }:
                return False

        return False

    def _collect_camera_runtime_state(self) -> dict:
        """Coleta o contrato oficial de saúde da câmera da Etapa 4."""
        state = self._camera_runtime_state_from_sources()
        camera_open = self._camera_is_open_for_heartbeat()

        camera_status = str(
            state.get("camera_status")
            or state.get("status")
            or state.get("camera_state")
            or ""
        ).strip().upper()

        if camera_status not in {
            "ONLINE", "OFFLINE", "SEM_FRAME", "INSTAVEL", "RECONECTANDO"
        }:
            if bool(state.get("is_reconnecting") or state.get("reconnecting")):
                camera_status = "RECONECTANDO"
            elif camera_open:
                camera_status = "ONLINE"
            else:
                camera_status = "OFFLINE"

        fps = state.get("camera_fps", state.get("current_fps", state.get("measured_fps", state.get("capture_fps"))))
        if fps is None:
            fps = self._heartbeat_numeric_value((
                "current_fps", "fps", "measured_fps", "camera_fps",
                "last_fps", "camera_capture_fps",
            ), default=None)
        try:
            fps = float(fps) if fps is not None else None
            if fps is not None and fps < 0:
                fps = None
        except Exception:
            fps = None

        reconnect_count = state.get("reconnect_count", state.get("camera_reconnect_count", state.get("reconnection_count")))
        if reconnect_count is None:
            reconnect_count = self._heartbeat_numeric_value((
                "reconnect_count", "camera_reconnect_count",
                "reconnection_count", "camera_service_reconnect_count",
            ), default=0, integer=True)
        try:
            reconnect_count = max(0, int(reconnect_count or 0))
        except Exception:
            reconnect_count = 0

        last_frame_at = (
            state.get("last_frame_at")
            or state.get("last_frame_time")
            or state.get("last_frame_timestamp")
            or self._heartbeat_datetime_value(
                "last_frame_at", "last_frame_time", "last_frame_timestamp",
                "camera_last_frame_at", "camera_service_last_frame_at",
            )
        )

        def safe_number(name, default=0.0, integer=False):
            value = state.get(name, default)
            try:
                return int(value or 0) if integer else float(value or 0.0)
            except Exception:
                return int(default) if integer else float(default)

        latest_age_sec = state.get("latest_age_sec", state.get("last_valid_frame_age_sec"))
        try:
            latest_age_sec = float(latest_age_sec) if latest_age_sec is not None else None
        except Exception:
            latest_age_sec = None

        return {
            "camera_status": camera_status,
            "camera_fps": fps,
            "last_frame_at": last_frame_at,
            "reconnect_count": reconnect_count,
            "camera_index": state.get("camera_index"),
            "camera_id": state.get("camera_id"),
            "backend": str(state.get("backend") or "").strip() or None,
            "opened": bool(state.get("opened") or state.get("is_open") or state.get("is_opened") or state.get("connected") or state.get("is_connected") or camera_open),
            "is_reconnecting": bool(state.get("is_reconnecting") or state.get("reconnecting") or camera_status == "RECONECTANDO"),
            "latest_age_sec": latest_age_sec,
            "capture_fps": safe_number("capture_fps", 0.0),
            "preview_fps": safe_number("preview_fps", 0.0),
            "buffer_len": safe_number("buffer_len", 0, integer=True),
            "dropped_frames": safe_number("dropped_frames", 0, integer=True),
            "read_failure_count": safe_number("read_failure_count", 0, integer=True),
            "consecutive_read_failures": safe_number("consecutive_read_failures", 0, integer=True),
            "last_read_elapsed_ms": safe_number("last_read_elapsed_ms", 0.0),
            "average_read_elapsed_ms": safe_number("average_read_elapsed_ms", 0.0),
            "recovery_attempts": safe_number("recovery_attempts", 0, integer=True),
            "recovery_failure_count": safe_number("recovery_failure_count", 0, integer=True),
            "last_recovery_ts": state.get("last_recovery_ts"),
            "last_open_error": str(state.get("last_open_error") or "").strip() or None,
            "last_status_reason": str(state.get("last_status_reason") or "").strip() or None,
        }

    def _collect_operator_runtime_state(self) -> dict:
        """Lê operador quando a UI/configuração já disponibilizar os campos."""
        operator_id = self._heartbeat_text_value(
            (
                "operator_id",
                "current_operator_id",
                "matricula_operador",
            )
        )
        operator_name = self._heartbeat_text_value(
            (
                "operator_name",
                "current_operator_name",
                "nome_operador",
            )
        )
        return {
            "operator_id": operator_id,
            "operator_name": operator_name,
        }

    def _publish_dashboard_state(
        self,
        status: str = "online",
        silent: bool = False,
    ):
        """
        Publica estado atual no middleware legado e na API principal.

        Toda operação de rede é executada pela thread de heartbeat, nunca pela
        MainThread do Tkinter.
        """
        model = str(
            getattr(self, "selected_model_cached", "") or ""
        ).strip()
        models = self._get_available_model_names()

        instance_id = str(
            getattr(self.cfg.instance, "id", "") or "linha_1"
        )
        line_name = str(
            getattr(self.cfg.instance, "name", "")
            or "Linha 1 - Esteira 1"
        )

        linha = line_name
        esteira = ""
        if "-" in line_name:
            parts = [
                part.strip()
                for part in line_name.split("-", 1)
            ]
            linha = parts[0] or line_name
            esteira = parts[1] if len(parts) > 1 else ""

        camera_state = self._collect_camera_runtime_state()
        operator_state = self._collect_operator_runtime_state()

        normalized_status = str(
            status or "online"
        ).strip().upper()

        legacy_payload = {
            "instance_id": instance_id,
            "linha": linha,
            "esteira": esteira,
            "modelo_ativo": model,
            "active_model": model,
            "model": model,
            "available_models": models,
            "models": models,
            "status": normalized_status.lower(),
            "camera_status": camera_state["camera_status"],
            "camera_fps": camera_state["camera_fps"],
            "last_frame_at": (
                camera_state["last_frame_at"].isoformat()
                if hasattr(
                    camera_state["last_frame_at"],
                    "isoformat",
                )
                else camera_state["last_frame_at"]
            ),
            "reconnect_count": camera_state["reconnect_count"],
            "camera_index": camera_state["camera_index"],
            "camera_id": camera_state["camera_id"],
            "camera_backend": camera_state["backend"],
            "camera_opened": camera_state["opened"],
            "camera_reconnecting": camera_state["is_reconnecting"],
            "camera_frame_age_sec": camera_state["latest_age_sec"],
            "camera_capture_fps": camera_state["capture_fps"],
            "camera_preview_fps": camera_state["preview_fps"],
            "camera_buffer_len": camera_state["buffer_len"],
            "camera_dropped_frames": camera_state["dropped_frames"],
            "camera_read_failure_count": camera_state["read_failure_count"],
            "camera_consecutive_failures": camera_state["consecutive_read_failures"],
            "camera_last_read_elapsed_ms": camera_state["last_read_elapsed_ms"],
            "camera_average_read_elapsed_ms": camera_state["average_read_elapsed_ms"],
            "camera_recovery_attempts": camera_state["recovery_attempts"],
            "camera_recovery_failure_count": camera_state["recovery_failure_count"],
            "camera_last_recovery_ts": camera_state["last_recovery_ts"],
            "camera_last_open_error": camera_state["last_open_error"],
            "camera_status_reason": camera_state["last_status_reason"],
        }

        middleware_ok = False
        middleware_msg = "middleware em cooldown"

        if not self._dashboard_middleware_in_cooldown():
            try:
                body = json.dumps(
                    legacy_payload,
                    ensure_ascii=False,
                ).encode("utf-8")
                request = urllib.request.Request(
                    "http://localhost:8001/api/vision/current-state",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )

                with urllib.request.urlopen(
                    request,
                    timeout=0.05,
                ) as response:
                    response.read()

                middleware_ok = True
                middleware_msg = (
                    "modelo ativo publicado no middleware: "
                    f"{model or '-'}"
                )
                self._mark_dashboard_middleware_success(
                    model,
                    line_name,
                    normalized_status,
                )
            except Exception as exc:
                middleware_msg = str(exc)
                self._mark_dashboard_middleware_failure(
                    middleware_msg
                )

        heartbeat_ok = False
        heartbeat_msg = "heartbeat não executado"

        try:
            api_obj = getattr(
                getattr(self, "inspector", None),
                "api",
                None,
            )

            if (
                api_obj is not None
                and hasattr(
                    api_obj,
                    "is_heartbeat_in_cooldown",
                )
                and api_obj.is_heartbeat_in_cooldown()
            ):
                heartbeat_msg = "heartbeat em cooldown"
            else:
                last_inspection_at = self._heartbeat_datetime_value(
                    "last_inspection_at",
                    "last_inspection_time",
                    "last_result_at",
                )
                started_at = self._heartbeat_datetime_value(
                    "application_started_at",
                    "started_at",
                    "start_time",
                )

                heartbeat_ok, heartbeat_msg = (
                    self.inspector.api.send_heartbeat(
                        normalized_status,
                        active_model=model,
                        available_models=models,
                        camera_status=camera_state[
                            "camera_status"
                        ],
                        camera_fps=camera_state["camera_fps"],
                        last_frame_at=camera_state[
                            "last_frame_at"
                        ],
                        reconnect_count=camera_state["reconnect_count"],
                        camera_index=camera_state["camera_index"],
                        camera_id=camera_state["camera_id"],
                        camera_backend=camera_state["backend"],
                        camera_frame_age_sec=camera_state["latest_age_sec"],
                        camera_capture_fps=camera_state["capture_fps"],
                        camera_preview_fps=camera_state["preview_fps"],
                        camera_buffer_len=camera_state["buffer_len"],
                        camera_dropped_frames=camera_state["dropped_frames"],
                        camera_read_failure_count=camera_state["read_failure_count"],
                        camera_consecutive_failures=camera_state["consecutive_read_failures"],
                        camera_last_read_elapsed_ms=camera_state["last_read_elapsed_ms"],
                        camera_average_read_elapsed_ms=camera_state["average_read_elapsed_ms"],
                        camera_recovery_attempts=camera_state["recovery_attempts"],
                        camera_recovery_failure_count=camera_state["recovery_failure_count"],
                        camera_last_open_error=camera_state["last_open_error"],
                        camera_status_reason=camera_state["last_status_reason"],
                        last_inspection_at=last_inspection_at,
                        operator_id=operator_state["operator_id"],
                        operator_name=operator_state[
                            "operator_name"
                        ],
                        started_at=started_at,
                    )
                )
        except TypeError:
            # Compatibilidade temporária com api_client antigo.
            try:
                heartbeat_ok, heartbeat_msg = (
                    self.inspector.api.send_heartbeat(
                        normalized_status,
                        active_model=model,
                        available_models=models,
                    )
                )
            except Exception as exc:
                heartbeat_msg = str(exc)
        except Exception as exc:
            heartbeat_msg = str(exc)

        ok = bool(middleware_ok or heartbeat_ok)
        msg = middleware_msg if middleware_ok else heartbeat_msg

        # O operador não deve receber erros repetidos da API na interface.
        return ok, msg

    def _request_dashboard_publish(
        self,
        status: str = "online",
    ) -> None:
        """
        Solicita uma publicação imediata pela thread de heartbeat.

        Seleção, criação ou exclusão de modelo não executa rede na MainThread.
        """
        try:
            self.dashboard_publish_requested_status = str(
                status or "online"
            )
            self.dashboard_publish_requested_event.set()
        except Exception:
            pass

    def _start_heartbeat_loop(self):
        if not getattr(
            self.cfg.instance,
            "heartbeat_enabled",
            True,
        ):
            return

        try:
            self.dashboard_publish_requested_event = (
                threading.Event()
            )
            self.dashboard_publish_requested_status = "online"
        except Exception:
            return

        def worker():
            fail_count = 0
            logger.info(
                "HEARTBEAT",
                "Loop de heartbeat iniciado",
            )

            # Primeira publicação ocorre em background.
            self.dashboard_publish_requested_event.set()

            while not self.heartbeat_stop_event.is_set():
                status = str(
                    getattr(
                        self,
                        "dashboard_publish_requested_status",
                        "online",
                    )
                    or "online"
                )
                self.dashboard_publish_requested_event.clear()

                started = time.perf_counter()
                ok, _ = self._publish_dashboard_state(
                    status,
                    silent=True,
                )
                elapsed_ms = (
                    time.perf_counter() - started
                ) * 1000.0

                if elapsed_ms >= 100.0:
                    logger.debug(
                        "HEARTBEAT",
                        (
                            "Publicação em background demorou "
                            f"{elapsed_ms:.0f} ms"
                        ),
                    )

                if ok:
                    fail_count = 0
                    interval = max(
                        2.0,
                        float(
                            getattr(
                                self.cfg.instance,
                                "heartbeat_interval_sec",
                                5.0,
                            )
                            or 5.0
                        ),
                    )
                else:
                    fail_count += 1
                    interval = (
                        60.0 if fail_count >= 2 else 30.0
                    )

                self.dashboard_publish_requested_event.wait(
                    timeout=max(1.0, interval)
                )

            # Tenta registrar desligamento sem impedir o encerramento.
            try:
                self._publish_dashboard_state(
                    "offline",
                    silent=True,
                )
            except Exception:
                pass

            logger.info(
                "HEARTBEAT",
                "Loop de heartbeat finalizado",
            )

        threading.Thread(
            target=worker,
            name="TuboVisionHeartbeat",
            daemon=True,
        ).start()

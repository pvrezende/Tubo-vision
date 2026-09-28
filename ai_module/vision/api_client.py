from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import socket
import time
from typing import Any

import requests

from .config import Config

try:
    from utils.logger import logger
except Exception:  # permite rodar testes isolados sem ai_module/utils
    logger = None


@dataclass
class InspectionPayload:
    """
    Contrato de envio de uma inspeção para a API principal.

    Os campos antigos continuam obrigatórios para não quebrar o fluxo atual.
    Os campos adicionados na Etapa 2 são opcionais e serão preenchidos
    gradualmente pelos módulos de inspeção, câmera e interface.
    """

    item_id: str
    track_id: str | None
    turno: str
    resultado: str
    confidence: float
    motivos: list[str]
    evidence_path: str | None
    instance_id: str = "default"

    # Dados de modelo e desempenho
    model_name: str | None = None
    model_version: str = "feature_alignment_v1"
    inspection_duration_ms: float | None = None

    # Diagnóstico estruturado
    failure_category: str | None = None
    failure_reason: str | None = None

    # Linha e lado produtivo
    line_number: int | None = None
    line_name: str | None = None
    side: str | None = None

    # Câmera
    camera_id: str | None = None
    camera_index: int | None = None

    # Operador e máquina
    operator_id: str | None = None
    operator_name: str | None = None
    machine_ip: str | None = None

    # Resultados complementares
    capilar_result: str | None = None
    flow_result: str | None = None


class APIClient:
    """Cliente HTTP da API/Dashboard com proteção industrial.

    Regras importantes:
    - A inspeção nunca deve travar esperando a API local desligada.
    - Quando a API falha, entramos em cooldown e evitamos novas tentativas.
    - Logs de erro são compactos para não poluir o terminal a cada peça.
    - Evidências continuam salvas localmente mesmo quando a API está offline.
    """

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._session = requests.Session()

        self._offline_until_ts = 0.0
        self._heartbeat_offline_until_ts = 0.0

        self._failure_count = 0
        self._heartbeat_failure_count = 0

        self._last_offline_log_ts = 0.0
        self._last_heartbeat_log_ts = 0.0
        self._last_success_log_ts = 0.0
        self._last_error_message = ""

        self._machine_ip_cache = self._resolve_machine_ip()

    @property
    def instance_id(self) -> str:
        return (
            getattr(
                getattr(self.cfg, "instance", None),
                "id",
                "default",
            )
            or "default"
        )

    @property
    def instance_name(self) -> str:
        return (
            getattr(
                getattr(self.cfg, "instance", None),
                "name",
                self.instance_id,
            )
            or self.instance_id
        )

    @property
    def line_number(self) -> int:
        try:
            return int(
                getattr(
                    getattr(self.cfg, "instance", None),
                    "line_number",
                    1,
                )
            )
        except Exception:
            return 1

    @property
    def side(self) -> str:
        instance = getattr(self.cfg, "instance", None)

        configured = (
            getattr(instance, "side", None)
            or getattr(instance, "line_side", None)
            or getattr(instance, "lado", None)
        )
        if configured:
            return str(configured).strip().upper()

        # Convenção atual do projeto:
        # Linha 1 = Lado A e Linha 2 = Lado B.
        return "A" if self.line_number == 1 else "B"

    @property
    def camera_index(self) -> int | None:
        camera_cfg = getattr(self.cfg, "camera", None)
        for attribute in ("index", "camera_index", "device_index"):
            value = getattr(camera_cfg, attribute, None)
            if value is None:
                continue
            try:
                return int(value)
            except Exception:
                continue
        return None

    @property
    def camera_id(self) -> str:
        configured = getattr(
            getattr(self.cfg, "camera", None),
            "id",
            None,
        )
        if configured:
            return str(configured)
        index = self.camera_index
        return f"camera_{index}" if index is not None else f"camera_{self.instance_id}"

    @property
    def machine_ip(self) -> str | None:
        return self._machine_ip_cache

    def _resolve_machine_ip(self) -> str | None:
        """
        Obtém o IP local sem depender da internet.

        O socket UDP não envia tráfego; ele é usado apenas para descobrir qual
        interface de rede o sistema operacional escolheria.
        """
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.2)
            sock.connect(("10.255.255.255", 1))
            value = sock.getsockname()[0]
            return str(value) if value else None
        except Exception:
            try:
                value = socket.gethostbyname(socket.gethostname())
                if value and value != "127.0.0.1":
                    return str(value)
            except Exception:
                pass
            return None
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    def _api_root(self) -> str:
        base = str(self.cfg.api.base_url or "").strip()
        marker = "/api/"

        if marker in base:
            return base.split(marker, 1)[0].rstrip("/") + "/api"

        if base.endswith("/api"):
            return base.rstrip("/")

        return base.rstrip("/")

    def _timeout(self) -> tuple[float, float]:
        """Timeout agressivo para não disputar tempo com câmera/inspeção."""
        try:
            configured = float(self.cfg.api.timeout_sec)
        except Exception:
            configured = 0.08

        value = max(0.03, min(0.12, configured))
        return value, value

    def _inspection_send_timeout(self) -> tuple[float, float]:
        """Timeout do POST da inspeção, executado em worker de background.

        O valor antigo de até 120 ms era curto demais: o MySQL podia concluir o
        INSERT e a resposta chegar depois do timeout, fazendo o mesmo item entrar
        na fila offline e ser reenviado ~60 s depois. Mantemos o heartbeat curto,
        mas damos margem local suficiente ao POST sem bloquear câmera/produção.
        """
        try:
            configured = float(self.cfg.api.timeout_sec)
        except Exception:
            configured = 0.08

        read_timeout = max(0.75, min(2.0, configured * 10.0))
        connect_timeout = max(0.25, min(0.75, read_timeout / 2.0))
        return connect_timeout, read_timeout


    def _cooldown_seconds(self, failure_count: int) -> float:
        if failure_count <= 1:
            return 60.0
        if failure_count <= 3:
            return 120.0
        return 300.0

    def _compact_error(self, exc: Exception | str) -> str:
        text = str(exc or "").strip()
        if not text:
            return "erro desconhecido"

        offline_markers = (
            "Failed to establish a new connection",
            "Connection refused",
            "WinError 10061",
            "Name or service not known",
        )
        if any(marker in text for marker in offline_markers):
            return "API offline/conexão recusada"

        if "Read timed out" in text or "timed out" in text:
            return "timeout ao chamar API"

        return text[:240]

    def _log_api_offline(
        self,
        area: str,
        msg: str,
        failure_count: int,
        cooldown: float,
    ) -> None:
        if logger is None:
            return

        now = time.time()
        if (
            failure_count in (1, 2, 3)
            or (now - self._last_offline_log_ts) > 60.0
        ):
            logger.warning(
                area,
                (
                    f"API indisponível: {msg}. "
                    f"Nova tentativa em {cooldown:.0f}s"
                ),
            )
            self._last_offline_log_ts = now

    def _mark_send_success(self) -> None:
        was_offline = self._failure_count > 0
        self._failure_count = 0
        self._offline_until_ts = 0.0
        self._last_error_message = ""
        self._log_recovery_if_needed("API", was_offline)

    def _mark_heartbeat_success(self) -> None:
        was_offline = self._heartbeat_failure_count > 0
        self._heartbeat_failure_count = 0
        self._heartbeat_offline_until_ts = 0.0
        self._log_recovery_if_needed("HEARTBEAT", was_offline)

    def _log_recovery_if_needed(
        self,
        area: str,
        was_offline: bool,
    ) -> None:
        if not was_offline or logger is None:
            return

        now = time.time()
        if (now - self._last_success_log_ts) > 5.0:
            logger.ok(area, "API voltou a responder")
            self._last_success_log_ts = now

    def is_send_in_cooldown(self) -> bool:
        return time.time() < float(self._offline_until_ts or 0.0)

    def is_heartbeat_in_cooldown(self) -> bool:
        return time.time() < float(
            self._heartbeat_offline_until_ts or 0.0
        )

    def offline_status(self) -> dict[str, Any]:
        now = time.time()
        return {
            "send_cooldown": max(
                0.0,
                float(self._offline_until_ts or 0.0) - now,
            ),
            "heartbeat_cooldown": max(
                0.0,
                float(self._heartbeat_offline_until_ts or 0.0) - now,
            ),
            "failure_count": int(self._failure_count),
            "heartbeat_failure_count": int(
                self._heartbeat_failure_count
            ),
            "last_error": self._last_error_message,
        }

    def send_heartbeat(
        self,
        status: str = "online",
        active_model: str | None = None,
        available_models: list[str] | None = None,
        *,
        camera_status: str | None = None,
        camera_fps: float | None = None,
        last_frame_at: datetime | str | None = None,
        reconnect_count: int = 0,
        camera_index: int | None = None,
        camera_id: str | None = None,
        camera_backend: str | None = None,
        camera_frame_age_sec: float | None = None,
        camera_capture_fps: float | None = None,
        camera_preview_fps: float | None = None,
        camera_buffer_len: int | None = None,
        camera_dropped_frames: int | None = None,
        camera_read_failure_count: int | None = None,
        camera_consecutive_failures: int | None = None,
        camera_last_read_elapsed_ms: float | None = None,
        camera_average_read_elapsed_ms: float | None = None,
        camera_recovery_attempts: int | None = None,
        camera_recovery_failure_count: int | None = None,
        camera_last_recovery_ts: float | None = None,
        camera_last_open_error: str | None = None,
        camera_status_reason: str | None = None,
        last_inspection_at: datetime | str | None = None,
        operator_id: str | None = None,
        operator_name: str | None = None,
        started_at: datetime | str | None = None,
    ) -> tuple[bool, str]:
        """
        Publica o estado operacional completo da linha.

        Os três primeiros argumentos permanecem posicionais para manter
        compatibilidade com o heartbeat_service atual.
        """
        if not self.cfg.api.enabled:
            return True, "API desabilitada"

        now = time.time()
        if now < self._heartbeat_offline_until_ts:
            remaining = max(
                1,
                int(self._heartbeat_offline_until_ts - now),
            )
            return (
                False,
                f"API heartbeat em cooldown ({remaining}s)",
            )

        url = self._api_root().rstrip("/") + "/runtime/heartbeat"

        body = {
            "instance_id": self.instance_id,
            "name": self.instance_name,
            "line_name": self.instance_name,
            "line_number": self.line_number,
            "side": self.side,
            "status": str(status or "online").strip().upper(),
            "active_model": active_model or "",
            "modelo_ativo": active_model or "",
            "selected_model": active_model or "",
            "available_models": available_models or [],
            "modelos_disponiveis": available_models or [],
            "camera_status": (
                str(camera_status).strip().upper()
                if camera_status
                else None
            ),
            "camera_id": camera_id or self.camera_id,
            "camera_index": (
                int(camera_index)
                if camera_index is not None
                else self.camera_index
            ),
            "camera_fps": (
                float(camera_fps)
                if camera_fps is not None
                else None
            ),
            "last_frame_at": self._datetime_to_iso(last_frame_at),
            "reconnect_count": max(0, int(reconnect_count or 0)),
            "camera_backend": (
                str(camera_backend).strip()
                if camera_backend
                else None
            ),
            "camera_frame_age_sec": (
                max(0.0, float(camera_frame_age_sec))
                if camera_frame_age_sec is not None
                else None
            ),
            "camera_capture_fps": (
                max(0.0, float(camera_capture_fps))
                if camera_capture_fps is not None
                else None
            ),
            "camera_preview_fps": (
                max(0.0, float(camera_preview_fps))
                if camera_preview_fps is not None
                else None
            ),
            "camera_buffer_len": (
                max(0, int(camera_buffer_len))
                if camera_buffer_len is not None
                else None
            ),
            "camera_dropped_frames": (
                max(0, int(camera_dropped_frames))
                if camera_dropped_frames is not None
                else None
            ),
            "camera_read_failure_count": (
                max(0, int(camera_read_failure_count))
                if camera_read_failure_count is not None
                else None
            ),
            "camera_consecutive_failures": (
                max(0, int(camera_consecutive_failures))
                if camera_consecutive_failures is not None
                else None
            ),
            "camera_last_read_elapsed_ms": (
                max(0.0, float(camera_last_read_elapsed_ms))
                if camera_last_read_elapsed_ms is not None
                else None
            ),
            "camera_average_read_elapsed_ms": (
                max(0.0, float(camera_average_read_elapsed_ms))
                if camera_average_read_elapsed_ms is not None
                else None
            ),
            "camera_recovery_attempts": (
                max(0, int(camera_recovery_attempts))
                if camera_recovery_attempts is not None
                else None
            ),
            "camera_recovery_failure_count": (
                max(0, int(camera_recovery_failure_count))
                if camera_recovery_failure_count is not None
                else None
            ),
            "camera_last_recovery_ts": (
                float(camera_last_recovery_ts)
                if camera_last_recovery_ts is not None
                else None
            ),
            "camera_last_open_error": (
                str(camera_last_open_error)[:1000]
                if camera_last_open_error
                else None
            ),
            "camera_status_reason": (
                str(camera_status_reason)[:1000]
                if camera_status_reason
                else None
            ),
            "last_inspection_at": self._datetime_to_iso(
                last_inspection_at
            ),
            "operator_id": operator_id,
            "operator_name": operator_name,
            "machine_ip": self.machine_ip,
            "started_at": self._datetime_to_iso(started_at),
        }

        try:
            response = self._session.post(
                url,
                json=body,
                timeout=self._timeout(),
            )
            response.raise_for_status()
            self._mark_heartbeat_success()
            return True, "Heartbeat enviado"
        except Exception as exc:
            msg = self._compact_error(exc)
            self._heartbeat_failure_count += 1
            cooldown = self._cooldown_seconds(
                self._heartbeat_failure_count
            )
            self._heartbeat_offline_until_ts = (
                time.time() + cooldown
            )
            self._log_api_offline(
                "HEARTBEAT",
                msg,
                self._heartbeat_failure_count,
                cooldown,
            )
            return False, msg

    def send(self, payload: InspectionPayload) -> tuple[bool, str]:
        """Envia uma inspeção sem bloquear a produção em caso de falha."""
        if not self.cfg.api.enabled:
            return True, "API desabilitada"

        now = time.time()
        if now < self._offline_until_ts:
            remaining = max(
                1,
                int(self._offline_until_ts - now),
            )
            return (
                False,
                (
                    f"API offline em cooldown ({remaining}s). "
                    "Resultado mantido localmente."
                ),
            )

        resultado = str(payload.resultado or "").strip().upper()
        capilar_result = str(
            payload.capilar_result or resultado
        ).strip().upper()

        failure_category = (
            payload.failure_category
            or self._derive_failure_category(
                resultado,
                payload.motivos,
            )
        )
        failure_reason = (
            payload.failure_reason
            or self._derive_failure_reason(
                resultado,
                payload.motivos,
            )
        )

        body: dict[str, Any] = {
            "item_id": str(payload.item_id),
            "track_id": payload.track_id,
            "timestamp_fim": datetime.now().isoformat(),
            "turno": str(payload.turno),
            "resultado": resultado,
            "capilar_result": capilar_result,
            "flow_result": payload.flow_result,
            "confidence": float(payload.confidence),
            "inspection_duration_ms": (
                float(payload.inspection_duration_ms)
                if payload.inspection_duration_ms is not None
                else None
            ),
            "motivos": list(payload.motivos or []),
            "failure_category": failure_category,
            "failure_reason": failure_reason,
            "model_name": payload.model_name,
            "model_version": (
                payload.model_version
                or "feature_alignment_v1"
            ),
            "evidence_path": payload.evidence_path,
            "source_mode": self.cfg.api.source_mode,
            "instance_id": (
                payload.instance_id or self.instance_id
            ),
            "line_number": (
                payload.line_number
                if payload.line_number is not None
                else self.line_number
            ),
            "line_name": (
                payload.line_name or self.instance_name
            ),
            "side": payload.side or self.side,
            "camera_id": payload.camera_id or self.camera_id,
            "camera_index": (
                payload.camera_index
                if payload.camera_index is not None
                else self.camera_index
            ),
            "operator_id": payload.operator_id,
            "operator_name": payload.operator_name,
            "machine_ip": (
                payload.machine_ip or self.machine_ip
            ),
        }

        try:
            response = self._session.post(
                self.cfg.api.base_url,
                json=body,
                timeout=self._inspection_send_timeout(),
            )
            response.raise_for_status()
            self._mark_send_success()

            if logger is not None:
                logger.debug(
                    "API",
                    (
                        f"Resultado enviado: {payload.item_id} | "
                        f"{resultado} | modelo={payload.model_name or '-'}"
                    ),
                )

            return True, "Enviado"
        except Exception as exc:
            msg = self._compact_error(exc)
            self._failure_count += 1
            cooldown = self._cooldown_seconds(
                self._failure_count
            )
            self._offline_until_ts = time.time() + cooldown
            self._last_error_message = msg
            self._log_api_offline(
                "API",
                msg,
                self._failure_count,
                cooldown,
            )
            return (
                False,
                f"{msg}. Resultado mantido localmente.",
            )

    @staticmethod
    def _datetime_to_iso(
        value: datetime | str | None,
    ) -> str | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.isoformat()
        text = str(value).strip()
        return text or None

    @staticmethod
    def _derive_failure_category(
        resultado: str,
        motivos: list[str] | None,
    ) -> str | None:
        if resultado != "REPROVADO":
            return None

        reason_text = " ".join(
            str(item or "").lower()
            for item in (motivos or [])
        )

        categories = (
            (("camera", "frame", "captura"), "CAMERA"),
            (("range_modelo", "confiança", "confidence"), "CONFIANCA"),
            (("ponta", "corte", "comprimento"), "DIMENSIONAL"),
            (("area", "perimetro", "largura", "altura"), "DIMENSIONAL"),
            (("iou", "forma", "contorno", "silhueta"), "FORMA"),
            (("alinhamento", "alignment"), "ALINHAMENTO"),
            (("modelo", "referência", "referencia"), "MODELO"),
        )

        for markers, category in categories:
            if any(marker in reason_text for marker in markers):
                return category

        return "NAO_CLASSIFICADO"

    @staticmethod
    def _derive_failure_reason(
        resultado: str,
        motivos: list[str] | None,
    ) -> str | None:
        if resultado != "REPROVADO":
            return None

        ignored_prefixes = (
            "tempo_teste_ms:",
            "item_id:",
            "fast_cached",
            "fast_mode",
            "flip_h",
        )

        for item in motivos or []:
            text = str(item or "").strip()
            if not text:
                continue
            if text.startswith(ignored_prefixes):
                continue
            return text[:500]

        return "Reprovação visual sem motivo principal classificado."

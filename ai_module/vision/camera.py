from __future__ import annotations

from dataclasses import dataclass
import cv2
import json
import re
import threading
import time
from .config import Config
from .storage import ensure_dir

try:
    from utils.logger import logger
except Exception:
    logger = None


@dataclass
class CameraInfo:
    index: int
    label: str


class CameraManager:
    """Gerenciador industrial da câmera.

    Atualização 019.0:
    - abertura e troca atômica do VideoCapture;
    - somente uma abertura/recovery por vez;
    - prioridade para o último backend que funcionou;
    - fallback controlado DSHOW -> MSMF -> AUTO;
    - validação real de frames;
    - recovery com backoff;
    - leitura thread-safe;
    - persistência separada por linha/instância;
    - FPS real medido por janela deslizante;
    - contagem de falhas de leitura e reconexões;
    - estado operacional ONLINE/OFFLINE/SEM_FRAME/INSTAVEL/RECONECTANDO;
    - telemetria pronta para heartbeat e dashboard.
    """

    BACKOFF_SECONDS = (0.0, 3.0, 5.0, 10.0, 20.0, 30.0)

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.cap = None
        self.current_index: int | None = None

        self.last_backend_name = ""
        self.last_backend_value = None
        self.last_open_error = ""
        self.last_read_elapsed_ms = 0.0
        self.last_valid_frame_ts = 0.0
        self.last_recovery_ts = 0.0
        self.recovery_attempts = 0

        # Telemetria industrial da câmera.
        self.camera_started_ts = 0.0
        self.last_frame_at = None
        self.current_fps = 0.0
        self.measured_fps = 0.0
        self.last_fps = 0.0
        self.read_count = 0
        self.valid_frame_count = 0
        self.read_failure_count = 0
        self.consecutive_read_failures = 0
        self.reconnect_count = 0
        self.recovery_failure_count = 0
        self.is_reconnecting = False
        self.reconnecting = False
        self.camera_status = "OFFLINE"
        self.camera_state = "OFFLINE"
        self.last_status_change_ts = time.time()
        self.last_status_reason = "camera_inicializada"
        self._fps_window_started_ts = time.perf_counter()
        self._fps_window_frames = 0
        self._read_elapsed_ema_ms = 0.0
        self._telemetry_lock = threading.RLock()

        # Garante que open/recover/release nunca ocorram simultaneamente.
        self._capture_lock = threading.RLock()
        self._open_lock = threading.Lock()
        self._recovery_lock = threading.Lock()

        # Cada linha/instância possui sua própria câmera salva.
        base_file = cfg.root_dir / cfg.runtime.selected_camera_file
        instance_id = str(
            getattr(getattr(cfg, "instance", None), "id", "") or "default"
        )
        safe_instance_id = (
            re.sub(r"[^a-zA-Z0-9_-]+", "_", instance_id).strip("_")
            or "default"
        )
        self.selected_file = base_file.with_name(
            f"{base_file.stem}_{safe_instance_id}{base_file.suffix}"
        )

        saved = self._load_selected_data()
        self.last_backend_name = str(saved.get("backend", "") or "").upper()

    def _set_camera_status(self, status: str, reason: str = "") -> None:
        """Atualiza o estado operacional sem gerar logs repetidos."""
        normalized = str(status or "OFFLINE").strip().upper()
        if normalized not in {
            "ONLINE",
            "OFFLINE",
            "SEM_FRAME",
            "INSTAVEL",
            "RECONECTANDO",
        }:
            normalized = "OFFLINE"

        now = time.time()
        with self._telemetry_lock:
            changed = normalized != self.camera_status
            self.camera_status = normalized
            self.camera_state = normalized
            if changed:
                self.last_status_change_ts = now
            if reason:
                self.last_status_reason = str(reason)[:240]

        if changed:
            level = (
                "ok"
                if normalized == "ONLINE"
                else "warning"
                if normalized in {"INSTAVEL", "RECONECTANDO", "SEM_FRAME"}
                else "error"
            )
            self._camera_log(
                level,
                f"Status da câmera: {normalized}"
                + (f" | motivo={reason}" if reason else ""),
            )

    def _register_valid_frame(self, elapsed_ms: float) -> None:
        """Registra frame válido e calcula FPS real por janela."""
        now_ts = time.time()
        now_perf = time.perf_counter()

        with self._telemetry_lock:
            self.read_count += 1
            self.valid_frame_count += 1
            self.consecutive_read_failures = 0
            self.last_valid_frame_ts = now_ts
            self.last_frame_at = now_ts

            elapsed = max(0.0, float(elapsed_ms or 0.0))
            if self._read_elapsed_ema_ms <= 0.0:
                self._read_elapsed_ema_ms = elapsed
            else:
                self._read_elapsed_ema_ms = (
                    self._read_elapsed_ema_ms * 0.85
                    + elapsed * 0.15
                )

            self._fps_window_frames += 1
            window_elapsed = now_perf - self._fps_window_started_ts
            if window_elapsed >= 1.0:
                fps = self._fps_window_frames / max(window_elapsed, 0.001)
                self.current_fps = float(fps)
                self.measured_fps = float(fps)
                self.last_fps = float(fps)
                self._fps_window_started_ts = now_perf
                self._fps_window_frames = 0

        self._set_camera_status("ONLINE", "frame_valido")

    def _register_read_failure(self, reason: str = "") -> None:
        """Registra falha de leitura e muda o estado conforme severidade."""
        with self._telemetry_lock:
            self.read_count += 1
            self.read_failure_count += 1
            self.consecutive_read_failures += 1
            failures = self.consecutive_read_failures

        if self.is_reconnecting:
            status = "RECONECTANDO"
        elif failures >= 8:
            status = "SEM_FRAME"
        elif failures >= 3:
            status = "INSTAVEL"
        else:
            status = self.camera_status if self.camera_status == "ONLINE" else "INSTAVEL"

        self._set_camera_status(status, reason or "falha_de_leitura")

    def _frame_age_seconds(self):
        with self._telemetry_lock:
            ts = float(self.last_valid_frame_ts or 0.0)
        return (time.time() - ts) if ts else None

    def _derive_camera_status(self) -> str:
        """Deriva o estado atual usando abertura, idade do frame e falhas."""
        if self.is_reconnecting:
            return "RECONECTANDO"

        if not self.is_opened():
            return "OFFLINE"

        age = self._frame_age_seconds()
        with self._telemetry_lock:
            failures = int(self.consecutive_read_failures or 0)

        if age is None:
            return "SEM_FRAME"
        if age > 3.0 or failures >= 8:
            return "SEM_FRAME"
        if age > 1.2 or failures >= 3:
            return "INSTAVEL"
        return "ONLINE"

    def _camera_log(self, level: str, message: str) -> None:
        try:
            if logger is None:
                print(f"[VISION.CAMERA][{level.upper()}] {message}")
                return

            level = str(level or "info").lower()
            if level in ("ok", "success"):
                logger.ok("VISION.CAMERA", message)
            elif level in ("warn", "warning"):
                logger.warning("VISION.CAMERA", message)
            elif level in ("error", "erro"):
                logger.error("VISION.CAMERA", message)
            elif level == "debug":
                logger.debug("VISION.CAMERA", message)
            else:
                logger.info("VISION.CAMERA", message)
        except Exception:
            pass

    def _is_valid_frame(self, frame) -> bool:
        try:
            if frame is None or getattr(frame, "size", 0) == 0:
                return False

            gray = (
                cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                if getattr(frame, "ndim", 0) == 3
                else frame
            )
            mean = float(gray.mean())
            std = float(gray.std())

            # Descarta imagem completamente preta ou sem informação visual.
            return not (mean < 6.0 and std < 4.0)
        except Exception:
            return False

    def _load_selected_data(self) -> dict:
        if not self.selected_file.exists():
            return {}

        try:
            data = json.loads(self.selected_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _backend_catalog(self) -> list[tuple[int, str]]:
        result: list[tuple[int, str]] = []

        try:
            result.append((cv2.CAP_DSHOW, "DSHOW"))
        except Exception:
            pass

        try:
            result.append((cv2.CAP_MSMF, "MSMF"))
        except Exception:
            pass

        result.append((cv2.CAP_ANY, "AUTO"))
        return result

    def _ordered_backends(self) -> list[tuple[int, str]]:
        """Coloca primeiro o backend que funcionou por último."""
        backends = self._backend_catalog()
        preferred = str(self.last_backend_name or "").upper()

        if not preferred:
            return backends

        preferred_items = [item for item in backends if item[1] == preferred]
        remaining = [item for item in backends if item[1] != preferred]
        return preferred_items + remaining

    def _configure_capture(self, cap) -> None:
        """Aplica propriedades sem considerar falha de set como erro fatal."""
        settings = (
            (cv2.CAP_PROP_FRAME_WIDTH, self.cfg.camera.width),
            (cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.camera.height),
            (cv2.CAP_PROP_FPS, self.cfg.camera.fps),
            (cv2.CAP_PROP_BUFFERSIZE, 1),
        )

        for prop, value in settings:
            try:
                cap.set(prop, value)
            except Exception:
                pass

    def _validate_capture(
        self,
        cap,
        *,
        max_reads: int = 18,
        valid_required: int = 2,
    ):
        """Valida a câmera e devolve o frame mais recente válido."""
        valid_count = 0
        last_valid_frame = None

        for _ in range(max(1, int(max_reads))):
            started = time.perf_counter()
            ok, frame = cap.read()
            elapsed_ms = (time.perf_counter() - started) * 1000.0

            if elapsed_ms >= 1000.0:
                self._camera_log(
                    "warning",
                    f"Validação cap.read demorou {elapsed_ms:.0f} ms",
                )

            if ok and self._is_valid_frame(frame):
                valid_count += 1
                last_valid_frame = frame
                if valid_count >= max(1, int(valid_required)):
                    return last_valid_frame
            else:
                valid_count = 0

            time.sleep(0.03)

        return None

    def _create_validated_capture(self, index: int):
        """Cria uma captura nova sem alterar a captura que já está ativa."""
        last_error = ""

        for backend, backend_name in self._ordered_backends():
            cap = None
            try:
                self._camera_log(
                    "info",
                    f"Tentando câmera {index} backend={backend_name}",
                )

                cap = cv2.VideoCapture(index, backend)
                if cap is None:
                    last_error = f"cap=None em {backend_name}"
                    continue

                self._configure_capture(cap)

                if not cap.isOpened():
                    last_error = f"{backend_name} não abriu"
                    self._camera_log(
                        "warning",
                        f"Câmera {index}: {last_error}",
                    )
                    continue

                first_frame = self._validate_capture(cap)
                if first_frame is None:
                    last_error = (
                        f"{backend_name} abriu, mas não entregou frame válido"
                    )
                    self._camera_log(
                        "warning",
                        f"Câmera {index}: {last_error}",
                    )
                    continue

                self.last_backend_name = backend_name
                self.last_backend_value = backend
                self.last_open_error = ""

                self._camera_log(
                    "ok",
                    f"Câmera {index} validada backend={backend_name}",
                )
                return cap, first_frame

            except Exception as exc:
                last_error = f"{backend_name}: {exc}"
                self._camera_log(
                    "warning",
                    f"Erro abrindo câmera {index} backend={backend_name}: {exc}",
                )
            finally:
                if cap is not None:
                    keep = False
                    try:
                        keep = bool(
                            cap.isOpened()
                            and self.last_backend_name == backend_name
                            and not last_error
                        )
                    except Exception:
                        keep = False

                    if not keep:
                        try:
                            cap.release()
                        except Exception:
                            pass

        self.last_open_error = last_error or "nenhum backend disponível"
        raise RuntimeError(
            f"Não foi possível abrir a câmera {index}: {self.last_open_error}"
        )

    def scan_cameras(self) -> list[CameraInfo]:
        cameras: list[CameraInfo] = []
        self._camera_log("info", "Escaneando câmeras disponíveis")

        for idx in range(self.cfg.camera.scan_max_index + 1):
            cap = None
            try:
                # Scan rápido: evita usar a rotina completa de recovery.
                backend = (
                    cv2.CAP_DSHOW
                    if hasattr(cv2, "CAP_DSHOW")
                    else cv2.CAP_ANY
                )
                cap = cv2.VideoCapture(idx, backend)

                if cap is None or not cap.isOpened():
                    if cap is not None:
                        cap.release()
                    cap = cv2.VideoCapture(idx, cv2.CAP_ANY)

                if cap is None or not cap.isOpened():
                    continue

                self._configure_capture(cap)
                frame = self._validate_capture(
                    cap,
                    max_reads=4,
                    valid_required=1,
                )

                if frame is not None:
                    cameras.append(CameraInfo(index=idx, label=f"Câmera {idx}"))
                    self._camera_log("ok", f"Câmera {idx} encontrada")

            except Exception as exc:
                self._camera_log(
                    "debug",
                    f"Probe câmera {idx} falhou: {exc}",
                )
            finally:
                try:
                    if cap is not None:
                        cap.release()
                except Exception:
                    pass

        self._camera_log(
            "info",
            f"Scan finalizado: {len(cameras)} câmera(s)",
        )
        return cameras

    def save_selected_index(self, index: int) -> None:
        ensure_dir(self.selected_file.parent)
        self.selected_file.write_text(
            json.dumps(
                {
                    "camera_index": int(index),
                    "instance_id": str(
                        getattr(
                            getattr(self.cfg, "instance", None),
                            "id",
                            "default",
                        )
                    ),
                    "backend": str(self.last_backend_name or ""),
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def load_selected_index(self) -> int:
        default_index = int(self.cfg.camera.index)
        data = self._load_selected_data()

        try:
            backend = str(data.get("backend", "") or "").upper()
            if backend:
                self.last_backend_name = backend
        except Exception:
            pass

        try:
            return int(data.get("camera_index", default_index))
        except Exception:
            return default_index

    def open(self, index: int | None = None):
        """Abre ou troca a câmera de forma atômica.

        A captura anterior só é liberada depois que a nova câmera entregar
        frames válidos. Isso evita deixar o sistema sem captura durante uma
        tentativa que falhou.
        """
        idx = self.load_selected_index() if index is None else int(index)

        if not self._open_lock.acquire(blocking=False):
            raise RuntimeError("abertura da câmera já está em andamento")

        try:
            self._camera_log("info", f"CameraManager.open({idx})")

            new_cap, first_frame = self._create_validated_capture(idx)

            with self._capture_lock:
                old_cap = self.cap
                self.cap = new_cap
                self.current_index = idx
                now_ts = time.time()
                self.last_valid_frame_ts = now_ts
                self.last_frame_at = now_ts
                if self.camera_started_ts <= 0.0:
                    self.camera_started_ts = now_ts
                self.consecutive_read_failures = 0
                self._fps_window_started_ts = time.perf_counter()
                self._fps_window_frames = 0

            if old_cap is not None and old_cap is not new_cap:
                try:
                    old_cap.release()
                except Exception:
                    pass

            self.save_selected_index(idx)
            self._set_camera_status(
                "ONLINE",
                f"camera_aberta_backend_{self.last_backend_name}",
            )
            self._register_valid_frame(0.0)
            self._camera_log(
                "ok",
                (
                    f"CameraManager câmera {idx} aberta "
                    f"backend={self.last_backend_name}"
                ),
            )
            return first_frame

        finally:
            self._open_lock.release()

    def recover(
        self,
        index: int | None = None,
        *,
        max_attempts: int = 5,
        stop_event=None,
        reason: str = "",
    ):
        """Recupera a câmera com backoff e apenas um recovery por vez.

        Retorna o primeiro frame válido após a recuperação.
        """
        if not self._recovery_lock.acquire(blocking=False):
            raise RuntimeError("recovery da câmera já está em andamento")

        try:
            self.is_reconnecting = True
            self.reconnecting = True
            self._set_camera_status(
                "RECONECTANDO",
                reason or "recovery_iniciado",
            )

            idx = (
                int(index)
                if index is not None
                else (
                    int(self.current_index)
                    if self.current_index is not None
                    else self.load_selected_index()
                )
            )

            max_attempts = max(1, min(int(max_attempts), 6))
            last_error = ""
            self.recovery_attempts = 0

            for attempt in range(1, max_attempts + 1):
                if stop_event is not None:
                    try:
                        if stop_event.is_set():
                            raise RuntimeError("recovery cancelado")
                    except AttributeError:
                        pass

                delay = self.BACKOFF_SECONDS[
                    min(attempt - 1, len(self.BACKOFF_SECONDS) - 1)
                ]

                if delay > 0:
                    self._camera_log(
                        "warning",
                        (
                            f"Recovery câmera {idx}: tentativa {attempt}/"
                            f"{max_attempts} em {delay:.0f}s"
                        ),
                    )
                    if stop_event is not None:
                        try:
                            if stop_event.wait(delay):
                                raise RuntimeError("recovery cancelado")
                        except AttributeError:
                            time.sleep(delay)
                    else:
                        time.sleep(delay)
                else:
                    self._camera_log(
                        "warning",
                        (
                            f"Recovery câmera {idx}: tentativa {attempt}/"
                            f"{max_attempts}"
                            + (f" | motivo={reason}" if reason else "")
                        ),
                    )

                self.recovery_attempts = attempt

                try:
                    frame = self.open(idx)
                    self.last_recovery_ts = time.time()
                    self.recovery_attempts = 0
                    self.reconnect_count += 1
                    self.is_reconnecting = False
                    self.reconnecting = False
                    self._set_camera_status(
                        "ONLINE",
                        "recovery_concluido",
                    )
                    self._camera_log(
                        "ok",
                        (
                            f"Recovery concluído câmera {idx} "
                            f"backend={self.last_backend_name}"
                        ),
                    )
                    return frame
                except Exception as exc:
                    last_error = str(exc)
                    self._camera_log(
                        "warning",
                        (
                            f"Recovery câmera {idx} falhou na tentativa "
                            f"{attempt}: {last_error}"
                        ),
                    )

            self.recovery_failure_count += 1
            self._set_camera_status(
                "OFFLINE",
                f"recovery_esgotado:{last_error}",
            )
            raise RuntimeError(
                f"Recovery da câmera {idx} esgotado: {last_error}"
            )

        finally:
            self.is_reconnecting = False
            self.reconnecting = False
            self._recovery_lock.release()

    def read_once(self):
        """Lê apenas uma vez, sem abrir ou recuperar automaticamente."""
        with self._capture_lock:
            cap = self.cap

        if cap is None:
            raise RuntimeError("câmera não aberta")

        started = time.perf_counter()
        ok, frame = cap.read()
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        self.last_read_elapsed_ms = elapsed_ms

        if elapsed_ms >= 750.0:
            self._camera_log(
                "warning",
                f"CameraManager cap.read demorou {elapsed_ms:.0f} ms",
            )

        if ok and self._is_valid_frame(frame):
            self._register_valid_frame(elapsed_ms)
            return frame

        reason = "frame_invalido_preto" if ok else "cap_read_false"
        self._register_read_failure(reason)
        raise RuntimeError("frame inválido/preto")

    def read(self):
        """Compatibilidade com módulos antigos.

        Faz poucas tentativas locais e, se necessário, um recovery controlado.
        A thread industrial nova deve preferir read_once() e chamar recover()
        explicitamente.
        """
        if self.cap is None:
            self.open()

        idx = (
            self.current_index
            if self.current_index is not None
            else self.load_selected_index()
        )

        last_error = ""
        for _ in range(3):
            try:
                return self.read_once()
            except Exception as exc:
                last_error = str(exc)
                time.sleep(0.03)

        self._camera_log(
            "warning",
            f"Falha lendo câmera {idx}; iniciando recovery ({last_error})",
        )
        return self.recover(
            idx,
            max_attempts=3,
            reason=last_error,
        )

    def is_opened(self) -> bool:
        with self._capture_lock:
            try:
                return bool(self.cap is not None and self.cap.isOpened())
            except Exception:
                return False

    def get_runtime_state(self) -> dict:
        """Retorna o contrato oficial de saúde da câmera para UI/heartbeat."""
        status = self._derive_camera_status()
        self._set_camera_status(
            status,
            self.last_status_reason,
        )

        with self._telemetry_lock:
            frame_age = self._frame_age_seconds()
            success_rate = (
                (self.valid_frame_count / self.read_count) * 100.0
                if self.read_count > 0
                else 0.0
            )

            return {
                "camera_status": status,
                "status": status,
                "camera_state": status,
                "camera_index": self.current_index,
                "camera_id": (
                    f"camera_{self.current_index}"
                    if self.current_index is not None
                    else None
                ),
                "backend": self.last_backend_name,
                "opened": self.is_opened(),
                "is_open": self.is_opened(),
                "is_opened": self.is_opened(),
                "connected": self.is_opened(),
                "is_connected": self.is_opened(),
                "is_reconnecting": bool(self.is_reconnecting),
                "reconnecting": bool(self.reconnecting),
                "camera_fps": float(self.current_fps),
                "current_fps": float(self.current_fps),
                "measured_fps": float(self.measured_fps),
                "last_fps": float(self.last_fps),
                "last_frame_at": self.last_frame_at,
                "last_frame_timestamp": self.last_frame_at,
                "last_valid_frame_age_sec": frame_age,
                "last_read_elapsed_ms": float(self.last_read_elapsed_ms),
                "average_read_elapsed_ms": float(self._read_elapsed_ema_ms),
                "read_count": int(self.read_count),
                "valid_frame_count": int(self.valid_frame_count),
                "read_failure_count": int(self.read_failure_count),
                "consecutive_read_failures": int(self.consecutive_read_failures),
                "read_success_rate_pct": float(success_rate),
                "reconnect_count": int(self.reconnect_count),
                "camera_reconnect_count": int(self.reconnect_count),
                "recovery_attempts": int(self.recovery_attempts),
                "recovery_failure_count": int(self.recovery_failure_count),
                "last_recovery_ts": float(self.last_recovery_ts),
                "last_open_error": self.last_open_error,
                "started_at": (
                    self.camera_started_ts
                    if self.camera_started_ts > 0
                    else None
                ),
                "last_status_change_ts": float(self.last_status_change_ts),
                "last_status_reason": self.last_status_reason,
            }

    @property
    def fps(self) -> float:
        return float(self.current_fps)

    @property
    def camera_fps(self) -> float:
        return float(self.current_fps)

    @property
    def reconnecting(self) -> bool:
        return bool(getattr(self, "_reconnecting", False))

    @reconnecting.setter
    def reconnecting(self, value: bool) -> None:
        self._reconnecting = bool(value)

    @property
    def last_frame_time(self):
        return self.last_frame_at

    @property
    def last_frame_timestamp(self):
        return self.last_frame_at

    @last_frame_timestamp.setter
    def last_frame_timestamp(self, value):
        self.last_frame_at = value

    def release(self) -> None:
        with self._capture_lock:
            cap = self.cap
            index = self.current_index
            self.cap = None

        self.current_fps = 0.0
        self.measured_fps = 0.0
        self.last_fps = 0.0
        self._set_camera_status(
            "OFFLINE",
            "camera_liberada",
        )

        if cap is not None:
            try:
                self._camera_log("info", f"Liberando câmera {index}")
                cap.release()
            except Exception as exc:
                self._camera_log(
                    "debug",
                    f"Erro liberando câmera: {exc}",
                )

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

try:
    from .logger import logger
except Exception:
    logger = None


@dataclass
class WatchdogState:
    name: str
    last_beat_ts: float = field(default_factory=time.monotonic)
    last_message: str = ""
    timeout_sec: float = 5.0
    triggered: bool = False


class Watchdog:
    """Watchdog genérico para detectar travamentos silenciosos.

    Ele não mata threads. Ele registra alerta e chama um callback opcional.
    Ideal para câmera, preview, inspeção, serial e heartbeat.
    """

    def __init__(
        self,
        name: str,
        timeout_sec: float = 5.0,
        interval_sec: float = 1.0,
        on_timeout: Callable[[WatchdogState], None] | None = None,
        area: str = "WATCHDOG",
    ):
        self.state = WatchdogState(name=name, timeout_sec=float(timeout_sec))
        self.interval_sec = float(interval_sec)
        self.on_timeout = on_timeout
        self.area = area
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name=f"Watchdog-{self.state.name}", daemon=True)
        self._thread.start()
        if logger is not None:
            logger.info(self.area, f"Watchdog iniciado: {self.state.name} timeout={self.state.timeout_sec:.1f}s")

    def stop(self, timeout: float = 1.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            try:
                self._thread.join(timeout=timeout)
            except Exception:
                pass
        if logger is not None:
            logger.info(self.area, f"Watchdog parado: {self.state.name}")

    def beat(self, message: str = "") -> None:
        with self._lock:
            self.state.last_beat_ts = time.monotonic()
            self.state.last_message = str(message or "")
            if self.state.triggered and logger is not None:
                logger.ok(self.area, f"{self.state.name} recuperado")
            self.state.triggered = False

    def seconds_since_beat(self) -> float:
        with self._lock:
            return time.monotonic() - self.state.last_beat_ts

    def _loop(self) -> None:
        while not self._stop_event.wait(self.interval_sec):
            callback_state: WatchdogState | None = None
            with self._lock:
                elapsed = time.monotonic() - self.state.last_beat_ts
                if elapsed >= self.state.timeout_sec and not self.state.triggered:
                    self.state.triggered = True
                    callback_state = WatchdogState(
                        name=self.state.name,
                        last_beat_ts=self.state.last_beat_ts,
                        last_message=self.state.last_message,
                        timeout_sec=self.state.timeout_sec,
                        triggered=True,
                    )

            if callback_state is not None:
                if logger is not None:
                    logger.warning(
                        self.area,
                        (
                            f"{callback_state.name} sem resposta há "
                            f"{time.monotonic() - callback_state.last_beat_ts:.1f}s | "
                            f"ultimo='{callback_state.last_message}'"
                        ),
                    )
                if self.on_timeout is not None:
                    try:
                        self.on_timeout(callback_state)
                    except Exception as exc:
                        if logger is not None:
                            logger.exception(self.area, f"Erro no callback do watchdog {callback_state.name}", exc)

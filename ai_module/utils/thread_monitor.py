from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Iterable

try:
    from .logger import logger
except Exception:
    logger = None


@dataclass
class ThreadSnapshot:
    name: str
    ident: int | None
    daemon: bool
    alive: bool


class ThreadMonitor:
    """Monitora threads vivas e ajuda a diagnosticar travamentos.

    Não altera comportamento do sistema. Apenas registra snapshots periódicos.
    """

    def __init__(self, interval_sec: float = 30.0, area: str = "THREAD"):
        self.interval_sec = float(interval_sec)
        self.area = area
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_names: set[str] = set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="ThreadMonitor", daemon=True)
        self._thread.start()
        if logger is not None:
            logger.info(self.area, "Monitor de threads iniciado")

    def stop(self, timeout: float = 1.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            try:
                self._thread.join(timeout=timeout)
            except Exception:
                pass
        if logger is not None:
            logger.info(self.area, "Monitor de threads parado")

    def snapshot(self) -> list[ThreadSnapshot]:
        result: list[ThreadSnapshot] = []
        for t in threading.enumerate():
            result.append(ThreadSnapshot(name=t.name, ident=t.ident, daemon=t.daemon, alive=t.is_alive()))
        return result

    def log_snapshot(self, only_changes: bool = True) -> None:
        if logger is None:
            return
        snap = self.snapshot()
        names = {s.name for s in snap}

        if only_changes and names == self._last_names:
            return

        self._last_names = names
        thread_list = ", ".join(f"{s.name}({'D' if s.daemon else 'N'})" for s in snap)
        logger.info(self.area, f"Threads ativas ({len(snap)}): {thread_list}")

    def _loop(self) -> None:
        while not self._stop_event.wait(self.interval_sec):
            try:
                self.log_snapshot(only_changes=True)
            except Exception as exc:
                if logger is not None:
                    logger.exception(self.area, "Erro ao registrar snapshot de threads", exc)

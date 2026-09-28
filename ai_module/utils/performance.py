from __future__ import annotations

import statistics
import threading
import time
from collections import defaultdict, deque
from contextlib import ContextDecorator
from dataclasses import dataclass
from typing import DefaultDict

try:
    from .logger import logger
except Exception:  # fallback para testes isolados
    logger = None


@dataclass
class PerformanceRecord:
    name: str
    elapsed_ms: float
    area: str = "PERF"


class PerformanceTimer(ContextDecorator):
    """Cronômetro simples para medir gargalos.

    Uso:
        with PerformanceTimer("segmentacao", area="VISION"):
            ...
    """

    def __init__(self, name: str, area: str = "PERF", warn_ms: float | None = None, enabled: bool = True):
        self.name = name
        self.area = area
        self.warn_ms = warn_ms
        self.enabled = enabled
        self.started = 0.0
        self.elapsed_ms = 0.0

    def __enter__(self):
        if self.enabled:
            self.started = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        if not self.enabled:
            return False

        self.elapsed_ms = (time.perf_counter() - self.started) * 1000.0

        if logger is not None:
            if self.warn_ms is not None and self.elapsed_ms >= self.warn_ms:
                logger.warning(self.area, f"{self.name} demorou {self.elapsed_ms:.1f} ms")
            else:
                logger.debug(self.area, f"{self.name}: {self.elapsed_ms:.1f} ms")

        PerformanceMonitor.global_monitor().add(self.name, self.elapsed_ms, area=self.area)
        return False


class PerformanceMonitor:
    _global: "PerformanceMonitor | None" = None
    _global_lock = threading.Lock()

    def __init__(self, max_samples: int = 300):
        self.max_samples = int(max_samples)
        self._lock = threading.Lock()
        self._samples: DefaultDict[str, deque[float]] = defaultdict(lambda: deque(maxlen=self.max_samples))

    @classmethod
    def global_monitor(cls) -> "PerformanceMonitor":
        with cls._global_lock:
            if cls._global is None:
                cls._global = PerformanceMonitor()
            return cls._global

    def add(self, name: str, elapsed_ms: float, area: str = "PERF") -> None:
        key = f"{area}.{name}"
        with self._lock:
            self._samples[key].append(float(elapsed_ms))

    def summary(self) -> dict[str, dict[str, float]]:
        with self._lock:
            data = {k: list(v) for k, v in self._samples.items()}

        out: dict[str, dict[str, float]] = {}
        for key, values in data.items():
            if not values:
                continue
            out[key] = {
                "count": float(len(values)),
                "last_ms": float(values[-1]),
                "avg_ms": float(sum(values) / len(values)),
                "min_ms": float(min(values)),
                "max_ms": float(max(values)),
                "p95_ms": float(_percentile(values, 95)),
            }
        return out

    def log_summary(self, area: str = "PERF") -> None:
        if logger is None:
            return
        summary = self.summary()
        if not summary:
            logger.info(area, "Sem dados de performance ainda")
            return
        for key, item in sorted(summary.items()):
            logger.info(
                area,
                (
                    f"{key} | count={int(item['count'])} "
                    f"last={item['last_ms']:.1f}ms avg={item['avg_ms']:.1f}ms "
                    f"p95={item['p95_ms']:.1f}ms max={item['max_ms']:.1f}ms"
                ),
            )


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    if len(values) == 1:
        return values[0]
    k = (len(values) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(values) - 1)
    if f == c:
        return values[f]
    return values[f] * (c - k) + values[c] * (k - f)

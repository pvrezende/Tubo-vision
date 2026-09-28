from __future__ import annotations

import atexit
import logging
import os
import queue
import sys
import threading
import time
import traceback
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Any
from contextlib import contextmanager


_LEVEL_OK = 25
logging.addLevelName(_LEVEL_OK, "OK")


class _SlowLogFilter(logging.Filter):
    """Mantém no slow.log apenas mensagens de desempenho/lentidão."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            area = str(getattr(record, "area", "") or "").upper()
            message = str(record.getMessage() or "").upper()
            return (
                area in {"PERFORMANCE", "SLOW", "UI", "CAMERA", "APP"}
                and (
                    "SLOW " in message
                    or "SLOW_" in message
                    or "SLOW STARTUP" in message
                    or "MAINTHREAD ATRASOU" in message
                    or "MAIN THREAD ATRASOU" in message
                )
            )
        except Exception:
            return False


class _TuboVisionFormatter(logging.Formatter):
    """Formato industrial: horário, nível, área e thread.

    Exemplo:
    [10:15:12.351][INFO ][CAMERA      ][CameraThread] Abrindo câmera 0
    """

    default_time_format = "%H:%M:%S"
    default_msec_format = "%s.%03d"

    def format(self, record: logging.LogRecord) -> str:
        area = getattr(record, "area", "SYSTEM")
        record.area = str(area or "SYSTEM")[:12].ljust(12)
        record.threadName = str(record.threadName or "MainThread")[:22]
        return super().format(record)


class TuboVisionLogger:
    def __init__(self) -> None:
        self._configured = False
        self._logger = logging.getLogger("TuboVision")
        self._queue: queue.Queue[logging.LogRecord] | None = None
        self._listener: QueueListener | None = None
        self.logs_dir: Path | None = None
        self.runtime_log: Path | None = None
        self.error_log: Path | None = None
        self.slow_log: Path | None = None

        # Atualização 018.3.4 — suporte central ao Slow Function Detector.
        self.slow_warning_ms = 250.0
        self.slow_error_ms = 1000.0
        self._slow_last_messages: dict[str, float] = {}
        self._slow_lock = threading.Lock()

    def configure(self, root_dir: str | os.PathLike[str] | None = None, level: int = logging.INFO) -> None:
        if self._configured:
            return

        if root_dir is None:
            root = Path.cwd()
        else:
            root = Path(root_dir)

        # Se receber a pasta ai_module, usa ai_module/logs.
        # Se receber a raiz do projeto, também funciona.
        logs_dir = root / "logs"
        try:
            if root.name.lower() != "ai_module" and (root / "ai_module").exists():
                logs_dir = root / "ai_module" / "logs"
        except Exception:
            pass

        logs_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir = logs_dir
        self.runtime_log = logs_dir / "runtime.log"
        self.error_log = logs_dir / "error.log"
        self.slow_log = logs_dir / "slow.log"

        self._logger.setLevel(logging.DEBUG)
        self._logger.propagate = False

        # Limpa handlers antigos para evitar log duplicado ao reiniciar em dev.
        for handler in list(self._logger.handlers):
            self._logger.removeHandler(handler)

        formatter = _TuboVisionFormatter(
            "[%(asctime)s][%(levelname)-5s][%(area)s][%(threadName)s] %(message)s"
        )

        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)

        runtime_handler = RotatingFileHandler(
            self.runtime_log,
            maxBytes=8 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        runtime_handler.setLevel(logging.DEBUG)
        runtime_handler.setFormatter(formatter)

        error_handler = RotatingFileHandler(
            self.error_log,
            maxBytes=8 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        error_handler.setLevel(logging.WARNING)
        error_handler.setFormatter(formatter)

        slow_handler = RotatingFileHandler(
            self.slow_log,
            maxBytes=8 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        slow_handler.setLevel(logging.INFO)
        slow_handler.setFormatter(formatter)
        slow_handler.addFilter(_SlowLogFilter())

        self._queue = queue.Queue(-1)
        queue_handler = QueueHandler(self._queue)
        queue_handler.setLevel(logging.DEBUG)
        self._logger.addHandler(queue_handler)

        self._listener = QueueListener(
            self._queue,
            console_handler,
            runtime_handler,
            error_handler,
            slow_handler,
            respect_handler_level=True,
        )
        self._listener.start()
        self._configured = True

        self.info("SYSTEM", "Logger industrial iniciado")
        self.info("SYSTEM", f"runtime.log: {self.runtime_log}")
        self.info("SYSTEM", f"error.log: {self.error_log}")
        self.info("SYSTEM", f"slow.log: {self.slow_log}")
        self.info("SYSTEM", "Slow Function Detector 018.3.4 ativo")

        atexit.register(self.shutdown)

    def shutdown(self) -> None:
        if self._listener is not None:
            try:
                self.info("SYSTEM", "Logger finalizando")
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    def _ensure_configured(self) -> None:
        if not self._configured:
            self.configure(Path.cwd())

    def _log(self, level: int, area: str, message: str, *args: Any, exc_info: Any = None) -> None:
        self._ensure_configured()
        self._logger.log(level, str(message), *args, extra={"area": area}, exc_info=exc_info)

    def debug(self, area: str, message: str, *args: Any) -> None:
        self._log(logging.DEBUG, area, message, *args)

    def info(self, area: str, message: str, *args: Any) -> None:
        self._log(logging.INFO, area, message, *args)

    def ok(self, area: str, message: str, *args: Any) -> None:
        self._log(_LEVEL_OK, area, message, *args)

    def warning(self, area: str, message: str, *args: Any) -> None:
        self._log(logging.WARNING, area, message, *args)

    # Alias curto.
    warn = warning

    def error(self, area: str, message: str, *args: Any) -> None:
        self._log(logging.ERROR, area, message, *args)

    def exception(self, area: str, message: str, exc: BaseException | None = None) -> None:
        if exc is None:
            self._log(logging.ERROR, area, message, exc_info=True)
        else:
            full_message = f"{message}: {exc}"
            self._log(logging.ERROR, area, full_message, exc_info=(type(exc), exc, exc.__traceback__))

    def critical(self, area: str, message: str, *args: Any) -> None:
        self._log(logging.CRITICAL, area, message, *args)

    def slow(
        self,
        area: str,
        function_name: str,
        elapsed_ms: float,
        *,
        piece_id: Any = None,
        stage: str = "",
        details: str = "",
        threshold_ms: float | None = None,
        cooldown_sec: float = 0.0,
        force: bool = False,
    ) -> bool:
        """Registra uma operação lenta com formato padronizado.

        Retorna True quando a mensagem foi registrada e False quando ficou
        abaixo do limite ou foi suprimida pelo cooldown.
        """
        try:
            elapsed_ms = float(elapsed_ms)
        except Exception:
            return False

        threshold = (
            float(threshold_ms)
            if threshold_ms is not None
            else float(self.slow_warning_ms)
        )
        if not force and elapsed_ms < threshold:
            return False

        message_key = (
            f"{area}|{function_name}|{piece_id}|{stage}|{details}"
        )

        if cooldown_sec and cooldown_sec > 0:
            now = time.monotonic()
            try:
                with self._slow_lock:
                    previous = float(
                        self._slow_last_messages.get(message_key, 0.0) or 0.0
                    )
                    if now - previous < float(cooldown_sec):
                        return False
                    self._slow_last_messages[message_key] = now
            except Exception:
                pass

        parts = [
            f"SLOW {function_name} -> {elapsed_ms:.1f} ms",
        ]
        if piece_id is not None:
            parts.append(f"ID={piece_id}")
        if stage:
            parts.append(f"etapa={stage}")
        if details:
            parts.append(str(details))
        parts.append(f"thread={threading.current_thread().name}")
        message = " | ".join(parts)

        try:
            if elapsed_ms >= float(self.slow_error_ms):
                self.error(area, message)
            elif elapsed_ms >= float(self.slow_warning_ms):
                self.warning(area, message)
            else:
                self.info(area, message)
            return True
        except Exception:
            return False


    @contextmanager
    def timed(
        self,
        area: str,
        function_name: str,
        *,
        piece_id: Any = None,
        stage: str = "",
        threshold_ms: float | None = None,
        details: str = "",
    ):
        """Context manager para medir blocos sem duplicar try/finally."""
        started = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self.slow(
                area,
                function_name,
                elapsed_ms,
                piece_id=piece_id,
                stage=stage,
                details=details,
                threshold_ms=threshold_ms,
            )


    def slow_summary(
        self,
        piece_id: Any,
        total_ms: float,
        stages: dict[str, float] | None = None,
        *,
        area: str = "PERFORMANCE",
    ) -> None:
        """Grava um resumo padronizado por peça."""
        try:
            stages = dict(stages or {})
            ordered = sorted(
                (
                    (str(name), float(value))
                    for name, value in stages.items()
                ),
                key=lambda item: item[1],
                reverse=True,
            )
            slowest_name, slowest_ms = ordered[0] if ordered else ("-", 0.0)
            details = " | ".join(
                f"{name}={value:.1f}ms"
                for name, value in ordered
            )
            self.slow(
                area,
                f"RESUMO ID {piece_id}",
                float(total_ms),
                piece_id=piece_id,
                stage=f"mais_lenta={slowest_name}:{slowest_ms:.1f}ms",
                details=details,
                threshold_ms=0.0,
                force=True,
            )
        except Exception:
            pass


    def install_global_exception_hooks(self) -> None:
        """Captura erro não tratado na thread principal e nas threads Python."""

        def excepthook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
            self._ensure_configured()
            self._logger.critical(
                "ERRO NAO TRATADO NA THREAD PRINCIPAL",
                extra={"area": "CRITICAL"},
                exc_info=(exc_type, exc, tb),
            )
            try:
                sys.__excepthook__(exc_type, exc, tb)
            except Exception:
                pass

        def thread_excepthook(args: threading.ExceptHookArgs) -> None:
            self._ensure_configured()
            thread_name = getattr(args.thread, "name", "Thread")
            self._logger.critical(
                f"ERRO NAO TRATADO NA THREAD {thread_name}",
                extra={"area": "THREAD"},
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )

        sys.excepthook = excepthook
        try:
            threading.excepthook = thread_excepthook
        except Exception:
            pass

        self.info("SYSTEM", "Hooks globais de exceção instalados")

    def format_exception(self, exc: BaseException) -> str:
        return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))


logger = TuboVisionLogger()


def configure_logger(root_dir: str | os.PathLike[str] | None = None, level: int = logging.INFO) -> TuboVisionLogger:
    logger.configure(root_dir=root_dir, level=level)
    logger.install_global_exception_hooks()
    return logger

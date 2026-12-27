"""Centralized logging with rotating log files and in-app log history."""

from __future__ import annotations

import logging
from collections import deque
from logging.handlers import RotatingFileHandler
from typing import Callable, Deque, List

from app.config import get_logs_dir


class InMemoryLogHandler(logging.Handler):
    def __init__(self, maxlen: int = 500) -> None:
        super().__init__()
        self.records: Deque[str] = deque(maxlen=maxlen)
        self.callbacks: List[Callable[[str], None]] = []

    def emit(self, record: logging.LogRecord) -> None:
        msg = self.format(record)
        self.records.append(msg)
        for cb in list(self.callbacks):
            try:
                cb(msg)
            except Exception:
                pass


_MEMORY_HANDLER: InMemoryLogHandler | None = None


def setup_logging(level: int = logging.INFO) -> InMemoryLogHandler:
    global _MEMORY_HANDLER
    if _MEMORY_HANDLER is not None:
        return _MEMORY_HANDLER

    log_file = get_logs_dir() / "batch_image_studio.log"
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(level)

    # Rotating file handler
    fh = RotatingFileHandler(str(log_file), maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)

    # In-memory handler for UI log panel
    mh = InMemoryLogHandler(maxlen=500)
    mh.setFormatter(fmt)
    root.addHandler(mh)
    _MEMORY_HANDLER = mh
    return mh


def get_memory_log_handler() -> InMemoryLogHandler:
    return setup_logging()

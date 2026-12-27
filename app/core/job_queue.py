"""Background Processing Queue Manager for non-blocking AI & image editing tasks."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, List, Optional

from PySide6.QtCore import QObject, QThread, Signal

from app.core.hardware import release_memory

logger = logging.getLogger(__name__)


@dataclass
class QueuedJob:
    job_id: str
    title: str
    category: str
    fn: Callable[[Callable[[int, str], None], threading.Event], Any]
    status: str = "queued"  # queued, running, completed, cancelled, failed
    progress: int = 0
    message: str = "Waiting in queue..."
    result: Any = None
    error: str = ""
    duration_seconds: float = 0.0
    created_at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))
    on_complete: Optional[Callable[[Any], None]] = None
    on_error: Optional[Callable[[str], None]] = None


class _QueueRunnerThread(QThread):
    job_started = Signal(str)
    job_progress = Signal(str, int, str)
    job_finished = Signal(str, object, float)
    job_failed = Signal(str, str, float)
    job_cancelled = Signal(str, float)

    def __init__(self, job: QueuedJob, parent=None) -> None:
        super().__init__(parent)
        self.job = job
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        t0 = time.perf_counter()
        self.job_started.emit(self.job.job_id)

        def _progress(pct: int, msg: str = "") -> None:
            self.job_progress.emit(self.job.job_id, max(0, min(100, int(pct))), msg)

        try:
            result = self.job.fn(_progress, self.cancel_event)
            elapsed = round(time.perf_counter() - t0, 2)
            if self.cancel_event.is_set():
                self.job_cancelled.emit(self.job.job_id, elapsed)
            else:
                self.job_finished.emit(self.job.job_id, result, elapsed)
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 2)
            logger.exception("Queued job '%s' failed", self.job.title)
            self.job_failed.emit(self.job.job_id, str(exc), elapsed)
        finally:
            release_memory()


class StudioJobQueue(QObject):
    """Sequential background job queue keeping the GUI responsive with live status & cancellation."""

    queue_updated = Signal()
    active_progress = Signal(str, int, str)  # title, percent, status_message

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._jobs: List[QueuedJob] = []
        self._active_thread: Optional[_QueueRunnerThread] = None
        self._active_job: Optional[QueuedJob] = None

    def list_jobs(self) -> List[QueuedJob]:
        return list(self._jobs)

    def is_busy(self) -> bool:
        return self._active_thread is not None and self._active_thread.isRunning()

    def submit(
        self,
        title: str,
        category: str,
        fn: Callable[[Callable[[int, str], None], threading.Event], Any],
        on_complete: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> str:
        job = QueuedJob(
            job_id=uuid.uuid4().hex[:10],
            title=title,
            category=category,
            fn=fn,
            on_complete=on_complete,
            on_error=on_error,
        )
        self._jobs.insert(0, job)
        # Keep recent 60 queue entries
        if len(self._jobs) > 60:
            self._jobs = self._jobs[:60]
        self.queue_updated.emit()
        self._pump_next()
        return job.job_id

    def cancel_active(self) -> None:
        if self._active_thread is not None and self._active_thread.isRunning():
            self._active_thread.cancel()
            if self._active_job:
                self._active_job.message = "Cancelling..."
            self.queue_updated.emit()

    def cancel_all(self) -> None:
        for job in self._jobs:
            if job.status == "queued":
                job.status = "cancelled"
                job.message = "Cancelled before start"
        self.cancel_active()
        self.queue_updated.emit()

    def clear_finished(self) -> None:
        self._jobs = [j for j in self._jobs if j.status in ("queued", "running")]
        self.queue_updated.emit()

    def _find_job(self, job_id: str) -> Optional[QueuedJob]:
        for j in self._jobs:
            if j.job_id == job_id:
                return j
        return None

    def _pump_next(self) -> None:
        if self.is_busy():
            return
        # Run oldest queued job first (FIFO)
        queued = [j for j in reversed(self._jobs) if j.status == "queued"]
        if not queued:
            return
        nxt = queued[0]
        self._active_job = nxt
        th = _QueueRunnerThread(nxt, parent=self)
        th.job_started.connect(self._on_started)
        th.job_progress.connect(self._on_progress)
        th.job_finished.connect(self._on_finished)
        th.job_failed.connect(self._on_failed)
        th.job_cancelled.connect(self._on_cancelled)
        self._active_thread = th
        th.start()

    def _on_started(self, job_id: str) -> None:
        job = self._find_job(job_id)
        if job:
            job.status = "running"
            job.progress = 5
            job.message = "Processing..."
            self.active_progress.emit(job.title, job.progress, job.message)
        self.queue_updated.emit()

    def _on_progress(self, job_id: str, pct: int, msg: str) -> None:
        job = self._find_job(job_id)
        if job:
            job.progress = pct
            if msg:
                job.message = msg
            self.active_progress.emit(job.title, pct, job.message)
        self.queue_updated.emit()

    def _on_finished(self, job_id: str, result: Any, elapsed: float) -> None:
        job = self._find_job(job_id)
        if job:
            job.status = "completed"
            job.progress = 100
            job.result = result
            job.duration_seconds = elapsed
            job.message = f"Completed in {elapsed:.1f}s"
            self.active_progress.emit(job.title, 100, job.message)
            if job.on_complete:
                try:
                    job.on_complete(result)
                except Exception:
                    logger.exception("Job completion callback failed")
        self._active_job = None
        self._active_thread = None
        self.queue_updated.emit()
        self._pump_next()

    def _on_failed(self, job_id: str, error: str, elapsed: float) -> None:
        job = self._find_job(job_id)
        if job:
            job.status = "failed"
            job.error = error
            job.duration_seconds = elapsed
            job.message = f"Failed: {error}"
            self.active_progress.emit(job.title, 0, job.message)
            if job.on_error:
                try:
                    job.on_error(error)
                except Exception:
                    pass
        self._active_job = None
        self._active_thread = None
        self.queue_updated.emit()
        self._pump_next()

    def _on_cancelled(self, job_id: str, elapsed: float) -> None:
        job = self._find_job(job_id)
        if job:
            job.status = "cancelled"
            job.duration_seconds = elapsed
            job.message = "Cancelled by user"
            self.active_progress.emit(job.title, 0, job.message)
        self._active_job = None
        self._active_thread = None
        self.queue_updated.emit()
        self._pump_next()

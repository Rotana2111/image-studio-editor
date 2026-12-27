"""Bottom Processing Queue & Activity Status Bar widget."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from app.core.job_queue import StudioJobQueue


class QueueDockWidget(QFrame):
    """Collapsible bottom processing queue panel showing active AI tasks, progress, and cancel control."""

    def __init__(self, job_queue: StudioJobQueue, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.queue = job_queue
        self._expanded = False
        self._build_ui()
        self.queue.queue_updated.connect(self._refresh)
        self.queue.active_progress.connect(self._on_progress)
        self._refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 6)
        root.setSpacing(6)

        bar = QHBoxLayout()
        bar.setSpacing(10)

        self.toggle_btn = QPushButton("▸  Processing Queue (0)")
        self.toggle_btn.setStyleSheet("background: transparent; border: none; font-weight: 600; color: #CBD5E1; padding: 2px 4px;")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(self._toggle_expand)
        bar.addWidget(self.toggle_btn)

        self.active_lbl = QLabel("Idle — Ready for AI & image tasks")
        self.active_lbl.setObjectName("MutedLabel")
        bar.addWidget(self.active_lbl, 1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedWidth(180)
        self.progress.setFixedHeight(14)
        self.progress.setVisible(False)
        bar.addWidget(self.progress)

        self.cancel_btn = QPushButton("Cancel Task")
        self.cancel_btn.setObjectName("DangerButton")
        self.cancel_btn.setFixedHeight(26)
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.queue.cancel_active)
        bar.addWidget(self.cancel_btn)

        self.clear_btn = QPushButton("Clear Done")
        self.clear_btn.setFixedHeight(26)
        self.clear_btn.setVisible(False)
        self.clear_btn.clicked.connect(self.queue.clear_finished)
        bar.addWidget(self.clear_btn)
        root.addLayout(bar)

        self.list_widget = QListWidget()
        self.list_widget.setMaximumHeight(110)
        self.list_widget.setVisible(False)
        root.addWidget(self.list_widget)

    def _toggle_expand(self) -> None:
        self._expanded = not self._expanded
        self.list_widget.setVisible(self._expanded)
        self.clear_btn.setVisible(self._expanded)
        self._refresh()

    def _on_progress(self, title: str, pct: int, msg: str) -> None:
        self.active_lbl.setText(f"{title}: {msg}")
        self.progress.setValue(pct)

    def _refresh(self) -> None:
        jobs = self.queue.list_jobs()
        active = [j for j in jobs if j.status in ("running", "queued")]
        arrow = "▾" if self._expanded else "▸"
        self.toggle_btn.setText(f"{arrow}  Processing Queue ({len(active)} active / {len(jobs)} total)")

        busy = self.queue.is_busy()
        self.progress.setVisible(busy)
        self.cancel_btn.setVisible(busy)
        if not busy and not jobs:
            self.active_lbl.setText("Idle — Ready for AI & image tasks")

        self.list_widget.clear()
        for j in jobs[:25]:
            icon = {"running": "⟳", "queued": "⏳", "completed": "✓", "failed": "✕", "cancelled": "⊘"}.get(j.status, "•")
            self.list_widget.addItem(f"{icon} [{j.created_at}] {j.title} ({j.category}) — {j.message}")

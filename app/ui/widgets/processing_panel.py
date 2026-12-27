"""Friendly Batch Processing control panel with clean progress, big primary action, and collapsible log."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from app.export.batch_runner import BatchSummary
from app.export.exporter import export_completed_as_zip


class ProcessingPanel(QFrame):
    """Clean, approachable batch action bar with Start/Pause/Resume/Cancel and collapsible log."""

    start_requested = Signal()
    pause_requested = Signal()
    resume_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, start_label: str = "Start Batch Processing", show_log: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._base_label = start_label
        self._last_summary: Optional[BatchSummary] = None
        self._build_ui(start_label, show_log)

    def _build_ui(self, start_label: str, show_log: bool) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        # Row 1: Primary action + Pause/Resume/Cancel + Post-export buttons
        btns = QHBoxLayout()
        btns.setSpacing(8)

        self.start_btn = QPushButton(f"▶  {start_label}")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.setMinimumHeight(40)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.start_requested.emit)
        btns.addWidget(self.start_btn)

        self.pause_btn = QPushButton("⏸ Pause")
        self.pause_btn.setMinimumHeight(38)
        self.pause_btn.setVisible(False)
        self.pause_btn.clicked.connect(self.pause_requested.emit)
        btns.addWidget(self.pause_btn)

        self.resume_btn = QPushButton("▶ Resume")
        self.resume_btn.setObjectName("SuccessButton")
        self.resume_btn.setMinimumHeight(38)
        self.resume_btn.setVisible(False)
        self.resume_btn.clicked.connect(self.resume_requested.emit)
        btns.addWidget(self.resume_btn)

        self.cancel_btn = QPushButton("✕ Stop")
        self.cancel_btn.setObjectName("DangerButton")
        self.cancel_btn.setMinimumHeight(38)
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        btns.addWidget(self.cancel_btn)

        btns.addStretch()

        self.open_out_btn = QPushButton("📂 Open Output")
        self.open_out_btn.setObjectName("SuccessButton")
        self.open_out_btn.setMinimumHeight(36)
        self.open_out_btn.setVisible(False)
        self.open_out_btn.clicked.connect(self._open_output_folder)
        btns.addWidget(self.open_out_btn)

        self.export_zip_btn = QPushButton("📦 Save ZIP")
        self.export_zip_btn.setMinimumHeight(36)
        self.export_zip_btn.setVisible(False)
        self.export_zip_btn.clicked.connect(self._export_zip)
        btns.addWidget(self.export_zip_btn)

        self.log_toggle_btn: Optional[QPushButton] = None
        if show_log:
            self.log_toggle_btn = QPushButton("Log ▸")
            self.log_toggle_btn.setCheckable(True)
            self.log_toggle_btn.setMinimumHeight(36)
            self.log_toggle_btn.toggled.connect(self._toggle_log)
            btns.addWidget(self.log_toggle_btn)

        layout.addLayout(btns)

        # Row 2: Progress bar + concise status
        prog_row = QHBoxLayout()
        self.status_lbl = QLabel("Ready")
        self.status_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
        prog_row.addWidget(self.status_lbl, 1)

        self.stats_lbl = QLabel("")
        self.stats_lbl.setStyleSheet("color: #CBD5E1; font-size: 12px; font-weight: 600;")
        prog_row.addWidget(self.stats_lbl)
        layout.addLayout(prog_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(16)
        self.progress_bar.setFormat("%p%")
        layout.addWidget(self.progress_bar)

        self.log_box: Optional[QPlainTextEdit] = None
        if show_log:
            self.log_box = QPlainTextEdit()
            self.log_box.setReadOnly(True)
            self.log_box.setMaximumHeight(95)
            self.log_box.setVisible(False)
            self.log_box.setPlaceholderText("Processing log...")
            layout.addWidget(self.log_box)

    def _toggle_log(self, checked: bool) -> None:
        if self.log_box is not None:
            self.log_box.setVisible(checked)
        if self.log_toggle_btn is not None:
            self.log_toggle_btn.setText("Log ▾" if checked else "Log ▸")

    def set_start_label(self, text: str) -> None:
        self.start_btn.setText(f"▶  {text}")

    def set_state(self, state: str) -> None:
        if state == "running":
            self.start_btn.setEnabled(False)
            self.pause_btn.setVisible(True)
            self.pause_btn.setEnabled(True)
            self.resume_btn.setVisible(False)
            self.cancel_btn.setVisible(True)
            self.cancel_btn.setEnabled(True)
            self.status_lbl.setText("Processing images...")
        elif state == "paused":
            self.start_btn.setEnabled(False)
            self.pause_btn.setVisible(False)
            self.resume_btn.setVisible(True)
            self.resume_btn.setEnabled(True)
            self.cancel_btn.setVisible(True)
            self.cancel_btn.setEnabled(True)
            self.status_lbl.setText("Paused — click Resume to continue")
        elif state == "cancelling":
            self.pause_btn.setEnabled(False)
            self.resume_btn.setEnabled(False)
            self.cancel_btn.setEnabled(False)
            self.status_lbl.setText("Stopping safely...")
        else:
            self.start_btn.setEnabled(True)
            self.pause_btn.setVisible(False)
            self.resume_btn.setVisible(False)
            self.cancel_btn.setVisible(False)

    def update_progress(self, done: int, total: int, succeeded: int, failed: int, current_file: str) -> None:
        pct = int(round((done / float(max(1, total))) * 100))
        self.progress_bar.setValue(pct)
        self.progress_bar.setFormat(f"{pct}% ({done}/{total})")
        fail_part = f"  •  {failed} failed" if failed else ""
        self.stats_lbl.setText(f"{succeeded} done{fail_part}")
        self.status_lbl.setText(f"Processing: {current_file}")

    def append_log(self, msg: str) -> None:
        if self.log_box is not None:
            self.log_box.appendPlainText(msg)

    def show_summary(self, summary: BatchSummary) -> None:
        self._last_summary = summary
        self.set_state("finished")
        pct = 100 if summary.total > 0 and not summary.cancelled else self.progress_bar.value()
        self.progress_bar.setValue(pct)
        if summary.cancelled:
            self.status_lbl.setText(f"Stopped after {summary.succeeded}/{summary.total} images ({summary.duration_seconds:.1f}s)")
        elif summary.failed == 0:
            self.status_lbl.setText(f"✓ Done! Processed {summary.succeeded} image(s) in {summary.duration_seconds:.1f}s")
        else:
            self.status_lbl.setText(
                f"Done with {summary.failed} issue(s) — {summary.succeeded}/{summary.total} saved in {summary.duration_seconds:.1f}s"
            )
        self.stats_lbl.setText(f"Saved {len(summary.output_paths)} file(s)")
        has_out = bool(summary.output_folder and Path(summary.output_folder).exists())
        self.open_out_btn.setVisible(has_out)
        self.open_out_btn.setEnabled(has_out)
        self.export_zip_btn.setVisible(bool(summary.output_paths))
        self.export_zip_btn.setEnabled(bool(summary.output_paths))

    def _open_output_folder(self) -> None:
        if self._last_summary and self._last_summary.output_folder:
            folder = Path(self._last_summary.output_folder)
            if folder.exists():
                os.startfile(str(folder))

    def _export_zip(self) -> None:
        if not self._last_summary or not self._last_summary.output_paths:
            return
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Save Completed Images as ZIP",
            str(Path(self._last_summary.output_folder) / "batch_export.zip"),
            "ZIP Archive (*.zip)",
        )
        if not dest:
            return
        try:
            out = export_completed_as_zip(self._last_summary.output_paths, dest)
            QMessageBox.information(
                self,
                "ZIP Saved",
                f"Saved {len(self._last_summary.output_paths)} image(s) to:\n{out}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "ZIP Export Failed", str(exc))

"""Unified History page: Generated/Edited Images Gallery + Batch Export History & Reports."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.scanner import load_image_safe
from app.export.exporter import export_completed_as_zip
from app.models.history import ExportRecord
from app.ui.app_state import AppState


class ExportHistoryPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._records: List[ExportRecord] = []
        self._gen_records: List[Dict[str, object]] = []
        self._build_ui()
        self.state.history_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("Studio History & Export Reports")
        t.setObjectName("PageTitle")
        s = QLabel("Browse all AI-generated/edited versions and batch export reports.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self.refresh)
        hdr.addWidget(ref_btn)
        root.addLayout(hdr)

        tabs = QTabWidget()

        # Tab 1: Generated & Edited Image History
        gen_tab = QWidget()
        gl = QVBoxLayout(gen_tab)
        gl.setContentsMargins(10, 10, 10, 10)
        gl.setSpacing(8)

        g_btns = QHBoxLayout()
        send_ed = QPushButton("Open in AI Editor →")
        send_ed.setObjectName("PrimaryButton")
        send_ed.clicked.connect(self._open_gen_in_editor)
        open_loc = QPushButton("Open Containing Folder")
        open_loc.clicked.connect(self._open_gen_folder)
        del_gen = QPushButton("Delete Record")
        del_gen.setObjectName("DangerButton")
        del_gen.clicked.connect(self._delete_gen_record)
        for b in (send_ed, open_loc, del_gen):
            g_btns.addWidget(b)
        g_btns.addStretch()
        gl.addLayout(g_btns)

        self.gen_table = QTableWidget(0, 6)
        self.gen_table.setHorizontalHeaderLabels(["Timestamp", "Tool / Kind", "Prompt / Label", "Seed", "Size", "File"])
        gh = self.gen_table.horizontalHeader()
        gh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for c in (0, 1, 3, 4, 5):
            gh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.gen_table.verticalHeader().setVisible(False)
        self.gen_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.gen_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        gl.addWidget(self.gen_table, 1)
        tabs.addTab(gen_tab, "✨  Generated & Edited Versions")

        # Tab 2: Batch Export History
        exp_tab = QWidget()
        el = QVBoxLayout(exp_tab)
        el.setContentsMargins(10, 10, 10, 10)
        el.setSpacing(8)

        e_btns = QHBoxLayout()
        open_btn = QPushButton("Open Output Folder")
        open_btn.setObjectName("PrimaryButton")
        open_btn.clicked.connect(self._open_selected_folder)
        report_btn = QPushButton("View Report")
        report_btn.clicked.connect(self._view_selected_report)
        zip_btn = QPushButton("Export Folder as ZIP")
        zip_btn.setObjectName("SuccessButton")
        zip_btn.clicked.connect(self._zip_selected_folder)
        del_btn = QPushButton("Delete Entry")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete_selected)
        for b in (open_btn, report_btn, zip_btn, del_btn):
            e_btns.addWidget(b)
        e_btns.addStretch()
        el.addLayout(e_btns)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            ["Timestamp", "Project", "Operation", "Format", "Total", "Succeeded", "Failed", "Duration", "Status"]
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (0, 2, 3, 4, 5, 6, 7, 8):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(lambda _idx: self._view_selected_report())
        el.addWidget(self.table, 1)

        self.path_lbl = QLabel("Select a row to inspect output folder & report path.")
        self.path_lbl.setObjectName("MutedLabel")
        self.table.currentCellChanged.connect(self._on_row_changed)
        el.addWidget(self.path_lbl)
        tabs.addTab(exp_tab, "📦  Batch Export History")

        root.addWidget(tabs, 1)

    def refresh(self) -> None:
        # Generation records
        self._gen_records = self.state.db.list_generation_history(limit=250)
        self.gen_table.setRowCount(len(self._gen_records))
        for r, rec in enumerate(self._gen_records):
            vals = [
                str(rec["created_at"]),
                str(rec["kind"]),
                str(rec["prompt"] or "—"),
                str(rec["seed"] or "—"),
                f"{rec['width']}×{rec['height']}" if rec["width"] else "—",
                Path(str(rec["output_path"])).name,
            ]
            for c, v in enumerate(vals):
                self.gen_table.setItem(r, c, QTableWidgetItem(v))

        # Batch export records
        self._records = self.state.db.list_export_history(limit=250)
        self.table.setRowCount(len(self._records))
        for r_idx, rec in enumerate(self._records):
            vals = [
                rec.created_at,
                rec.project_name,
                rec.operation_type,
                rec.output_format,
                str(rec.total_images),
                str(rec.succeeded),
                str(rec.failed),
                f"{rec.duration_seconds:.1f}s",
                rec.status.upper(),
            ]
            for c_idx, v in enumerate(vals):
                self.table.setItem(r_idx, c_idx, QTableWidgetItem(v))

    def _open_gen_in_editor(self) -> None:
        row = self.gen_table.currentRow()
        if 0 <= row < len(self._gen_records):
            p = Path(str(self._gen_records[row]["output_path"]))
            if p.exists():
                self.state.send_image_to_editor(load_image_safe(str(p)), p.name)
            else:
                QMessageBox.warning(self, "File Missing", f"File no longer exists:\n{p}")

    def _open_gen_folder(self) -> None:
        row = self.gen_table.currentRow()
        if 0 <= row < len(self._gen_records):
            p = Path(str(self._gen_records[row]["output_path"])).parent
            if p.exists():
                os.startfile(str(p))

    def _delete_gen_record(self) -> None:
        row = self.gen_table.currentRow()
        if 0 <= row < len(self._gen_records):
            self.state.db.delete_generation_record(int(self._gen_records[row]["id"]))
            self.refresh()

    def _current_record(self) -> ExportRecord | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def _on_row_changed(self, row: int, _c, _pr, _pc) -> None:
        if 0 <= row < len(self._records):
            rec = self._records[row]
            self.path_lbl.setText(f"Output: {rec.output_folder}  |  Report: {rec.report_path or 'None'}")

    def _open_selected_folder(self) -> None:
        rec = self._current_record()
        if rec and Path(rec.output_folder).exists():
            os.startfile(str(Path(rec.output_folder)))

    def _view_selected_report(self) -> None:
        rec = self._current_record()
        if not rec or not rec.report_path or not Path(rec.report_path).exists():
            QMessageBox.information(self, "No Report", "No report file saved for this export.")
            return
        raw = Path(rec.report_path).read_text(encoding="utf-8", errors="replace")
        try:
            pretty = json.dumps(json.loads(raw), indent=2)
        except Exception:
            pretty = raw
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Report — {rec.project_name}")
        dlg.resize(740, 520)
        lay = QVBoxLayout(dlg)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setPlainText(pretty)
        lay.addWidget(txt)
        btn = QPushButton("Close")
        btn.clicked.connect(dlg.accept)
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def _zip_selected_folder(self) -> None:
        rec = self._current_record()
        if not rec or not Path(rec.output_folder).exists():
            return
        files = [str(p) for p in Path(rec.output_folder).rglob("*") if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}]
        if not files:
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Save ZIP", str(Path(rec.output_folder) / "export.zip"), "ZIP (*.zip)")
        if dest:
            out = export_completed_as_zip(files, dest)
            QMessageBox.information(self, "ZIP Created", f"Bundled {len(files)} image(s) into:\n{out}")

    def _delete_selected(self) -> None:
        rec = self._current_record()
        if rec and rec.id is not None:
            self.state.db.delete_export_record(rec.id)
            self.refresh()

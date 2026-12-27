"""User-friendly All-in-One Batch Workflow page: Toggle/Reorder Steps -> Pick Format -> Run."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config import STEP_LABELS
from app.core.scanner import load_image_safe
from app.export.batch_runner import BatchSummary, BatchWorkerThread
from app.models.history import BatchCheckpoint
from app.models.pipeline import PipelineConfig
from app.models.project import ImageStatus
from app.processing.pipeline_engine import PipelineEngine
from app.ui.app_state import AppState
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.collapsible_section import CollapsibleSection
from app.ui.widgets.processing_panel import ProcessingPanel
from app.ui.widgets.quick_folder_bar import QuickFolderBar

STEP_PAGE_MAP = {
    "bg_removal": "bg_removal",
    "bg_template": "bg_templates",
    "resize_crop": "resize_crop",
    "logo_overlay": "logo_studio",
}


class BatchWorkflowPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._worker: Optional[BatchWorkerThread] = None
        self._syncing = False
        self._checkpoints: List[BatchCheckpoint] = []
        self._build_ui()

        self.state.pipeline_changed.connect(self._sync_from_state)
        self.state.images_changed.connect(self._update_cta_label)
        self.state.history_changed.connect(self._refresh_checkpoints)
        self._sync_from_state()
        self._update_cta_label()
        self._refresh_checkpoints()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        t = QLabel("All-in-One Batch Workflow")
        t.setObjectName("PageTitle")
        s = QLabel("Check the edits you want to combine, arrange their order, choose an output format, and run once.")
        s.setObjectName("PageSubtitle")
        root.addWidget(t)
        root.addWidget(s)

        self.folder_bar = QuickFolderBar(self.state)
        root.addWidget(self.folder_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(375)
        scroll.setMaximumWidth(455)
        left_inner = QWidget()
        ll = QVBoxLayout(left_inner)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(12)

        # Card 1: Pipeline Steps
        step_card = QFrame()
        step_card.setObjectName("Card")
        sl = QVBoxLayout(step_card)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(8)
        sl.addWidget(self._hdr("1. Choose & Order Steps"))

        self.steps_list = QListWidget()
        self.steps_list.setMaximumHeight(138)
        self.steps_list.itemChanged.connect(self._on_step_toggled)
        sl.addWidget(self.steps_list)

        s_btns = QHBoxLayout()
        up_btn = QPushButton("↑ Up")
        up_btn.clicked.connect(lambda: self._move_step(-1))
        dn_btn = QPushButton("↓ Down")
        dn_btn.clicked.connect(lambda: self._move_step(1))
        cfg_btn = QPushButton("Edit Selected Step →")
        cfg_btn.clicked.connect(self._configure_selected_step)
        s_btns.addWidget(up_btn)
        s_btns.addWidget(dn_btn)
        s_btns.addWidget(cfg_btn, 1)
        sl.addLayout(s_btns)

        self.preview_btn = QPushButton("👁  Preview Combined Result")
        self.preview_btn.setObjectName("PrimaryButton")
        self.preview_btn.setMinimumHeight(36)
        self.preview_btn.clicked.connect(self.render_preview)
        sl.addWidget(self.preview_btn)
        ll.addWidget(step_card)

        # Card 2: Simple Output Format & Quality
        out_card = QFrame()
        out_card.setObjectName("Card")
        ol = QVBoxLayout(out_card)
        ol.setContentsMargins(14, 12, 14, 12)
        ol.setSpacing(8)
        ol.addWidget(self._hdr("2. Output Format & Naming"))

        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(8)
        self.fmt_group = QButtonGroup(self)
        self.fmt_group.setExclusive(True)
        self._fmt_btns = {}
        for fmt in ("PNG", "JPG", "WEBP"):
            b = QPushButton(fmt)
            b.setObjectName("ChipButton")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, f=fmt: self._set_format(f))
            self.fmt_group.addButton(b)
            self._fmt_btns[fmt] = b
            fmt_row.addWidget(b)
        ol.addLayout(fmt_row)

        q_row = QHBoxLayout()
        q_row.addWidget(QLabel("Quality:"))
        self.quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.quality_slider.setRange(40, 100)
        self.quality_slider.sliderReleased.connect(self._push_export_settings)
        self.quality_lbl = QLabel("92%")
        self.quality_slider.valueChanged.connect(lambda v: self.quality_lbl.setText(f"{v}%"))
        q_row.addWidget(self.quality_slider, 1)
        q_row.addWidget(self.quality_lbl)
        ol.addLayout(q_row)

        self.naming_mode = QComboBox()
        self.naming_mode.addItem("Keep Original Filenames", "original")
        self.naming_mode.addItem("Rename Automatically (Pattern)", "pattern")
        self.naming_mode.currentIndexChanged.connect(self._push_export_settings)
        ol.addWidget(self.naming_mode)

        self.pattern_edit = QLineEdit()
        self.pattern_edit.setPlaceholderText("{name}_edited_{index:04d}")
        self.pattern_edit.editingFinished.connect(self._push_export_settings)
        ol.addWidget(self.pattern_edit)

        self.stage_folders_chk = QCheckBox("Save separate folder for each processing step")
        self.stage_folders_chk.toggled.connect(self._push_export_settings)
        ol.addWidget(self.stage_folders_chk)
        ll.addWidget(out_card)

        # Card 3: Collapsible Advanced Export & Checkpoints
        adv = CollapsibleSection("Advanced Export Options & Resume Interrupted Jobs", expanded=False)
        af = QFormLayout()
        af.setSpacing(8)

        self.scope_combo = QComboBox()
        self.scope_combo.addItem("All Images in Folder", "all")
        self.scope_combo.addItem("Selected Images Only", "selected")
        af.addRow("Scope:", self.scope_combo)

        self.subfolders_chk = QCheckBox("Preserve source subfolder structure")
        self.subfolders_chk.toggled.connect(self._push_export_settings)
        af.addRow(self.subfolders_chk)

        self.prevent_ow_chk = QCheckBox("Prevent overwriting existing files")
        self.prevent_ow_chk.toggled.connect(self._push_export_settings)
        af.addRow(self.prevent_ow_chk)

        self.report_chk = QCheckBox("Save JSON & CSV processing report")
        self.report_chk.toggled.connect(self._push_export_settings)
        af.addRow(self.report_chk)

        adv.content_layout.addLayout(af)

        adv.content_layout.addWidget(QLabel("Interrupted Jobs (Checkpoints):"))
        self.cp_combo = QComboBox()
        adv.content_layout.addWidget(self.cp_combo)
        cp_btns = QHBoxLayout()
        self.resume_cp_btn = QPushButton("Resume Checkpoint")
        self.resume_cp_btn.setObjectName("SuccessButton")
        self.resume_cp_btn.clicked.connect(self._resume_checkpoint)
        del_cp_btn = QPushButton("Discard")
        del_cp_btn.clicked.connect(self._discard_checkpoint)
        cp_btns.addWidget(self.resume_cp_btn)
        cp_btns.addWidget(del_cp_btn)
        adv.content_layout.addLayout(cp_btns)

        ll.addWidget(adv)
        ll.addStretch()

        scroll.setWidget(left_inner)
        splitter.addWidget(scroll)

        # Right: Full Pipeline Preview + Batch Bar
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(10)

        self.viewer = BeforeAfterViewer("Combined Pipeline — Before / After Preview")
        rl.addWidget(self.viewer, 1)

        self.proc_panel = ProcessingPanel("Run All-in-One Batch")
        self.proc_panel.start_requested.connect(self._start_batch)
        self.proc_panel.pause_requested.connect(lambda: self._worker.pause() if self._worker else None)
        self.proc_panel.resume_requested.connect(lambda: self._worker.resume() if self._worker else None)
        self.proc_panel.cancel_requested.connect(lambda: self._worker.cancel() if self._worker else None)
        rl.addWidget(self.proc_panel)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

    def _hdr(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("SectionHeader")
        return lbl

    def _update_cta_label(self) -> None:
        n = len(self.state.images)
        self.proc_panel.set_start_label(f"Run All-in-One Batch ({n} images)" if n else "Run All-in-One Batch")

    def _sync_from_state(self) -> None:
        self._syncing = True
        try:
            pipe = self.state.pipeline
            self.steps_list.blockSignals(True)
            self.steps_list.clear()
            for idx, step_key in enumerate(pipe.step_order, start=1):
                item = QListWidgetItem(f"{idx}. {STEP_LABELS.get(step_key, step_key)}")
                item.setData(Qt.ItemDataRole.UserRole, step_key)
                item.setFlags(
                    item.flags()
                    | Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEnabled
                )
                item.setCheckState(
                    Qt.CheckState.Checked if pipe.is_step_enabled(step_key) else Qt.CheckState.Unchecked
                )
                self.steps_list.addItem(item)
            self.steps_list.blockSignals(False)

            exp = pipe.export
            fmt = (exp.output_format or "PNG").upper()
            btn = self._fmt_btns.get(fmt, self._fmt_btns["PNG"])
            btn.setChecked(True)
            self.quality_slider.setValue(exp.quality)
            nidx = self.naming_mode.findData(exp.naming_mode)
            if nidx >= 0:
                self.naming_mode.setCurrentIndex(nidx)
            self.pattern_edit.setText(exp.naming_pattern)
            self.pattern_edit.setVisible(exp.naming_mode == "pattern")
            self.stage_folders_chk.setChecked(exp.create_stage_folders)
            self.subfolders_chk.setChecked(exp.preserve_subfolder_structure)
            self.prevent_ow_chk.setChecked(exp.prevent_overwrite)
            self.report_chk.setChecked(exp.generate_report)
        finally:
            self._syncing = False

    def _set_format(self, fmt: str) -> None:
        if self._syncing:
            return
        self.state.pipeline.export.output_format = fmt
        self.state.commit_pipeline(f"Set Format: {fmt}")

    def _on_step_toggled(self, item: QListWidgetItem) -> None:
        if self._syncing:
            return
        step_key = item.data(Qt.ItemDataRole.UserRole)
        enabled = item.checkState() == Qt.CheckState.Checked
        self.state.pipeline.set_step_enabled(step_key, enabled)
        self.state.commit_pipeline(f"{'Enable' if enabled else 'Disable'} {STEP_LABELS.get(step_key, step_key)}")

    def _move_step(self, delta: int) -> None:
        row = self.steps_list.currentRow()
        if row < 0:
            return
        new_row = row + delta
        order = list(self.state.pipeline.step_order)
        if 0 <= new_row < len(order):
            order[row], order[new_row] = order[new_row], order[row]
            self.state.pipeline.step_order = order
            self.state.commit_pipeline("Reorder Steps")
            self.steps_list.setCurrentRow(new_row)

    def _configure_selected_step(self) -> None:
        item = self.steps_list.currentItem()
        if not item:
            return
        target_page = STEP_PAGE_MAP.get(item.data(Qt.ItemDataRole.UserRole))
        if target_page:
            self.state.navigate_requested.emit(target_page)

    def _push_export_settings(self) -> None:
        if self._syncing:
            return
        exp = self.state.pipeline.export
        exp.quality = self.quality_slider.value()
        exp.naming_mode = self.naming_mode.currentData()
        self.pattern_edit.setVisible(exp.naming_mode == "pattern")
        exp.naming_pattern = self.pattern_edit.text().strip() or "{name}_edited_{index:04d}"
        exp.create_stage_folders = self.stage_folders_chk.isChecked()
        exp.preserve_subfolder_structure = self.subfolders_chk.isChecked()
        exp.prevent_overwrite = self.prevent_ow_chk.isChecked()
        exp.generate_report = self.report_chk.isChecked()
        self.state.commit_pipeline("Update Export Settings")

    def _refresh_checkpoints(self) -> None:
        self._checkpoints = self.state.db.list_incomplete_checkpoints()
        self.cp_combo.clear()
        if not self._checkpoints:
            self.cp_combo.addItem("No interrupted jobs", "")
            self.resume_cp_btn.setEnabled(False)
            return
        self.resume_cp_btn.setEnabled(True)
        for cp in self._checkpoints:
            self.cp_combo.addItem(
                f"{cp.project_name} — {len(cp.processed_paths)}/{cp.total_images} done ({cp.updated_at})",
                cp.job_id,
            )

    def _resolve_selected_bg_templates(self):
        return [
            t for tid in self.state.pipeline.bg_template.additional_template_ids
            if (t := self.state.db.get_background_template(tid)) is not None
        ]

    def _resolve_selected_logo_templates(self):
        return [
            t for tid in self.state.pipeline.logo_overlay.selected_template_ids
            if (t := self.state.db.get_logo_template(tid)) is not None
        ]

    def render_preview(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if not img:
            QMessageBox.information(self, "Choose Folder First", "Click '📁 Choose Input Folder' at the top first.")
            return
        try:
            self.preview_btn.setEnabled(False)
            self.preview_btn.setText("Rendering Preview...")
            orig = load_image_safe(img.path)
            preview_src = orig.copy()
            preview_src.thumbnail((850, 850))
            res = PipelineEngine().process_image(preview_src, self.state.pipeline)
            steps_txt = " → ".join(STEP_LABELS.get(s, s) for s in res.applied_steps) or "No steps enabled"
            self.viewer.set_pil_images(
                preview_src,
                res.final_image,
                f"Applied: {steps_txt}  •  {res.final_image.width}×{res.final_image.height} px",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Preview Failed", str(exc))
        finally:
            self.preview_btn.setEnabled(True)
            self.preview_btn.setText("👁  Preview Combined Result")

    def _start_batch(self, resume_cp: Optional[BatchCheckpoint] = None) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        selected_only = self.scope_combo.currentData() == "selected"
        targets = self.state.get_target_images(selected_only=selected_only)
        if not targets:
            self.folder_bar.browse_source_folder()
            targets = self.state.get_target_images(selected_only=selected_only)
            if not targets:
                return

        out_folder = self.state.project.output_folder or self.state.pipeline.export.output_folder
        if not out_folder:
            src_p = Path(self.state.project.source_folder or targets[0].path).resolve()
            out_folder = str(src_p.parent / f"{src_p.name}_output")
            self.state.set_output_folder(out_folder)

        cfg = PipelineConfig.from_json(resume_cp.pipeline_json) if resume_cp else copy.deepcopy(self.state.pipeline)
        cfg.export.output_folder = out_folder
        bg_tpls = self._resolve_selected_bg_templates()
        logo_tpls = self._resolve_selected_logo_templates()
        if cfg.logo_overlay.enabled and not cfg.logo_overlay.placements and logo_tpls:
            cfg.logo_overlay.placements = [p.to_dict() for lt in logo_tpls for p in lt.placements]

        w_pref = self.state.db.get_setting("max_workers", "0")
        c_pref = self.state.db.get_setting("batch_chunk_size", "24")
        cfg.export.max_workers = int(w_pref) if w_pref.isdigit() else 0
        cfg.export.batch_chunk_size = int(c_pref) if c_pref.isdigit() else 24

        self._worker = BatchWorkerThread(
            images=targets,
            config=cfg,
            db=self.state.db,
            project_id=self.state.project.id,
            project_name=self.state.project.name,
            operation_type="batch_pipeline",
            source_folder=self.state.project.source_folder,
            bg_templates=bg_tpls,
            logo_templates=logo_tpls,
            resume_checkpoint=resume_cp,
            parent=self,
        )
        self._worker.progress_changed.connect(self.proc_panel.update_progress)
        self._worker.log_message.connect(self.proc_panel.append_log)
        self._worker.state_changed.connect(self.proc_panel.set_state)
        self._worker.image_processed.connect(
            lambda sp, st, op, err: self.state.mark_image_status(sp, ImageStatus(st), op, err)
        )
        self._worker.batch_finished.connect(self._on_finished)
        self._worker.start()

    def _resume_checkpoint(self) -> None:
        job_id = self.cp_combo.currentData()
        if job_id:
            cp = self.state.db.get_checkpoint(job_id)
            if cp:
                self._start_batch(resume_cp=cp)

    def _discard_checkpoint(self) -> None:
        job_id = self.cp_combo.currentData()
        if job_id:
            self.state.db.delete_checkpoint(job_id)
            self._refresh_checkpoints()

    def _on_finished(self, summary: BatchSummary) -> None:
        self.proc_panel.show_summary(summary)
        self.state.images_changed.emit()
        self.state.history_changed.emit()
        self._refresh_checkpoints()
        QMessageBox.information(
            self,
            "Batch Workflow Complete",
            f"Completed {summary.succeeded}/{summary.total} image(s) in {summary.duration_seconds:.1f}s.\n\n"
            f"Output Folder: {summary.output_folder}",
        )

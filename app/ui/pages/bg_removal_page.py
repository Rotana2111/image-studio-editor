"""User-friendly Batch Background Removal Studio: Pick Folder -> Preview -> Start."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.ai.bg_remover import get_background_remover
from app.core.scanner import load_image_safe
from app.export.batch_runner import BatchSummary, BatchWorkerThread
from app.models.project import ImageStatus
from app.ui.app_state import AppState
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.collapsible_section import CollapsibleSection
from app.ui.widgets.processing_panel import ProcessingPanel
from app.ui.widgets.quick_folder_bar import QuickFolderBar


class BgRemovalPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._worker: Optional[BatchWorkerThread] = None
        self._syncing = False
        self._build_ui()

        self.state.pipeline_changed.connect(self._sync_from_state)
        self.state.images_changed.connect(self._update_cta_label)
        self.state.current_preview_image_changed.connect(lambda _img: self._load_original_preview())
        self._sync_from_state()
        self._update_cta_label()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("Remove Background")
        t.setObjectName("PageTitle")
        s = QLabel("Cut out products from an entire folder into clean transparent PNGs.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        self.engine_badge = QLabel("AI Ready")
        self.engine_badge.setObjectName("BadgeSuccess")
        hdr.addWidget(self.engine_badge)
        root.addLayout(hdr)

        # Universal Quick Folder Bar (Pick Input / Pick Output / Switch Preview Image)
        self.folder_bar = QuickFolderBar(self.state)
        self.folder_bar.folder_loaded.connect(self._load_original_preview)
        self.folder_bar.preview_image_selected.connect(lambda _i: self._load_original_preview())
        root.addWidget(self.folder_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Panel: Clean Simple Controls + Collapsible Advanced Drawer
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(330)
        scroll.setMaximumWidth(400)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(12)

        # Card 1: Simple Quality Presets
        preset_card = QFrame()
        preset_card.setObjectName("Card")
        pl = QVBoxLayout(preset_card)
        pl.setContentsMargins(14, 14, 14, 14)
        pl.setSpacing(10)

        p_title = QLabel("Cutout Edge Style")
        p_title.setObjectName("SectionHeader")
        pl.addWidget(p_title)

        p_hint = QLabel("Choose how edges around your product are smoothed:")
        p_hint.setObjectName("MutedLabel")
        p_hint.setWordWrap(True)
        pl.addWidget(p_hint)

        self.preset_group = QButtonGroup(self)
        self.preset_group.setExclusive(True)
        presets = [
            ("✨  Balanced AI (Recommended)", "balanced"),
            ("🔪  Crisp Hard Edges", "crisp"),
            ("🪶  Soft Smooth Edges", "soft"),
        ]
        for idx, (label, key) in enumerate(presets):
            btn = QPushButton(label)
            btn.setObjectName("ChipButton")
            btn.setCheckable(True)
            btn.setMinimumHeight(34)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self._apply_style_preset(k))
            self.preset_group.addButton(btn, idx)
            pl.addWidget(btn)
            if idx == 0:
                btn.setChecked(True)

        # Preview Actions
        prev_row = QHBoxLayout()
        self.preview_btn = QPushButton("👁  Preview Cutout")
        self.preview_btn.setObjectName("PrimaryButton")
        self.preview_btn.setMinimumHeight(38)
        self.preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_btn.clicked.connect(self.render_preview)
        prev_row.addWidget(self.preview_btn, 1)

        pick_one = QPushButton("Test File...")
        pick_one.setMinimumHeight(38)
        pick_one.setToolTip("Test background removal on any single image file")
        pick_one.clicked.connect(self._pick_preview_file)
        prev_row.addWidget(pick_one)
        pl.addLayout(prev_row)
        ll.addWidget(preset_card)

        # Card 2: Collapsible Advanced Settings (hidden by default!)
        adv = CollapsibleSection("Advanced AI & Edge Settings", expanded=False)
        form = QFormLayout()
        form.setSpacing(8)

        self.scope_combo = QComboBox()
        self.scope_combo.addItem("All Images in Folder", "all")
        self.scope_combo.addItem("Selected Images Only", "selected")
        form.addRow("Process:", self.scope_combo)

        self.engine_combo = QComboBox()
        self.engine_combo.addItem("Auto (Best Available AI)", "auto")
        self.engine_combo.addItem("ONNX AI (U2-Net / IS-Net)", "onnx")
        self.engine_combo.addItem("Smart Local (OpenCV)", "smart_local")
        self.engine_combo.addItem("rembg Engine", "rembg")
        self.engine_combo.currentIndexChanged.connect(self._push_settings)
        form.addRow("Engine:", self.engine_combo)

        self.model_combo = QComboBox()
        self.model_combo.addItem("U2-Net Portable (Bundled)", "u2netp")
        self.model_combo.addItem("U2-Net High Accuracy", "u2net")
        self.model_combo.addItem("IS-Net Product", "isnet-general-use")
        self.model_combo.currentIndexChanged.connect(self._push_settings)
        form.addRow("AI Model:", self.model_combo)

        self.gpu_chk = QCheckBox("Use GPU acceleration if available")
        self.gpu_chk.toggled.connect(self._push_settings)
        form.addRow(self.gpu_chk)

        self.matting_chk = QCheckBox("Alpha Matting (smooth transitions)")
        self.matting_chk.toggled.connect(self._push_settings)
        form.addRow(self.matting_chk)

        self.detail_chk = QCheckBox("Preserve fine product details")
        self.detail_chk.toggled.connect(self._push_settings)
        form.addRow(self.detail_chk)

        self.edge_slider = QSlider(Qt.Orientation.Horizontal)
        self.edge_slider.setRange(0, 100)
        self.edge_slider.sliderReleased.connect(self._push_settings)
        form.addRow("Edge Smooth:", self.edge_slider)

        self.feather_spin = QDoubleSpinBox()
        self.feather_spin.setRange(0.0, 5.0)
        self.feather_spin.setSingleStep(0.2)
        self.feather_spin.valueChanged.connect(self._push_settings)
        form.addRow("Feather (px):", self.feather_spin)

        self.fg_thresh = QSpinBox()
        self.fg_thresh.setRange(100, 255)
        self.fg_thresh.valueChanged.connect(self._push_settings)
        form.addRow("FG Threshold:", self.fg_thresh)

        self.bg_thresh = QSpinBox()
        self.bg_thresh.setRange(0, 120)
        self.bg_thresh.valueChanged.connect(self._push_settings)
        form.addRow("BG Threshold:", self.bg_thresh)

        adv.content_layout.addLayout(form)
        ll.addWidget(adv)
        ll.addStretch()

        scroll.setWidget(left)
        splitter.addWidget(scroll)

        # Right: Large Preview Canvas + Clean Batch Bar
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(10)

        self.viewer = BeforeAfterViewer("Before / After Preview  (drag the center line to compare)")
        rl.addWidget(self.viewer, 1)

        self.proc_panel = ProcessingPanel("Remove Background from Folder")
        self.proc_panel.start_requested.connect(self._start_batch)
        self.proc_panel.pause_requested.connect(self._pause_batch)
        self.proc_panel.resume_requested.connect(self._resume_batch)
        self.proc_panel.cancel_requested.connect(self._cancel_batch)
        rl.addWidget(self.proc_panel)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

    def _apply_style_preset(self, preset: str) -> None:
        cfg = self.state.pipeline.bg_removal
        if preset == "crisp":
            cfg.alpha_matting = True
            cfg.edge_refinement = 0.2
            cfg.feather_radius = 0.0
            cfg.foreground_threshold = 220
            cfg.background_threshold = 30
        elif preset == "soft":
            cfg.alpha_matting = True
            cfg.edge_refinement = 0.85
            cfg.feather_radius = 1.6
            cfg.foreground_threshold = 245
            cfg.background_threshold = 12
        else:
            cfg.alpha_matting = True
            cfg.edge_refinement = 0.5
            cfg.feather_radius = 0.8
            cfg.foreground_threshold = 235
            cfg.background_threshold = 18
        self.state.commit_pipeline(f"Background Removal Preset: {preset}")
        if self.state.images:
            self.render_preview()

    def _sync_from_state(self) -> None:
        self._syncing = True
        try:
            cfg = self.state.pipeline.bg_removal
            idx = self.engine_combo.findData(cfg.engine)
            if idx >= 0:
                self.engine_combo.setCurrentIndex(idx)
            midx = self.model_combo.findData(cfg.model_name)
            if midx >= 0:
                self.model_combo.setCurrentIndex(midx)
            self.gpu_chk.setChecked(cfg.use_gpu)
            self.matting_chk.setChecked(cfg.alpha_matting)
            self.detail_chk.setChecked(cfg.preserve_details)
            self.edge_slider.setValue(int(round(cfg.edge_refinement * 100)))
            self.feather_spin.setValue(cfg.feather_radius)
            self.fg_thresh.setValue(cfg.foreground_threshold)
            self.bg_thresh.setValue(cfg.background_threshold)
            self.engine_badge.setText(get_background_remover().get_active_engine_label(cfg))
        finally:
            self._syncing = False

    def _update_cta_label(self) -> None:
        n = len(self.state.images)
        if n > 0:
            self.proc_panel.set_start_label(f"Remove Background ({n} images)")
        else:
            self.proc_panel.set_start_label("Remove Background from Folder")

    def _push_settings(self) -> None:
        if self._syncing:
            return
        cfg = self.state.pipeline.bg_removal
        cfg.engine = self.engine_combo.currentData()
        cfg.model_name = self.model_combo.currentData()
        cfg.use_gpu = self.gpu_chk.isChecked()
        cfg.alpha_matting = self.matting_chk.isChecked()
        cfg.preserve_details = self.detail_chk.isChecked()
        cfg.edge_refinement = self.edge_slider.value() / 100.0
        cfg.feather_radius = self.feather_spin.value()
        cfg.foreground_threshold = self.fg_thresh.value()
        cfg.background_threshold = self.bg_thresh.value()
        self.engine_badge.setText(get_background_remover().get_active_engine_label(cfg))
        self.state.commit_pipeline("Update Background Removal Settings")

    def load_source_folder(self, folder: str, quiet: bool = False) -> bool:
        """Programmatic helper to load a folder directly (also used by tests)."""
        p = Path(folder)
        if not p.exists() or not p.is_dir():
            return False
        items, skipped = self.state.import_source_folder(str(p), include_subfolders=self.folder_bar.nested_chk.isChecked())
        self._load_original_preview()
        if not quiet and skipped:
            QMessageBox.information(
                self, "Folder Loaded", f"Loaded {len(items)} image(s). Skipped {len(skipped)} file(s)."
            )
        return len(items) > 0

    def _pick_preview_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose Image to Test", self.state.project.source_folder, "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self._preview_specific_path(path)

    def _load_original_preview(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if not img or not Path(img.path).exists():
            return
        try:
            orig = load_image_safe(img.path)
            self.viewer.set_pil_images(orig, None, f"{img.filename} ({orig.width}×{orig.height} px) — click 'Preview Cutout'")
        except Exception:
            pass

    def render_preview(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if not img:
            QMessageBox.information(self, "Choose a Folder First", "Click '📁 Choose Input Folder' at the top first.")
            return
        self._preview_specific_path(img.path)

    def _preview_specific_path(self, path: str) -> None:
        try:
            self.preview_btn.setEnabled(False)
            self.preview_btn.setText("Removing Background...")
            orig = load_image_safe(path)
            preview_src = orig.copy()
            preview_src.thumbnail((900, 900))
            remover = get_background_remover()
            cutout = remover.remove_background(preview_src, self.state.pipeline.bg_removal)
            self.viewer.set_pil_images(
                preview_src,
                cutout,
                f"✓ Cutout Ready: {Path(path).name}  ({remover.get_active_engine_label(self.state.pipeline.bg_removal)})",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Preview Error", str(exc))
        finally:
            self.preview_btn.setEnabled(True)
            self.preview_btn.setText("👁  Preview Cutout")

    def _start_batch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        selected_only = self.scope_combo.currentData() == "selected"
        targets = self.state.get_target_images(selected_only=selected_only)
        if not targets:
            self.folder_bar.browse_source_folder()
            targets = self.state.get_target_images(selected_only=selected_only)
            if not targets:
                return

        out_folder = self.state.project.output_folder
        if not out_folder:
            src_p = Path(self.state.project.source_folder or targets[0].path).resolve()
            base_dir = src_p if src_p.is_dir() else src_p.parent
            out_folder = str(base_dir.parent / f"{base_dir.name}_output")
            self.state.set_output_folder(out_folder)

        cfg = copy.deepcopy(self.state.pipeline)
        cfg.step_order = ["bg_removal"]
        cfg.bg_removal.enabled = True
        cfg.bg_template.enabled = False
        cfg.resize_crop.enabled = False
        cfg.logo_overlay.enabled = False
        cfg.export.output_folder = str(Path(out_folder) / "bg_removed")
        cfg.export.output_format = "PNG"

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
            operation_type="background_removal",
            source_folder=self.state.project.source_folder,
            parent=self,
        )
        self._worker.progress_changed.connect(self.proc_panel.update_progress)
        self._worker.log_message.connect(self.proc_panel.append_log)
        self._worker.state_changed.connect(self.proc_panel.set_state)
        self._worker.image_processed.connect(self._on_image_done)
        self._worker.batch_finished.connect(self._on_batch_finished)
        self._worker.start()

    def _pause_batch(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.pause()

    def _resume_batch(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.resume()

    def _cancel_batch(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()

    def _on_image_done(self, src_path: str, status_str: str, out_path: str, err: str) -> None:
        self.state.mark_image_status(src_path, ImageStatus(status_str), out_path, err)

    def _on_batch_finished(self, summary: BatchSummary) -> None:
        self.proc_panel.show_summary(summary)
        self.state.images_changed.emit()
        self.state.history_changed.emit()
        err_details = ""
        if summary.errors:
            sample = "\n".join(f"• {Path(k).name}: {v}" for k, v in list(summary.errors.items())[:5])
            err_details = f"\n\nErrors:\n{sample}"
        QMessageBox.information(
            self,
            "Background Removal Complete",
            f"Saved {summary.succeeded} of {summary.total} transparent PNG(s) in {summary.duration_seconds:.1f}s.\n\n"
            f"Folder: {summary.output_folder}{err_details}",
        )

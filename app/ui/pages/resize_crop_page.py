"""User-friendly Resize & Crop Studio with 1-click size chips, instant live preview, and collapsible advanced options."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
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

from app.core.scanner import load_image_safe
from app.export.batch_runner import BatchSummary, BatchWorkerThread
from app.models.project import ImageStatus
from app.processing.resize_crop import apply_resize_and_crop
from app.ui.app_state import AppState
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.collapsible_section import CollapsibleSection
from app.ui.widgets.processing_panel import ProcessingPanel
from app.ui.widgets.quick_folder_bar import QuickFolderBar


class ResizeCropPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._worker: Optional[BatchWorkerThread] = None
        self._syncing = False

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(180)
        self._preview_timer.timeout.connect(self.render_preview)

        self._build_ui()
        self.state.pipeline_changed.connect(self._sync_from_state)
        self.state.images_changed.connect(self._update_cta_label)
        self._sync_from_state()
        self._update_cta_label()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        t = QLabel("Resize & Crop")
        t.setObjectName("PageTitle")
        s = QLabel("Pick a popular marketplace size or scale %, preview instantly, and apply to your whole folder.")
        s.setObjectName("PageSubtitle")
        root.addWidget(t)
        root.addWidget(s)

        self.folder_bar = QuickFolderBar(self.state)
        self.folder_bar.folder_loaded.connect(self._schedule_preview)
        self.folder_bar.preview_image_selected.connect(lambda _i: self._schedule_preview())
        root.addWidget(self.folder_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(360)
        scroll.setMaximumWidth(440)
        left_inner = QWidget()
        ll = QVBoxLayout(left_inner)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(12)

        # Card 1: Popular 1-Click Size Presets
        preset_card = QFrame()
        preset_card.setObjectName("Card")
        pl = QVBoxLayout(preset_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(8)

        pl.addWidget(self._hdr("1. Quick Presets"))
        grid = QGridLayout()
        grid.setSpacing(6)
        quick_sizes = [
            ("500 × 500", 500, 500),
            ("800 × 800", 800, 800),
            ("1000 × 1000", 1000, 1000),
            ("1080 × 1080", 1080, 1080),
            ("1200 × 1200", 1200, 1200),
            ("1920 × 1080", 1920, 1080),
        ]
        for idx, (lbl, pw, ph) in enumerate(quick_sizes):
            b = QPushButton(lbl)
            b.setObjectName("ChipButton")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, w=pw, h=ph: self._apply_dim_preset(w, h))
            grid.addWidget(b, idx // 3, idx % 3)
        pl.addLayout(grid)

        pct_row = QHBoxLayout()
        pct_row.setSpacing(6)
        pct_row.addWidget(QLabel("Scale:"))
        for pct in (50, 75, 100, 150, 200):
            b = QPushButton(f"{pct}%")
            b.setObjectName("ChipButton")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, p=pct: self._set_scale_preset(p))
            pct_row.addWidget(b)
        pl.addLayout(pct_row)
        ll.addWidget(preset_card)

        # Card 2: Resize Dimensions / Scale
        res_card = QFrame()
        res_card.setObjectName("Card")
        rl_in = QVBoxLayout(res_card)
        rl_in.setContentsMargins(14, 12, 14, 12)
        rl_in.setSpacing(8)

        rl_in.addWidget(self._hdr("2. Custom Size & Quality"))
        rf = QFormLayout()
        rf.setSpacing(8)

        self.resize_chk = QCheckBox("Enable Resize")
        self.resize_chk.toggled.connect(self._push_settings)
        rf.addRow(self.resize_chk)

        self.resize_mode = QComboBox()
        self.resize_mode.addItem("Exact Width × Height", "dimensions")
        self.resize_mode.addItem("Scale by Percentage (%)", "percentage")
        self.resize_mode.currentIndexChanged.connect(self._push_settings)
        rf.addRow("Mode:", self.resize_mode)

        dim_row = QHBoxLayout()
        self.width_spin = QSpinBox()
        self.width_spin.setRange(16, 12000)
        self.width_spin.setSuffix(" px")
        self.width_spin.valueChanged.connect(self._push_settings)
        self.height_spin = QSpinBox()
        self.height_spin.setRange(16, 12000)
        self.height_spin.setSuffix(" px")
        self.height_spin.valueChanged.connect(self._push_settings)
        dim_row.addWidget(self.width_spin)
        dim_row.addWidget(QLabel("×"))
        dim_row.addWidget(self.height_spin)
        rf.addRow("Size:", dim_row)

        self.scale_spin = QSpinBox()
        self.scale_spin.setRange(10, 500)
        self.scale_spin.setSuffix(" %")
        self.scale_spin.valueChanged.connect(self._push_settings)
        rf.addRow("Scale %:", self.scale_spin)

        self.lock_aspect_chk = QCheckBox("Keep original aspect ratio (no stretching)")
        self.lock_aspect_chk.toggled.connect(self._push_settings)
        rf.addRow(self.lock_aspect_chk)

        self.allow_upscale_chk = QCheckBox("Allow enlarging smaller images (Smart Upscale)")
        self.allow_upscale_chk.toggled.connect(self._push_settings)
        rf.addRow(self.allow_upscale_chk)

        q_row = QHBoxLayout()
        self.quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.quality_slider.setRange(40, 100)
        self.quality_slider.sliderReleased.connect(self._push_settings)
        self.quality_lbl = QLabel("92%")
        self.quality_slider.valueChanged.connect(lambda v: self.quality_lbl.setText(f"{v}%"))
        q_row.addWidget(self.quality_slider, 1)
        q_row.addWidget(self.quality_lbl)
        rf.addRow("Quality:", q_row)
        rl_in.addLayout(rf)
        ll.addWidget(res_card)

        # Card 3: Simple Crop
        crop_card = QFrame()
        crop_card.setObjectName("Card")
        cl = QVBoxLayout(crop_card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)
        cl.addWidget(self._hdr("3. Batch Crop (Optional)"))

        cf = QFormLayout()
        self.crop_chk = QCheckBox("Enable Batch Crop")
        self.crop_chk.toggled.connect(self._push_settings)
        cf.addRow(self.crop_chk)

        self.crop_aspect = QComboBox()
        self.crop_aspect.addItem("Square (1:1)", "square")
        self.crop_aspect.addItem("Portrait (4:5)", "portrait")
        self.crop_aspect.addItem("Landscape (16:9)", "landscape")
        self.crop_aspect.addItem("Custom Ratio", "custom")
        self.crop_aspect.currentIndexChanged.connect(self._push_settings)
        cf.addRow("Shape:", self.crop_aspect)

        self.crop_pos = QComboBox()
        for label, key in [("Center", "center"), ("Top", "top"), ("Bottom", "bottom"), ("Left", "left"), ("Right", "right")]:
            self.crop_pos.addItem(label, key)
        self.crop_pos.currentIndexChanged.connect(self._push_settings)
        cf.addRow("Focus Area:", self.crop_pos)
        cl.addLayout(cf)
        ll.addWidget(crop_card)

        # Card 4: Collapsible Advanced Crop Coords, Padding & Canvas Expansion
        adv = CollapsibleSection("Advanced Crop Coordinates, Padding & Canvas", expanded=False)
        af = QFormLayout()
        af.setSpacing(8)

        self.crop_mode = QComboBox()
        self.crop_mode.addItem("By Aspect Shape", "aspect")
        self.crop_mode.addItem("Exact Crop W × H", "dimensions")
        self.crop_mode.addItem("Custom Coordinates (X, Y, W, H)", "custom_coords")
        self.crop_mode.currentIndexChanged.connect(self._push_settings)
        af.addRow("Crop Mode:", self.crop_mode)

        cdim = QHBoxLayout()
        self.crop_w = QSpinBox()
        self.crop_w.setRange(16, 12000)
        self.crop_h = QSpinBox()
        self.crop_h.setRange(16, 12000)
        self.crop_w.valueChanged.connect(self._push_settings)
        self.crop_h.valueChanged.connect(self._push_settings)
        cdim.addWidget(QLabel("W:"))
        cdim.addWidget(self.crop_w)
        cdim.addWidget(QLabel("H:"))
        cdim.addWidget(self.crop_h)
        af.addRow("Crop W×H:", cdim)

        cxy = QHBoxLayout()
        self.crop_x = QSpinBox()
        self.crop_x.setRange(0, 12000)
        self.crop_y = QSpinBox()
        self.crop_y.setRange(0, 12000)
        self.crop_x.valueChanged.connect(self._push_settings)
        self.crop_y.valueChanged.connect(self._push_settings)
        cxy.addWidget(QLabel("X:"))
        cxy.addWidget(self.crop_x)
        cxy.addWidget(QLabel("Y:"))
        cxy.addWidget(self.crop_y)
        af.addRow("Crop X/Y:", cxy)

        self.pad_chk = QCheckBox("Enable Padding / Canvas Expansion")
        self.pad_chk.toggled.connect(self._push_settings)
        af.addRow(self.pad_chk)

        self.pad_canvas_chk = QCheckBox("Pad to exact Target W × H canvas")
        self.pad_canvas_chk.toggled.connect(self._push_settings)
        af.addRow(self.pad_canvas_chk)

        prow = QHBoxLayout()
        self.pad_top = QSpinBox()
        self.pad_bottom = QSpinBox()
        self.pad_left = QSpinBox()
        self.pad_right = QSpinBox()
        for sp in (self.pad_top, self.pad_bottom, self.pad_left, self.pad_right):
            sp.setRange(0, 2000)
            sp.valueChanged.connect(self._push_settings)
        prow.addWidget(QLabel("T:"))
        prow.addWidget(self.pad_top)
        prow.addWidget(QLabel("B:"))
        prow.addWidget(self.pad_bottom)
        prow.addWidget(QLabel("L:"))
        prow.addWidget(self.pad_left)
        prow.addWidget(QLabel("R:"))
        prow.addWidget(self.pad_right)
        af.addRow("Margins:", prow)

        crow = QHBoxLayout()
        self.pad_color_btn = QPushButton("#FFFFFF")
        self.pad_color_btn.clicked.connect(self._pick_pad_color)
        self.pad_trans_chk = QCheckBox("Transparent")
        self.pad_trans_chk.toggled.connect(self._push_settings)
        crow.addWidget(self.pad_color_btn)
        crow.addWidget(self.pad_trans_chk)
        af.addRow("Pad Fill:", crow)

        self.enhance_upscale_chk = QCheckBox("Detail-preserving upscale sharpening")
        self.enhance_upscale_chk.toggled.connect(self._push_settings)
        af.addRow(self.enhance_upscale_chk)

        self.resample_combo = QComboBox()
        self.resample_combo.addItem("Lanczos (Best Quality)", "lanczos")
        self.resample_combo.addItem("Bicubic", "bicubic")
        self.resample_combo.addItem("Bilinear (Fast)", "bilinear")
        self.resample_combo.currentIndexChanged.connect(self._push_settings)
        af.addRow("Resampling:", self.resample_combo)

        adv.content_layout.addLayout(af)
        ll.addWidget(adv)
        ll.addStretch()

        scroll.setWidget(left_inner)
        splitter.addWidget(scroll)

        # Right: Live Preview + Processing Panel
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(10)

        self.viewer = BeforeAfterViewer("Resize & Crop — Instant Preview")
        rl.addWidget(self.viewer, 1)

        self.proc_panel = ProcessingPanel("Resize & Crop Folder")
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

    def _schedule_preview(self) -> None:
        if self.state.images:
            self._preview_timer.start()

    def _update_cta_label(self) -> None:
        n = len(self.state.images)
        self.proc_panel.set_start_label(f"Resize & Crop ({n} images)" if n else "Resize & Crop Folder")

    def _sync_from_state(self) -> None:
        self._syncing = True
        try:
            cfg = self.state.pipeline.resize_crop
            self.resize_chk.setChecked(cfg.resize_enabled)
            for combo, val in (
                (self.resize_mode, cfg.resize_mode),
                (self.resample_combo, cfg.resample_method),
                (self.crop_mode, cfg.crop_mode),
                (self.crop_aspect, cfg.crop_aspect),
                (self.crop_pos, cfg.crop_position),
            ):
                idx = combo.findData(val)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            self.width_spin.setValue(cfg.target_width)
            self.height_spin.setValue(cfg.target_height)
            self.scale_spin.setValue(int(round(cfg.scale_percent)))
            self.lock_aspect_chk.setChecked(cfg.maintain_aspect_ratio)
            self.allow_upscale_chk.setChecked(cfg.allow_upscale)
            self.enhance_upscale_chk.setChecked(cfg.upscale_enhance)
            self.crop_chk.setChecked(cfg.crop_enabled)
            self.crop_w.setValue(cfg.crop_width)
            self.crop_h.setValue(cfg.crop_height)
            self.crop_x.setValue(cfg.crop_x)
            self.crop_y.setValue(cfg.crop_y)
            self.pad_chk.setChecked(cfg.padding_enabled)
            self.pad_canvas_chk.setChecked(cfg.pad_to_target_canvas)
            self.pad_top.setValue(cfg.pad_top)
            self.pad_bottom.setValue(cfg.pad_bottom)
            self.pad_left.setValue(cfg.pad_left)
            self.pad_right.setValue(cfg.pad_right)
            self.pad_color_btn.setText(cfg.pad_color_hex)
            self.pad_trans_chk.setChecked(cfg.pad_transparent)
            self.quality_slider.setValue(cfg.quality)
        finally:
            self._syncing = False

    def _apply_dim_preset(self, w: int, h: int) -> None:
        self._syncing = True
        self.resize_chk.setChecked(True)
        self.resize_mode.setCurrentIndex(0)
        self.width_spin.setValue(w)
        self.height_spin.setValue(h)
        self._syncing = False
        self._push_settings()

    def _set_scale_preset(self, pct: int) -> None:
        self._syncing = True
        self.resize_chk.setChecked(True)
        self.resize_mode.setCurrentIndex(1)
        self.scale_spin.setValue(pct)
        self._syncing = False
        self._push_settings()

    def _pick_pad_color(self) -> None:
        color = QColorDialog.getColor(QColor(self.state.pipeline.resize_crop.pad_color_hex), self, "Canvas Fill Color")
        if color.isValid():
            self.pad_color_btn.setText(color.name().upper())
            self._push_settings()

    def _push_settings(self) -> None:
        if self._syncing:
            return
        cfg = self.state.pipeline.resize_crop
        cfg.resize_enabled = self.resize_chk.isChecked()
        cfg.resize_mode = self.resize_mode.currentData()
        cfg.target_width = self.width_spin.value()
        cfg.target_height = self.height_spin.value()
        cfg.scale_percent = float(self.scale_spin.value())
        cfg.maintain_aspect_ratio = self.lock_aspect_chk.isChecked()
        cfg.allow_upscale = self.allow_upscale_chk.isChecked()
        cfg.upscale_enhance = self.enhance_upscale_chk.isChecked()
        cfg.resample_method = self.resample_combo.currentData()
        cfg.crop_enabled = self.crop_chk.isChecked()
        cfg.crop_mode = self.crop_mode.currentData()
        cfg.crop_aspect = self.crop_aspect.currentData()
        cfg.crop_position = self.crop_pos.currentData()
        cfg.crop_width = self.crop_w.value()
        cfg.crop_height = self.crop_h.value()
        cfg.crop_x = self.crop_x.value()
        cfg.crop_y = self.crop_y.value()
        cfg.padding_enabled = self.pad_chk.isChecked()
        cfg.pad_to_target_canvas = self.pad_canvas_chk.isChecked()
        cfg.pad_top = self.pad_top.value()
        cfg.pad_bottom = self.pad_bottom.value()
        cfg.pad_left = self.pad_left.value()
        cfg.pad_right = self.pad_right.value()
        cfg.pad_color_hex = self.pad_color_btn.text()
        cfg.pad_transparent = self.pad_trans_chk.isChecked()
        cfg.quality = self.quality_slider.value()
        self.state.pipeline.export.quality = cfg.quality
        self.state.commit_pipeline("Update Resize & Crop Settings")
        self._schedule_preview()

    def render_preview(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if not img:
            return
        try:
            orig = load_image_safe(img.path)
            result = apply_resize_and_crop(orig, self.state.pipeline.resize_crop)
            self.viewer.set_pil_images(
                orig,
                result,
                f"Before: {orig.width}×{orig.height} px   →   After: {result.width}×{result.height} px",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Preview Failed", str(exc))

    def _start_batch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        targets = self.state.get_target_images(selected_only=True)
        if not targets:
            self.folder_bar.browse_source_folder()
            targets = self.state.get_target_images(selected_only=True)
            if not targets:
                return
        out_folder = self.state.project.output_folder
        if not out_folder:
            src_p = Path(self.state.project.source_folder or targets[0].path).resolve()
            out_folder = str(src_p.parent / f"{src_p.name}_output")
            self.state.set_output_folder(out_folder)

        cfg = copy.deepcopy(self.state.pipeline)
        cfg.step_order = ["resize_crop"]
        cfg.bg_removal.enabled = False
        cfg.bg_template.enabled = False
        cfg.resize_crop.enabled = True
        cfg.logo_overlay.enabled = False
        cfg.export.output_folder = str(Path(out_folder) / "resized_cropped")
        cfg.export.quality = cfg.resize_crop.quality

        self._worker = BatchWorkerThread(
            images=targets,
            config=cfg,
            db=self.state.db,
            project_id=self.state.project.id,
            project_name=self.state.project.name,
            operation_type="resize_crop",
            source_folder=self.state.project.source_folder,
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

    def _on_finished(self, summary: BatchSummary) -> None:
        self.proc_panel.show_summary(summary)
        self.state.images_changed.emit()
        self.state.history_changed.emit()
        QMessageBox.information(
            self,
            "Resize & Crop Complete",
            f"Saved {summary.succeeded}/{summary.total} image(s) to:\n{summary.output_folder}",
        )

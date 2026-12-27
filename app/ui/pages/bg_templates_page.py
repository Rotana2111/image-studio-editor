"""User-friendly Change Background (Template Studio) page with visual picker, alignment chips, and live preview."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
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
from app.models.templates import BackgroundTemplate
from app.processing.bg_template import apply_background_template, render_background_canvas
from app.ui.app_state import AppState
from app.ui.theme import pil_to_qpixmap
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.collapsible_section import CollapsibleSection
from app.ui.widgets.processing_panel import ProcessingPanel
from app.ui.widgets.quick_folder_bar import QuickFolderBar


class BgTemplatesPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._templates: List[BackgroundTemplate] = []
        self._worker: Optional[BatchWorkerThread] = None
        self._syncing = False
        self._cached_cutout_path: str = ""
        self._cached_cutout_img = None

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(220)
        self._preview_timer.timeout.connect(self.render_preview)

        self._build_ui()
        self.state.templates_changed.connect(self.refresh_library)
        self.state.pipeline_changed.connect(self._sync_from_state)
        self.state.images_changed.connect(self._update_cta_label)
        self.refresh_library()
        self._sync_from_state()
        self._update_cta_label()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("Change Background")
        t.setObjectName("PageTitle")
        s = QLabel("Pick a backdrop from the library — your product is automatically cut out and positioned.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        import_btn = QPushButton("+ Add Photo Backdrop")
        import_btn.setObjectName("PrimaryButton")
        import_btn.clicked.connect(self._import_bg_images)
        solid_btn = QPushButton("+ Solid Color")
        solid_btn.clicked.connect(self._add_solid_template)
        grad_btn = QPushButton("+ Gradient")
        grad_btn.clicked.connect(self._add_gradient_template)
        del_btn = QPushButton("Delete")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete_selected_template)
        for b in (import_btn, solid_btn, grad_btn, del_btn):
            hdr.addWidget(b)
        root.addLayout(hdr)

        self.folder_bar = QuickFolderBar(self.state)
        self.folder_bar.folder_loaded.connect(self._on_preview_source_changed)
        self.folder_bar.preview_image_selected.connect(lambda _i: self._on_preview_source_changed())
        root.addWidget(self.folder_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(355)
        scroll.setMaximumWidth(430)
        left_inner = QWidget()
        ll = QVBoxLayout(left_inner)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(12)

        # Card 1: Visual Backdrop Library
        lib_card = QFrame()
        lib_card.setObjectName("Card")
        lib_lay = QVBoxLayout(lib_card)
        lib_lay.setContentsMargins(14, 12, 14, 12)
        lib_lay.setSpacing(6)

        lib_hdr = QLabel("1. Pick a Background (check multiple for variants)")
        lib_hdr.setObjectName("SectionHeader")
        lib_lay.addWidget(lib_hdr)

        self.tpl_list = QListWidget()
        self.tpl_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.tpl_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.tpl_list.setMovement(QListWidget.Movement.Static)
        self.tpl_list.setIconSize(QSize(78, 56))
        self.tpl_list.setGridSize(QSize(110, 88))
        self.tpl_list.setMinimumHeight(210)
        self.tpl_list.currentItemChanged.connect(self._on_template_selected)
        self.tpl_list.itemChanged.connect(self._on_template_checked)
        lib_lay.addWidget(self.tpl_list)
        ll.addWidget(lib_card)

        # Card 2: Simple Placement Controls
        place_card = QFrame()
        place_card.setObjectName("Card")
        pl = QVBoxLayout(place_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(10)

        p_hdr = QLabel("2. Product Placement")
        p_hdr.setObjectName("SectionHeader")
        pl.addWidget(p_hdr)

        align_row = QHBoxLayout()
        align_row.setSpacing(6)
        self.align_group = QButtonGroup(self)
        self.align_group.setExclusive(True)
        self._align_btns = {}
        for label, key in [("Center", "center"), ("Top", "top"), ("Bottom", "bottom"), ("Left", "left"), ("Right", "right")]:
            b = QPushButton(label)
            b.setObjectName("ChipButton")
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, k=key: self._set_alignment(k))
            self.align_group.addButton(b)
            self._align_btns[key] = b
            align_row.addWidget(b)
        pl.addLayout(align_row)

        sz_row = QHBoxLayout()
        sz_row.addWidget(QLabel("Product Size:"))
        self.scale_slider = QSlider(Qt.Orientation.Horizontal)
        self.scale_slider.setRange(25, 100)
        self.scale_slider.setValue(82)
        self.scale_lbl = QLabel("82%")
        self.scale_slider.valueChanged.connect(lambda v: self.scale_lbl.setText(f"{v}%"))
        self.scale_slider.sliderReleased.connect(self._push_settings)
        sz_row.addWidget(self.scale_slider, 1)
        sz_row.addWidget(self.scale_lbl)
        pl.addLayout(sz_row)

        self.shadow_chk = QCheckBox("Add soft studio drop shadow")
        self.shadow_chk.toggled.connect(self._push_settings)
        pl.addWidget(self.shadow_chk)

        self.auto_rmbg_chk = QCheckBox("Automatically remove original background first")
        self.auto_rmbg_chk.setChecked(True)
        self.auto_rmbg_chk.toggled.connect(lambda: self._schedule_preview())
        pl.addWidget(self.auto_rmbg_chk)

        self.preview_btn = QPushButton("👁  Refresh Preview")
        self.preview_btn.setObjectName("PrimaryButton")
        self.preview_btn.setMinimumHeight(36)
        self.preview_btn.clicked.connect(self.render_preview)
        pl.addWidget(self.preview_btn)
        ll.addWidget(place_card)

        # Card 3: Collapsible Advanced Settings
        adv = CollapsibleSection("Advanced Backdrop Adjustments", expanded=False)
        form = QFormLayout()
        form.setSpacing(8)

        self.fit_combo = QComboBox()
        self.fit_combo.addItem("Cover (Fill & Crop)", "cover")
        self.fit_combo.addItem("Contain (Show Whole Backdrop)", "contain")
        self.fit_combo.addItem("Stretch", "stretch")
        self.fit_combo.currentIndexChanged.connect(self._push_settings)
        form.addRow("Background Fit:", self.fit_combo)

        self.pad_spin = QSpinBox()
        self.pad_spin.setRange(0, 300)
        self.pad_spin.setSuffix(" px")
        self.pad_spin.valueChanged.connect(self._push_settings)
        form.addRow("Edge Margin:", self.pad_spin)

        self.blur_spin = QDoubleSpinBox()
        self.blur_spin.setRange(0.0, 40.0)
        self.blur_spin.setSingleStep(1.0)
        self.blur_spin.valueChanged.connect(self._push_settings)
        form.addRow("Backdrop Blur:", self.blur_spin)

        self.bright_slider = QSlider(Qt.Orientation.Horizontal)
        self.bright_slider.setRange(20, 200)
        self.bright_slider.sliderReleased.connect(self._push_settings)
        form.addRow("Brightness:", self.bright_slider)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.sliderReleased.connect(self._push_settings)
        form.addRow("Opacity:", self.opacity_slider)

        size_row = QHBoxLayout()
        self.out_w_spin = QSpinBox()
        self.out_w_spin.setRange(0, 6000)
        self.out_w_spin.setSpecialValueText("Auto")
        self.out_h_spin = QSpinBox()
        self.out_h_spin.setRange(0, 6000)
        self.out_h_spin.setSpecialValueText("Auto")
        self.out_w_spin.valueChanged.connect(self._push_settings)
        self.out_h_spin.valueChanged.connect(self._push_settings)
        size_row.addWidget(QLabel("W:"))
        size_row.addWidget(self.out_w_spin)
        size_row.addWidget(QLabel("H:"))
        size_row.addWidget(self.out_h_spin)
        form.addRow("Canvas Size:", size_row)

        adv.content_layout.addLayout(form)
        ll.addWidget(adv)
        ll.addStretch()

        scroll.setWidget(left_inner)
        splitter.addWidget(scroll)

        # Right: Live Preview + Processing Panel
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(10)

        self.viewer = BeforeAfterViewer("Live Background Composition Preview")
        rl.addWidget(self.viewer, 1)

        self.proc_panel = ProcessingPanel("Apply Background to Folder")
        self.proc_panel.start_requested.connect(self._start_batch)
        self.proc_panel.pause_requested.connect(lambda: self._worker.pause() if self._worker else None)
        self.proc_panel.resume_requested.connect(lambda: self._worker.resume() if self._worker else None)
        self.proc_panel.cancel_requested.connect(lambda: self._worker.cancel() if self._worker else None)
        rl.addWidget(self.proc_panel)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

    def _on_preview_source_changed(self) -> None:
        self._cached_cutout_path = ""
        self._cached_cutout_img = None
        if self.state.images:
            self._schedule_preview()

    def _schedule_preview(self) -> None:
        if self.state.images:
            self._preview_timer.start()

    def _update_cta_label(self) -> None:
        n = len(self.state.images)
        self.proc_panel.set_start_label(f"Apply Background ({n} images)" if n else "Apply Background to Folder")

    def refresh_library(self) -> None:
        self._templates = self.state.list_background_templates()
        selected_id = self.state.pipeline.bg_template.template_id
        checked_ids = set(self.state.pipeline.bg_template.additional_template_ids)

        self.tpl_list.blockSignals(True)
        self.tpl_list.clear()
        selected_row = 0
        for idx, tpl in enumerate(self._templates):
            preview_img = render_background_canvas(tpl, 96, 72)
            icon = QIcon(pil_to_qpixmap(preview_img))
            item = QListWidgetItem(icon, tpl.name)
            item.setData(Qt.ItemDataRole.UserRole, tpl.id)
            item.setFlags(
                item.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsEnabled
            )
            is_checked = tpl.id in checked_ids or tpl.id == selected_id
            item.setCheckState(Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked)
            self.tpl_list.addItem(item)
            if tpl.id == selected_id:
                selected_row = idx
        self.tpl_list.blockSignals(False)

        if self._templates:
            self.tpl_list.setCurrentRow(selected_row)
            if self.state.pipeline.bg_template.template_data is None:
                tpl = self._templates[selected_row]
                self.state.pipeline.bg_template.template_id = tpl.id
                self.state.pipeline.bg_template.template_data = tpl.to_dict()

    def _sync_from_state(self) -> None:
        self._syncing = True
        try:
            cfg = self.state.pipeline.bg_template
            idx = self.fit_combo.findData(cfg.fit_mode)
            if idx >= 0:
                self.fit_combo.setCurrentIndex(idx)
            btn = self._align_btns.get(cfg.alignment, self._align_btns["center"])
            btn.setChecked(True)
            self.scale_slider.setValue(int(round(cfg.product_scale * 100)))
            self.pad_spin.setValue(cfg.padding_px)
            self.blur_spin.setValue(cfg.blur_radius)
            self.bright_slider.setValue(int(round(cfg.brightness * 100)))
            self.opacity_slider.setValue(int(round(cfg.opacity * 100)))
            self.shadow_chk.setChecked(cfg.drop_shadow)
            self.out_w_spin.setValue(cfg.output_width)
            self.out_h_spin.setValue(cfg.output_height)
        finally:
            self._syncing = False

    def _set_alignment(self, align_key: str) -> None:
        if self._syncing:
            return
        self.state.pipeline.bg_template.alignment = align_key
        self.state.commit_pipeline(f"Align Product: {align_key}")
        self._schedule_preview()

    def _get_active_template(self) -> BackgroundTemplate:
        item = self.tpl_list.currentItem()
        if item:
            tid = item.data(Qt.ItemDataRole.UserRole)
            for t in self._templates:
                if t.id == tid:
                    return t
        return self._templates[0] if self._templates else BackgroundTemplate()

    def _get_checked_templates(self) -> List[BackgroundTemplate]:
        checked: List[BackgroundTemplate] = []
        for i in range(self.tpl_list.count()):
            it = self.tpl_list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                tid = it.data(Qt.ItemDataRole.UserRole)
                for t in self._templates:
                    if t.id == tid:
                        checked.append(t)
                        break
        return checked if checked else [self._get_active_template()]

    def _on_template_selected(self, current: Optional[QListWidgetItem], _prev) -> None:
        if not current or self._syncing:
            return
        tpl = self._get_active_template()
        self.state.pipeline.bg_template.template_id = tpl.id
        self.state.pipeline.bg_template.template_data = tpl.to_dict()
        self.state.commit_pipeline(f"Pick Background: {tpl.name}")
        self._schedule_preview()

    def _on_template_checked(self, _item: QListWidgetItem) -> None:
        if self._syncing:
            return
        checked = self._get_checked_templates()
        self.state.pipeline.bg_template.additional_template_ids = [t.id for t in checked if t.id is not None]
        self.state.commit_pipeline("Update Selected Backgrounds")

    def _push_settings(self) -> None:
        if self._syncing:
            return
        cfg = self.state.pipeline.bg_template
        tpl = self._get_active_template()
        cfg.template_id = tpl.id
        cfg.template_data = tpl.to_dict()
        cfg.fit_mode = self.fit_combo.currentData()
        cfg.product_scale = self.scale_slider.value() / 100.0
        cfg.padding_px = self.pad_spin.value()
        cfg.blur_radius = self.blur_spin.value()
        cfg.brightness = self.bright_slider.value() / 100.0
        cfg.opacity = self.opacity_slider.value() / 100.0
        cfg.drop_shadow = self.shadow_chk.isChecked()
        cfg.output_width = self.out_w_spin.value()
        cfg.output_height = self.out_h_spin.value()
        self.state.commit_pipeline("Update Background Settings")
        self._schedule_preview()

    def _import_bg_images(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add Background Photos", str(Path.home()), "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if not files:
            return
        for f in files:
            p = Path(f)
            self.state.db.save_background_template(
                BackgroundTemplate(name=p.stem.replace("_", " ").title(), kind="image", image_path=str(p), category="Imported")
            )
        self.state.templates_changed.emit()

    def _add_solid_template(self) -> None:
        color = QColorDialog.getColor(QColor("#F8FAFC"), self, "Choose Background Color")
        if not color.isValid():
            return
        name, ok = QInputDialog.getText(self, "Template Name", "Name:", text=f"Solid {color.name().upper()}")
        if ok and name.strip():
            self.state.db.save_background_template(
                BackgroundTemplate(name=name.strip(), kind="solid", color_hex=color.name(), category="Custom")
            )
            self.state.templates_changed.emit()

    def _add_gradient_template(self) -> None:
        c1 = QColorDialog.getColor(QColor("#FFFFFF"), self, "Gradient Start Color")
        if not c1.isValid():
            return
        c2 = QColorDialog.getColor(QColor("#CBD5E1"), self, "Gradient End Color")
        if not c2.isValid():
            return
        name, ok = QInputDialog.getText(self, "Gradient Name", "Name:", text="Custom Gradient")
        if ok and name.strip():
            self.state.db.save_background_template(
                BackgroundTemplate(
                    name=name.strip(), kind="gradient", color_hex=c1.name(), gradient_end_hex=c2.name(), category="Custom"
                )
            )
            self.state.templates_changed.emit()

    def _delete_selected_template(self) -> None:
        tpl = self._get_active_template()
        if tpl.id is None:
            return
        if QMessageBox.question(self, "Delete Background", f"Delete '{tpl.name}'?") == QMessageBox.StandardButton.Yes:
            self.state.db.delete_background_template(tpl.id)
            self.state.templates_changed.emit()

    def render_preview(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if not img:
            return
        try:
            orig = load_image_safe(img.path)
            preview_src = orig.copy()
            preview_src.thumbnail((850, 850))
            if self.auto_rmbg_chk.isChecked():
                # Cache cutout of current image so switching templates is instant!
                if self._cached_cutout_path == img.path and self._cached_cutout_img is not None:
                    fg = self._cached_cutout_img
                else:
                    fg = get_background_remover().remove_background(preview_src, self.state.pipeline.bg_removal)
                    self._cached_cutout_path = img.path
                    self._cached_cutout_img = fg
            else:
                fg = preview_src
            tpl = self._get_active_template()
            composed = apply_background_template(fg, self.state.pipeline.bg_template, override_template=tpl)
            self.viewer.set_pil_images(preview_src, composed, f"Backdrop: {tpl.name}  •  {img.filename}")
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

        selected_tpls = self._get_checked_templates()
        cfg = copy.deepcopy(self.state.pipeline)
        cfg.step_order = (["bg_removal", "bg_template"] if self.auto_rmbg_chk.isChecked() else ["bg_template"])
        cfg.bg_removal.enabled = self.auto_rmbg_chk.isChecked()
        cfg.bg_template.enabled = True
        cfg.bg_template.template_id = selected_tpls[0].id
        cfg.bg_template.template_data = selected_tpls[0].to_dict()
        cfg.resize_crop.enabled = False
        cfg.logo_overlay.enabled = False
        cfg.export.output_folder = str(Path(out_folder) / "bg_templates")

        self._worker = BatchWorkerThread(
            images=targets,
            config=cfg,
            db=self.state.db,
            project_id=self.state.project.id,
            project_name=self.state.project.name,
            operation_type="background_template",
            source_folder=self.state.project.source_folder,
            bg_templates=selected_tpls,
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
            "Backgrounds Applied",
            f"Completed {summary.succeeded}/{summary.total} images ({len(summary.output_paths)} file(s)).\n"
            f"Saved to: {summary.output_folder}",
        )

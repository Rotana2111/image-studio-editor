"""User-friendly Logo & Watermark Studio: Visual corner pad, auto-preview, reusable templates, collapsible advanced."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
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

from app.core.scanner import load_image_safe, scan_logo_folder
from app.export.batch_runner import BatchSummary, BatchWorkerThread
from app.models.project import ImageStatus
from app.models.templates import LogoAsset, LogoPlacement, LogoTemplate
from app.processing.logo_overlay import (
    apply_logo_placements,
    inspect_logo_dimensions,
    load_logo_image,
)
from app.ui.app_state import AppState
from app.ui.theme import pil_to_qpixmap
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.collapsible_section import CollapsibleSection
from app.ui.widgets.processing_panel import ProcessingPanel
from app.ui.widgets.quick_folder_bar import QuickFolderBar


class LogoStudioPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._assets: List[LogoAsset] = []
        self._logo_templates: List[LogoTemplate] = []
        self._placements: List[LogoPlacement] = []
        self._worker: Optional[BatchWorkerThread] = None
        self._syncing = False

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(160)
        self._preview_timer.timeout.connect(self.render_preview)

        self._build_ui()
        self.state.logos_changed.connect(self.refresh_libraries)
        self.state.pipeline_changed.connect(self._sync_from_state)
        self.state.images_changed.connect(self._update_cta_label)
        self.refresh_libraries()
        self._sync_from_state()
        self._update_cta_label()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("Add Brand Logos & Watermarks")
        t.setObjectName("PageTitle")
        s = QLabel("Import PNG or SVG logos, snap them to any corner, save templates, and apply to your whole folder.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        imp_folder_btn = QPushButton("+ Import Logo Folder")
        imp_folder_btn.setObjectName("PrimaryButton")
        imp_folder_btn.clicked.connect(self._import_logo_folder)
        imp_files_btn = QPushButton("+ Add Logo File")
        imp_files_btn.clicked.connect(self._import_logo_files)
        save_tpl_btn = QPushButton("💾 Save as Template")
        save_tpl_btn.setObjectName("SuccessButton")
        save_tpl_btn.clicked.connect(self._save_as_template)
        for b in (imp_folder_btn, imp_files_btn, save_tpl_btn):
            hdr.addWidget(b)
        root.addLayout(hdr)

        self.folder_bar = QuickFolderBar(self.state)
        self.folder_bar.folder_loaded.connect(self._schedule_preview)
        self.folder_bar.preview_image_selected.connect(lambda _i: self._schedule_preview())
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

        # Card 1: Logo Library
        lib_card = QFrame()
        lib_card.setObjectName("Card")
        lib_lay = QVBoxLayout(lib_card)
        lib_lay.setContentsMargins(14, 12, 14, 12)
        lib_lay.setSpacing(6)
        lib_lay.addWidget(self._hdr("1. Your Logo Library (double-click to add)"))

        self.logo_lib_list = QListWidget()
        self.logo_lib_list.setIconSize(QSize(40, 40))
        self.logo_lib_list.setMaximumHeight(115)
        self.logo_lib_list.itemDoubleClicked.connect(lambda _it: self._add_selected_logo_layer())
        lib_lay.addWidget(self.logo_lib_list)

        lib_btns = QHBoxLayout()
        add_btn = QPushButton("+ Place Selected Logo")
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self._add_selected_logo_layer)
        del_btn = QPushButton("Delete")
        del_btn.clicked.connect(self._delete_selected_asset)
        lib_btns.addWidget(add_btn, 1)
        lib_btns.addWidget(del_btn)
        lib_lay.addLayout(lib_btns)
        ll.addWidget(lib_card)

        # Card 2: Placed Logos + Visual Position Pad + Size & Opacity
        pos_card = QFrame()
        pos_card.setObjectName("Card")
        pl = QVBoxLayout(pos_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(8)
        pl.addWidget(self._hdr("2. Placed Logos (click one to position)"))

        self.layers_list = QListWidget()
        self.layers_list.setMaximumHeight(92)
        self.layers_list.currentRowChanged.connect(self._load_layer_controls)
        pl.addWidget(self.layers_list)

        l_btns = QHBoxLayout()
        self.layer_enabled_chk = QCheckBox("Visible")
        self.layer_enabled_chk.toggled.connect(self._update_active_layer)
        rem_btn = QPushButton("Remove")
        rem_btn.setObjectName("DangerButton")
        rem_btn.clicked.connect(self._remove_active_layer)
        clr_btn = QPushButton("Clear All")
        clr_btn.clicked.connect(self._clear_layers)
        l_btns.addWidget(self.layer_enabled_chk)
        l_btns.addStretch()
        l_btns.addWidget(rem_btn)
        l_btns.addWidget(clr_btn)
        pl.addLayout(l_btns)

        # Visual Position Pad
        pos_grid = QGridLayout()
        pos_grid.setSpacing(6)
        self.pos_group = QButtonGroup(self)
        self.pos_group.setExclusive(True)
        self._pos_btns = {}
        positions = [
            ("↖ Top Left", "top_left", 0, 0),
            ("↗ Top Right", "top_right", 0, 1),
            ("◎ Center", "center", 0, 2),
            ("↙ Bottom Left", "bottom_left", 1, 0),
            ("↘ Bottom Right", "bottom_right", 1, 1),
            ("⌖ Custom X/Y", "custom", 1, 2),
        ]
        for lbl, key, r, c in positions:
            b = QPushButton(lbl)
            b.setObjectName("ChipButton")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _chk=False, k=key: self._set_layer_position(k))
            self.pos_group.addButton(b)
            self._pos_btns[key] = b
            pos_grid.addWidget(b, r, c)
        pl.addLayout(pos_grid)

        # Clean Size & Opacity sliders
        sz_row = QHBoxLayout()
        sz_row.addWidget(QLabel("Size:"))
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(3, 85)
        self.size_slider.setValue(18)
        self.size_lbl = QLabel("18%")
        self.size_slider.valueChanged.connect(lambda v: self.size_lbl.setText(f"{v}%"))
        self.size_slider.sliderReleased.connect(self._update_active_layer)
        sz_row.addWidget(self.size_slider, 1)
        sz_row.addWidget(self.size_lbl)
        pl.addLayout(sz_row)

        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("Opacity:"))
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(10, 100)
        self.opacity_slider.setValue(90)
        self.opacity_lbl = QLabel("90%")
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_lbl.setText(f"{v}%"))
        self.opacity_slider.sliderReleased.connect(self._update_active_layer)
        op_row.addWidget(self.opacity_slider, 1)
        op_row.addWidget(self.opacity_lbl)
        pl.addLayout(op_row)
        ll.addWidget(pos_card)

        # Card 3: Saved Logo Templates
        tpl_card = QFrame()
        tpl_card.setObjectName("Card")
        tl = QVBoxLayout(tpl_card)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(6)
        tl.addWidget(self._hdr("3. Saved Logo Templates"))

        self.tpl_list = QListWidget()
        self.tpl_list.setMaximumHeight(95)
        self.tpl_list.itemChanged.connect(self._on_templates_checked)
        tl.addWidget(self.tpl_list)

        t_btns = QHBoxLayout()
        load_btn = QPushButton("Load Template")
        load_btn.clicked.connect(self._load_selected_template)
        del_tpl_btn = QPushButton("Delete")
        del_tpl_btn.clicked.connect(self._delete_selected_template)
        t_btns.addWidget(load_btn, 1)
        t_btns.addWidget(del_tpl_btn)
        tl.addLayout(t_btns)
        ll.addWidget(tpl_card)

        # Card 4: Collapsible Advanced Settings
        adv = CollapsibleSection("Advanced Coordinates, Margins & Multi-Template Mode", expanded=False)
        af = QFormLayout()
        af.setSpacing(8)

        xy_row = QHBoxLayout()
        self.custom_x = QSpinBox()
        self.custom_x.setRange(-2000, 10000)
        self.custom_y = QSpinBox()
        self.custom_y.setRange(-2000, 10000)
        self.custom_x.valueChanged.connect(self._update_active_layer)
        self.custom_y.valueChanged.connect(self._update_active_layer)
        xy_row.addWidget(QLabel("X:"))
        xy_row.addWidget(self.custom_x)
        xy_row.addWidget(QLabel("Y:"))
        xy_row.addWidget(self.custom_y)
        af.addRow("Custom X/Y:", xy_row)

        self.aspect_chk = QCheckBox("Maintain Logo Aspect Ratio")
        self.aspect_chk.setChecked(True)
        self.aspect_chk.toggled.connect(self._update_active_layer)
        af.addRow(self.aspect_chk)

        wh_row = QHBoxLayout()
        self.custom_w = QSpinBox()
        self.custom_w.setRange(0, 4000)
        self.custom_w.setSpecialValueText("Auto")
        self.custom_h = QSpinBox()
        self.custom_h.setRange(0, 4000)
        self.custom_h.setSpecialValueText("Auto")
        self.custom_w.valueChanged.connect(self._update_active_layer)
        self.custom_h.valueChanged.connect(self._update_active_layer)
        wh_row.addWidget(QLabel("W:"))
        wh_row.addWidget(self.custom_w)
        wh_row.addWidget(QLabel("H:"))
        wh_row.addWidget(self.custom_h)
        af.addRow("Custom W×H:", wh_row)

        m_row = QHBoxLayout()
        self.margin_x = QSpinBox()
        self.margin_x.setRange(0, 1000)
        self.margin_y = QSpinBox()
        self.margin_y.setRange(0, 1000)
        self.pad_spin = QSpinBox()
        self.pad_spin.setRange(0, 300)
        for sp in (self.margin_x, self.margin_y, self.pad_spin):
            sp.valueChanged.connect(self._update_active_layer)
        m_row.addWidget(QLabel("MX:"))
        m_row.addWidget(self.margin_x)
        m_row.addWidget(QLabel("MY:"))
        m_row.addWidget(self.margin_y)
        m_row.addWidget(QLabel("Pad:"))
        m_row.addWidget(self.pad_spin)
        af.addRow("Margins/Pad:", m_row)

        self.apply_mode_combo = QComboBox()
        self.apply_mode_combo.addItem("Combine active/checked logos on each image", "combine")
        self.apply_mode_combo.addItem("Export separate file per checked Template", "variants")
        self.apply_mode_combo.currentIndexChanged.connect(self._on_templates_checked)
        af.addRow("Multi-Template:", self.apply_mode_combo)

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

        self.viewer = BeforeAfterViewer("Logo & Watermark — Instant Preview")
        rl.addWidget(self.viewer, 1)

        self.proc_panel = ProcessingPanel("Apply Logos to Folder")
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
        self.proc_panel.set_start_label(f"Apply Logos ({n} images)" if n else "Apply Logos to Folder")

    def refresh_libraries(self) -> None:
        self._assets = self.state.list_logo_assets()
        self.logo_lib_list.clear()
        for asset in self._assets:
            icon = QIcon()
            if Path(asset.file_path).exists():
                try:
                    img = load_logo_image(asset.file_path, 44, 44, maintain_aspect=True)
                    icon = QIcon(pil_to_qpixmap(img))
                except Exception:
                    pass
            item = QListWidgetItem(icon, f"{asset.name} ({asset.file_type.upper()})")
            item.setData(Qt.ItemDataRole.UserRole, asset.id)
            self.logo_lib_list.addItem(item)

        self._logo_templates = self.state.list_logo_templates()
        checked_ids = set(self.state.pipeline.logo_overlay.selected_template_ids)
        self.tpl_list.blockSignals(True)
        self.tpl_list.clear()
        for tpl in self._logo_templates:
            it = QListWidgetItem(f"{tpl.name}  ({len(tpl.placements)} logo(s))")
            it.setData(Qt.ItemDataRole.UserRole, tpl.id)
            it.setFlags(
                it.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsEnabled
            )
            it.setCheckState(Qt.CheckState.Checked if tpl.id in checked_ids else Qt.CheckState.Unchecked)
            self.tpl_list.addItem(it)
        self.tpl_list.blockSignals(False)

    def _sync_from_state(self) -> None:
        self._syncing = True
        try:
            self._placements = self.state.pipeline.logo_overlay.get_placements()
            idx = self.apply_mode_combo.findData(self.state.pipeline.logo_overlay.apply_mode)
            if idx >= 0:
                self.apply_mode_combo.setCurrentIndex(idx)
            self._refresh_layers_list()
        finally:
            self._syncing = False

    def _refresh_layers_list(self, keep_row: int = 0) -> None:
        self.layers_list.blockSignals(True)
        self.layers_list.clear()
        for idx, p in enumerate(self._placements, start=1):
            eye = "👁" if p.enabled else "🚫"
            self.layers_list.addItem(f"{eye} {idx}. {p.logo_name or Path(p.logo_path).name} ({p.position})")
        self.layers_list.blockSignals(False)
        if self._placements:
            row = max(0, min(len(self._placements) - 1, keep_row))
            self.layers_list.setCurrentRow(row)
            self._load_layer_controls(row)

    def _load_layer_controls(self, row: int) -> None:
        if row < 0 or row >= len(self._placements):
            return
        self._syncing = True
        try:
            p = self._placements[row]
            self.layer_enabled_chk.setChecked(p.enabled)
            btn = self._pos_btns.get(p.position, self._pos_btns["bottom_right"])
            btn.setChecked(True)
            self.custom_x.setValue(p.custom_x)
            self.custom_y.setValue(p.custom_y)
            self.size_slider.setValue(int(round(p.scale_percent)))
            self.aspect_chk.setChecked(p.maintain_aspect)
            self.custom_w.setValue(p.custom_width)
            self.custom_h.setValue(p.custom_height)
            self.opacity_slider.setValue(int(round(p.opacity * 100)))
            self.margin_x.setValue(p.margin_x)
            self.margin_y.setValue(p.margin_y)
            self.pad_spin.setValue(p.padding)
        finally:
            self._syncing = False

    def _commit_placements(self, label: str = "Update Logos") -> None:
        self.state.pipeline.logo_overlay.placements = [p.to_dict() for p in self._placements]
        self.state.commit_pipeline(label)
        self._schedule_preview()

    def _set_layer_position(self, pos_key: str) -> None:
        if self._syncing:
            return
        row = self.layers_list.currentRow()
        if 0 <= row < len(self._placements):
            self._placements[row].position = pos_key
            self._refresh_layers_list(keep_row=row)
            self._commit_placements(f"Move Logo: {pos_key}")

    def _update_active_layer(self) -> None:
        if self._syncing:
            return
        row = self.layers_list.currentRow()
        if row < 0 or row >= len(self._placements):
            return
        p = self._placements[row]
        p.enabled = self.layer_enabled_chk.isChecked()
        p.custom_x = self.custom_x.value()
        p.custom_y = self.custom_y.value()
        p.scale_percent = float(self.size_slider.value())
        p.maintain_aspect = self.aspect_chk.isChecked()
        p.custom_width = self.custom_w.value()
        p.custom_height = self.custom_h.value()
        p.opacity = self.opacity_slider.value() / 100.0
        p.margin_x = self.margin_x.value()
        p.margin_y = self.margin_y.value()
        p.padding = self.pad_spin.value()
        self._refresh_layers_list(keep_row=row)
        self._commit_placements("Edit Logo Placement")

    def _import_logo_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Import Folder of Logos", str(Path.home()))
        if not folder:
            return
        files = scan_logo_folder(folder)
        if not files:
            QMessageBox.information(self, "No Logos Found", "No PNG, SVG, WebP, or JPG files found in that folder.")
            return
        self._register_logo_files([str(p) for p in files])

    def _import_logo_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add Logo Files", str(Path.home()), "Logos (*.png *.svg *.webp *.jpg *.jpeg)"
        )
        if files:
            self._register_logo_files(files)

    def _register_logo_files(self, paths: List[str]) -> None:
        added = 0
        for f in paths:
            p = Path(f)
            try:
                w, h = inspect_logo_dimensions(str(p))
                self.state.db.add_logo_asset(
                    LogoAsset(name=p.stem.replace("_", " ").title(), file_path=str(p), file_type=p.suffix.lstrip(".").lower(), width=w, height=h)
                )
                added += 1
            except Exception:
                pass
        self.state.logos_changed.emit()
        QMessageBox.information(self, "Logos Imported", f"Added {added} logo(s) to your library.")

    def _add_selected_logo_layer(self) -> None:
        item = self.logo_lib_list.currentItem()
        if not item:
            if self.logo_lib_list.count() > 0:
                self.logo_lib_list.setCurrentRow(0)
                item = self.logo_lib_list.currentItem()
            else:
                QMessageBox.information(self, "Import Logos First", "Click '+ Import Logo Folder' or '+ Add Logo File' first.")
                return
        aid = item.data(Qt.ItemDataRole.UserRole)
        asset = next((a for a in self._assets if a.id == aid), None)
        if not asset:
            return
        corners = ["bottom_right", "top_left", "top_right", "bottom_left", "center"]
        pos = corners[len(self._placements) % len(corners)]
        self._placements.append(
            LogoPlacement(logo_path=asset.file_path, logo_name=asset.name, position=pos, scale_percent=18.0, opacity=0.92, margin_x=24, margin_y=24)
        )
        self._refresh_layers_list(keep_row=len(self._placements) - 1)
        self._commit_placements(f"Add Logo: {asset.name}")

    def _remove_active_layer(self) -> None:
        row = self.layers_list.currentRow()
        if 0 <= row < len(self._placements):
            self._placements.pop(row)
            self._refresh_layers_list(keep_row=max(0, row - 1))
            self._commit_placements("Remove Logo")

    def _clear_layers(self) -> None:
        self._placements.clear()
        self._refresh_layers_list()
        self._commit_placements("Clear Logos")

    def _delete_selected_asset(self) -> None:
        item = self.logo_lib_list.currentItem()
        if item:
            self.state.db.delete_logo_asset(item.data(Qt.ItemDataRole.UserRole))
            self.state.logos_changed.emit()

    def _save_as_template(self) -> None:
        if not self._placements:
            QMessageBox.warning(self, "No Logos Placed", "Place at least one logo before saving a template.")
            return
        name, ok = QInputDialog.getText(self, "Save Logo Template", "Template Name:", text="Brand Watermark")
        if ok and name.strip():
            self.state.db.save_logo_template(LogoTemplate(name=name.strip(), placements=copy.deepcopy(self._placements)))
            self.state.logos_changed.emit()

    def _load_selected_template(self) -> None:
        item = self.tpl_list.currentItem()
        if not item:
            return
        tpl = self.state.db.get_logo_template(item.data(Qt.ItemDataRole.UserRole))
        if tpl:
            self._placements = copy.deepcopy(tpl.placements)
            self._refresh_layers_list()
            self._commit_placements(f"Load Template: {tpl.name}")

    def _delete_selected_template(self) -> None:
        item = self.tpl_list.currentItem()
        if item and QMessageBox.question(self, "Delete Template", "Delete selected logo template?") == QMessageBox.StandardButton.Yes:
            self.state.db.delete_logo_template(item.data(Qt.ItemDataRole.UserRole))
            self.state.logos_changed.emit()

    def _get_checked_logo_templates(self) -> List[LogoTemplate]:
        checked: List[LogoTemplate] = []
        for i in range(self.tpl_list.count()):
            it = self.tpl_list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                tid = it.data(Qt.ItemDataRole.UserRole)
                tpl = next((t for t in self._logo_templates if t.id == tid), None)
                if tpl:
                    checked.append(tpl)
        return checked

    def _on_templates_checked(self) -> None:
        if self._syncing:
            return
        checked = self._get_checked_logo_templates()
        self.state.pipeline.logo_overlay.selected_template_ids = [t.id for t in checked if t.id is not None]
        self.state.pipeline.logo_overlay.apply_mode = self.apply_mode_combo.currentData()
        self.state.commit_pipeline("Update Logo Templates")
        self._schedule_preview()

    def _effective_preview_placements(self) -> List[LogoPlacement]:
        if self._placements:
            return self._placements
        merged: List[LogoPlacement] = []
        for t in self._get_checked_logo_templates():
            merged.extend(t.placements)
        return merged

    def render_preview(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if not img:
            return
        try:
            orig = load_image_safe(img.path)
            preview_src = orig.copy()
            preview_src.thumbnail((950, 950))
            placements = self._effective_preview_placements()
            out = apply_logo_placements(preview_src, placements) if placements else preview_src
            active_n = len([p for p in placements if p.enabled])
            self.viewer.set_pil_images(preview_src, out, f"{active_n} logo(s) placed on {img.filename}")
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

        checked_tpls = self._get_checked_logo_templates()
        mode = self.apply_mode_combo.currentData()
        combined = list(self._placements)
        if not combined and checked_tpls:
            for t in checked_tpls:
                combined.extend(t.placements)

        if not combined and not checked_tpls:
            QMessageBox.warning(self, "No Logos Placed", "Double-click a logo from your library (or check a template) first.")
            return

        cfg = copy.deepcopy(self.state.pipeline)
        cfg.step_order = ["logo_overlay"]
        cfg.bg_removal.enabled = False
        cfg.bg_template.enabled = False
        cfg.resize_crop.enabled = False
        cfg.logo_overlay.enabled = True
        cfg.logo_overlay.apply_mode = mode
        cfg.logo_overlay.placements = [p.to_dict() for p in combined]
        cfg.export.output_folder = str(Path(out_folder) / "logo_overlay")

        self._worker = BatchWorkerThread(
            images=targets,
            config=cfg,
            db=self.state.db,
            project_id=self.state.project.id,
            project_name=self.state.project.name,
            operation_type="logo_overlay",
            source_folder=self.state.project.source_folder,
            logo_templates=checked_tpls if mode == "variants" else [],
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
            "Logos Applied",
            f"Completed {summary.succeeded}/{summary.total} image(s) ({len(summary.output_paths)} file(s)).\n"
            f"Saved to: {summary.output_folder}",
        )

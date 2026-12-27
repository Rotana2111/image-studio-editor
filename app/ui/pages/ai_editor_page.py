"""AI Image Editor — Full 4-Panel Non-Destructive Workspace (Tools | Interactive Canvas | Layers & AI | Versions)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.ai.bg_remover import get_background_remover
from app.ai.enhancer import EnhanceConfig, enhance_image
from app.ai.generative_engine import apply_reference_images, get_generative_engine
from app.ai.inpainting import InpaintConfig, inpaint_image
from app.core.scanner import load_image_safe
from app.export.exporter import save_generated_version
from app.models.pipeline import BgRemovalConfig
from app.processing.layer_engine import LayerDocument
from app.ui.app_state import AppState
from app.ui.theme import pil_to_qpixmap
from app.ui.widgets.export_dialog import ExportImageDialog
from app.ui.widgets.interactive_canvas import InteractiveStudioCanvas


class AIImageEditorPage(QWidget):
    """Professional 4-panel creative workspace with Layers, Masks, Transforms, Reference Images, and AI Actions."""

    fullscreen_requested = Signal()

    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self.doc = LayerDocument()
        self._references: List[Tuple[str, Image.Image, str, float]] = []
        self._syncing_layers = False
        self._build_ui()

        self.state.editor_image_sent.connect(self.load_pil_image)
        self.state.current_preview_image_changed.connect(self._on_project_image_selected)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        t = QLabel("AI Image Editor")
        t.setObjectName("PageTitle")
        hdr.addWidget(t)
        hdr.addStretch()

        self.undo_doc_btn = QPushButton("↶ Undo Edit")
        self.undo_doc_btn.clicked.connect(self._undo_doc)
        self.redo_doc_btn = QPushButton("↷ Redo Edit")
        self.redo_doc_btn.clicked.connect(self._redo_doc)
        self.save_ver_btn = QPushButton("💾 Save Version")
        self.save_ver_btn.clicked.connect(self._save_version_file)
        self.export_btn = QPushButton("Export Image...")
        self.export_btn.setObjectName("PrimaryButton")
        self.export_btn.clicked.connect(self._open_export_dialog)

        for b in (self.undo_doc_btn, self.redo_doc_btn, self.save_ver_btn, self.export_btn):
            hdr.addWidget(b)
        root.addLayout(hdr)

        # Main 3-column horizontal splitter (Left Tools | Center Canvas | Right Inspector)
        main_split = QSplitter(Qt.Orientation.Horizontal)

        # ---- LEFT PANEL: Import, Transforms, Quick AI Actions ----
        left_panel = QFrame()
        left_panel.setObjectName("Card")
        left_panel.setFixedWidth(210)
        ll = QVBoxLayout(left_panel)
        ll.setContentsMargins(10, 12, 10, 12)
        ll.setSpacing(8)

        ll.addWidget(self._sec("FILE & IMPORT"))
        imp_btn = QPushButton("📂  Import Image")
        imp_btn.setObjectName("PrimaryButton")
        imp_btn.clicked.connect(self._import_image_dialog)
        ll.addWidget(imp_btn)

        from_proj_btn = QPushButton("🖼  Load Active Project Img")
        from_proj_btn.clicked.connect(self._load_from_active_project)
        ll.addWidget(from_proj_btn)

        ll.addWidget(self._sec("TRANSFORM"))
        r90 = QPushButton("↻  Rotate 90° Right")
        r90.clicked.connect(lambda: self._transform("rot90"))
        rl90 = QPushButton("↺  Rotate 90° Left")
        rl90.clicked.connect(lambda: self._transform("rot-90"))
        fh = QPushButton("⇄  Flip Horizontal")
        fh.clicked.connect(lambda: self._transform("fliph"))
        fv = QPushButton("⇅  Flip Vertical")
        fv.clicked.connect(lambda: self._transform("flipv"))
        crop_sel = QPushButton("✂  Crop to Selection")
        crop_sel.clicked.connect(self._crop_to_selection)
        for b in (r90, rl90, fh, fv, crop_sel):
            ll.addWidget(b)

        ll.addWidget(self._sec("QUICK AI ACTIONS"))
        rm_bg = QPushButton("✨  AI Remove BG")
        rm_bg.setObjectName("SuccessButton")
        rm_bg.clicked.connect(self._quick_bg_remove)
        rm_obj = QPushButton("🪄  Remove Masked Object")
        rm_obj.clicked.connect(self._quick_mask_inpaint)
        auto_enh = QPushButton("🌟  Auto Enhance")
        auto_enh.clicked.connect(self._quick_auto_enhance)
        apply_mask_layer = QPushButton("🎭  Apply Paint as Layer Mask")
        apply_mask_layer.clicked.connect(self._apply_paint_as_layer_mask)
        for b in (rm_bg, rm_obj, auto_enh, apply_mask_layer):
            ll.addWidget(b)

        ll.addStretch()
        main_split.addWidget(left_panel)

        # ---- CENTER PANEL: Interactive Studio Canvas ----
        self.canvas = InteractiveStudioCanvas(show_mask_tools=True)
        self.canvas.image_dropped.connect(self.load_image_path)
        self.canvas.fullscreen_requested.connect(self.fullscreen_requested.emit)
        main_split.addWidget(self.canvas)

        # ---- RIGHT PANEL: Tabs (Layers | AI Prompt | References) ----
        right_tabs = QTabWidget()
        right_tabs.setMinimumWidth(300)
        right_tabs.setMaximumWidth(370)

        # Tab 1: Layers
        layers_tab = QWidget()
        ly_lay = QVBoxLayout(layers_tab)
        ly_lay.setContentsMargins(10, 10, 10, 10)
        ly_lay.setSpacing(8)

        self.layer_list = QListWidget()
        self.layer_list.currentRowChanged.connect(self._on_layer_row_selected)
        self.layer_list.itemChanged.connect(self._on_layer_vis_toggled)
        ly_lay.addWidget(self.layer_list, 1)

        l_row1 = QHBoxLayout()
        add_img_l = QPushButton("+ Image")
        add_img_l.clicked.connect(self._add_image_layer)
        add_col_l = QPushButton("+ Solid")
        add_col_l.clicked.connect(self._add_solid_layer)
        del_l = QPushButton("Delete")
        del_l.setObjectName("DangerButton")
        del_l.clicked.connect(self._delete_layer)
        for b in (add_img_l, add_col_l, del_l):
            l_row1.addWidget(b)
        ly_lay.addLayout(l_row1)

        l_row2 = QHBoxLayout()
        up_l = QPushButton("↑ Up")
        up_l.clicked.connect(lambda: self._move_layer(1))
        dn_l = QPushButton("↓ Down")
        dn_l.clicked.connect(lambda: self._move_layer(-1))
        flat_l = QPushButton("Flatten")
        flat_l.clicked.connect(self._flatten_layers)
        for b in (up_l, dn_l, flat_l):
            l_row2.addWidget(b)
        ly_lay.addLayout(l_row2)

        lf = QFormLayout()
        self.blend_combo = QComboBox()
        for m in ("normal", "multiply", "screen", "overlay"):
            self.blend_combo.addItem(m.title(), m)
        self.blend_combo.currentIndexChanged.connect(self._on_layer_blend_changed)
        lf.addRow("Blend Mode:", self.blend_combo)

        op_row = QHBoxLayout()
        self.layer_opacity = QSlider(Qt.Orientation.Horizontal)
        self.layer_opacity.setRange(0, 100)
        self.layer_opacity.setValue(100)
        self.layer_op_lbl = QLabel("100%")
        self.layer_opacity.valueChanged.connect(lambda v: self.layer_op_lbl.setText(f"{v}%"))
        self.layer_opacity.sliderReleased.connect(self._on_layer_opacity_changed)
        op_row.addWidget(self.layer_opacity, 1)
        op_row.addWidget(self.layer_op_lbl)
        lf.addRow("Opacity:", op_row)
        ly_lay.addLayout(lf)
        right_tabs.addTab(layers_tab, "Layers")

        # Tab 2: AI Prompt & Selective Edit
        ai_tab = QWidget()
        al = QVBoxLayout(ai_tab)
        al.setContentsMargins(10, 10, 10, 10)
        al.setSpacing(8)

        self.gen_status_lbl = QLabel("")
        self.gen_status_lbl.setWordWrap(True)
        self.gen_status_lbl.setObjectName("MutedLabel")
        al.addWidget(self.gen_status_lbl)

        al.addWidget(QLabel("Edit Prompt (for Generative AI backend):"))
        self.prompt_edit = QTextEdit()
        self.prompt_edit.setMaximumHeight(90)
        self.prompt_edit.setPlaceholderText("e.g. Change jacket color to navy blue, soft studio daylight...")
        al.addWidget(self.prompt_edit)

        self.strength_slider = QSlider(Qt.Orientation.Horizontal)
        self.strength_slider.setRange(10, 95)
        self.strength_slider.setValue(55)
        al.addWidget(QLabel("Edit Strength (10% – 95%):"))
        al.addWidget(self.strength_slider)

        run_ai_edit = QPushButton("✨ Run Generative Edit (uses Mask if painted)")
        run_ai_edit.setObjectName("PrimaryButton")
        run_ai_edit.clicked.connect(self._run_generative_edit)
        al.addWidget(run_ai_edit)

        al.addStretch()
        right_tabs.addTab(ai_tab, "AI Prompt")

        # Tab 3: Reference Images (Color / Style / Composition)
        ref_tab = QWidget()
        rf = QVBoxLayout(ref_tab)
        rf.setContentsMargins(10, 10, 10, 10)
        rf.setSpacing(8)

        ref_btns = QHBoxLayout()
        add_ref = QPushButton("+ Add Reference")
        add_ref.setObjectName("PrimaryButton")
        add_ref.clicked.connect(self._add_reference_image)
        clr_ref = QPushButton("Clear")
        clr_ref.clicked.connect(self._clear_references)
        ref_btns.addWidget(add_ref, 1)
        ref_btns.addWidget(clr_ref)
        rf.addLayout(ref_btns)

        self.ref_role_combo = QComboBox()
        self.ref_role_combo.addItem("Color Reference (Reinhard Lab)", "color")
        self.ref_role_combo.addItem("Style / Tone Reference (Histogram)", "style")
        self.ref_role_combo.addItem("Composition Blend Guide", "composition")
        rf.addWidget(self.ref_role_combo)

        self.ref_strength = QSlider(Qt.Orientation.Horizontal)
        self.ref_strength.setRange(10, 100)
        self.ref_strength.setValue(75)
        rf.addWidget(QLabel("Reference Influence:"))
        rf.addWidget(self.ref_strength)

        self.ref_list = QListWidget()
        self.ref_list.setIconSize(QSize(48, 48))
        rf.addWidget(self.ref_list, 1)

        apply_ref_btn = QPushButton("Apply Reference(s) as New Layer")
        apply_ref_btn.setObjectName("SuccessButton")
        apply_ref_btn.clicked.connect(self._apply_references)
        rf.addWidget(apply_ref_btn)
        right_tabs.addTab(ref_tab, "References")

        main_split.addWidget(right_tabs)
        main_split.setStretchFactor(0, 0)
        main_split.setStretchFactor(1, 1)
        main_split.setStretchFactor(2, 0)
        root.addWidget(main_split, 1)

        # ---- BOTTOM VERSION HISTORY STRIP ----
        ver_card = QFrame()
        ver_card.setObjectName("Card")
        ver_card.setFixedHeight(86)
        vl = QHBoxLayout(ver_card)
        vl.setContentsMargins(12, 6, 12, 6)
        vl.setSpacing(10)
        vl.addWidget(QLabel("Versions:"))

        self.version_list = QListWidget()
        self.version_list.setFlow(QListWidget.Flow.LeftToRight)
        self.version_list.setWrapping(False)
        self.version_list.setIconSize(QSize(48, 48))
        self.version_list.setMaximumHeight(68)
        self.version_list.currentRowChanged.connect(self._on_version_clicked)
        vl.addWidget(self.version_list, 1)
        root.addWidget(ver_card)

        self._refresh_gen_status()

    def _sec(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("NavSection")
        return lbl

    def _refresh_gen_status(self) -> None:
        ready, _b, msg = get_generative_engine().get_status()
        self.gen_status_lbl.setText(f"✓ {msg}" if ready else f"ℹ {msg}")

    def _on_project_image_selected(self, item) -> None:
        if item and not self.doc.has_document() and Path(item.path).exists():
            self.load_image_path(item.path)

    def _import_image_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Image into AI Editor", self.state.project.source_folder, "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self.load_image_path(path)

    def _load_from_active_project(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if not img or not Path(img.path).exists():
            QMessageBox.information(self, "No Project Image", "Import an image folder first or click 'Import Image'.")
            return
        self.load_image_path(img.path)

    def load_image_path(self, path: str) -> None:
        try:
            pil = load_image_safe(path)
            self.doc.load_image(pil, path=path, name=Path(path).name)
            self._refresh_all(reset_mask=True)
        except Exception as exc:
            QMessageBox.critical(self, "Import Failed", str(exc))

    def load_pil_image(self, pil_img: Image.Image, label: str = "Studio Edit") -> None:
        self.doc.load_image(pil_img, path="", name=label)
        self._refresh_all(reset_mask=True)

    def _refresh_all(self, reset_mask: bool = False) -> None:
        if not self.doc.has_document():
            return
        rendered = self.doc.render()
        self.canvas.set_images(
            rendered,
            before_pil=self.doc.original_image,
            info_text=f"{rendered.width}×{rendered.height} px  •  {len(self.doc.layers)} layer(s)  •  {len(self.doc.versions)} version(s)",
            reset_mask=reset_mask,
        )
        self._refresh_layer_list()
        self._refresh_version_strip()
        self.undo_doc_btn.setEnabled(self.doc.can_undo)
        self.redo_doc_btn.setEnabled(self.doc.can_redo)

    def _refresh_layer_list(self) -> None:
        self._syncing_layers = True
        try:
            self.layer_list.clear()
            # Display top layer at index 0 in UI list (Photoshop convention)
            for idx in range(len(self.doc.layers) - 1, -1, -1):
                layer = self.doc.layers[idx]
                mask_tag = " [Mask]" if layer.mask is not None else ""
                item = QListWidgetItem(f"{layer.name}{mask_tag}  ({int(layer.opacity * 100)}%)")
                item.setData(Qt.ItemDataRole.UserRole, idx)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                item.setCheckState(Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked)
                self.layer_list.addItem(item)
                if idx == self.doc.active_layer_index:
                    self.layer_list.setCurrentItem(item)
        finally:
            self._syncing_layers = False
        self._sync_active_layer_controls()

    def _sync_active_layer_controls(self) -> None:
        if not self.doc.layers:
            return
        idx = max(0, min(len(self.doc.layers) - 1, self.doc.active_layer_index))
        layer = self.doc.layers[idx]
        self._syncing_layers = True
        try:
            self.layer_opacity.setValue(int(round(layer.opacity * 100)))
            bidx = self.blend_combo.findData(layer.blend_mode)
            if bidx >= 0:
                self.blend_combo.setCurrentIndex(bidx)
        finally:
            self._syncing_layers = False

    def _refresh_version_strip(self) -> None:
        self.version_list.blockSignals(True)
        self.version_list.clear()
        for idx, ver in enumerate(self.doc.versions):
            th = ver.image.copy()
            th.thumbnail((48, 48), Image.Resampling.LANCZOS)
            it = QListWidgetItem(QIcon(pil_to_qpixmap(th)), f"{ver.label}\n{ver.timestamp}")
            it.setData(Qt.ItemDataRole.UserRole, idx)
            self.version_list.addItem(it)
        if self.doc.versions:
            self.version_list.setCurrentRow(len(self.doc.versions) - 1)
        self.version_list.blockSignals(False)

    def _on_version_clicked(self, row: int) -> None:
        if 0 <= row < len(self.doc.versions):
            ver = self.doc.versions[row]
            self.canvas.set_images(ver.image, before_pil=self.doc.original_image, info_text=f"Viewing Version: {ver.label} ({ver.timestamp})")

    def _selected_doc_layer_index(self) -> int:
        it = self.layer_list.currentItem()
        if it is None:
            return self.doc.active_layer_index
        return int(it.data(Qt.ItemDataRole.UserRole))

    def _on_layer_row_selected(self, _row: int) -> None:
        if self._syncing_layers:
            return
        self.doc.active_layer_index = self._selected_doc_layer_index()
        self._sync_active_layer_controls()

    def _on_layer_vis_toggled(self, item: QListWidgetItem) -> None:
        if self._syncing_layers:
            return
        idx = int(item.data(Qt.ItemDataRole.UserRole))
        self.doc.set_layer_visibility(idx, item.checkState() == Qt.CheckState.Checked)
        self._refresh_all()

    def _on_layer_opacity_changed(self) -> None:
        if self._syncing_layers or not self.doc.layers:
            return
        self.doc.set_layer_opacity(self.doc.active_layer_index, self.layer_opacity.value() / 100.0)
        self._refresh_all()

    def _on_layer_blend_changed(self) -> None:
        if self._syncing_layers or not self.doc.layers:
            return
        self.doc.set_layer_blend_mode(self.doc.active_layer_index, self.blend_combo.currentData())
        self._refresh_all()

    def _add_image_layer(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Add Image Layer", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        img = load_image_safe(path)
        if not self.doc.has_document():
            self.doc.load_image(img, path=path, name=Path(path).name)
        else:
            self.doc.add_layer(img, name=Path(path).name)
        self._refresh_all()

    def _add_solid_layer(self) -> None:
        if not self.doc.has_document():
            return
        col = QColorDialog.getColor(QColor("#FFFFFF"), self, "Choose Fill Layer Color")
        if col.isValid():
            self.doc.add_solid_layer((col.red(), col.green(), col.blue(), 255), name=f"Fill {col.name().upper()}")
            self._refresh_all()

    def _delete_layer(self) -> None:
        if self.doc.remove_layer(self.doc.active_layer_index):
            self._refresh_all()

    def _move_layer(self, delta: int) -> None:
        if self.doc.move_layer(self.doc.active_layer_index, delta):
            self._refresh_all()

    def _flatten_layers(self) -> None:
        self.doc.flatten()
        self._refresh_all()

    def _undo_doc(self) -> None:
        if self.doc.undo():
            self._refresh_all()

    def _redo_doc(self) -> None:
        if self.doc.redo():
            self._refresh_all()

    def _transform(self, kind: str) -> None:
        if not self.doc.has_document():
            return
        if kind == "rot90":
            self.doc.rotate(90)
        elif kind == "rot-90":
            self.doc.rotate(-90)
        elif kind == "fliph":
            self.doc.flip(True)
        elif kind == "flipv":
            self.doc.flip(False)
        self._refresh_all(reset_mask=True)

    def _crop_to_selection(self) -> None:
        if not self.doc.has_document():
            return
        box = self.canvas.surface.get_selection_box()
        if not box:
            QMessageBox.information(self, "No Selection", "Use the '⬚ Select' tool on the canvas to drag a crop rectangle first.")
            return
        self.doc.crop(box)
        self.canvas.surface.clear_selection()
        self._refresh_all(reset_mask=True)

    def _apply_paint_as_layer_mask(self) -> None:
        if not self.doc.has_document():
            return
        mask = self.canvas.surface.get_mask_pil()
        if mask is None or mask.getextrema()[1] == 0:
            QMessageBox.information(self, "Paint a Mask First", "Use '🖌 Mask Brush' to paint the region you want visible.")
            return
        self.doc.apply_layer_mask(self.doc.active_layer_index, mask)
        self.canvas.surface.clear_mask()
        self._refresh_all()

    def _quick_bg_remove(self) -> None:
        if not self.doc.has_document():
            return
        src = self.doc.render()
        cfg = BgRemovalConfig(engine="auto", model_name=self.state.pipeline.bg_removal.model_name)

        def _work(prog, _cancel):
            prog(35, "Running AI Background Removal...")
            return get_background_remover().remove_background(src, cfg)

        self.state.job_queue.submit(
            "AI Remove Background",
            "Editor",
            _work,
            on_complete=lambda res: (self.doc.add_layer(res, "AI Background Cutout"), self._refresh_all()),
            on_error=lambda err: QMessageBox.critical(self, "AI Error", err),
        )

    def _quick_mask_inpaint(self) -> None:
        if not self.doc.has_document():
            return
        mask = self.canvas.surface.get_mask_pil()
        if mask is None or mask.getextrema()[1] == 0:
            QMessageBox.information(self, "Paint Object First", "Select '🖌 Mask Brush' and paint over the object to remove.")
            return
        src = self.doc.render()

        def _work(prog, _cancel):
            prog(40, "Inpainting masked region...")
            return inpaint_image(src, mask, InpaintConfig())

        self.state.job_queue.submit(
            "Object Removal",
            "Inpainting",
            _work,
            on_complete=lambda res: (
                self.doc.add_layer(res, "Object Removed"),
                self.canvas.surface.clear_mask(),
                self._refresh_all(),
            ),
            on_error=lambda err: QMessageBox.critical(self, "Inpaint Error", err),
        )

    def _quick_auto_enhance(self) -> None:
        if not self.doc.has_document():
            return
        src = self.doc.render()

        def _work(prog, _cancel):
            prog(45, "Enhancing exposure, clarity & white balance...")
            out, _ = enhance_image(
                src,
                EnhanceConfig(auto_white_balance=True, contrast=1.10, vibrance=0.22, clarity=0.28, sharpen=0.32),
            )
            return out

        self.state.job_queue.submit(
            "Auto Studio Enhance",
            "Enhancement",
            _work,
            on_complete=lambda res: (self.doc.add_layer(res, "Auto Enhanced"), self._refresh_all()),
            on_error=lambda err: QMessageBox.critical(self, "Enhance Error", err),
        )

    def _add_reference_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Add Reference Image", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        pil = load_image_safe(path)
        role = self.ref_role_combo.currentData()
        strength = self.ref_strength.value() / 100.0
        self._references.append((path, pil, role, strength))
        th = pil.copy()
        th.thumbnail((48, 48))
        self.ref_list.addItem(QListWidgetItem(QIcon(pil_to_qpixmap(th)), f"{Path(path).name} [{role}]"))

    def _clear_references(self) -> None:
        self._references.clear()
        self.ref_list.clear()

    def _apply_references(self) -> None:
        if not self.doc.has_document() or not self._references:
            QMessageBox.information(self, "Add Reference", "Load an image and add at least one reference image first.")
            return
        src = self.doc.render()
        refs = [(img, role, self.ref_strength.value() / 100.0) for (_p, img, role, _s) in self._references]

        def _work(prog, _cancel):
            prog(50, "Transferring reference style/color...")
            return apply_reference_images(src, refs)

        self.state.job_queue.submit(
            "Apply Reference Style",
            "Reference",
            _work,
            on_complete=lambda res: (self.doc.add_layer(res, "Reference Applied"), self._refresh_all()),
            on_error=lambda err: QMessageBox.critical(self, "Reference Error", err),
        )

    def _run_generative_edit(self) -> None:
        if not self.doc.has_document():
            QMessageBox.information(self, "Import Image", "Import an image first.")
            return
        prompt = self.prompt_edit.toPlainText().strip()
        if not prompt:
            QMessageBox.warning(self, "Prompt Required", "Enter an editing instruction prompt first.")
            return
        src = self.doc.render()
        mask = self.canvas.surface.get_mask_pil() if self.canvas.surface.has_mask() else None
        strength = self.strength_slider.value() / 100.0

        def _work(prog, _cancel):
            prog(30, "Sending edit to Generative AI backend...")
            out, _seed = get_generative_engine().generate_image_to_image(src, prompt=prompt, strength=strength, mask=mask)
            return out

        self.state.job_queue.submit(
            "Generative AI Edit",
            "AI Edit",
            _work,
            on_complete=lambda res: (self.doc.add_layer(res, "AI Prompt Edit"), self._refresh_all()),
            on_error=lambda err: QMessageBox.warning(self, "Generative Backend Not Ready", err),
        )

    def _save_version_file(self) -> None:
        if not self.doc.has_document():
            return
        rendered = self.doc.render()
        out_path = save_generated_version(rendered, prefix="editor_version")
        self.state.db.add_generation_record(
            kind="editor_version",
            output_path=str(out_path),
            width=rendered.width,
            height=rendered.height,
            source_path=self.doc.original_path,
        )
        self.state.history_changed.emit()
        QMessageBox.information(self, "Version Saved", f"Saved non-destructive version to:\n{out_path}")

    def _open_export_dialog(self) -> None:
        if not self.doc.has_document():
            QMessageBox.information(self, "No Image", "Import an image before exporting.")
            return
        rendered = self.doc.render()
        stem = Path(self.doc.original_path).stem + "_edited" if self.doc.original_path else "ai_studio_export"
        dlg = ExportImageDialog(rendered, self.state, default_name=stem, parent=self)
        dlg.exec()

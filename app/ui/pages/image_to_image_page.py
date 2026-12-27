"""Image-to-Image Studio: Local Reference Style/Color/Composition Transfer + Generative Instruction Editing."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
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

from app.ai.generative_engine import apply_reference_images, get_generative_engine
from app.core.scanner import load_image_safe
from app.export.exporter import save_generated_version
from app.ui.app_state import AppState
from app.ui.theme import pil_to_qpixmap
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.export_dialog import ExportImageDialog


class ImageToImagePage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._source: Optional[Image.Image] = None
        self._result: Optional[Image.Image] = None
        self._source_path: str = ""
        self._references: List[Tuple[str, Image.Image, str]] = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        t = QLabel("Image to Image & Reference Transfer")
        t.setObjectName("PageTitle")
        s = QLabel("Transform photos using Color/Style/Composition reference images locally, or run prompt-guided Img2Img with a connected SD backend.")
        s.setObjectName("PageSubtitle")
        root.addWidget(t)
        root.addWidget(s)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QFrame()
        left.setObjectName("Card")
        left.setFixedWidth(365)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 12, 12, 12)
        ll.setSpacing(10)

        src_row = QHBoxLayout()
        imp_btn = QPushButton("📂  Choose Source Image")
        imp_btn.setObjectName("PrimaryButton")
        imp_btn.clicked.connect(self._pick_source)
        proj_btn = QPushButton("Active Project")
        proj_btn.clicked.connect(self._load_active)
        src_row.addWidget(imp_btn, 1)
        src_row.addWidget(proj_btn)
        ll.addLayout(src_row)

        tabs = QTabWidget()

        # Tab 1: Reference Image Transfer (100% Local & Real)
        ref_tab = QWidget()
        rl = QVBoxLayout(ref_tab)
        rl.setSpacing(8)
        rl.addWidget(QLabel("Upload 1 or more reference images (works 100% offline):"))

        r_row = QHBoxLayout()
        self.role_combo = QComboBox()
        self.role_combo.addItem("Color Palette (Reinhard Lab)", "color")
        self.role_combo.addItem("Style / Tone (Histogram)", "style")
        self.role_combo.addItem("Composition Blend", "composition")
        add_ref = QPushButton("+ Add Ref")
        add_ref.clicked.connect(self._add_reference)
        r_row.addWidget(self.role_combo, 1)
        r_row.addWidget(add_ref)
        rl.addLayout(r_row)

        self.ref_list = QListWidget()
        self.ref_list.setIconSize(QSize(48, 48))
        self.ref_list.setMaximumHeight(140)
        rl.addWidget(self.ref_list)

        clr_ref = QPushButton("Clear References")
        clr_ref.clicked.connect(self._clear_refs)
        rl.addWidget(clr_ref)

        s_row = QHBoxLayout()
        s_row.addWidget(QLabel("Strength:"))
        self.ref_strength = QSlider(Qt.Orientation.Horizontal)
        self.ref_strength.setRange(10, 100)
        self.ref_strength.setValue(80)
        self.ref_str_lbl = QLabel("80%")
        self.ref_strength.valueChanged.connect(lambda v: self.ref_str_lbl.setText(f"{v}%"))
        s_row.addWidget(self.ref_strength, 1)
        s_row.addWidget(self.ref_str_lbl)
        rl.addLayout(s_row)

        run_ref = QPushButton("🎨  Apply Reference Transfer")
        run_ref.setObjectName("PrimaryButton")
        run_ref.setMinimumHeight(38)
        run_ref.clicked.connect(self._run_reference_transfer)
        rl.addWidget(run_ref)
        rl.addStretch()
        tabs.addTab(ref_tab, "Reference Transfer")

        # Tab 2: Generative Prompt Img2Img
        gen_tab = QWidget()
        gl = QVBoxLayout(gen_tab)
        gl.setSpacing(8)
        ready, _b, msg = get_generative_engine().get_status()
        status_lbl = QLabel(f"✓ {msg}" if ready else f"⚠ {msg}")
        status_lbl.setWordWrap(True)
        status_lbl.setObjectName("MutedLabel")
        gl.addWidget(status_lbl)

        self.prompt_edit = QTextEdit()
        self.prompt_edit.setMaximumHeight(95)
        self.prompt_edit.setPlaceholderText("Instruction prompt (e.g., studio marble lighting, luxury warm reflections)...")
        gl.addWidget(self.prompt_edit)

        self.denoise_slider = QSlider(Qt.Orientation.Horizontal)
        self.denoise_slider.setRange(10, 90)
        self.denoise_slider.setValue(50)
        gl.addWidget(QLabel("Transformation Strength:"))
        gl.addWidget(self.denoise_slider)

        run_gen = QPushButton("✨  Run Generative Img2Img")
        run_gen.setObjectName("PrimaryButton")
        run_gen.setMinimumHeight(38)
        run_gen.clicked.connect(self._run_generative_img2img)
        gl.addWidget(run_gen)
        gl.addStretch()
        tabs.addTab(gen_tab, "Prompt Img2Img")

        ll.addWidget(tabs, 1)

        act = QHBoxLayout()
        send_btn = QPushButton("Send to Editor →")
        send_btn.clicked.connect(lambda: self.state.send_image_to_editor(self._result, "Img2Img Result") if self._result else None)
        exp_btn = QPushButton("💾 Export...")
        exp_btn.setObjectName("SuccessButton")
        exp_btn.clicked.connect(lambda: ExportImageDialog(self._result, self.state, "img2img_result", self).exec() if self._result else None)
        act.addWidget(send_btn)
        act.addWidget(exp_btn)
        ll.addLayout(act)
        splitter.addWidget(left)

        self.viewer = BeforeAfterViewer("Image to Image — Before / After")
        splitter.addWidget(self.viewer)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

    def _pick_source(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Choose Source Image", self.state.project.source_folder, "Images (*.png *.jpg *.jpeg *.webp)")
        if p:
            self._source_path = p
            self._source = load_image_safe(p)
            self.viewer.set_pil_images(self._source, None, f"Source: {Path(p).name}")

    def _load_active(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if img and Path(img.path).exists():
            self._source_path = img.path
            self._source = load_image_safe(img.path)
            self.viewer.set_pil_images(self._source, None, f"Source: {img.filename}")

    def _add_reference(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select Reference Image", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not p:
            return
        im = load_image_safe(p)
        role = self.role_combo.currentData()
        self._references.append((p, im, role))
        th = im.copy()
        th.thumbnail((48, 48))
        self.ref_list.addItem(QListWidgetItem(QIcon(pil_to_qpixmap(th)), f"{Path(p).name}  [{role}]"))

    def _clear_refs(self) -> None:
        self._references.clear()
        self.ref_list.clear()

    def _run_reference_transfer(self) -> None:
        if self._source is None or not self._references:
            QMessageBox.information(self, "Missing Images", "Choose a source image and add at least one reference image.")
            return
        src = self._source.copy()
        strength = self.ref_strength.value() / 100.0
        refs = [(im, role, strength) for (_p, im, role) in self._references]

        def _work(prog, _cancel):
            prog(45, "Applying reference color/style transfer...")
            res = apply_reference_images(src, refs)
            saved = save_generated_version(res, prefix="ref_transfer")
            return res, str(saved)

        def _done(payload):
            res, saved = payload
            self._result = res
            self.viewer.set_pil_images(src, res, f"✓ Applied {len(refs)} reference(s) • saved {Path(saved).name}")
            self.state.db.add_generation_record("reference_transfer", saved, width=res.width, height=res.height, source_path=self._source_path)
            self.state.history_changed.emit()

        self.state.job_queue.submit("Reference Transfer", "Image-to-Image", _work, on_complete=_done)

    def _run_generative_img2img(self) -> None:
        if self._source is None:
            QMessageBox.information(self, "Choose Source", "Choose a source image first.")
            return
        prompt = self.prompt_edit.toPlainText().strip()
        if not prompt:
            QMessageBox.warning(self, "Prompt Required", "Enter a prompt first.")
            return
        src = self._source.copy()
        strength = self.denoise_slider.value() / 100.0

        def _work(prog, _cancel):
            prog(30, "Running generative Image-to-Image...")
            res, seed = get_generative_engine().generate_image_to_image(src, prompt=prompt, strength=strength)
            saved = save_generated_version(res, prefix="img2img")
            return res, seed, str(saved)

        def _done(payload):
            res, seed, saved = payload
            self._result = res
            self.viewer.set_pil_images(src, res, f"✓ Generated (Seed {seed})")
            self.state.db.add_generation_record("image_to_image", saved, prompt=prompt, seed=seed, width=res.width, height=res.height, source_path=self._source_path)
            self.state.history_changed.emit()

        self.state.job_queue.submit(
            "Generative Img2Img",
            "Generative",
            _work,
            on_complete=_done,
            on_error=lambda e: QMessageBox.warning(self, "Generative Backend Notice", e),
        )

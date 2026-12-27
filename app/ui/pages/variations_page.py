"""Image Variations Studio: Generate seeded studio lighting, color, and mood variations with optional reference."""

from __future__ import annotations

import random
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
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
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.ai.generative_engine import generate_local_variations
from app.core.scanner import load_image_safe
from app.export.exporter import save_generated_version
from app.ui.app_state import AppState
from app.ui.theme import pil_to_qpixmap
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.export_dialog import ExportImageDialog


class VariationsPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._source: Optional[Image.Image] = None
        self._ref: Optional[Image.Image] = None
        self._source_path: str = ""
        self._variants: List[Tuple[str, Image.Image, int, str]] = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        t = QLabel("Image Variations Studio")
        t.setObjectName("PageTitle")
        s = QLabel("Generate multiple seeded lighting, tone, and commercial color variations from a single product photo.")
        s.setObjectName("PageSubtitle")
        root.addWidget(t)
        root.addWidget(s)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QFrame()
        left.setObjectName("Card")
        left.setFixedWidth(330)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 14)
        ll.setSpacing(10)

        imp_btn = QPushButton("📂  Choose Source Image")
        imp_btn.setObjectName("PrimaryButton")
        imp_btn.setMinimumHeight(38)
        imp_btn.clicked.connect(self._pick_source)
        ll.addWidget(imp_btn)

        proj_btn = QPushButton("Load Active Project Image")
        proj_btn.clicked.connect(self._load_active)
        ll.addWidget(proj_btn)

        ref_row = QHBoxLayout()
        ref_btn = QPushButton("+ Optional Color Reference")
        ref_btn.clicked.connect(self._pick_ref)
        clr_ref = QPushButton("Clear")
        clr_ref.clicked.connect(self._clear_ref)
        ref_row.addWidget(ref_btn, 1)
        ref_row.addWidget(clr_ref)
        ll.addLayout(ref_row)

        self.ref_lbl = QLabel("Reference: None")
        self.ref_lbl.setObjectName("MutedLabel")
        ll.addWidget(self.ref_lbl)

        form = QFormLayout()
        self.count_spin = QSpinBox()
        self.count_spin.setRange(2, 6)
        self.count_spin.setValue(4)
        form.addRow("Variations:", self.count_spin)

        self.strength_sl = QSlider(Qt.Orientation.Horizontal)
        self.strength_sl.setRange(20, 100)
        self.strength_sl.setValue(60)
        form.addRow("Variation Strength:", self.strength_sl)

        seed_row = QHBoxLayout()
        self.seed_spin = QSpinBox()
        self.seed_spin.setRange(1, 999999)
        self.seed_spin.setValue(42)
        rnd = QPushButton("🎲")
        rnd.setFixedWidth(34)
        rnd.clicked.connect(lambda: self.seed_spin.setValue(random.randint(1, 999999)))
        seed_row.addWidget(self.seed_spin, 1)
        seed_row.addWidget(rnd)
        form.addRow("Seed:", seed_row)
        ll.addLayout(form)

        self.gen_btn = QPushButton("✨  Generate Variations")
        self.gen_btn.setObjectName("PrimaryButton")
        self.gen_btn.setMinimumHeight(42)
        self.gen_btn.clicked.connect(self._run_variations)
        ll.addWidget(self.gen_btn)

        send_btn = QPushButton("Send Selected to AI Editor →")
        send_btn.clicked.connect(self._send_selected)
        exp_btn = QPushButton("💾  Export Selected Variation...")
        exp_btn.setObjectName("SuccessButton")
        exp_btn.clicked.connect(self._export_selected)
        ll.addWidget(send_btn)
        ll.addWidget(exp_btn)
        ll.addStretch()
        splitter.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(10)

        self.viewer = BeforeAfterViewer("Variation Comparison — Before / After")
        rl.addWidget(self.viewer, 1)

        self.var_list = QListWidget()
        self.var_list.setFlow(QListWidget.Flow.LeftToRight)
        self.var_list.setIconSize(QSize(110, 110))
        self.var_list.setMaximumHeight(150)
        self.var_list.currentRowChanged.connect(self._on_variant_selected)
        rl.addWidget(self.var_list)

        splitter.addWidget(right)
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

    def _pick_ref(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Color Reference", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if p:
            self._ref = load_image_safe(p)
            self.ref_lbl.setText(f"Reference: {Path(p).name}")

    def _clear_ref(self) -> None:
        self._ref = None
        self.ref_lbl.setText("Reference: None")

    def _run_variations(self) -> None:
        if self._source is None:
            self._load_active()
        if self._source is None:
            QMessageBox.information(self, "Choose Image", "Choose a source image first.")
            return
        src = self._source.copy()
        ref = self._ref.copy() if self._ref is not None else None
        count = self.count_spin.value()
        strength = self.strength_sl.value() / 100.0
        seed = self.seed_spin.value()
        self.gen_btn.setEnabled(False)

        def _work(prog, _cancel):
            prog(30, f"Generating {count} variations...")
            raw = generate_local_variations(src, count=count, strength=strength, seed=seed, reference_image=ref)
            saved = []
            for label, im, s_val in raw:
                out_p = save_generated_version(im, prefix="variation")
                saved.append((label, im, s_val, str(out_p)))
            return saved

        def _done(items):
            self._variants = items
            self.var_list.clear()
            for label, im, s_val, out_p in items:
                th = im.copy()
                th.thumbnail((110, 110))
                self.var_list.addItem(QListWidgetItem(QIcon(pil_to_qpixmap(th)), label))
                self.state.db.add_generation_record(
                    kind="variation", output_path=out_p, prompt=label, seed=s_val, width=im.width, height=im.height, source_path=self._source_path
                )
            if self.var_list.count() > 0:
                self.var_list.setCurrentRow(0)
            self.state.history_changed.emit()
            self.gen_btn.setEnabled(True)

        self.state.job_queue.submit(
            f"Generate {count} Variations",
            "Variations",
            _work,
            on_complete=_done,
            on_error=lambda e: (self.gen_btn.setEnabled(True), QMessageBox.critical(self, "Error", e)),
        )

    def _on_variant_selected(self, row: int) -> None:
        if 0 <= row < len(self._variants):
            label, im, _s, _p = self._variants[row]
            self.viewer.set_pil_images(self._source, im, f"Variation: {label}")

    def _send_selected(self) -> None:
        row = self.var_list.currentRow()
        if 0 <= row < len(self._variants):
            self.state.send_image_to_editor(self._variants[row][1], self._variants[row][0])

    def _export_selected(self) -> None:
        row = self.var_list.currentRow()
        if 0 <= row < len(self._variants):
            ExportImageDialog(self._variants[row][1], self.state, f"variation_{self._variants[row][2]}", self).exec()

"""Text-to-Image Studio: Natural language prompt, enhancer, negative prompt, aspect ratio, seed, and history."""

from __future__ import annotations

import random
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.ai.generative_engine import (
    PROMPT_STYLE_PRESETS,
    enhance_prompt,
    get_generative_engine,
)
from app.config import ASPECT_RATIO_PRESETS
from app.export.exporter import save_generated_version
from app.ui.app_state import AppState
from app.ui.theme import pil_to_qpixmap
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.export_dialog import ExportImageDialog


class TextToImagePage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._generated: List[Tuple[Image.Image, int, str]] = []
        self._build_ui()
        self.refresh_status()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("Text to Image")
        t.setObjectName("PageTitle")
        s = QLabel("Generate studio visuals from natural language prompts using a connected local SD WebUI, Diffusers, or Image API.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        cfg_btn = QPushButton("⚙ Configure Backend")
        cfg_btn.clicked.connect(lambda: self.state.navigate_requested.emit("settings"))
        hdr.addWidget(cfg_btn)
        root.addLayout(hdr)

        # Honest backend status banner (never fakes output!)
        self.status_banner = QLabel("")
        self.status_banner.setWordWrap(True)
        self.status_banner.setStyleSheet(
            "background-color: rgba(99, 102, 241, 0.14); border: 1px solid rgba(99, 102, 241, 0.4); "
            "border-radius: 8px; padding: 10px 14px; color: #E2E8F0;"
        )
        root.addWidget(self.status_banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Prompt Controls
        left = QFrame()
        left.setObjectName("Card")
        left.setFixedWidth(365)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 14)
        ll.setSpacing(10)

        p_hdr = QHBoxLayout()
        p_hdr.addWidget(QLabel("Prompt:"))
        p_hdr.addStretch()
        self.style_combo = QComboBox()
        for k in PROMPT_STYLE_PRESETS:
            self.style_combo.addItem(k, k)
        p_hdr.addWidget(self.style_combo)
        enh_btn = QPushButton("✨ Enhance")
        enh_btn.clicked.connect(self._enhance_prompt_text)
        p_hdr.addWidget(enh_btn)
        ll.addLayout(p_hdr)

        self.prompt_edit = QTextEdit()
        self.prompt_edit.setMaximumHeight(110)
        self.prompt_edit.setPlaceholderText("Describe your product scene, lighting, background, and camera angle...")
        ll.addWidget(self.prompt_edit)

        ll.addWidget(QLabel("Negative Prompt (things to avoid):"))
        self.neg_edit = QTextEdit()
        self.neg_edit.setMaximumHeight(64)
        self.neg_edit.setPlainText("blurry, low quality, distorted, watermark, text artifacts")
        ll.addWidget(self.neg_edit)

        form = QFormLayout()
        self.aspect_combo = QComboBox()
        for lbl, w, h in ASPECT_RATIO_PRESETS:
            self.aspect_combo.addItem(lbl, (w, h))
        form.addRow("Aspect & Size:", self.aspect_combo)

        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 4)
        self.count_spin.setValue(1)
        form.addRow("Image Count:", self.count_spin)

        self.steps_spin = QSpinBox()
        self.steps_spin.setRange(8, 60)
        self.steps_spin.setValue(25)
        form.addRow("Steps:", self.steps_spin)

        seed_row = QHBoxLayout()
        self.seed_spin = QSpinBox()
        self.seed_spin.setRange(-1, 999999999)
        self.seed_spin.setValue(-1)
        self.seed_spin.setSpecialValueText("Random (-1)")
        rnd_btn = QPushButton("🎲")
        rnd_btn.setFixedWidth(34)
        rnd_btn.clicked.connect(lambda: self.seed_spin.setValue(random.randint(1, 9999999)))
        seed_row.addWidget(self.seed_spin, 1)
        seed_row.addWidget(rnd_btn)
        form.addRow("Seed:", seed_row)
        ll.addLayout(form)

        self.gen_btn = QPushButton("✨  Generate Image(s)")
        self.gen_btn.setObjectName("PrimaryButton")
        self.gen_btn.setMinimumHeight(42)
        self.gen_btn.clicked.connect(self._run_generate)
        ll.addWidget(self.gen_btn)

        act = QHBoxLayout()
        send_btn = QPushButton("Send to Editor →")
        send_btn.clicked.connect(self._send_selected_to_editor)
        exp_btn = QPushButton("💾 Export...")
        exp_btn.clicked.connect(self._export_selected)
        act.addWidget(send_btn)
        act.addWidget(exp_btn)
        ll.addLayout(act)
        ll.addStretch()
        splitter.addWidget(left)

        # Right: Large Preview + Generated Batch Strip
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(10)

        self.viewer = BeforeAfterViewer("Generated Image Preview")
        rl.addWidget(self.viewer, 1)

        self.gallery = QListWidget()
        self.gallery.setFlow(QListWidget.Flow.LeftToRight)
        self.gallery.setIconSize(QSize(96, 96))
        self.gallery.setMaximumHeight(130)
        self.gallery.currentRowChanged.connect(self._on_gallery_select)
        rl.addWidget(self.gallery)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

    def refresh_status(self) -> None:
        ready, _backend, msg = get_generative_engine().get_status()
        if ready:
            self.status_banner.setText(f"✓  Backend Active: {msg}")
            self.status_banner.setStyleSheet(
                "background-color: rgba(16, 185, 129, 0.14); border: 1px solid rgba(16, 185, 129, 0.45); "
                "border-radius: 8px; padding: 10px 14px; color: #A7F3D0;"
            )
        else:
            self.status_banner.setText(f"⚠  Generative Backend Required: {msg}")
            self.status_banner.setStyleSheet(
                "background-color: rgba(245, 158, 11, 0.14); border: 1px solid rgba(245, 158, 11, 0.45); "
                "border-radius: 8px; padding: 10px 14px; color: #FDE68A;"
            )

    def _enhance_prompt_text(self) -> None:
        cur = self.prompt_edit.toPlainText().strip()
        style = self.style_combo.currentData()
        self.prompt_edit.setPlainText(enhance_prompt(cur, style))

    def _run_generate(self) -> None:
        self.refresh_status()
        prompt = self.prompt_edit.toPlainText().strip()
        if not prompt:
            QMessageBox.warning(self, "Prompt Required", "Enter a prompt describing the image to generate.")
            return
        neg = self.neg_edit.toPlainText().strip()
        w, h = self.aspect_combo.currentData()
        count = self.count_spin.value()
        steps = self.steps_spin.value()
        seed = self.seed_spin.value()

        self.gen_btn.setEnabled(False)

        def _work(prog, _cancel):
            prog(25, f"Generating {count} image(s) ({w}×{h})...")
            imgs = get_generative_engine().generate_text_to_image(
                prompt=prompt, negative_prompt=neg, width=w, height=h, steps=steps, seed=seed, batch_count=count
            )
            saved_items = []
            for im, s_val in imgs:
                path = save_generated_version(im, prefix="txt2img")
                saved_items.append((im, s_val, str(path)))
            return saved_items

        def _done(items):
            for im, s_val, path in items:
                self._generated.insert(0, (im, s_val, path))
                th = im.copy()
                th.thumbnail((96, 96))
                self.gallery.insertItem(0, QListWidgetItem(QIcon(pil_to_qpixmap(th)), f"Seed {s_val}"))
                self.state.db.add_generation_record(
                    kind="text_to_image", output_path=path, prompt=prompt, seed=s_val, width=im.width, height=im.height
                )
            if self.gallery.count() > 0:
                self.gallery.setCurrentRow(0)
            self.state.history_changed.emit()
            self.gen_btn.setEnabled(True)

        def _err(msg):
            self.gen_btn.setEnabled(True)
            QMessageBox.warning(self, "Text-to-Image Backend Notice", msg)

        self.state.job_queue.submit("Text to Image", "Generative", _work, on_complete=_done, on_error=_err)

    def _on_gallery_select(self, row: int) -> None:
        if 0 <= row < len(self._generated):
            im, s_val, path = self._generated[row]
            self.viewer.set_pil_images(None, im, f"Seed: {s_val}  •  {im.width}×{im.height}  •  {Path(path).name}")

    def _send_selected_to_editor(self) -> None:
        row = self.gallery.currentRow()
        if 0 <= row < len(self._generated):
            self.state.send_image_to_editor(self._generated[row][0], f"Generated Seed {self._generated[row][1]}")

    def _export_selected(self) -> None:
        row = self.gallery.currentRow()
        if 0 <= row < len(self._generated):
            ExportImageDialog(self._generated[row][0], self.state, f"txt2img_{self._generated[row][1]}", self).exec()

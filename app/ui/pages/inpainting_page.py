"""AI Inpainting & Outpainting Studio page."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.ai.generative_engine import get_generative_engine
from app.ai.inpainting import InpaintConfig, inpaint_image, outpaint_image
from app.core.scanner import load_image_safe
from app.export.exporter import save_generated_version
from app.ui.app_state import AppState
from app.ui.widgets.export_dialog import ExportImageDialog
from app.ui.widgets.interactive_canvas import InteractiveStudioCanvas


class InpaintingPage(QWidget):
    """Unified AI Inpainting (selective fill/replace) & Outpainting (canvas expansion)."""

    fullscreen_requested = Signal()

    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._original: Optional[Image.Image] = None
        self._current: Optional[Image.Image] = None
        self._source_path: str = ""
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        t = QLabel("AI Inpainting & Outpainting")
        t.setObjectName("PageTitle")
        s = QLabel("Paint regions to fill or replace with AI, or seamlessly extend image borders via Outpainting.")
        s.setObjectName("PageSubtitle")
        root.addWidget(t)
        root.addWidget(s)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QFrame()
        left.setObjectName("Card")
        left.setFixedWidth(325)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 12, 12, 12)
        ll.setSpacing(10)

        imp_btn = QPushButton("📂  Import Image")
        imp_btn.setObjectName("PrimaryButton")
        imp_btn.setMinimumHeight(36)
        imp_btn.clicked.connect(self._import_image)
        ll.addWidget(imp_btn)

        tabs = QTabWidget()

        # Tab 1: Inpainting / Replacement
        inp_tab = QWidget()
        il = QVBoxLayout(inp_tab)
        il.setSpacing(8)
        il.addWidget(QLabel("Paint the target region on the canvas:"))
        self.prompt_edit = QTextEdit()
        self.prompt_edit.setMaximumHeight(90)
        self.prompt_edit.setPlaceholderText(
            "Optional prompt for Generative Replacement (leave empty for local seamless fill / LaMa AI)..."
        )
        il.addWidget(self.prompt_edit)

        self.inpaint_btn = QPushButton("✨  Run Inpainting")
        self.inpaint_btn.setObjectName("PrimaryButton")
        self.inpaint_btn.setMinimumHeight(38)
        self.inpaint_btn.clicked.connect(self._run_inpaint)
        il.addWidget(self.inpaint_btn)
        il.addStretch()
        tabs.addTab(inp_tab, "Inpainting")

        # Tab 2: Outpainting
        out_tab = QWidget()
        ol = QVBoxLayout(out_tab)
        ol.setSpacing(8)
        ol.addWidget(QLabel("Expand canvas borders outward seamlessly (pixels):"))
        of = QFormLayout()
        self.exp_top = QSpinBox()
        self.exp_bottom = QSpinBox()
        self.exp_left = QSpinBox()
        self.exp_right = QSpinBox()
        for sp in (self.exp_top, self.exp_bottom, self.exp_left, self.exp_right):
            sp.setRange(0, 1200)
            sp.setSingleStep(32)
            sp.setValue(64)
            sp.setSuffix(" px")
        of.addRow("Top:", self.exp_top)
        of.addRow("Bottom:", self.exp_bottom)
        of.addRow("Left:", self.exp_left)
        of.addRow("Right:", self.exp_right)
        ol.addLayout(of)

        self.outpaint_btn = QPushButton("⤢  Run Outpainting")
        self.outpaint_btn.setObjectName("PrimaryButton")
        self.outpaint_btn.setMinimumHeight(38)
        self.outpaint_btn.clicked.connect(self._run_outpaint)
        ol.addWidget(self.outpaint_btn)
        ol.addStretch()
        tabs.addTab(out_tab, "Outpainting")

        ll.addWidget(tabs, 1)

        send_btn = QPushButton("Send to AI Editor →")
        send_btn.clicked.connect(lambda: self.state.send_image_to_editor(self._current, "Inpainted") if self._current else None)
        exp_btn = QPushButton("💾  Export Image...")
        exp_btn.setObjectName("SuccessButton")
        exp_btn.clicked.connect(lambda: ExportImageDialog(self._current, self.state, "inpaint_result", self).exec() if self._current else None)
        ll.addWidget(send_btn)
        ll.addWidget(exp_btn)
        splitter.addWidget(left)

        self.canvas = InteractiveStudioCanvas(show_mask_tools=True)
        self.canvas.select_tool("brush")
        self.canvas.image_dropped.connect(self.load_path)
        self.canvas.fullscreen_requested.connect(self.fullscreen_requested.emit)
        splitter.addWidget(self.canvas)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

    def _import_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Image", self.state.project.source_folder, "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        pil = load_image_safe(path)
        self._source_path = path
        self._original = pil.copy()
        self._current = pil.copy()
        self.canvas.set_images(self._current, before_pil=self._original, info_text=f"Loaded {Path(path).name} ({pil.width}×{pil.height})", reset_mask=True)

    def _run_inpaint(self) -> None:
        if self._current is None:
            QMessageBox.information(self, "Import Image", "Import an image first.")
            return
        mask = self.canvas.surface.get_mask_pil()
        if mask is None or mask.getextrema()[1] == 0:
            QMessageBox.information(self, "Paint Mask", "Paint the area to inpaint on the canvas first.")
            return

        src = self._current.copy()
        prompt = self.prompt_edit.toPlainText().strip()
        self.inpaint_btn.setEnabled(False)

        def _work(prog, _cancel):
            if prompt:
                ready, _b, msg = get_generative_engine().get_status()
                if not ready:
                    raise RuntimeError(f"Prompt-guided replacement needs a generative backend.\n{msg}\n\nClear the prompt to use local LaMa / Seamless Inpainting.")
                prog(35, "Running generative inpainting...")
                res, _seed = get_generative_engine().generate_image_to_image(src, prompt=prompt, strength=0.75, mask=mask)
            else:
                prog(40, "Running local AI inpainting...")
                res = inpaint_image(src, mask, InpaintConfig())
            saved = save_generated_version(res, prefix="inpainted")
            return res, str(saved)

        def _done(payload):
            res, saved = payload
            self._current = res
            self.canvas.surface.clear_mask()
            self.canvas.set_images(res, before_pil=self._original, info_text=f"✓ Inpainting complete ({Path(saved).name})")
            self.state.db.add_generation_record("inpainting", saved, prompt=prompt, width=res.width, height=res.height, source_path=self._source_path)
            self.state.history_changed.emit()
            self.inpaint_btn.setEnabled(True)

        def _err(msg):
            self.inpaint_btn.setEnabled(True)
            QMessageBox.warning(self, "Inpainting Notice", msg)

        self.state.job_queue.submit("AI Inpainting", "Inpainting", _work, on_complete=_done, on_error=_err)

    def _run_outpaint(self) -> None:
        if self._current is None:
            QMessageBox.information(self, "Import Image", "Import an image first.")
            return
        src = self._current.copy()
        t, b, l, r = self.exp_top.value(), self.exp_bottom.value(), self.exp_left.value(), self.exp_right.value()
        self.outpaint_btn.setEnabled(False)

        def _work(prog, _cancel):
            prog(45, "Synthesizing extended canvas borders...")
            res = outpaint_image(src, expand_top=t, expand_bottom=b, expand_left=l, expand_right=r)
            saved = save_generated_version(res, prefix="outpainted")
            return res, str(saved)

        def _done(payload):
            res, saved = payload
            self._current = res
            self.canvas.set_images(res, before_pil=self._original, info_text=f"✓ Outpainted to {res.width}×{res.height} px", reset_mask=True)
            self.state.db.add_generation_record("outpainting", saved, width=res.width, height=res.height, source_path=self._source_path)
            self.state.history_changed.emit()
            self.outpaint_btn.setEnabled(True)

        def _err(msg):
            self.outpaint_btn.setEnabled(True)
            QMessageBox.critical(self, "Outpainting Failed", msg)

        self.state.job_queue.submit("AI Outpainting", "Outpainting", _work, on_complete=_done, on_error=_err)

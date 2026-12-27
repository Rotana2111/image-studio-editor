"""Object Removal Studio: Paint over unwanted objects and remove seamlessly with LaMa ONNX or Multi-Scale CV."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.ai.inpainting import InpaintConfig, inpaint_image
from app.ai.model_manager import get_model_manager
from app.core.scanner import load_image_safe
from app.export.exporter import save_generated_version
from app.ui.app_state import AppState
from app.ui.widgets.export_dialog import ExportImageDialog
from app.ui.widgets.interactive_canvas import InteractiveStudioCanvas


class ObjectRemovalPage(QWidget):
    fullscreen_requested = Signal()

    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._original: Optional[Image.Image] = None
        self._current: Optional[Image.Image] = None
        self._source_path: str = ""
        self._undo_stack: List[Image.Image] = []
        self._redo_stack: List[Image.Image] = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("Object Removal Studio")
        t.setObjectName("PageTitle")
        s = QLabel("Paint over any unwanted object, blemish, or watermark — AI seamlessly reconstructs the background.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        lama_ok = get_model_manager().is_installed("lama_fp32")
        self.engine_badge = QLabel("LaMa Neural AI Ready" if lama_ok else "Multi-Scale CV Inpaint (LaMa optional in Model Manager)")
        self.engine_badge.setObjectName("BadgeSuccess" if lama_ok else "BadgeAccent")
        hdr.addWidget(self.engine_badge)
        root.addLayout(hdr)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Controls
        left = QFrame()
        left.setObjectName("Card")
        left.setFixedWidth(310)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 14)
        ll.setSpacing(10)

        imp_btn = QPushButton("📂  Import Image")
        imp_btn.setObjectName("PrimaryButton")
        imp_btn.setMinimumHeight(38)
        imp_btn.clicked.connect(self._import_image)
        ll.addWidget(imp_btn)

        proj_btn = QPushButton("Load Active Project Image")
        proj_btn.clicked.connect(self._load_active_project_image)
        ll.addWidget(proj_btn)

        tip = QLabel("1. Use '🖌 Mask Brush' to paint over unwanted objects.\n2. Click 'Remove Object' below.")
        tip.setObjectName("MutedLabel")
        tip.setWordWrap(True)
        ll.addWidget(tip)

        form = QFormLayout()
        self.method_combo = QComboBox()
        self.method_combo.addItem("Auto (LaMa AI if installed, else Multi-Scale)", "auto")
        self.method_combo.addItem("Multi-Scale Hybrid (Offline)", "hybrid")
        self.method_combo.addItem("Fast Telea", "telea")
        self.method_combo.addItem("Navier-Stokes Smooth", "ns")
        self.method_combo.addItem("LaMa ONNX Neural (Model Manager)", "lama")
        form.addRow("Engine:", self.method_combo)

        self.radius_spin = QSpinBox()
        self.radius_spin.setRange(2, 20)
        self.radius_spin.setValue(5)
        form.addRow("Patch Radius:", self.radius_spin)

        self.dilate_spin = QSpinBox()
        self.dilate_spin.setRange(0, 15)
        self.dilate_spin.setValue(3)
        form.addRow("Mask Expand (px):", self.dilate_spin)

        self.feather_spin = QSpinBox()
        self.feather_spin.setRange(0, 15)
        self.feather_spin.setValue(4)
        form.addRow("Edge Blend (px):", self.feather_spin)
        ll.addLayout(form)

        self.remove_btn = QPushButton("🪄  Remove Painted Object")
        self.remove_btn.setObjectName("PrimaryButton")
        self.remove_btn.setMinimumHeight(42)
        self.remove_btn.clicked.connect(self._run_removal)
        ll.addWidget(self.remove_btn)

        ur_row = QHBoxLayout()
        self.undo_btn = QPushButton("↶ Undo")
        self.undo_btn.clicked.connect(self._undo)
        self.redo_btn = QPushButton("↷ Redo")
        self.redo_btn.clicked.connect(self._redo)
        ur_row.addWidget(self.undo_btn)
        ur_row.addWidget(self.redo_btn)
        ll.addLayout(ur_row)

        send_btn = QPushButton("Send to AI Editor →")
        send_btn.clicked.connect(self._send_to_editor)
        export_btn = QPushButton("💾  Export Result...")
        export_btn.setObjectName("SuccessButton")
        export_btn.clicked.connect(self._export_result)
        ll.addWidget(send_btn)
        ll.addWidget(export_btn)
        ll.addStretch()
        splitter.addWidget(left)

        # Right Canvas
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
            self, "Open Image for Object Removal", self.state.project.source_folder, "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self.load_path(path)

    def _load_active_project_image(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if img and Path(img.path).exists():
            self.load_path(img.path)
        else:
            QMessageBox.information(self, "No Project Image", "Import an image directly or load a project folder first.")

    def load_path(self, path: str) -> None:
        pil = load_image_safe(path)
        self._source_path = path
        self._original = pil.copy()
        self._current = pil.copy()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.canvas.set_images(self._current, before_pil=self._original, info_text=f"Paint object to remove • {Path(path).name}", reset_mask=True)
        self.canvas.select_tool("brush")

    def _run_removal(self) -> None:
        if self._current is None:
            QMessageBox.information(self, "No Image", "Import an image first.")
            return
        mask = self.canvas.surface.get_mask_pil()
        if mask is None or mask.getextrema()[1] == 0:
            QMessageBox.information(self, "Paint Mask", "Paint over the object you want to remove using the Mask Brush.")
            return

        src = self._current.copy()
        method = self.method_combo.currentData()
        cfg = InpaintConfig(
            method="auto" if method == "hybrid" else method,
            radius=self.radius_spin.value(),
            passes=2 if self.state.performance_mode != "fast" else 1,
            mask_dilation=self.dilate_spin.value(),
            edge_feather=self.feather_spin.value(),
        )
        if method == "hybrid":
            cfg.method = "telea" if self.state.performance_mode == "fast" else "auto"

        self.remove_btn.setEnabled(False)

        def _work(prog, _cancel):
            prog(35, "Reconstructing background...")
            res = inpaint_image(src, mask, cfg)
            saved = save_generated_version(res, prefix="object_removed")
            return res, str(saved)

        def _done(payload):
            res, saved_path = payload
            self._undo_stack.append(self._current.copy())
            self._redo_stack.clear()
            self._current = res
            self.canvas.surface.clear_mask()
            self.canvas.set_images(self._current, before_pil=self._original, info_text=f"✓ Object removed (saved version: {Path(saved_path).name})")
            self.state.db.add_generation_record(
                kind="object_removal", output_path=saved_path, width=res.width, height=res.height, source_path=self._source_path
            )
            self.state.history_changed.emit()
            self.remove_btn.setEnabled(True)

        def _err(msg):
            self.remove_btn.setEnabled(True)
            QMessageBox.critical(self, "Object Removal Failed", msg)

        self.state.job_queue.submit("Object Removal", "Inpainting", _work, on_complete=_done, on_error=_err)

    def _undo(self) -> None:
        if not self._undo_stack or self._current is None:
            return
        self._redo_stack.append(self._current.copy())
        self._current = self._undo_stack.pop()
        self.canvas.set_images(self._current, before_pil=self._original)

    def _redo(self) -> None:
        if not self._redo_stack or self._current is None:
            return
        self._undo_stack.append(self._current.copy())
        self._current = self._redo_stack.pop()
        self.canvas.set_images(self._current, before_pil=self._original)

    def _send_to_editor(self) -> None:
        if self._current is not None:
            self.state.send_image_to_editor(self._current, "Object Removed")

    def _export_result(self) -> None:
        if self._current is not None:
            ExportImageDialog(self._current, self.state, default_name="object_removed", parent=self).exec()

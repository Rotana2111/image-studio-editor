"""AI Upscaling Studio: 2x / 3x / 4x / Custom Resolution Neural (Real-ESRGAN ONNX) & Detail-Preserving Upscaling."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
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

from app.ai.model_manager import get_model_manager
from app.ai.upscaler import upscale_image
from app.core.scanner import load_image_safe
from app.export.exporter import save_generated_version, save_image
from app.ui.app_state import AppState
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.export_dialog import ExportImageDialog
from app.ui.widgets.quick_folder_bar import QuickFolderBar


class UpscalingPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._source: Optional[Image.Image] = None
        self._result: Optional[Image.Image] = None
        self._source_path: str = ""
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("AI Upscaling Studio")
        t.setObjectName("PageTitle")
        s = QLabel("Enlarge product photos 2×, 3×, or 4× while keeping crisp edges, textures, and transparent alpha.")
        s.setObjectName("PageSubtitle")
        box.addWidget(t)
        box.addWidget(s)
        hdr.addLayout(box)
        hdr.addStretch()

        esrgan_ok = get_model_manager().is_installed("realesrgan_x4")
        self.badge = QLabel("Real-ESRGAN Neural Ready" if esrgan_ok else "Detail-Preserving Upscaler (Real-ESRGAN optional in Model Manager)")
        self.badge.setObjectName("BadgeSuccess" if esrgan_ok else "BadgeAccent")
        hdr.addWidget(self.badge)
        root.addLayout(hdr)

        self.folder_bar = QuickFolderBar(self.state)
        self.folder_bar.folder_loaded.connect(self._load_active_img)
        self.folder_bar.preview_image_selected.connect(lambda _i: self._load_active_img())
        root.addWidget(self.folder_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QFrame()
        left.setObjectName("Card")
        left.setFixedWidth(330)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 14)
        ll.setSpacing(10)

        form = QFormLayout()
        self.scale_combo = QComboBox()
        self.scale_combo.addItem("2× Upscale (Recommended)", 2.0)
        self.scale_combo.addItem("3× Upscale", 3.0)
        self.scale_combo.addItem("4× Ultra HD Upscale", 4.0)
        self.scale_combo.addItem("Custom Width × Height", 0.0)
        form.addRow("Scale Factor:", self.scale_combo)

        dim_row = QHBoxLayout()
        self.custom_w = QSpinBox()
        self.custom_w.setRange(64, 10000)
        self.custom_w.setValue(2048)
        self.custom_h = QSpinBox()
        self.custom_h.setRange(64, 10000)
        self.custom_h.setValue(2048)
        dim_row.addWidget(self.custom_w)
        dim_row.addWidget(QLabel("×"))
        dim_row.addWidget(self.custom_h)
        form.addRow("Custom Size:", dim_row)

        self.use_ai_chk = QCheckBox("Use Real-ESRGAN ONNX when installed")
        self.use_ai_chk.setChecked(True)
        form.addRow(self.use_ai_chk)

        self.enhance_chk = QCheckBox("Detail-preserving edge sharpening")
        self.enhance_chk.setChecked(True)
        form.addRow(self.enhance_chk)
        ll.addLayout(form)

        open_btn = QPushButton("📂  Open Single Image")
        open_btn.clicked.connect(self._open_single)
        ll.addWidget(open_btn)

        self.upscale_btn = QPushButton("🚀  Upscale Current Image")
        self.upscale_btn.setObjectName("PrimaryButton")
        self.upscale_btn.setMinimumHeight(40)
        self.upscale_btn.clicked.connect(self._run_single)
        ll.addWidget(self.upscale_btn)

        self.export_btn = QPushButton("💾  Export Upscaled Image...")
        self.export_btn.clicked.connect(lambda: ExportImageDialog(self._result, self.state, "upscaled", self).exec() if self._result else None)
        ll.addWidget(self.export_btn)

        self.batch_btn = QPushButton("⚡  Batch Upscale Entire Folder")
        self.batch_btn.setObjectName("SuccessButton")
        self.batch_btn.setMinimumHeight(38)
        self.batch_btn.clicked.connect(self._run_batch)
        ll.addWidget(self.batch_btn)
        ll.addStretch()
        splitter.addWidget(left)

        self.viewer = BeforeAfterViewer("AI Upscaling — Before / After Comparison")
        splitter.addWidget(self.viewer)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

    def _target_dims(self, im: Image.Image) -> tuple[int, int]:
        factor = float(self.scale_combo.currentData())
        if factor > 0:
            return (int(round(im.width * factor)), int(round(im.height * factor)))
        return (self.custom_w.value(), self.custom_h.value())

    def _open_single(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Open Image", self.state.project.source_folder, "Images (*.png *.jpg *.jpeg *.webp)")
        if p:
            self._source_path = p
            self._source = load_image_safe(p)
            self.viewer.set_pil_images(self._source, None, f"Loaded {Path(p).name} ({self._source.width}×{self._source.height})")

    def _load_active_img(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if img and Path(img.path).exists():
            self._source_path = img.path
            self._source = load_image_safe(img.path)
            self.viewer.set_pil_images(self._source, None, f"Loaded {img.filename} ({self._source.width}×{self._source.height})")

    def _run_single(self) -> None:
        if self._source is None:
            self._load_active_img()
        if self._source is None:
            QMessageBox.information(self, "No Image", "Open an image or choose an input folder first.")
            return
        src = self._source.copy()
        tw, th = self._target_dims(src)
        use_ai = self.use_ai_chk.isChecked()
        enh = self.enhance_chk.isChecked()
        self.upscale_btn.setEnabled(False)

        def _work(prog, _cancel):
            prog(35, f"Upscaling {src.width}×{src.height} → {tw}×{th}...")
            out = upscale_image(src, tw, th, enhance_details=enh, use_ai_model=use_ai)
            saved = save_generated_version(out, prefix="upscaled")
            return out, str(saved)

        def _done(payload):
            out, saved = payload
            self._result = out
            self.viewer.set_pil_images(src, out, f"✓ Upscaled: {src.width}×{src.height} → {out.width}×{out.height} px")
            self.state.db.add_generation_record("upscaling", saved, width=out.width, height=out.height, source_path=self._source_path)
            self.state.history_changed.emit()
            self.upscale_btn.setEnabled(True)

        def _err(msg):
            self.upscale_btn.setEnabled(True)
            QMessageBox.critical(self, "Upscale Error", msg)

        self.state.job_queue.submit(f"Upscale → {tw}×{th}", "Upscaling", _work, on_complete=_done, on_error=_err)

    def _run_batch(self) -> None:
        targets = self.state.get_target_images(selected_only=False)
        if not targets:
            self.folder_bar.browse_source_folder()
            targets = self.state.get_target_images(selected_only=False)
            if not targets:
                return
        out_root = Path(self.state.project.output_folder or (Path(targets[0].path).parent.parent / "upscaled_output")) / "upscaled"
        use_ai = self.use_ai_chk.isChecked()
        enh = self.enhance_chk.isChecked()

        def _work(prog, cancel):
            out_root.mkdir(parents=True, exist_ok=True)
            done = 0
            for idx, item in enumerate(targets, start=1):
                if cancel.is_set():
                    break
                im = load_image_safe(item.path)
                tw, th = self._target_dims(im)
                res = upscale_image(im, tw, th, enhance_details=enh, use_ai_model=use_ai)
                save_image(res, out_root / f"{Path(item.path).stem}_{tw}x{th}.png", output_format="PNG")
                done += 1
                prog(int(round(idx * 100 / len(targets))), f"Upscaled {item.filename}")
            return done, str(out_root)

        self.state.job_queue.submit(
            f"Batch Upscale ({len(targets)} imgs)",
            "Upscaling",
            _work,
            on_complete=lambda r: QMessageBox.information(self, "Batch Upscale Complete", f"Upscaled {r[0]} image(s) to:\n{r[1]}"),
            on_error=lambda e: QMessageBox.critical(self, "Batch Upscale Error", e),
        )

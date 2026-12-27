"""Professional Export Dialog with Preview, Custom Resolution, Format, Quality & Compression."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
)

from app.config import get_exports_dir
from app.export.exporter import FORMAT_EXT_MAP, save_image
from app.models.history import ExportRecord
from app.ui.app_state import AppState
from app.ui.theme import pil_to_qpixmap


class ExportImageDialog(QDialog):
    """Export single edited image with live preview, custom resolution, quality, and compression."""

    def __init__(self, image: Image.Image, state: AppState, default_name: str = "studio_export", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Image — AI Image Studio")
        self.resize(680, 480)
        self._image = image.convert("RGBA")
        self.state = state
        self.exported_path: Optional[Path] = None
        self._orig_ratio = self._image.width / float(max(1, self._image.height))
        self._updating_dims = False

        self._build_ui(default_name)
        self._update_preview_estimate()

    def _build_ui(self, default_name: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(16)

        # Left Preview
        left = QVBoxLayout()
        self.preview_lbl = QLabel()
        self.preview_lbl.setFixedSize(260, 260)
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setStyleSheet("background-color: #11141C; border: 1px solid #2A3042; border-radius: 8px;")
        thumb = self._image.copy()
        thumb.thumbnail((250, 250), Image.Resampling.LANCZOS)
        self.preview_lbl.setPixmap(pil_to_qpixmap(thumb))
        left.addWidget(self.preview_lbl)

        self.meta_lbl = QLabel(f"Original: {self._image.width} × {self._image.height} px")
        self.meta_lbl.setObjectName("MutedLabel")
        self.est_lbl = QLabel("Estimated size: calculating...")
        self.est_lbl.setObjectName("BadgeAccent")
        left.addWidget(self.meta_lbl)
        left.addWidget(self.est_lbl)
        left.addStretch()
        body.addLayout(left)

        # Right Settings
        form = QFormLayout()
        form.setSpacing(10)

        self.name_edit = QLineEdit(default_name)
        form.addRow("File Name:", self.name_edit)

        dir_row = QHBoxLayout()
        default_dir = self.state.project.output_folder or str(get_exports_dir())
        self.dir_edit = QLineEdit(default_dir)
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(browse_btn)
        form.addRow("Output Folder:", dir_row)

        self.fmt_combo = QComboBox()
        self.fmt_combo.addItem("Transparent PNG (.png)", "PNG")
        self.fmt_combo.addItem("JPEG (.jpg)", "JPG")
        self.fmt_combo.addItem("WebP (.webp)", "WEBP")
        self.fmt_combo.currentIndexChanged.connect(self._update_preview_estimate)
        form.addRow("Format:", self.fmt_combo)

        dim_row = QHBoxLayout()
        self.w_spin = QSpinBox()
        self.w_spin.setRange(16, 12000)
        self.w_spin.setValue(self._image.width)
        self.w_spin.valueChanged.connect(self._on_w_changed)
        self.h_spin = QSpinBox()
        self.h_spin.setRange(16, 12000)
        self.h_spin.setValue(self._image.height)
        self.h_spin.valueChanged.connect(self._on_h_changed)
        dim_row.addWidget(self.w_spin)
        dim_row.addWidget(QLabel("×"))
        dim_row.addWidget(self.h_spin)
        form.addRow("Resolution:", dim_row)

        self.lock_chk = QCheckBox("Lock Aspect Ratio")
        self.lock_chk.setChecked(True)
        form.addRow("", self.lock_chk)

        q_row = QHBoxLayout()
        self.q_slider = QSlider(Qt.Orientation.Horizontal)
        self.q_slider.setRange(40, 100)
        self.q_slider.setValue(94)
        self.q_lbl = QLabel("94%")
        self.q_slider.valueChanged.connect(lambda v: (self.q_lbl.setText(f"{v}%"), self._update_preview_estimate()))
        q_row.addWidget(self.q_slider, 1)
        q_row.addWidget(self.q_lbl)
        form.addRow("Quality (JPG/WebP):", q_row)

        c_row = QHBoxLayout()
        self.comp_slider = QSlider(Qt.Orientation.Horizontal)
        self.comp_slider.setRange(0, 9)
        self.comp_slider.setValue(6)
        self.comp_lbl = QLabel("6")
        self.comp_slider.valueChanged.connect(lambda v: (self.comp_lbl.setText(str(v)), self._update_preview_estimate()))
        c_row.addWidget(self.comp_slider, 1)
        c_row.addWidget(self.comp_lbl)
        form.addRow("PNG Compression:", c_row)

        body.addLayout(form, 1)
        root.addLayout(body, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        export_btn = QPushButton("Export Image")
        export_btn.setObjectName("PrimaryButton")
        export_btn.setMinimumHeight(38)
        export_btn.clicked.connect(self._do_export)
        btns.addWidget(cancel_btn)
        btns.addWidget(export_btn)
        root.addLayout(btns)

    def _browse_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Export Folder", self.dir_edit.text())
        if folder:
            self.dir_edit.setText(folder)

    def _on_w_changed(self, val: int) -> None:
        if self._updating_dims or not self.lock_chk.isChecked():
            return
        self._updating_dims = True
        self.h_spin.setValue(max(16, int(round(val / self._orig_ratio))))
        self._updating_dims = False

    def _on_h_changed(self, val: int) -> None:
        if self._updating_dims or not self.lock_chk.isChecked():
            return
        self._updating_dims = True
        self.w_spin.setValue(max(16, int(round(val * self._orig_ratio))))
        self._updating_dims = False

    def _update_preview_estimate(self) -> None:
        fmt = self.fmt_combo.currentData()
        buf = io.BytesIO()
        sample = self._image.copy()
        if fmt == "JPG":
            flat = Image.new("RGB", sample.size, (255, 255, 255))
            flat.paste(sample, mask=sample.getchannel("A"))
            flat.save(buf, format="JPEG", quality=self.q_slider.value())
        elif fmt == "WEBP":
            sample.save(buf, format="WEBP", quality=self.q_slider.value())
        else:
            sample.save(buf, format="PNG", compress_level=self.comp_slider.value())
        kb = len(buf.getvalue()) / 1024.0
        txt = f"~{kb / 1024.0:.2f} MB" if kb >= 1024 else f"~{kb:.0f} KB"
        self.est_lbl.setText(f"Est. Size ({fmt}): {txt}")

    def _do_export(self) -> None:
        folder = Path(self.dir_edit.text().strip() or str(get_exports_dir()))
        fmt = self.fmt_combo.currentData()
        ext = FORMAT_EXT_MAP.get(fmt, ".png")
        stem = self.name_edit.text().strip() or "studio_export"
        dest = folder / f"{stem}{ext}"
        counter = 1
        while dest.exists():
            dest = folder / f"{stem}_{counter}{ext}"
            counter += 1

        out_img = self._image
        tw, th = self.w_spin.value(), self.h_spin.value()
        if (tw, th) != out_img.size:
            out_img = out_img.resize((tw, th), Image.Resampling.LANCZOS)

        try:
            save_image(
                out_img,
                dest,
                output_format=fmt,
                quality=self.q_slider.value(),
                compression_level=self.comp_slider.value(),
            )
            self.exported_path = dest
            self.state.db.add_export_record(
                ExportRecord(
                    project_id=self.state.project.id,
                    project_name=self.state.project.name,
                    operation_type="studio_export",
                    output_folder=str(folder),
                    output_format=fmt,
                    total_images=1,
                    succeeded=1,
                    failed=0,
                    status="completed",
                )
            )
            self.state.history_changed.emit()
            QMessageBox.information(self, "Export Saved", f"Saved image ({tw}×{th} {fmt}) to:\n{dest}")
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", str(exc))

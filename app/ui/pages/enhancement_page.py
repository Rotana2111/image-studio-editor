"""Image Enhancement Studio: Color Correction, Auto-WB, Denoise, Clarity, Sharpen & Face Restoration."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.ai.enhancer import EnhanceConfig, enhance_image
from app.core.scanner import load_image_safe
from app.export.exporter import save_generated_version, save_image
from app.ui.app_state import AppState
from app.ui.widgets.before_after_viewer import BeforeAfterViewer
from app.ui.widgets.export_dialog import ExportImageDialog
from app.ui.widgets.quick_folder_bar import QuickFolderBar


class EnhancementPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._source: Optional[Image.Image] = None
        self._result: Optional[Image.Image] = None
        self._source_path: str = ""

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.render_preview)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        t = QLabel("Image Enhancement Studio")
        t.setObjectName("PageTitle")
        s = QLabel("Color correction, Auto White Balance, noise reduction, clarity, sharpening, and portrait face restoration.")
        s.setObjectName("PageSubtitle")
        root.addWidget(t)
        root.addWidget(s)

        self.folder_bar = QuickFolderBar(self.state)
        self.folder_bar.folder_loaded.connect(self._load_current_project_img)
        self.folder_bar.preview_image_selected.connect(lambda _i: self._load_current_project_img())
        root.addWidget(self.folder_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(340)
        scroll.setMaximumWidth(420)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(10)

        # Quick Presets
        p_card = QFrame()
        p_card.setObjectName("Card")
        pl = QVBoxLayout(p_card)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.addWidget(QLabel("Quick Studio Presets"))
        grid = QGridLayout()
        presets = [
            ("✨ Auto Studio Fix", "studio"),
            ("👤 Portrait Restore", "portrait"),
            ("🛍 Crisp E-Commerce", "ecommerce"),
            ("↺ Reset All", "reset"),
        ]
        for i, (lbl, key) in enumerate(presets):
            b = QPushButton(lbl)
            b.setObjectName("ChipButton")
            b.clicked.connect(lambda _c=False, k=key: self._apply_preset(k))
            grid.addWidget(b, i // 2, i % 2)
        pl.addLayout(grid)
        ll.addWidget(p_card)

        # Sliders Card
        s_card = QFrame()
        s_card.setObjectName("Card")
        form = QFormLayout(s_card)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(8)

        self.awb_chk = QCheckBox("Auto White Balance")
        self.awb_chk.toggled.connect(self._schedule)
        form.addRow(self.awb_chk)

        self.exp_sl = self._slider(-100, 100, 0)
        self.con_sl = self._slider(50, 180, 100)
        self.sat_sl = self._slider(0, 200, 100)
        self.vib_sl = self._slider(-100, 100, 0)
        self.tmp_sl = self._slider(-100, 100, 0)
        self.cla_sl = self._slider(0, 100, 0)
        self.shp_sl = self._slider(0, 150, 0)
        self.den_sl = self._slider(0, 100, 0)

        form.addRow("Exposure:", self.exp_sl)
        form.addRow("Contrast:", self.con_sl)
        form.addRow("Saturation:", self.sat_sl)
        form.addRow("Vibrance:", self.vib_sl)
        form.addRow("Temperature:", self.tmp_sl)
        form.addRow("Clarity:", self.cla_sl)
        form.addRow("Sharpen:", self.shp_sl)
        form.addRow("Denoise:", self.den_sl)

        self.face_chk = QCheckBox("Adaptive Face Restoration")
        self.face_chk.toggled.connect(self._schedule)
        form.addRow(self.face_chk)

        self.face_sl = self._slider(0, 100, 60)
        form.addRow("Face Strength:", self.face_sl)
        ll.addWidget(s_card)

        # Actions
        act_row = QHBoxLayout()
        pick_btn = QPushButton("Open Single File...")
        pick_btn.clicked.connect(self._open_single_file)
        send_btn = QPushButton("Send to Editor →")
        send_btn.clicked.connect(lambda: self.state.send_image_to_editor(self._result, "Enhanced") if self._result else None)
        act_row.addWidget(pick_btn)
        act_row.addWidget(send_btn)
        ll.addLayout(act_row)

        exp_btn = QPushButton("💾  Export Enhanced Image...")
        exp_btn.setObjectName("PrimaryButton")
        exp_btn.setMinimumHeight(38)
        exp_btn.clicked.connect(self._export_single)
        ll.addWidget(exp_btn)

        batch_btn = QPushButton("⚡  Batch Enhance Entire Folder")
        batch_btn.setObjectName("SuccessButton")
        batch_btn.setMinimumHeight(38)
        batch_btn.clicked.connect(self._batch_enhance_folder)
        ll.addWidget(batch_btn)
        ll.addStretch()

        scroll.setWidget(left)
        splitter.addWidget(scroll)

        self.viewer = BeforeAfterViewer("Image Enhancement — Before / After")
        splitter.addWidget(self.viewer)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

    def _slider(self, lo: int, hi: int, val: int) -> QSlider:
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        s.sliderReleased.connect(self._schedule)
        return s

    def _schedule(self) -> None:
        if self._source is not None or self.state.images:
            self._timer.start()

    def _config(self) -> EnhanceConfig:
        return EnhanceConfig(
            auto_white_balance=self.awb_chk.isChecked(),
            exposure=self.exp_sl.value() / 100.0,
            contrast=self.con_sl.value() / 100.0,
            saturation=self.sat_sl.value() / 100.0,
            vibrance=self.vib_sl.value() / 100.0,
            temperature=self.tmp_sl.value() / 100.0,
            clarity=self.cla_sl.value() / 100.0,
            sharpen=self.shp_sl.value() / 100.0,
            denoise=self.den_sl.value() / 100.0,
            face_restore=self.face_chk.isChecked(),
            face_restore_strength=self.face_sl.value() / 100.0,
            fast_mode=(self.state.performance_mode == "fast"),
        )

    def _apply_preset(self, key: str) -> None:
        if key == "reset":
            self.awb_chk.setChecked(False)
            self.exp_sl.setValue(0)
            self.con_sl.setValue(100)
            self.sat_sl.setValue(100)
            self.vib_sl.setValue(0)
            self.tmp_sl.setValue(0)
            self.cla_sl.setValue(0)
            self.shp_sl.setValue(0)
            self.den_sl.setValue(0)
            self.face_chk.setChecked(False)
        elif key == "studio":
            self.awb_chk.setChecked(True)
            self.exp_sl.setValue(8)
            self.con_sl.setValue(112)
            self.sat_sl.setValue(106)
            self.vib_sl.setValue(22)
            self.tmp_sl.setValue(0)
            self.cla_sl.setValue(25)
            self.shp_sl.setValue(35)
            self.den_sl.setValue(15)
            self.face_chk.setChecked(False)
        elif key == "portrait":
            self.awb_chk.setChecked(True)
            self.exp_sl.setValue(6)
            self.con_sl.setValue(105)
            self.sat_sl.setValue(102)
            self.vib_sl.setValue(18)
            self.tmp_sl.setValue(12)
            self.cla_sl.setValue(12)
            self.shp_sl.setValue(20)
            self.den_sl.setValue(25)
            self.face_chk.setChecked(True)
            self.face_sl.setValue(65)
        elif key == "ecommerce":
            self.awb_chk.setChecked(True)
            self.exp_sl.setValue(10)
            self.con_sl.setValue(118)
            self.sat_sl.setValue(110)
            self.vib_sl.setValue(25)
            self.tmp_sl.setValue(-4)
            self.cla_sl.setValue(35)
            self.shp_sl.setValue(50)
            self.den_sl.setValue(10)
            self.face_chk.setChecked(False)
        self.render_preview()

    def _open_single_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open Image", self.state.project.source_folder, "Images (*.png *.jpg *.jpeg *.webp)")
        if path:
            self._source_path = path
            self._source = load_image_safe(path)
            self.render_preview()

    def _load_current_project_img(self) -> None:
        img = self.state.current_image or (self.state.images[0] if self.state.images else None)
        if img and Path(img.path).exists():
            self._source_path = img.path
            self._source = load_image_safe(img.path)
            self.render_preview()

    def render_preview(self) -> None:
        if self._source is None:
            img = self.state.current_image or (self.state.images[0] if self.state.images else None)
            if img and Path(img.path).exists():
                self._source_path = img.path
                self._source = load_image_safe(img.path)
        if self._source is None:
            return
        preview = self._source.copy()
        preview.thumbnail((950, 950))
        out, stats = enhance_image(preview, self._config())
        self._result = out
        face_txt = f"  •  Faces restored: {stats['faces_restored']}" if stats.get("faces_restored") else ""
        self.viewer.set_pil_images(preview, out, f"Enhanced Preview ({preview.width}×{preview.height}){face_txt}")

    def _export_single(self) -> None:
        if self._source is None:
            QMessageBox.information(self, "No Image", "Choose a folder or open a file first.")
            return
        full_out, _ = enhance_image(self._source, self._config())
        ExportImageDialog(full_out, self.state, default_name="enhanced_photo", parent=self).exec()

    def _batch_enhance_folder(self) -> None:
        targets = self.state.get_target_images(selected_only=False)
        if not targets:
            self.folder_bar.browse_source_folder()
            targets = self.state.get_target_images(selected_only=False)
            if not targets:
                return
        out_root = Path(self.state.project.output_folder or (Path(targets[0].path).parent.parent / "enhanced_output")) / "enhanced"
        cfg = self._config()

        def _work(prog, cancel):
            out_root.mkdir(parents=True, exist_ok=True)
            done = 0
            for idx, item in enumerate(targets, start=1):
                if cancel.is_set():
                    break
                im = load_image_safe(item.path)
                res, _ = enhance_image(im, cfg)
                dest = out_root / f"{Path(item.path).stem}_enhanced.png"
                save_image(res, dest, output_format="PNG")
                done += 1
                prog(int(round(idx * 100 / len(targets))), f"Enhanced {item.filename}")
            return done, str(out_root)

        self.state.job_queue.submit(
            f"Batch Enhance ({len(targets)} imgs)",
            "Enhancement",
            _work,
            on_complete=lambda r: QMessageBox.information(self, "Batch Enhance Complete", f"Enhanced {r[0]} image(s) into:\n{r[1]}"),
            on_error=lambda e: QMessageBox.critical(self, "Batch Enhance Error", e),
        )

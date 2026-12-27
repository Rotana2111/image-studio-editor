"""Universal Quick Folder & Preview Image Switcher bar shared across all Studio pages."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from app.ui.app_state import AppState


class QuickFolderBar(QFrame):
    """
    Friendly top bar shown inside every Studio tool:
    - Pick Input Folder (with image count & subfolders toggle)
    - Pick Output Folder (auto-suggested so user never gets blocked)
    - Switch preview image (< Prev | filename dropdown | Next >) without leaving the page!
    """

    folder_loaded = Signal()
    preview_image_selected = Signal(object)  # ImageItem or None

    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self.setObjectName("Card")
        self._syncing = False
        self._build_ui()

        self.state.project_changed.connect(self.sync_from_state)
        self.state.images_changed.connect(self.sync_from_state)
        self.state.current_preview_image_changed.connect(self._sync_selected_image)
        self.sync_from_state()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(10)

        # Input folder button + path label
        self.pick_src_btn = QPushButton("📁  Choose Input Folder")
        self.pick_src_btn.setObjectName("PrimaryButton")
        self.pick_src_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_src_btn.setToolTip("Select a folder of product images (originals are never changed)")
        self.pick_src_btn.clicked.connect(self.browse_source_folder)
        row1.addWidget(self.pick_src_btn)

        self.src_lbl = QLabel("No folder selected")
        self.src_lbl.setStyleSheet("color: #CBD5E1; font-weight: 500;")
        self.src_lbl.setMinimumWidth(140)
        row1.addWidget(self.src_lbl, 1)

        self.nested_chk = QCheckBox("Subfolders")
        self.nested_chk.setToolTip("Also include images inside nested subfolders")
        self.nested_chk.toggled.connect(self._on_nested_toggled)
        row1.addWidget(self.nested_chk)

        # Vertical divider
        div1 = QFrame()
        div1.setFrameShape(QFrame.Shape.VLine)
        div1.setStyleSheet("color: #2A3042;")
        row1.addWidget(div1)

        # Output folder button + path label
        self.pick_out_btn = QPushButton("💾  Output Folder")
        self.pick_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_out_btn.setToolTip("Choose where processed images will be saved")
        self.pick_out_btn.clicked.connect(self.browse_output_folder)
        row1.addWidget(self.pick_out_btn)

        self.out_lbl = QLabel("Auto")
        self.out_lbl.setStyleSheet("color: #94A3B8;")
        self.out_lbl.setMinimumWidth(120)
        row1.addWidget(self.out_lbl, 1)

        # Vertical divider
        div2 = QFrame()
        div2.setFrameShape(QFrame.Shape.VLine)
        div2.setStyleSheet("color: #2A3042;")
        row1.addWidget(div2)

        # Preview image switcher (< Prev | combo | Next >)
        row1.addWidget(QLabel("Preview:"))
        self.prev_btn = QPushButton("◀")
        self.prev_btn.setFixedWidth(30)
        self.prev_btn.setToolTip("Previous image")
        self.prev_btn.clicked.connect(lambda: self._step_image(-1))

        self.img_combo = QComboBox()
        self.img_combo.setMinimumWidth(155)
        self.img_combo.setMaximumWidth(220)
        self.img_combo.currentIndexChanged.connect(self._on_combo_changed)

        self.next_btn = QPushButton("▶")
        self.next_btn.setFixedWidth(30)
        self.next_btn.setToolTip("Next image")
        self.next_btn.clicked.connect(lambda: self._step_image(1))

        row1.addWidget(self.prev_btn)
        row1.addWidget(self.img_combo)
        row1.addWidget(self.next_btn)

        outer.addLayout(row1)

    def _shorten_path(self, path_str: str, max_len: int = 34) -> str:
        if not path_str:
            return "Not selected"
        if len(path_str) <= max_len:
            return path_str
        p = Path(path_str)
        return f"...\\{p.parent.name}\\{p.name}" if p.parent.name else path_str[-max_len:]

    def sync_from_state(self) -> None:
        self._syncing = True
        try:
            src = self.state.project.source_folder
            out = self.state.project.output_folder
            count = len(self.state.images)

            if src:
                self.src_lbl.setText(f"{self._shorten_path(src)}  ({count} imgs)")
                self.src_lbl.setToolTip(src)
            else:
                self.src_lbl.setText("Click 'Choose Input Folder' to start")
                self.src_lbl.setToolTip("")

            if out:
                self.out_lbl.setText(self._shorten_path(out))
                self.out_lbl.setToolTip(out)
            else:
                self.out_lbl.setText("Auto-created next to input")
                self.out_lbl.setToolTip("")

            self.nested_chk.setChecked(self.state.project.include_subfolders)

            # Populate image switcher dropdown (cap display list for huge folders, keep responsive)
            self.img_combo.clear()
            if not self.state.images:
                self.img_combo.addItem("No images", "")
                self.prev_btn.setEnabled(False)
                self.next_btn.setEnabled(False)
            else:
                for img in self.state.images[:300]:
                    self.img_combo.addItem(img.filename, img.path)
                self.prev_btn.setEnabled(len(self.state.images) > 1)
                self.next_btn.setEnabled(len(self.state.images) > 1)
                self._sync_selected_image(self.state.current_image)
        finally:
            self._syncing = False

    def _sync_selected_image(self, item) -> None:
        if item is None:
            return
        self._syncing = True
        try:
            idx = self.img_combo.findData(item.path)
            if idx >= 0 and self.img_combo.currentIndex() != idx:
                self.img_combo.setCurrentIndex(idx)
        finally:
            self._syncing = False

    def _on_combo_changed(self, index: int) -> None:
        if self._syncing or index < 0:
            return
        path = self.img_combo.currentData()
        if not path:
            return
        match = next((i for i in self.state.images if i.path == path), None)
        if match:
            self.state.set_current_preview_image(match)
            self.preview_image_selected.emit(match)

    def _step_image(self, delta: int) -> None:
        count = self.img_combo.count()
        if count <= 1:
            return
        nxt = (self.img_combo.currentIndex() + delta) % count
        self.img_combo.setCurrentIndex(nxt)

    def _on_nested_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        src = self.state.project.source_folder
        if src and Path(src).is_dir():
            self.state.import_source_folder(src, include_subfolders=checked)
            self.folder_loaded.emit()

    def browse_source_folder(self) -> None:
        start = self.state.project.source_folder or self.state.db.get_setting("last_source_folder", str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Choose Folder of Images", start)
        if not folder:
            return
        items, skipped = self.state.import_source_folder(folder, include_subfolders=self.nested_chk.isChecked())
        if not items:
            QMessageBox.warning(
                self,
                "No Supported Images",
                f"No PNG, JPG, JPEG, or WebP images were found in:\n{folder}",
            )
            return
        if skipped:
            QMessageBox.information(
                self,
                "Folder Loaded",
                f"Loaded {len(items)} image(s).\nSkipped {len(skipped)} unsupported or corrupted file(s).",
            )
        self.folder_loaded.emit()

    def browse_output_folder(self) -> None:
        start = self.state.project.output_folder or self.state.db.get_setting("last_output_folder", str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Choose Output Folder", start)
        if folder:
            self.state.set_output_folder(folder)

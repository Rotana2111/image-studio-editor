"""High-performance lazy-loaded thumbnail gallery with search, filter, bulk selection, and zoom."""

from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QVBoxLayout,
)

from app.core.scanner import create_thumbnail_image
from app.models.project import ImageItem, ImageStatus
from app.ui.theme import pil_to_qpixmap


class _ThumbSignals(QObject):
    loaded = Signal(str, QPixmap, int)  # path, pixmap, generation


class _ThumbTask(QRunnable):
    def __init__(self, path: str, max_size: int, generation: int, signals: _ThumbSignals) -> None:
        super().__init__()
        self.path = path
        self.max_size = max_size
        self.generation = generation
        self.signals = signals

    def run(self) -> None:
        pil_thumb = create_thumbnail_image(self.path, max_size=self.max_size)
        if pil_thumb is not None:
            pix = pil_to_qpixmap(pil_thumb)
            self.signals.loaded.emit(self.path, pix, self.generation)


STATUS_BADGE_COLORS = {
    ImageStatus.PENDING: "#64748B",
    ImageStatus.PROCESSING: "#F59E0B",
    ImageStatus.COMPLETED: "#10B981",
    ImageStatus.FAILED: "#EF4444",
    ImageStatus.SKIPPED: "#94A3B8",
}


class ImageGalleryWidget(QFrame):
    """
    Thumbnail gallery supporting 1,000+ images with async thumbnail rendering,
    search, status filter, individual & bulk selection, and zoom slider.
    """

    current_image_changed = Signal(object)  # ImageItem or None
    selection_changed = Signal(int)  # count of selected images

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._images: List[ImageItem] = []
        self._item_by_path: Dict[str, ImageItem] = {}
        self._list_item_by_path: Dict[str, QListWidgetItem] = {}
        self._thumb_cache: Dict[str, QPixmap] = {}
        self._generation = 0
        self._thumb_size = 132
        self._pool = QThreadPool.globalInstance()
        self._signals = _ThumbSignals()
        self._signals.loaded.connect(self._on_thumb_loaded)
        self._placeholder_icon = self._make_placeholder_icon()
        self._updating_checks = False

        self._build_ui()

    def _make_placeholder_icon(self) -> QIcon:
        pix = QPixmap(128, 128)
        pix.fill(QColor("#171B26"))
        p = QPainter(pix)
        p.setPen(QColor("#475569"))
        p.drawRect(1, 1, 125, 125)
        p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "Loading...")
        p.end()
        return QIcon(pix)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Row 1: Search & Filter
        row1 = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search images by filename...")
        self.search_edit.textChanged.connect(self._apply_filter)
        row1.addWidget(self.search_edit, 2)

        self.status_filter = QComboBox()
        self.status_filter.addItem("All Statuses", "all")
        self.status_filter.addItem("Selected Only", "selected")
        self.status_filter.addItem("Pending", ImageStatus.PENDING.value)
        self.status_filter.addItem("Completed", ImageStatus.COMPLETED.value)
        self.status_filter.addItem("Failed", ImageStatus.FAILED.value)
        self.status_filter.currentIndexChanged.connect(self._apply_filter)
        row1.addWidget(self.status_filter, 1)
        layout.addLayout(row1)

        # Row 2: Bulk selection + Zoom slider
        row2 = QHBoxLayout()
        btn_all = QPushButton("Select All")
        btn_all.clicked.connect(lambda: self.set_all_selected(True))
        btn_none = QPushButton("Select None")
        btn_none.clicked.connect(lambda: self.set_all_selected(False))
        btn_invert = QPushButton("Invert")
        btn_invert.clicked.connect(self.invert_selection)
        btn_failed = QPushButton("Select Failed")
        btn_failed.clicked.connect(self.select_failed_only)

        row2.addWidget(btn_all)
        row2.addWidget(btn_none)
        row2.addWidget(btn_invert)
        row2.addWidget(btn_failed)
        row2.addStretch()

        row2.addWidget(QLabel("Zoom:"))
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(84, 220)
        self.zoom_slider.setValue(self._thumb_size)
        self.zoom_slider.setFixedWidth(95)
        self.zoom_slider.valueChanged.connect(self._on_zoom_changed)
        row2.addWidget(self.zoom_slider)
        layout.addLayout(row2)

        # Thumbnail Grid
        self.list_widget = QListWidget()
        self.list_widget.setViewMode(QListWidget.ViewMode.IconMode)
        self.list_widget.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list_widget.setMovement(QListWidget.Movement.Static)
        self.list_widget.setSpacing(10)
        self.list_widget.setIconSize(QSize(self._thumb_size, self._thumb_size))
        self.list_widget.setGridSize(QSize(self._thumb_size + 32, self._thumb_size + 52))
        self.list_widget.setWordWrap(True)
        self.list_widget.setUniformItemSizes(True)
        self.list_widget.itemChanged.connect(self._on_item_check_changed)
        self.list_widget.currentItemChanged.connect(self._on_current_item_changed)
        layout.addWidget(self.list_widget, 1)

        # Footer summary bar
        self.summary_lbl = QLabel("0 images loaded")
        self.summary_lbl.setObjectName("MutedLabel")
        layout.addWidget(self.summary_lbl)

    def set_images(self, images: List[ImageItem]) -> None:
        self._generation += 1
        self._images = list(images)
        self._item_by_path = {img.path: img for img in self._images}
        self._list_item_by_path.clear()
        self._thumb_cache.clear()
        self.list_widget.clear()

        self._updating_checks = True
        try:
            for img in self._images:
                item = QListWidgetItem(self._placeholder_icon, self._format_caption(img))
                item.setData(Qt.ItemDataRole.UserRole, img.path)
                item.setFlags(
                    item.flags()
                    | Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEnabled
                )
                item.setCheckState(
                    Qt.CheckState.Checked if img.selected else Qt.CheckState.Unchecked
                )
                item.setToolTip(self._format_tooltip(img))
                self.list_widget.addItem(item)
                self._list_item_by_path[img.path] = item
        finally:
            self._updating_checks = False

        self._apply_filter()
        self._update_summary()

        # Queue async thumbnail generation (bounded to avoid huge memory use; caches up to 400 thumbs, loads on demand)
        gen = self._generation
        for img in self._images[:500]:
            self._pool.start(_ThumbTask(img.path, 180, gen, self._signals))

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)
        else:
            self.current_image_changed.emit(None)

    def _format_caption(self, img: ImageItem) -> str:
        name = img.filename if len(img.filename) <= 18 else img.filename[:15] + "..."
        badge = {
            ImageStatus.PENDING: "•",
            ImageStatus.PROCESSING: "⟳",
            ImageStatus.COMPLETED: "✓",
            ImageStatus.FAILED: "✕",
            ImageStatus.SKIPPED: "–",
        }.get(img.status, "•")
        dims = f"{img.width}×{img.height}" if img.width and img.height else ""
        return f"{badge} {name}\n{dims}"

    def _format_tooltip(self, img: ImageItem) -> str:
        kb = img.file_size / 1024.0
        lines = [
            f"File: {img.filename}",
            f"Path: {img.path}",
            f"Dimensions: {img.width} × {img.height} ({img.format})",
            f"Size: {kb:.1f} KB",
            f"Status: {img.status.value.upper()}",
        ]
        if img.output_path:
            lines.append(f"Output: {img.output_path}")
        if img.error_message:
            lines.append(f"Error: {img.error_message}")
        return "\n".join(lines)

    def _decorate_thumb(self, pix: QPixmap, status: ImageStatus) -> QIcon:
        # Draw a crisp colored status dot in top-right corner
        out = QPixmap(pix)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor(STATUS_BADGE_COLORS.get(status, "#64748B"))
        p.setBrush(color)
        p.setPen(QColor("#0F1117"))
        r = 12
        p.drawEllipse(max(2, out.width() - r - 4), 4, r, r)
        p.end()
        return QIcon(out)

    def _on_thumb_loaded(self, path: str, pix: QPixmap, generation: int) -> None:
        if generation != self._generation:
            return
        self._thumb_cache[path] = pix
        list_item = self._list_item_by_path.get(path)
        img = self._item_by_path.get(path)
        if list_item and img:
            list_item.setIcon(self._decorate_thumb(pix, img.status))

    def update_image_status(self, path: str, status: ImageStatus, output_path: str = "", error: str = "") -> None:
        img = self._item_by_path.get(path)
        list_item = self._list_item_by_path.get(path)
        if not img or not list_item:
            return
        img.status = status
        img.output_path = output_path
        img.error_message = error
        list_item.setText(self._format_caption(img))
        list_item.setToolTip(self._format_tooltip(img))
        if path in self._thumb_cache:
            list_item.setIcon(self._decorate_thumb(self._thumb_cache[path], status))
        self._update_summary()

    def _on_item_check_changed(self, item: QListWidgetItem) -> None:
        if self._updating_checks:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        img = self._item_by_path.get(path)
        if img:
            img.selected = item.checkState() == Qt.CheckState.Checked
        self._update_summary()
        self.selection_changed.emit(len(self.get_selected_images()))

    def _on_current_item_changed(self, current: Optional[QListWidgetItem], _prev) -> None:
        if current is None:
            self.current_image_changed.emit(None)
            return
        path = current.data(Qt.ItemDataRole.UserRole)
        img = self._item_by_path.get(path)
        # Ensure thumbnail is loaded if beyond initial batch
        if path and path not in self._thumb_cache:
            self._pool.start(_ThumbTask(path, 180, self._generation, self._signals))
        self.current_image_changed.emit(img)

    def _on_zoom_changed(self, val: int) -> None:
        self._thumb_size = val
        self.list_widget.setIconSize(QSize(val, val))
        self.list_widget.setGridSize(QSize(val + 32, val + 52))

    def _apply_filter(self) -> None:
        query = self.search_edit.text().strip().lower()
        status_val = self.status_filter.currentData()
        visible = 0
        for img in self._images:
            item = self._list_item_by_path.get(img.path)
            if not item:
                continue
            match_text = not query or query in img.filename.lower() or query in img.relative_path.lower()
            if status_val == "all":
                match_status = True
            elif status_val == "selected":
                match_status = img.selected
            else:
                match_status = img.status.value == status_val
            show = match_text and match_status
            item.setHidden(not show)
            if show:
                visible += 1
        self._update_summary(visible)

    def set_all_selected(self, selected: bool) -> None:
        self._updating_checks = True
        try:
            for img in self._images:
                item = self._list_item_by_path.get(img.path)
                if item and not item.isHidden():
                    img.selected = selected
                    item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        finally:
            self._updating_checks = False
        self._update_summary()
        self.selection_changed.emit(len(self.get_selected_images()))

    def invert_selection(self) -> None:
        self._updating_checks = True
        try:
            for img in self._images:
                item = self._list_item_by_path.get(img.path)
                if item and not item.isHidden():
                    img.selected = not img.selected
                    item.setCheckState(Qt.CheckState.Checked if img.selected else Qt.CheckState.Unchecked)
        finally:
            self._updating_checks = False
        self._update_summary()
        self.selection_changed.emit(len(self.get_selected_images()))

    def select_failed_only(self) -> None:
        self._updating_checks = True
        try:
            for img in self._images:
                item = self._list_item_by_path.get(img.path)
                if item:
                    img.selected = img.status == ImageStatus.FAILED
                    item.setCheckState(Qt.CheckState.Checked if img.selected else Qt.CheckState.Unchecked)
        finally:
            self._updating_checks = False
        self._update_summary()
        self.selection_changed.emit(len(self.get_selected_images()))

    def get_selected_images(self) -> List[ImageItem]:
        return [img for img in self._images if img.selected]

    def get_all_images(self) -> List[ImageItem]:
        return list(self._images)

    def get_current_image(self) -> Optional[ImageItem]:
        item = self.list_widget.currentItem()
        if not item:
            return self._images[0] if self._images else None
        path = item.data(Qt.ItemDataRole.UserRole)
        return self._item_by_path.get(path)

    def _update_summary(self, visible_count: Optional[int] = None) -> None:
        total = len(self._images)
        selected = sum(1 for i in self._images if i.selected)
        done = sum(1 for i in self._images if i.status == ImageStatus.COMPLETED)
        failed = sum(1 for i in self._images if i.status == ImageStatus.FAILED)
        rem = max(0, total - done - failed)
        vis_part = f" | Showing {visible_count}" if visible_count is not None and visible_count != total else ""
        self.summary_lbl.setText(
            f"Total: {total}  •  Selected: {selected}  •  Done: {done}  •  Failed: {failed}  •  Remaining: {rem}{vis_part}"
        )

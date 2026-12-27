"""Interactive Before / After image comparison canvas with zoom, split-slider, and checkerboard."""

from __future__ import annotations

from typing import Optional

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import make_checkerboard_brush, pil_to_qpixmap


class _ComparisonCanvas(QWidget):
    """Custom painted canvas supporting Split-Slider, Side-by-Side, Before, and After views."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 260)
        self._before_pix: Optional[QPixmap] = None
        self._after_pix: Optional[QPixmap] = None
        self._mode: str = "split"  # split, side_by_side, after, before
        self._split_ratio: float = 0.5
        self._zoom: float = 1.0
        self._fit_mode: bool = True
        self._dragging_split: bool = False
        self._checker_brush = make_checkerboard_brush(10)
        self.setMouseTracking(True)

    def set_images(self, before: Optional[QPixmap], after: Optional[QPixmap]) -> None:
        self._before_pix = before
        self._after_pix = after
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.update()

    def set_zoom(self, zoom: float) -> None:
        self._fit_mode = False
        self._zoom = max(0.15, min(4.0, zoom))
        self.update()

    def set_fit(self) -> None:
        self._fit_mode = True
        self._zoom = 1.0
        self.update()

    def _compute_draw_rect(self, pix: QPixmap, bounds: QRectF) -> QRectF:
        pw, ph = float(max(1, pix.width())), float(max(1, pix.height()))
        if self._fit_mode:
            scale = min(bounds.width() / pw, bounds.height() / ph)
        else:
            scale = self._zoom
        dw, dh = pw * scale, ph * scale
        x = bounds.x() + (bounds.width() - dw) / 2.0
        y = bounds.y() + (bounds.height() - dh) / 2.0
        return QRectF(x, y, dw, dh)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w, h = self.width(), self.height()
        painter.fillRect(0, 0, w, h, QColor("#11141C"))

        primary = self._after_pix or self._before_pix
        if primary is None or primary.isNull():
            painter.setPen(QColor("#64748B"))
            painter.drawText(
                QRectF(0, 0, w, h),
                Qt.AlignmentFlag.AlignCenter,
                "Select an image and click Preview to inspect Before / After",
            )
            painter.end()
            return

        pad = 16.0
        full_bounds = QRectF(pad, pad, max(10.0, w - 2 * pad), max(10.0, h - 2 * pad))

        if self._mode == "side_by_side" and self._before_pix and self._after_pix:
            half_w = (full_bounds.width() - 12.0) / 2.0
            left_bounds = QRectF(full_bounds.x(), full_bounds.y(), half_w, full_bounds.height())
            right_bounds = QRectF(
                full_bounds.x() + half_w + 12.0, full_bounds.y(), half_w, full_bounds.height()
            )
            r_before = self._compute_draw_rect(self._before_pix, left_bounds)
            r_after = self._compute_draw_rect(self._after_pix, right_bounds)

            painter.fillRect(r_before, self._checker_brush)
            painter.drawPixmap(r_before.toRect(), self._before_pix)
            painter.fillRect(r_after, self._checker_brush)
            painter.drawPixmap(r_after.toRect(), self._after_pix)

            self._draw_pill_label(painter, left_bounds.x() + 8, left_bounds.y() + 8, "BEFORE")
            self._draw_pill_label(painter, right_bounds.x() + 8, right_bounds.y() + 8, "AFTER")

        elif self._mode == "before" and self._before_pix:
            rect = self._compute_draw_rect(self._before_pix, full_bounds)
            painter.fillRect(rect, self._checker_brush)
            painter.drawPixmap(rect.toRect(), self._before_pix)
            self._draw_pill_label(painter, rect.x() + 8, rect.y() + 8, "BEFORE")

        elif self._mode == "after" or not self._before_pix or not self._after_pix:
            pix = self._after_pix if self._after_pix else self._before_pix
            rect = self._compute_draw_rect(pix, full_bounds)
            painter.fillRect(rect, self._checker_brush)
            painter.drawPixmap(rect.toRect(), pix)
            tag = "AFTER" if self._after_pix else "ORIGINAL"
            self._draw_pill_label(painter, rect.x() + 8, rect.y() + 8, tag)

        else:
            # Split comparison slider
            rect = self._compute_draw_rect(self._after_pix, full_bounds)
            painter.fillRect(rect, self._checker_brush)

            split_x = rect.x() + rect.width() * self._split_ratio
            # Left side = BEFORE
            painter.save()
            painter.setClipRect(QRectF(rect.x(), rect.y(), split_x - rect.x(), rect.height()))
            painter.drawPixmap(rect.toRect(), self._before_pix)
            painter.restore()

            # Right side = AFTER
            painter.save()
            painter.setClipRect(QRectF(split_x, rect.y(), rect.right() - split_x, rect.height()))
            painter.drawPixmap(rect.toRect(), self._after_pix)
            painter.restore()

            # Split divider line + draggable handle
            pen = QPen(QColor("#6366F1"), 2)
            painter.setPen(pen)
            painter.drawLine(QPointF(split_x, rect.top()), QPointF(split_x, rect.bottom()))

            handle_y = rect.center().y()
            painter.setBrush(QColor("#6366F1"))
            painter.setPen(QPen(QColor("#FFFFFF"), 2))
            painter.drawEllipse(QPointF(split_x, handle_y), 11, 11)

            self._draw_pill_label(painter, rect.x() + 8, rect.y() + 8, "BEFORE")
            self._draw_pill_label(painter, rect.right() - 62, rect.y() + 8, "AFTER")

        painter.end()

    def _draw_pill_label(self, painter: QPainter, x: float, y: float, text: str) -> None:
        rect = QRectF(x, y, 56, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(15, 17, 23, 195))
        painter.drawRoundedRect(rect, 5, 5)
        painter.setPen(QColor("#E2E8F0"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._mode == "split" and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_split = True
            self._update_split_from_x(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging_split:
            self._update_split_from_x(event.position().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging_split = False

    def _update_split_from_x(self, mx: float) -> None:
        if not self._after_pix:
            return
        pad = 16.0
        full_bounds = QRectF(pad, pad, max(10.0, self.width() - 2 * pad), max(10.0, self.height() - 2 * pad))
        rect = self._compute_draw_rect(self._after_pix, full_bounds)
        if rect.width() > 1:
            self._split_ratio = max(0.0, min(1.0, (mx - rect.x()) / rect.width()))
            self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self.set_zoom((self._zoom if not self._fit_mode else 1.0) * 1.15)
        elif delta < 0:
            self.set_zoom((self._zoom if not self._fit_mode else 1.0) / 1.15)


class BeforeAfterViewer(QFrame):
    """Complete preview panel with mode selector, zoom controls, and info bar."""

    def __init__(self, title: str = "Live Before / After Preview", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Toolbar
        top = QHBoxLayout()
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("SectionHeader")
        top.addWidget(self.title_lbl)
        top.addStretch()

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Split Slider", "split")
        self.mode_combo.addItem("Side by Side", "side_by_side")
        self.mode_combo.addItem("After Only", "after")
        self.mode_combo.addItem("Before Only", "before")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        top.addWidget(self.mode_combo)

        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setFixedWidth(30)
        self.zoom_out_btn.clicked.connect(lambda: self._step_zoom(0.8))

        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(25, 300)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setFixedWidth(90)
        self.zoom_slider.valueChanged.connect(self._on_slider_zoom)

        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedWidth(30)
        self.zoom_in_btn.clicked.connect(lambda: self._step_zoom(1.25))

        self.fit_btn = QPushButton("Fit")
        self.fit_btn.setFixedWidth(44)
        self.fit_btn.clicked.connect(self.fit_to_view)

        top.addWidget(self.zoom_out_btn)
        top.addWidget(self.zoom_slider)
        top.addWidget(self.zoom_in_btn)
        top.addWidget(self.fit_btn)
        layout.addLayout(top)

        self.canvas = _ComparisonCanvas()
        layout.addWidget(self.canvas, 1)

        self.info_lbl = QLabel("No preview rendered yet")
        self.info_lbl.setObjectName("MutedLabel")
        layout.addWidget(self.info_lbl)

    def _on_mode_changed(self) -> None:
        self.canvas.set_mode(self.mode_combo.currentData())

    def _on_slider_zoom(self, val: int) -> None:
        self.canvas.set_zoom(val / 100.0)

    def _step_zoom(self, factor: float) -> None:
        val = int(round(self.zoom_slider.value() * factor))
        self.zoom_slider.setValue(max(25, min(300, val)))

    def fit_to_view(self) -> None:
        self.canvas.set_fit()

    def set_pil_images(
        self,
        before: Optional[Image.Image],
        after: Optional[Image.Image],
        info_text: str = "",
    ) -> None:
        b_pix = pil_to_qpixmap(before) if before is not None else None
        a_pix = pil_to_qpixmap(after) if after is not None else None
        self.canvas.set_images(b_pix, a_pix)
        if info_text:
            self.info_lbl.setText(info_text)
        elif before and after:
            self.info_lbl.setText(
                f"Before: {before.width}×{before.height} px  →  After: {after.width}×{after.height} px"
            )
        elif before:
            self.info_lbl.setText(f"Original: {before.width}×{before.height} px")

    def clear(self) -> None:
        self.canvas.set_images(None, None)
        self.info_lbl.setText("No preview rendered yet")

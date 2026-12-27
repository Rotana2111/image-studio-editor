"""Interactive Studio Canvas with Pan, Zoom, Fit, Before/After Split, Brush/Eraser Masking, and Selection."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageFilter
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import make_checkerboard_brush, pil_to_qpixmap


class _StudioCanvasSurface(QWidget):
    """Interactive custom-painted canvas supporting pan, zoom, mask brush/eraser, selection, and split compare."""

    image_dropped = Signal(str)
    mask_changed = Signal()
    selection_changed = Signal(object)  # (x1, y1, x2, y2) or None

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(400, 320)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)

        self._before_pix: Optional[QPixmap] = None
        self._after_pix: Optional[QPixmap] = None
        self._img_w: int = 0
        self._img_h: int = 0

        self._tool: str = "pan"  # pan, brush, eraser, select
        self._brush_size: int = 36
        self._brush_softness: float = 0.25  # 0.0 .. 1.0
        self._compare_split: bool = False
        self._split_ratio: float = 0.5

        self._zoom: float = 1.0
        self._fit_mode: bool = True
        self._pan_offset = QPointF(0.0, 0.0)

        self._mask_img: Optional[QImage] = None
        self._mask_undo: List[QImage] = []
        self._mask_redo: List[QImage] = []

        self._sel_start: Optional[QPointF] = None
        self._sel_rect_img: Optional[QRectF] = None

        self._dragging = False
        self._dragging_split = False
        self._last_mouse = QPointF(0.0, 0.0)
        self._hover_pos: Optional[QPointF] = None
        self._checker = make_checkerboard_brush(10)

    def set_images(self, after_pil: Optional[Image.Image], before_pil: Optional[Image.Image] = None, reset_mask: bool = False) -> None:
        self._after_pix = pil_to_qpixmap(after_pil) if after_pil is not None else None
        self._before_pix = pil_to_qpixmap(before_pil) if before_pil is not None else self._before_pix
        if after_pil is not None:
            new_w, new_h = after_pil.size
            size_changed = (new_w != self._img_w or new_h != self._img_h)
            self._img_w, self._img_h = new_w, new_h
            if reset_mask or size_changed or self._mask_img is None:
                self._init_mask(new_w, new_h)
        self.update()

    def _init_mask(self, w: int, h: int) -> None:
        self._mask_img = QImage(max(1, w), max(1, h), QImage.Format.Format_Grayscale8)
        self._mask_img.fill(0)
        self._mask_undo.clear()
        self._mask_redo.clear()
        self._sel_rect_img = None

    def set_tool(self, tool: str) -> None:
        self._tool = tool
        if tool == "pan":
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif tool in ("brush", "eraser", "select"):
            self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def set_brush_size(self, size: int) -> None:
        self._brush_size = max(4, min(250, int(size)))
        self.update()

    def set_brush_softness(self, softness: float) -> None:
        self._brush_softness = max(0.0, min(1.0, float(softness)))

    def set_compare_split(self, enabled: bool) -> None:
        self._compare_split = enabled
        self.update()

    def set_zoom(self, zoom: float) -> None:
        self._fit_mode = False
        self._zoom = max(0.1, min(6.0, float(zoom)))
        self.update()

    def fit_to_view(self) -> None:
        self._fit_mode = True
        self._zoom = 1.0
        self._pan_offset = QPointF(0.0, 0.0)
        self.update()

    def clear_mask(self) -> None:
        if self._mask_img is None:
            return
        self._push_mask_undo()
        self._mask_img.fill(0)
        self.mask_changed.emit()
        self.update()

    def invert_mask(self) -> None:
        if self._mask_img is None:
            return
        self._push_mask_undo()
        self._mask_img.invertPixels()
        self.mask_changed.emit()
        self.update()

    def clear_selection(self) -> None:
        self._sel_rect_img = None
        self.selection_changed.emit(None)
        self.update()

    def undo_mask(self) -> bool:
        if not self._mask_undo or self._mask_img is None:
            return False
        self._mask_redo.append(self._mask_img.copy())
        self._mask_img = self._mask_undo.pop()
        self.mask_changed.emit()
        self.update()
        return True

    def redo_mask(self) -> bool:
        if not self._mask_redo or self._mask_img is None:
            return False
        self._mask_undo.append(self._mask_img.copy())
        self._mask_img = self._mask_redo.pop()
        self.mask_changed.emit()
        self.update()
        return True

    def _push_mask_undo(self) -> None:
        if self._mask_img is None:
            return
        self._mask_undo.append(self._mask_img.copy())
        if len(self._mask_undo) > 25:
            self._mask_undo.pop(0)
        self._mask_redo.clear()

    def has_mask(self) -> bool:
        if self._mask_img is None:
            return False
        pil = self.get_mask_pil()
        return pil is not None and pil.getextrema()[1] > 0

    def get_mask_pil(self) -> Optional[Image.Image]:
        if self._mask_img is None:
            return None
        q = self._mask_img.convertToFormat(QImage.Format.Format_Grayscale8)
        ptr = q.constBits()
        raw = bytes(ptr[: q.sizeInBytes()])
        pil = Image.frombytes("L", (q.width(), q.height()), raw, "raw", "L", q.bytesPerLine())
        if self._brush_softness > 0.05:
            pil = pil.filter(ImageFilter.GaussianBlur(radius=self._brush_softness * 4.0))
        return pil

    def get_selection_box(self) -> Optional[Tuple[int, int, int, int]]:
        if self._sel_rect_img is None:
            return None
        r = self._sel_rect_img.normalized()
        if r.width() < 4 or r.height() < 4:
            return None
        return (
            max(0, int(round(r.left()))),
            max(0, int(round(r.top()))),
            min(self._img_w, int(round(r.right()))),
            min(self._img_h, int(round(r.bottom()))),
        )

    def _image_draw_rect(self) -> QRectF:
        if self._after_pix is None or self._after_pix.isNull():
            return QRectF()
        pad = 20.0
        bw = max(10.0, self.width() - 2 * pad)
        bh = max(10.0, self.height() - 2 * pad)
        pw, ph = float(max(1, self._after_pix.width())), float(max(1, self._after_pix.height()))
        scale = min(bw / pw, bh / ph) if self._fit_mode else self._zoom
        dw, dh = pw * scale, ph * scale
        x = (self.width() - dw) / 2.0 + self._pan_offset.x()
        y = (self.height() - dh) / 2.0 + self._pan_offset.y()
        return QRectF(x, y, dw, dh)

    def _widget_to_image(self, pos: QPointF) -> Optional[QPointF]:
        rect = self._image_draw_rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return None
        ix = (pos.x() - rect.x()) * (self._img_w / rect.width())
        iy = (pos.y() - rect.y()) * (self._img_h / rect.height())
        return QPointF(ix, iy)

    def _paint_mask_stroke(self, p1: QPointF, p2: QPointF) -> None:
        if self._mask_img is None:
            return
        painter = QPainter(self._mask_img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        val = 255 if self._tool == "brush" else 0
        color = QColor(val, val, val)
        pen = QPen(color, self._brush_size, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(p1, p2)
        painter.end()
        self.mask_changed.emit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), QColor("#0C0F17"))

        if self._after_pix is None or self._after_pix.isNull():
            painter.setPen(QColor("#64748B"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Drop an image here or click 'Import Image' to begin editing",
            )
            painter.end()
            return

        rect = self._image_draw_rect()
        painter.fillRect(rect, self._checker)

        if self._compare_split and self._before_pix is not None:
            split_x = rect.x() + rect.width() * self._split_ratio
            painter.save()
            painter.setClipRect(QRectF(rect.x(), rect.y(), split_x - rect.x(), rect.height()))
            painter.drawPixmap(rect.toRect(), self._before_pix)
            painter.restore()

            painter.save()
            painter.setClipRect(QRectF(split_x, rect.y(), rect.right() - split_x, rect.height()))
            painter.drawPixmap(rect.toRect(), self._after_pix)
            painter.restore()

            painter.setPen(QPen(QColor("#8B5CF6"), 2))
            painter.drawLine(QPointF(split_x, rect.top()), QPointF(split_x, rect.bottom()))
            painter.setBrush(QColor("#6366F1"))
            painter.setPen(QPen(QColor("#FFFFFF"), 2))
            painter.drawEllipse(QPointF(split_x, rect.center().y()), 10, 10)
        else:
            painter.drawPixmap(rect.toRect(), self._after_pix)

        # Draw translucent purple-magenta mask overlay
        if self._mask_img is not None:
            overlay = QImage(self._mask_img.size(), QImage.Format.Format_ARGB32)
            overlay.fill(Qt.GlobalColor.transparent)
            # Fast numpy alpha tint for mask visualization
            q_gray = self._mask_img.convertToFormat(QImage.Format.Format_Grayscale8)
            mw, mh = q_gray.width(), q_gray.height()
            raw = bytes(q_gray.constBits()[: q_gray.sizeInBytes()])
            m_arr = np.frombuffer(raw, dtype=np.uint8).reshape(mh, q_gray.bytesPerLine())[:, :mw]
            if np.any(m_arr > 0):
                rgba = np.zeros((mh, mw, 4), dtype=np.uint8)
                rgba[:, :, 0] = 168  # R
                rgba[:, :, 1] = 85   # G
                rgba[:, :, 2] = 247  # B (violet/purple mask)
                rgba[:, :, 3] = (m_arr.astype(np.float32) * 0.52).astype(np.uint8)
                ov_q = QImage(rgba.data, mw, mh, mw * 4, QImage.Format.Format_RGBA8888)
                painter.drawImage(rect, ov_q)

        # Draw Selection Box
        if self._sel_rect_img is not None and self._img_w > 0 and self._img_h > 0:
            r = self._sel_rect_img.normalized()
            sx = rect.width() / float(self._img_w)
            sy = rect.height() / float(self._img_h)
            sel_w = QRectF(rect.x() + r.x() * sx, rect.y() + r.y() * sy, r.width() * sx, r.height() * sy)
            painter.setPen(QPen(QColor("#38BDF8"), 2, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(56, 189, 248, 35))
            painter.drawRect(sel_w)

        # Draw brush cursor ring
        if self._tool in ("brush", "eraser") and self._hover_pos is not None and rect.contains(self._hover_pos):
            scale = rect.width() / float(max(1, self._img_w))
            rad = max(3.0, (self._brush_size * scale) / 2.0)
            pen_col = QColor("#C084FC") if self._tool == "brush" else QColor("#F87171")
            painter.setPen(QPen(pen_col, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(self._hover_pos, rad, rad)

        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        self._last_mouse = pos
        if self._after_pix is None:
            return

        rect = self._image_draw_rect()
        if self._compare_split and event.button() == Qt.MouseButton.LeftButton:
            split_x = rect.x() + rect.width() * self._split_ratio
            if abs(pos.x() - split_x) < 18:
                self._dragging_split = True
                return

        if event.button() == Qt.MouseButton.MiddleButton or (self._tool == "pan" and event.button() == Qt.MouseButton.LeftButton):
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() == Qt.MouseButton.LeftButton:
            img_pt = self._widget_to_image(pos)
            if img_pt is None:
                return
            if self._tool in ("brush", "eraser"):
                self._push_mask_undo()
                self._dragging = True
                self._paint_mask_stroke(img_pt, img_pt)
                self.update()
            elif self._tool == "select":
                self._dragging = True
                self._sel_start = img_pt
                self._sel_rect_img = QRectF(img_pt, img_pt)
                self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        self._hover_pos = pos

        if self._dragging_split:
            rect = self._image_draw_rect()
            if rect.width() > 1:
                self._split_ratio = max(0.0, min(1.0, (pos.x() - rect.x()) / rect.width()))
                self.update()
            return

        if self._dragging:
            if self._tool == "pan" or (event.buttons() & Qt.MouseButton.MiddleButton):
                delta = pos - self._last_mouse
                self._pan_offset += delta
                self._last_mouse = pos
                self.update()
                return

            p1 = self._widget_to_image(self._last_mouse)
            p2 = self._widget_to_image(pos)
            self._last_mouse = pos
            if p1 and p2:
                if self._tool in ("brush", "eraser"):
                    self._paint_mask_stroke(p1, p2)
                    self.update()
                elif self._tool == "select" and self._sel_start is not None:
                    self._sel_rect_img = QRectF(self._sel_start, p2)
                    self.update()
        else:
            if self._tool in ("brush", "eraser"):
                self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = False
        self._dragging_split = False
        if self._tool == "pan":
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif self._tool == "select":
            self.selection_changed.emit(self.get_selection_box())

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        cur = self._zoom if not self._fit_mode else (
            self._image_draw_rect().width() / float(max(1, self._img_w))
        )
        if delta > 0:
            self.set_zoom(cur * 1.15)
        elif delta < 0:
            self.set_zoom(cur / 1.15)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if Path(url.toLocalFile()).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                    event.acceptProposedAction()
                    return

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                self.image_dropped.emit(str(p))
                return


class InteractiveStudioCanvas(QFrame):
    """Complete interactive canvas widget with tool bar, brush controls, zoom, compare, and fullscreen."""

    image_dropped = Signal(str)
    mask_changed = Signal()
    fullscreen_requested = Signal()

    def __init__(self, show_mask_tools: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._build_ui(show_mask_tools)

    def _build_ui(self, show_mask_tools: bool) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Toolbar
        tb = QHBoxLayout()
        tb.setSpacing(6)

        self.pan_btn = QPushButton("✋ Pan")
        self.pan_btn.setObjectName("ChipButton")
        self.pan_btn.setCheckable(True)
        self.pan_btn.setChecked(True)
        self.pan_btn.clicked.connect(lambda: self.select_tool("pan"))
        tb.addWidget(self.pan_btn)

        self.sel_btn = QPushButton("⬚ Select")
        self.sel_btn.setObjectName("ChipButton")
        self.sel_btn.setCheckable(True)
        self.sel_btn.clicked.connect(lambda: self.select_tool("select"))
        tb.addWidget(self.sel_btn)

        self.brush_btn = QPushButton("🖌 Mask Brush")
        self.brush_btn.setObjectName("ChipButton")
        self.brush_btn.setCheckable(True)
        self.brush_btn.clicked.connect(lambda: self.select_tool("brush"))

        self.eraser_btn = QPushButton("⌫ Eraser")
        self.eraser_btn.setObjectName("ChipButton")
        self.eraser_btn.setCheckable(True)
        self.eraser_btn.clicked.connect(lambda: self.select_tool("eraser"))

        self.clear_mask_btn = QPushButton("Clear Mask")
        self.clear_mask_btn.clicked.connect(lambda: self.surface.clear_mask())

        if show_mask_tools:
            tb.addWidget(self.brush_btn)
            tb.addWidget(self.eraser_btn)
            tb.addWidget(self.clear_mask_btn)

        tb.addStretch()

        self.compare_btn = QPushButton("◧ Before/After")
        self.compare_btn.setObjectName("ChipButton")
        self.compare_btn.setCheckable(True)
        self.compare_btn.toggled.connect(lambda c: self.surface.set_compare_split(c))
        tb.addWidget(self.compare_btn)

        z_out = QPushButton("−")
        z_out.setFixedWidth(28)
        z_out.clicked.connect(lambda: self._step_zoom(0.8))
        z_in = QPushButton("+")
        z_in.setFixedWidth(28)
        z_in.clicked.connect(lambda: self._step_zoom(1.25))
        fit_btn = QPushButton("Fit")
        fit_btn.clicked.connect(lambda: self.surface.fit_to_view())
        fs_btn = QPushButton("⛶")
        fs_btn.setToolTip("Toggle Fullscreen (F11)")
        fs_btn.setFixedWidth(32)
        fs_btn.clicked.connect(self.fullscreen_requested.emit)

        for b in (z_out, z_in, fit_btn, fs_btn):
            tb.addWidget(b)
        layout.addLayout(tb)

        # Optional brush size / softness strip
        self.brush_bar = QWidget()
        bb = QHBoxLayout(self.brush_bar)
        bb.setContentsMargins(2, 0, 2, 0)
        bb.setSpacing(8)
        bb.addWidget(QLabel("Brush Size:"))
        self.brush_slider = QSlider(Qt.Orientation.Horizontal)
        self.brush_slider.setRange(6, 180)
        self.brush_slider.setValue(36)
        self.brush_slider.setFixedWidth(130)
        self.brush_sz_lbl = QLabel("36 px")
        self.brush_slider.valueChanged.connect(self._on_brush_size)
        bb.addWidget(self.brush_slider)
        bb.addWidget(self.brush_sz_lbl)

        bb.addWidget(QLabel("Softness:"))
        self.soft_slider = QSlider(Qt.Orientation.Horizontal)
        self.soft_slider.setRange(0, 100)
        self.soft_slider.setValue(25)
        self.soft_slider.setFixedWidth(100)
        self.soft_slider.valueChanged.connect(lambda v: self.surface.set_brush_softness(v / 100.0))
        bb.addWidget(self.soft_slider)

        inv_btn = QPushButton("Invert Mask")
        inv_btn.clicked.connect(lambda: self.surface.invert_mask())
        undo_m = QPushButton("↶ Mask Undo")
        undo_m.clicked.connect(lambda: self.surface.undo_mask())
        bb.addWidget(inv_btn)
        bb.addWidget(undo_m)
        bb.addStretch()
        self.brush_bar.setVisible(show_mask_tools)
        layout.addWidget(self.brush_bar)

        self.surface = _StudioCanvasSurface()
        self.surface.image_dropped.connect(self.image_dropped.emit)
        self.surface.mask_changed.connect(self.mask_changed.emit)
        layout.addWidget(self.surface, 1)

        self.info_lbl = QLabel("Drop an image or click Import to start")
        self.info_lbl.setObjectName("MutedLabel")
        layout.addWidget(self.info_lbl)

    def select_tool(self, tool: str) -> None:
        for key, btn in (
            ("pan", self.pan_btn),
            ("select", self.sel_btn),
            ("brush", self.brush_btn),
            ("eraser", self.eraser_btn),
        ):
            btn.setChecked(key == tool)
        self.surface.set_tool(tool)

    def _on_brush_size(self, val: int) -> None:
        self.brush_sz_lbl.setText(f"{val} px")
        self.surface.set_brush_size(val)

    def _step_zoom(self, factor: float) -> None:
        cur = self.surface._zoom if not self.surface._fit_mode else 1.0
        self.surface.set_zoom(cur * factor)

    def set_images(
        self,
        after_pil: Optional[Image.Image],
        before_pil: Optional[Image.Image] = None,
        info_text: str = "",
        reset_mask: bool = False,
    ) -> None:
        self.surface.set_images(after_pil, before_pil, reset_mask=reset_mask)
        if info_text:
            self.info_lbl.setText(info_text)
        elif after_pil is not None:
            self.info_lbl.setText(f"{after_pil.width} × {after_pil.height} px  •  Mode: {after_pil.mode}")

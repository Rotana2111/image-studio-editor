"""Multiple Logo & Watermark Overlay engine supporting PNG, WebP, JPG, and SVG."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image

from app.models.pipeline import LogoOverlayConfig
from app.models.templates import LogoPlacement

logger = logging.getLogger(__name__)


def load_svg_as_pil(svg_path: str, target_width: int = 512, target_height: Optional[int] = None) -> Image.Image:
    """Render an SVG file crisply to a Pillow RGBA Image using PySide6.QtSvg (thread-safe QImage)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(svg_path)
    if not renderer.isValid():
        raise ValueError(f"Invalid SVG logo file: {svg_path}")

    default_size = renderer.defaultSize()
    dw = max(1, default_size.width())
    dh = max(1, default_size.height())

    if target_height is None or target_height <= 0:
        scale = max(1, target_width) / float(dw)
        rw = max(1, int(round(dw * scale)))
        rh = max(1, int(round(dh * scale)))
    else:
        rw = max(1, int(target_width))
        rh = max(1, int(target_height))

    qimg = QImage(rw, rh, QImage.Format.Format_RGBA8888)
    qimg.fill(Qt.GlobalColor.transparent)
    painter = QPainter(qimg)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, rw, rh))
    painter.end()

    ptr = qimg.constBits()
    raw_bytes = bytes(ptr[: qimg.sizeInBytes()])
    return Image.frombytes("RGBA", (rw, rh), raw_bytes, "raw", "RGBA", qimg.bytesPerLine())


def inspect_logo_dimensions(logo_path: str) -> Tuple[int, int]:
    """Return natural (width, height) of a PNG/WebP/JPG/SVG logo."""
    p = Path(logo_path)
    if p.suffix.lower() == ".svg":
        try:
            from PySide6.QtSvg import QSvgRenderer

            r = QSvgRenderer(str(p))
            if r.isValid():
                sz = r.defaultSize()
                return (max(1, sz.width()), max(1, sz.height()))
        except Exception:
            return (256, 256)
    with Image.open(p) as im:
        return im.size


def load_logo_image(
    logo_path: str,
    target_width: int,
    target_height: int,
    maintain_aspect: bool = True,
) -> Image.Image:
    """Load a raster or SVG logo resized cleanly to requested dimensions."""
    p = Path(logo_path)
    if not p.exists():
        raise FileNotFoundError(f"Logo file not found: {logo_path}")

    if p.suffix.lower() == ".svg":
        if maintain_aspect:
            return load_svg_as_pil(str(p), target_width=max(1, target_width), target_height=None)
        return load_svg_as_pil(str(p), target_width=max(1, target_width), target_height=max(1, target_height))

    with Image.open(p) as im:
        rgba = im.convert("RGBA")
        lw, lh = rgba.size
        if maintain_aspect:
            scale = max(1, target_width) / float(max(lw, 1))
            nw = max(1, int(round(lw * scale)))
            nh = max(1, int(round(lh * scale)))
        else:
            nw = max(1, target_width)
            nh = max(1, target_height)
        if nw != lw or nh != lh:
            rgba = rgba.resize((nw, nh), Image.Resampling.LANCZOS)
        return rgba


def apply_logo_placements(image: Image.Image, placements: List[LogoPlacement]) -> Image.Image:
    """Overlay one or more logos onto an image with position, size, opacity, margins, and padding."""
    canvas = image.convert("RGBA").copy()
    cw, ch = canvas.size

    for placement in placements:
        if not placement.enabled or not placement.logo_path:
            continue
        if not Path(placement.logo_path).exists():
            logger.warning("Logo path missing, skipping: %s", placement.logo_path)
            continue

        # Target logo dimensions
        if placement.maintain_aspect or placement.custom_width <= 0 or placement.custom_height <= 0:
            target_w = max(8, int(round(cw * (max(1.0, min(100.0, placement.scale_percent)) / 100.0))))
            target_h = target_w
        else:
            target_w = max(8, int(placement.custom_width))
            target_h = max(8, int(placement.custom_height))

        logo_img = load_logo_image(
            placement.logo_path,
            target_width=target_w,
            target_height=target_h,
            maintain_aspect=placement.maintain_aspect,
        )

        # Apply inner padding around logo if set
        pad = max(0, int(placement.padding))
        if pad > 0:
            padded = Image.new("RGBA", (logo_img.width + 2 * pad, logo_img.height + 2 * pad), (0, 0, 0, 0))
            padded.alpha_composite(logo_img, (pad, pad))
            logo_img = padded

        # Apply opacity
        opacity = max(0.0, min(1.0, float(placement.opacity)))
        if opacity < 0.999:
            alpha = logo_img.getchannel("A")
            alpha = alpha.point(lambda a: int(round(a * opacity)))
            logo_img.putalpha(alpha)

        lw, lh = logo_img.size
        mx = int(placement.margin_x)
        my = int(placement.margin_y)
        pos = (placement.position or "bottom_right").lower()

        if pos == "top_left":
            x, y = mx, my
        elif pos == "top_right":
            x, y = cw - lw - mx, my
        elif pos == "bottom_left":
            x, y = mx, ch - lh - my
        elif pos == "bottom_right":
            x, y = cw - lw - mx, ch - lh - my
        elif pos == "center":
            x, y = (cw - lw) // 2 + mx, (ch - lh) // 2 + my
        elif pos == "custom":
            x, y = int(placement.custom_x), int(placement.custom_y)
        else:
            x, y = cw - lw - mx, ch - lh - my

        # Safely composite even if partially outside bounds
        layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        layer.paste(logo_img, (x, y), logo_img)
        canvas.alpha_composite(layer)

    return canvas


def apply_logo_overlay(image: Image.Image, config: LogoOverlayConfig) -> Image.Image:
    """Apply all configured LogoOverlayConfig placements to an image."""
    placements = config.get_placements()
    if not placements:
        return image.convert("RGBA")
    return apply_logo_placements(image, placements)

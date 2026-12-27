"""Batch Image Resize, Crop, Padding & Canvas Expansion engine."""

from __future__ import annotations

from typing import Tuple

from PIL import Image, ImageColor

from app.ai.upscaler import upscale_image
from app.models.pipeline import ResizeCropConfig


def _get_resample(method: str) -> Image.Resampling:
    mapping = {
        "lanczos": Image.Resampling.LANCZOS,
        "bicubic": Image.Resampling.BICUBIC,
        "bilinear": Image.Resampling.BILINEAR,
    }
    return mapping.get((method or "lanczos").lower(), Image.Resampling.LANCZOS)


def _hex_to_rgba(hex_color: str, transparent: bool = False) -> Tuple[int, int, int, int]:
    if transparent:
        return (0, 0, 0, 0)
    try:
        rgb = ImageColor.getrgb(hex_color)
        return (int(rgb[0]), int(rgb[1]), int(rgb[2]), 255)
    except Exception:
        return (255, 255, 255, 255)


def crop_image(image: Image.Image, config: ResizeCropConfig) -> Image.Image:
    """Crop image by aspect ratio, target dimensions, or custom coordinates with anchor positioning."""
    rgba = image.convert("RGBA")
    w, h = rgba.size
    mode = (config.crop_mode or "aspect").lower()

    if mode == "custom_coords":
        x = max(0, min(w - 1, int(config.crop_x)))
        y = max(0, min(h - 1, int(config.crop_y)))
        cw = max(1, min(w - x, int(config.crop_width)))
        ch = max(1, min(h - y, int(config.crop_height)))
        return rgba.crop((x, y, x + cw, y + ch))

    if mode == "dimensions":
        cw = max(1, min(w, int(config.crop_width)))
        ch = max(1, min(h, int(config.crop_height)))
    else:
        # Aspect mode
        aspect_key = (config.crop_aspect or "square").lower()
        if aspect_key == "square":
            target_ratio = 1.0
        elif aspect_key == "portrait":
            target_ratio = 4.0 / 5.0
        elif aspect_key == "landscape":
            target_ratio = 16.0 / 9.0
        else:
            target_ratio = max(1, config.crop_width) / float(max(1, config.crop_height))

        src_ratio = w / float(max(h, 1))
        if src_ratio > target_ratio:
            ch = h
            cw = max(1, int(round(h * target_ratio)))
        else:
            cw = w
            ch = max(1, int(round(w / target_ratio)))

    pos = (config.crop_position or "center").lower()
    left = (w - cw) // 2
    top = (h - ch) // 2
    if pos == "top":
        top = 0
    elif pos == "bottom":
        top = max(0, h - ch)
    elif pos == "left":
        left = 0
    elif pos == "right":
        left = max(0, w - cw)

    return rgba.crop((left, top, left + cw, top + ch))


def resize_image(image: Image.Image, config: ResizeCropConfig) -> Image.Image:
    """Resize image by percentage or custom dimensions with optional aspect ratio lock & upscaling."""
    rgba = image.convert("RGBA")
    w, h = rgba.size
    mode = (config.resize_mode or "dimensions").lower()

    if mode == "percentage":
        factor = max(0.05, float(config.scale_percent) / 100.0)
        if not config.allow_upscale and factor > 1.0:
            factor = 1.0
        new_w = max(1, int(round(w * factor)))
        new_h = max(1, int(round(h * factor)))
    else:
        req_w = max(1, int(config.target_width))
        req_h = max(1, int(config.target_height))
        if config.maintain_aspect_ratio:
            scale = min(req_w / float(max(w, 1)), req_h / float(max(h, 1)))
            if not config.allow_upscale and scale > 1.0:
                scale = 1.0
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
        else:
            if not config.allow_upscale:
                new_w = min(w, req_w)
                new_h = min(h, req_h)
            else:
                new_w, new_h = req_w, req_h

    if new_w == w and new_h == h:
        return rgba

    if (new_w > w or new_h > h) and config.upscale_enhance:
        return upscale_image(rgba, new_w, new_h, enhance_details=True)

    return rgba.resize((new_w, new_h), _get_resample(config.resample_method))


def apply_padding(image: Image.Image, config: ResizeCropConfig) -> Image.Image:
    """Apply directional padding or expand canvas to exact target width × height."""
    rgba = image.convert("RGBA")
    fill = _hex_to_rgba(config.pad_color_hex, config.pad_transparent)

    # First apply explicit directional padding if non-zero
    pt = max(0, int(config.pad_top))
    pb = max(0, int(config.pad_bottom))
    pl = max(0, int(config.pad_left))
    pr = max(0, int(config.pad_right))
    if pt or pb or pl or pr:
        canvas = Image.new("RGBA", (rgba.width + pl + pr, rgba.height + pt + pb), fill)
        canvas.alpha_composite(rgba, (pl, pt))
        rgba = canvas

    # Then expand canvas to target_width × target_height if requested (e.g. square marketplace frame)
    if config.pad_to_target_canvas:
        tw = max(rgba.width, int(config.target_width))
        th = max(rgba.height, int(config.target_height))
        if tw != rgba.width or th != rgba.height:
            canvas = Image.new("RGBA", (tw, th), fill)
            ox = (tw - rgba.width) // 2
            oy = (th - rgba.height) // 2
            canvas.alpha_composite(rgba, (ox, oy))
            rgba = canvas

    return rgba


def apply_resize_and_crop(image: Image.Image, config: ResizeCropConfig) -> Image.Image:
    """Run the full Resize, Crop, and Canvas Expansion stage."""
    out = image.convert("RGBA")
    if config.crop_enabled:
        out = crop_image(out, config)
    if config.resize_enabled:
        out = resize_image(out, config)
    if config.padding_enabled:
        out = apply_padding(out, config)
    return out

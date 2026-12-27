"""Background Template Studio compositor engine."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image, ImageColor, ImageEnhance, ImageFilter

from app.models.pipeline import BgTemplateConfig
from app.models.templates import BackgroundTemplate


def _hex_to_rgb(hex_color: str, fallback: Tuple[int, int, int] = (255, 255, 255)) -> Tuple[int, int, int]:
    try:
        rgb = ImageColor.getrgb(hex_color)
        return (int(rgb[0]), int(rgb[1]), int(rgb[2]))
    except Exception:
        return fallback


def generate_gradient_image(
    width: int, height: int, start_hex: str, end_hex: str, angle_deg: float = 135.0
) -> Image.Image:
    """Create a smooth linear gradient RGBA image of (width, height)."""
    c1 = np.array(_hex_to_rgb(start_hex), dtype=np.float32)
    c2 = np.array(_hex_to_rgb(end_hex), dtype=np.float32)

    rad = math.radians(angle_deg)
    dx, dy = math.cos(rad), math.sin(rad)

    xs = np.linspace(-0.5, 0.5, width, dtype=np.float32)
    ys = np.linspace(-0.5, 0.5, height, dtype=np.float32)
    grid_x, grid_y = np.meshgrid(xs, ys)

    proj = grid_x * dx + grid_y * dy
    p_min, p_max = float(proj.min()), float(proj.max())
    t = (proj - p_min) / max(p_max - p_min, 1e-6)
    t = np.clip(t, 0.0, 1.0)[:, :, None]

    rgb = (c1 * (1.0 - t) + c2 * t).clip(0, 255).astype(np.uint8)
    alpha = np.full((height, width, 1), 255, dtype=np.uint8)
    return Image.fromarray(np.concatenate([rgb, alpha], axis=2), mode="RGBA")


def fit_background_image(bg: Image.Image, target_w: int, target_h: int, fit_mode: str) -> Image.Image:
    """Fit a background image to (target_w, target_h) using cover, contain, or stretch."""
    bg_rgba = bg.convert("RGBA")
    bw, bh = bg_rgba.size
    if bw == target_w and bh == target_h:
        return bg_rgba

    mode = (fit_mode or "cover").lower()
    if mode == "stretch":
        return bg_rgba.resize((target_w, target_h), Image.Resampling.LANCZOS)

    scale_x = target_w / float(max(bw, 1))
    scale_y = target_h / float(max(bh, 1))

    if mode == "contain":
        scale = min(scale_x, scale_y)
        new_w = max(1, int(round(bw * scale)))
        new_h = max(1, int(round(bh * scale)))
        resized = bg_rgba.resize((new_w, new_h), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
        ox = (target_w - new_w) // 2
        oy = (target_h - new_h) // 2
        canvas.alpha_composite(resized, (ox, oy))
        return canvas

    # Default: cover (fill entire canvas without distortion, center crop overflow)
    scale = max(scale_x, scale_y)
    new_w = max(target_w, int(round(bw * scale)))
    new_h = max(target_h, int(round(bh * scale)))
    resized = bg_rgba.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def render_background_canvas(
    template: BackgroundTemplate, target_w: int, target_h: int
) -> Image.Image:
    """Render a BackgroundTemplate (image / solid / gradient) with blur, brightness, and opacity."""
    kind = (template.kind or "solid").lower()
    if kind == "image" and template.image_path and Path(template.image_path).exists():
        with Image.open(template.image_path) as bg_img:
            canvas = fit_background_image(bg_img, target_w, target_h, template.fit_mode)
    elif kind == "gradient":
        canvas = generate_gradient_image(
            target_w, target_h, template.color_hex, template.gradient_end_hex, template.gradient_angle
        )
    else:
        rgb = _hex_to_rgb(template.color_hex)
        canvas = Image.new("RGBA", (target_w, target_h), (*rgb, 255))

    # Blur adjustment
    if template.blur_radius > 0.1:
        canvas = canvas.filter(ImageFilter.GaussianBlur(radius=float(template.blur_radius)))

    # Brightness adjustment (applied to RGB only)
    if abs(template.brightness - 1.0) > 0.01:
        rgb_part = canvas.convert("RGB")
        alpha_part = canvas.getchannel("A")
        bright = ImageEnhance.Brightness(rgb_part).enhance(max(0.1, float(template.brightness)))
        canvas = bright.convert("RGBA")
        canvas.putalpha(alpha_part)

    # Opacity adjustment
    opacity = max(0.0, min(1.0, float(template.opacity)))
    if opacity < 0.999:
        alpha = canvas.getchannel("A")
        alpha = alpha.point(lambda a: int(round(a * opacity)))
        canvas.putalpha(alpha)

    return canvas


def _trim_transparent_margins(rgba: Image.Image) -> Image.Image:
    """Tightly crop around non-transparent product pixels while keeping full details."""
    alpha = rgba.getchannel("A")
    # Threshold slightly above 0 to ignore near-invisible 1-2 alpha noise
    mask = alpha.point(lambda a: 255 if a > 8 else 0)
    bbox = mask.getbbox()
    if not bbox:
        return rgba
    return rgba.crop(bbox)


def apply_background_template(
    foreground: Image.Image,
    config: BgTemplateConfig,
    override_template: BackgroundTemplate | None = None,
) -> Image.Image:
    """
    Composite a foreground product image onto a BackgroundTemplate with automatic
    proportion preservation, alignment, padding, and optional natural drop shadow.
    """
    fg_rgba = foreground.convert("RGBA")
    template = override_template if override_template is not None else config.get_template()
    # Apply config overrides cleanly
    effective_tpl = BackgroundTemplate(
        id=template.id,
        name=template.name,
        kind=template.kind,
        image_path=template.image_path,
        color_hex=template.color_hex,
        gradient_end_hex=template.gradient_end_hex,
        gradient_angle=template.gradient_angle,
        fit_mode=config.fit_mode,
        blur_radius=config.blur_radius,
        brightness=config.brightness,
        opacity=config.opacity,
        category=template.category,
    )

    # Determine output canvas size
    out_w = config.output_width if config.output_width > 0 else fg_rgba.width
    out_h = config.output_height if config.output_height > 0 else fg_rgba.height

    canvas = render_background_canvas(effective_tpl, out_w, out_h)

    # Trim empty transparent margins so alignment & product scaling are accurate
    trimmed_fg = _trim_transparent_margins(fg_rgba)
    fw, fh = trimmed_fg.size

    pad = max(0, int(config.padding_px))
    avail_w = max(16, int(round((out_w - 2 * pad) * max(0.1, min(1.0, config.product_scale)))))
    avail_h = max(16, int(round((out_h - 2 * pad) * max(0.1, min(1.0, config.product_scale)))))

    # Maintain product proportions
    scale = min(avail_w / float(max(fw, 1)), avail_h / float(max(fh, 1)))
    new_fw = max(1, int(round(fw * scale)))
    new_fh = max(1, int(round(fh * scale)))
    scaled_fg = trimmed_fg.resize((new_fw, new_fh), Image.Resampling.LANCZOS)

    # Alignment positioning
    align = (config.alignment or "center").lower()
    x = (out_w - new_fw) // 2
    y = (out_h - new_fh) // 2
    if align == "left":
        x = pad
    elif align == "right":
        x = max(0, out_w - new_fw - pad)
    elif align == "top":
        y = pad
    elif align == "bottom":
        y = max(0, out_h - new_fh - pad)

    # Optional soft studio drop shadow (only meaningful when foreground has transparency)
    if config.drop_shadow and config.shadow_opacity > 0.01:
        fg_alpha = scaled_fg.getchannel("A")
        if fg_alpha.getextrema()[0] < 245:
            shadow_blur = max(6, int(min(out_w, out_h) * 0.02))
            shadow_offset_y = max(4, int(min(out_w, out_h) * 0.012))
            shadow_layer = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            shadow_alpha = fg_alpha.point(lambda a: int(round(a * config.shadow_opacity)))
            black_shape = Image.new("RGBA", (new_fw, new_fh), (0, 0, 0, 255))
            black_shape.putalpha(shadow_alpha)
            sx = max(0, min(out_w - new_fw, x))
            sy = max(0, min(out_h - new_fh, y + shadow_offset_y))
            shadow_layer.paste(black_shape, (sx, sy), black_shape)
            shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=shadow_blur))
            canvas.alpha_composite(shadow_layer)

    # Composite product onto background
    canvas.alpha_composite(scaled_fg, (x, y))
    return canvas

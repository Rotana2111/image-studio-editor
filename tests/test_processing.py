"""Tests for AI background removal, background templates, resize/crop, and PNG/SVG logo overlay."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from app.ai.bg_remover import BackgroundRemover
from app.models.pipeline import BgRemovalConfig, BgTemplateConfig, ResizeCropConfig
from app.models.templates import BackgroundTemplate, LogoPlacement
from app.processing.bg_template import apply_background_template
from app.processing.logo_overlay import apply_logo_placements
from app.processing.resize_crop import apply_resize_and_crop


def _make_studio_product_image(w: int = 400, h: int = 400) -> Image.Image:
    im = Image.new("RGB", (w, h), (242, 244, 248))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([120, 80, 280, 320], radius=24, fill=(210, 60, 50), outline=(120, 30, 25), width=4)
    return im


def test_background_removal_creates_transparency():
    src = _make_studio_product_image()
    remover = BackgroundRemover()
    cfg = BgRemovalConfig(engine="smart_local", alpha_matting=True, edge_refinement=0.5)
    out = remover.remove_background(src, cfg)
    assert out.mode == "RGBA"
    assert out.size == src.size
    alpha = np.array(out)[:, :, 3]
    # Corners must be transparent, center product must be opaque
    assert alpha[5, 5] < 30
    assert alpha[200, 200] > 220


def test_background_template_composition():
    fg = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    ImageDraw.Draw(fg).ellipse([75, 75, 225, 225], fill=(40, 120, 220, 255))

    tpl = BackgroundTemplate(name="Dark Luxury", kind="gradient", color_hex="#1E293B", gradient_end_hex="#0F172A")
    cfg = BgTemplateConfig(
        enabled=True,
        template_data=tpl.to_dict(),
        fit_mode="cover",
        alignment="center",
        product_scale=0.8,
        blur_radius=2.0,
        brightness=1.1,
        opacity=1.0,
        drop_shadow=True,
        output_width=500,
        output_height=500,
    )
    res = apply_background_template(fg, cfg)
    assert res.size == (500, 500)
    # Center is blue product, corner is dark background
    arr = np.array(res)
    assert arr[250, 250, 2] > 180
    assert arr[10, 10, 0] < 60


def test_resize_crop_percentage_presets_upscale_and_padding():
    img = Image.new("RGBA", (600, 400), (200, 100, 50, 255))

    # 1. Scale by 150% (upscale)
    cfg_pct = ResizeCropConfig(
        enabled=True, resize_enabled=True, resize_mode="percentage", scale_percent=150.0, allow_upscale=True
    )
    out_pct = apply_resize_and_crop(img, cfg_pct)
    assert out_pct.size == (900, 600)

    # 2. Square crop + resize to 500x500
    cfg_sq = ResizeCropConfig(
        enabled=True,
        crop_enabled=True,
        crop_mode="aspect",
        crop_aspect="square",
        crop_position="center",
        resize_enabled=True,
        resize_mode="dimensions",
        target_width=500,
        target_height=500,
        maintain_aspect_ratio=True,
    )
    out_sq = apply_resize_and_crop(img, cfg_sq)
    assert out_sq.size == (500, 500)

    # 3. Custom coords crop + canvas expansion padding
    cfg_pad = ResizeCropConfig(
        enabled=True,
        crop_enabled=True,
        crop_mode="custom_coords",
        crop_x=50,
        crop_y=40,
        crop_width=200,
        crop_height=100,
        resize_enabled=False,
        padding_enabled=True,
        pad_top=20,
        pad_bottom=20,
        pad_left=10,
        pad_right=10,
        pad_color_hex="#FFFFFF",
    )
    out_pad = apply_resize_and_crop(img, cfg_pad)
    assert out_pad.size == (220, 140)


def test_multi_logo_png_and_svg_overlay(tmp_path: Path):
    base = Image.new("RGBA", (600, 600), (240, 240, 240, 255))

    png_logo = tmp_path / "logo.png"
    im_lg = Image.new("RGBA", (120, 60), (255, 0, 0, 255))
    im_lg.save(png_logo)

    svg_logo = tmp_path / "mark.svg"
    svg_logo.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
        '<circle cx="50" cy="50" r="45" fill="#00AAFF"/></svg>',
        encoding="utf-8",
    )

    placements = [
        LogoPlacement(logo_path=str(png_logo), position="top_left", scale_percent=20.0, opacity=1.0, margin_x=10, margin_y=10),
        LogoPlacement(logo_path=str(svg_logo), position="bottom_right", scale_percent=18.0, opacity=0.9, margin_x=10, margin_y=10),
    ]
    out = apply_logo_placements(base, placements)
    arr = np.array(out)
    # Red PNG at top-left
    assert arr[25, 25, 0] > 230 and arr[25, 25, 1] < 30
    # Cyan/Blue SVG at bottom-right
    assert arr[540, 540, 2] > 200

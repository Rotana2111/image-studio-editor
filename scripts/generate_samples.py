"""Generate crisp app icons and realistic e-commerce sample products, backgrounds, and PNG/SVG logos."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def _radial_gradient(w: int, h: int, inner_rgb, outer_rgb, center=(0.5, 0.45)) -> Image.Image:
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32) - center[0]
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32) - center[1]
    gx, gy = np.meshgrid(xs, ys)
    dist = np.sqrt(gx * gx + gy * gy)
    t = np.clip(dist / 0.78, 0.0, 1.0)[:, :, None]
    c1 = np.array(inner_rgb, dtype=np.float32)
    c2 = np.array(outer_rgb, dtype=np.float32)
    rgb = (c1 * (1.0 - t) + c2 * t).clip(0, 255).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB")


def generate_app_icons() -> None:
    icons_dir = ASSETS / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)
    sz = 256
    img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded square dark indigo gradient backdrop
    bg = _radial_gradient(sz, sz, (99, 102, 241), (30, 27, 75), center=(0.3, 0.25)).convert("RGBA")
    mask = Image.new("L", (sz, sz), 0)
    ImageDraw.Draw(mask).rounded_rectangle([12, 12, sz - 12, sz - 12], radius=52, fill=255)
    img.paste(bg, (0, 0), mask)

    # Layered photo stack emblem
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([54, 72, 168, 174], radius=18, fill=(255, 255, 255, 55), outline=(255, 255, 255, 160), width=4)
    d.rounded_rectangle([84, 92, 204, 196], radius=18, fill=(15, 23, 42, 220), outline=(6, 182, 212, 255), width=5)
    # Mountain + sun glyph inside top card
    d.polygon([(98, 182), (132, 134), (160, 164), (176, 146), (192, 182)], fill=(99, 102, 241, 240))
    d.ellipse([156, 108, 180, 132], fill=(6, 182, 212, 255))

    png_path = icons_dir / "app_icon.png"
    ico_path = icons_dir / "app_icon.ico"
    img.save(png_path, format="PNG")
    img.save(ico_path, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])


def generate_sample_products() -> None:
    prod_dir = ASSETS / "samples" / "products"
    prod_dir.mkdir(parents=True, exist_ok=True)
    w, h = 800, 800

    # 1. Luxury Perfume Bottle (JPG)
    im1 = _radial_gradient(w, h, (244, 245, 248), (222, 226, 234))
    d = ImageDraw.Draw(im1)
    # Cap
    d.rounded_rectangle([350, 150, 450, 240], radius=12, fill=(30, 34, 46), outline=(70, 76, 95), width=3)
    # Neck
    d.rectangle([376, 240, 424, 275], fill=(212, 175, 55))
    # Glass bottle body
    d.rounded_rectangle([240, 275, 560, 640], radius=34, fill=(235, 190, 120), outline=(170, 125, 65), width=6)
    # Inner shine
    d.rounded_rectangle([264, 298, 310, 610], radius=16, fill=(252, 226, 180))
    # Front label
    d.rounded_rectangle([295, 390, 505, 540], radius=10, fill=(250, 248, 242), outline=(190, 165, 110), width=3)
    d.text((348, 438), "AURA NO. 9", fill=(30, 34, 46))
    d.text((352, 474), "EAU DE PARFUM", fill=(120, 105, 80))
    im1.save(prod_dir / "perfume_bottle.jpg", format="JPEG", quality=94)

    # 2. Matte Insulated Water Bottle (PNG)
    im2 = _radial_gradient(w, h, (238, 244, 248), (214, 225, 235))
    d = ImageDraw.Draw(im2)
    # Lid & loop
    d.arc([350, 100, 450, 180], 180, 360, fill=(45, 55, 72), width=12)
    d.rounded_rectangle([332, 145, 468, 212], radius=16, fill=(38, 46, 61))
    # Body
    d.rounded_rectangle([288, 212, 512, 670], radius=46, fill=(20, 138, 136), outline=(14, 98, 96), width=5)
    # Specular highlight
    d.rounded_rectangle([318, 245, 355, 635], radius=14, fill=(48, 175, 172))
    # Brand stripe
    d.rectangle([292, 430, 508, 488], fill=(15, 108, 108))
    d.text((346, 452), "HYDRO PEAK", fill=(235, 252, 250))
    im2.save(prod_dir / "insulated_bottle.png", format="PNG")

    # 3. Ceramic Studio Coffee Mug (JPG)
    im3 = _radial_gradient(w, h, (248, 244, 238), (230, 222, 212))
    d = ImageDraw.Draw(im3)
    # Handle
    d.ellipse([485, 315, 615, 515], outline=(214, 92, 64), width=32)
    # Mug cylinder
    d.rounded_rectangle([225, 255, 530, 610], radius=28, fill=(214, 92, 64), outline=(165, 64, 42), width=5)
    # Top rim
    d.ellipse([225, 232, 530, 290], fill=(242, 235, 225), outline=(185, 75, 52), width=4)
    # Highlight
    d.rounded_rectangle([258, 305, 294, 575], radius=14, fill=(232, 124, 98))
    im3.save(prod_dir / "ceramic_mug.jpg", format="JPEG", quality=94)

    # 4. Studio Headphones (WebP)
    im4 = _radial_gradient(w, h, (242, 244, 249), (220, 224, 236))
    d = ImageDraw.Draw(im4)
    # Headband arc
    d.arc([200, 145, 600, 560], 180, 360, fill=(38, 44, 62), width=36)
    # Left & Right earcups
    d.rounded_rectangle([175, 355, 285, 565], radius=45, fill=(52, 60, 86), outline=(99, 102, 241), width=6)
    d.rounded_rectangle([515, 355, 625, 565], radius=45, fill=(52, 60, 86), outline=(99, 102, 241), width=6)
    # Ear cushions
    d.rounded_rectangle([250, 380, 308, 540], radius=24, fill=(24, 28, 38))
    d.rounded_rectangle([492, 380, 550, 540], radius=24, fill=(24, 28, 38))
    im4.save(prod_dir / "wireless_headphones.webp", format="WEBP", quality=92)

    # 5. Skincare Serum Dropper (PNG)
    im5 = _radial_gradient(w, h, (245, 242, 248), (228, 222, 236))
    d = ImageDraw.Draw(im5)
    # Dropper bulb
    d.rounded_rectangle([365, 130, 435, 218], radius=28, fill=(240, 240, 245), outline=(180, 180, 195), width=4)
    # Collar
    d.rectangle([348, 212, 452, 258], fill=(205, 175, 120))
    # Amber glass body
    d.rounded_rectangle([285, 258, 515, 650], radius=38, fill=(138, 72, 34), outline=(95, 48, 20), width=5)
    d.rounded_rectangle([305, 360, 495, 565], radius=8, fill=(252, 249, 244))
    d.text((336, 420), "BOTANICA", fill=(55, 45, 40))
    d.text((334, 456), "VITAMIN C 15%", fill=(150, 95, 45))
    im5.save(prod_dir / "skincare_serum.png", format="PNG")

    # 6. Smart Watch Product Shot (JPG)
    im6 = _radial_gradient(w, h, (240, 243, 248), (218, 224, 234))
    d = ImageDraw.Draw(im6)
    # Straps
    d.rounded_rectangle([332, 110, 468, 310], radius=22, fill=(45, 55, 72))
    d.rounded_rectangle([332, 490, 468, 690], radius=22, fill=(45, 55, 72))
    # Case
    d.rounded_rectangle([268, 255, 532, 545], radius=56, fill=(30, 35, 48), outline=(148, 163, 184), width=8)
    # Watch screen
    d.rounded_rectangle([294, 282, 506, 518], radius=40, fill=(15, 23, 42))
    # Fitness rings
    d.arc([335, 325, 465, 455], 0, 290, fill=(6, 182, 212), width=14)
    d.arc([356, 346, 444, 434], 0, 240, fill=(99, 102, 241), width=12)
    im6.save(prod_dir / "smart_watch.jpg", format="JPEG", quality=94)


def generate_sample_backgrounds() -> None:
    bg_dir = ASSETS / "samples" / "backgrounds"
    bg_dir.mkdir(parents=True, exist_ok=True)
    w, h = 1200, 1200

    # 1. Marble Studio Pedestal
    bg1 = _radial_gradient(w, h, (252, 252, 254), (226, 232, 240), center=(0.5, 0.35))
    d = ImageDraw.Draw(bg1)
    # Subtle studio floor horizon
    d.rectangle([0, 820, w, h], fill=(236, 240, 246))
    d.line([(0, 820), (w, 820)], fill=(210, 218, 228), width=3)
    bg1 = bg1.filter(ImageFilter.GaussianBlur(radius=1.5))
    bg1.save(bg_dir / "marble_studio_sweep.jpg", format="JPEG", quality=94)

    # 2. Luxury Dark Spotlight
    bg2 = _radial_gradient(w, h, (56, 66, 94), (13, 16, 26), center=(0.5, 0.38))
    bg2.save(bg_dir / "luxury_dark_spotlight.jpg", format="JPEG", quality=94)

    # 3. Pastel Peach & Cream Lifestyle
    bg3 = _radial_gradient(w, h, (255, 244, 236), (247, 214, 194), center=(0.45, 0.35))
    bg3.save(bg_dir / "pastel_peach_lifestyle.jpg", format="JPEG", quality=94)

    # 4. Cool Mint Minimalist
    bg4 = _radial_gradient(w, h, (238, 252, 248), (196, 236, 228), center=(0.5, 0.4))
    bg4.save(bg_dir / "mint_minimal_backdrop.jpg", format="JPEG", quality=94)


def generate_sample_logos() -> None:
    logos_dir = ASSETS / "samples" / "logos"
    logos_dir.mkdir(parents=True, exist_ok=True)

    # 1. Transparent PNG Brand Wordmark
    lg1 = Image.new("RGBA", (420, 120), (0, 0, 0, 0))
    d = ImageDraw.Draw(lg1)
    d.rounded_rectangle([6, 10, 414, 110], radius=22, fill=(15, 23, 42, 215), outline=(99, 102, 241, 255), width=4)
    d.ellipse([28, 32, 84, 88], fill=(99, 102, 241, 255))
    d.ellipse([44, 48, 68, 72], fill=(6, 182, 212, 255))
    d.text((108, 40), "NOVA STUDIO", fill=(255, 255, 255, 255))
    d.text((108, 66), "OFFICIAL COLLECTION", fill=(165, 180, 252, 255))
    lg1.save(logos_dir / "nova_brand_logo.png", format="PNG")

    # 2. Transparent PNG Quality Badge
    lg2 = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
    d = ImageDraw.Draw(lg2)
    d.ellipse([12, 12, 208, 208], fill=(16, 185, 129, 225), outline=(255, 255, 255, 245), width=6)
    d.ellipse([28, 28, 192, 192], outline=(255, 255, 255, 170), width=2)
    d.text((62, 84), "PREMIUM", fill=(255, 255, 255, 255))
    d.text((64, 112), "QUALITY", fill=(236, 253, 245, 255))
    lg2.save(logos_dir / "premium_quality_badge.png", format="PNG")

    # 3. Vector SVG Brand Watermark
    svg_content = """<svg xmlns="http://www.w3.org/2000/svg" width="320" height="96" viewBox="0 0 320 96">
  <defs>
    <linearGradient id="g" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#6366F1"/>
      <stop offset="100%" stop-color="#06B6D4"/>
    </linearGradient>
  </defs>
  <rect x="4" y="4" width="312" height="88" rx="18" fill="#0F172A" fill-opacity="0.86" stroke="url(#g)" stroke-width="4"/>
  <circle cx="48" cy="48" r="22" fill="url(#g)"/>
  <polygon points="48,34 60,56 36,56" fill="#FFFFFF"/>
  <text x="86" y="45" font-family="Segoe UI, Arial, sans-serif" font-size="22" font-weight="700" fill="#FFFFFF">STUDIO PRO</text>
  <text x="86" y="68" font-family="Segoe UI, Arial, sans-serif" font-size="12" font-weight="600" fill="#94A3B8" letter-spacing="2">VERIFIED PRODUCT</text>
</svg>
"""
    (logos_dir / "studio_pro_mark.svg").write_text(svg_content, encoding="utf-8")


if __name__ == "__main__":
    generate_app_icons()
    generate_sample_products()
    generate_sample_backgrounds()
    generate_sample_logos()
    print("Generated icons and sample studio assets in:", ASSETS)

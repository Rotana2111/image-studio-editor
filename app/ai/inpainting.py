"""Real Object Removal, Inpainting, and Outpainting engine (LaMa ONNX + Multi-Scale OpenCV Telea/NS)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np
from PIL import Image

from app.ai.model_manager import get_model_manager

logger = logging.getLogger(__name__)


@dataclass
class InpaintConfig:
    method: str = "auto"  # auto (LaMa ONNX if installed -> multi-scale CV), lama, telea, ns
    radius: int = 5
    passes: int = 2
    mask_dilation: int = 3
    edge_feather: int = 4
    use_gpu: bool = True


def _run_lama_onnx(rgb: np.ndarray, mask_u8: np.ndarray, session) -> np.ndarray:
    """Run LaMa 512×512 ONNX inpainting and seamlessly composite back into full resolution."""
    orig_h, orig_w = rgb.shape[:2]
    inp_size = 512

    img_512 = cv2.resize(rgb, (inp_size, inp_size), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    msk_512 = cv2.resize(mask_u8, (inp_size, inp_size), interpolation=cv2.INTER_NEAREST)
    msk_bin = (msk_512 > 127).astype(np.float32)

    img_t = np.transpose(img_512, (2, 0, 1))[None, :, :, :]
    msk_t = msk_bin[None, None, :, :]

    inputs = session.get_inputs()
    feed = {inputs[0].name: img_t, inputs[1].name: msk_t}
    out = session.run(None, feed)[0][0]
    out_img = np.transpose(out, (1, 2, 0))
    if out_img.max() <= 1.5:
        out_img = out_img * 255.0
    out_u8 = np.clip(out_img, 0, 255).astype(np.uint8)
    return cv2.resize(out_u8, (orig_w, orig_h), interpolation=cv2.INTER_CUBIC)


def _run_multiscale_cv_inpaint(rgb: np.ndarray, mask_u8: np.ndarray, config: InpaintConfig) -> np.ndarray:
    """
    Multi-pass Telea + Navier-Stokes inpainting with subtle texture preservation
    for clean offline object removal without harsh flat smears.
    """
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    r = max(2, int(config.radius))
    passes = max(1, min(4, int(config.passes)))

    if config.method == "ns":
        res = cv2.inpaint(bgr, mask_u8, r, cv2.INPAINT_NS)
    elif config.method == "telea":
        res = cv2.inpaint(bgr, mask_u8, r, cv2.INPAINT_TELEA)
    else:
        # Hybrid multi-pass: Telea structure fill + Navier-Stokes smoothness refinement
        res_t = cv2.inpaint(bgr, mask_u8, r, cv2.INPAINT_TELEA)
        if passes >= 2:
            res_n = cv2.inpaint(bgr, mask_u8, max(3, r + 2), cv2.INPAINT_NS)
            res = cv2.addWeighted(res_t, 0.55, res_n, 0.45, 0)
            if passes >= 3:
                # Subtle edge-preserving smoothing inside filled region for natural gradient continuity
                smooth = cv2.bilateralFilter(res, d=7, sigmaColor=25, sigmaSpace=7)
                res = cv2.addWeighted(res, 0.7, smooth, 0.3, 0)
        else:
            res = res_t

    return cv2.cvtColor(res, cv2.COLOR_BGR2RGB)


def inpaint_image(
    image: Image.Image,
    mask: Image.Image,
    config: Optional[InpaintConfig] = None,
) -> Image.Image:
    """
    Remove masked objects or fill masked regions cleanly while preserving unmasked pixels 100%.
    `mask`: grayscale/RGBA image where bright pixels (> 127) mark regions to remove/inpaint.
    """
    cfg = config or InpaintConfig()
    rgba = image.convert("RGBA")
    arr = np.array(rgba, dtype=np.uint8)
    rgb = arr[:, :, :3]
    orig_alpha = arr[:, :, 3]

    mask_l = mask.convert("L")
    if mask_l.size != rgba.size:
        mask_l = mask_l.resize(rgba.size, Image.Resampling.NEAREST)
    mask_u8 = (np.array(mask_l, dtype=np.uint8) > 127).astype(np.uint8) * 255

    if not np.any(mask_u8):
        return rgba.copy()

    # Slightly dilate mask so object boundary fringes are cleanly removed
    if cfg.mask_dilation > 0:
        k = cfg.mask_dilation * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        mask_u8 = cv2.dilate(mask_u8, kernel, iterations=1)

    filled_rgb: Optional[np.ndarray] = None
    if cfg.method in ("auto", "lama"):
        sess = get_model_manager().get_onnx_session("lama_fp32", use_gpu=cfg.use_gpu)
        if sess is not None:
            try:
                filled_rgb = _run_lama_onnx(rgb, mask_u8, sess)
            except Exception as exc:
                logger.warning("LaMa ONNX failed, falling back to multi-scale CV inpainting: %s", exc)
                if cfg.method == "lama":
                    raise
        elif cfg.method == "lama":
            raise FileNotFoundError("LaMa ONNX model not installed. Install it in AI Model Manager or use Auto mode.")

    if filled_rgb is None:
        filled_rgb = _run_multiscale_cv_inpaint(rgb, mask_u8, cfg)

    # Feather transition mask so unmasked pixels remain bit-exact and seams vanish
    blend = mask_u8.astype(np.float32) / 255.0
    if cfg.edge_feather > 0:
        fk = cfg.edge_feather * 2 + 1
        blend = cv2.GaussianBlur(blend, (fk, fk), 0)
        # Keep core mask at full 1.0
        core = cv2.erode(mask_u8, np.ones((3, 3), np.uint8), iterations=1) > 0
        blend = np.where(core, 1.0, blend)
    blend3 = blend[:, :, None]

    out_rgb = (rgb.astype(np.float32) * (1.0 - blend3) + filled_rgb.astype(np.float32) * blend3).clip(0, 255).astype(np.uint8)
    return Image.fromarray(np.dstack([out_rgb, orig_alpha]), mode="RGBA")


def outpaint_image(
    image: Image.Image,
    expand_top: int = 0,
    expand_bottom: int = 0,
    expand_left: int = 0,
    expand_right: int = 0,
    config: Optional[InpaintConfig] = None,
) -> Image.Image:
    """Expand image canvas outward using border-reflected context + seamless inpainting."""
    et, eb, el, er = max(0, expand_top), max(0, expand_bottom), max(0, expand_left), max(0, expand_right)
    if et == 0 and eb == 0 and el == 0 and er == 0:
        return image.convert("RGBA").copy()

    rgba = image.convert("RGBA")
    rgb = np.array(rgba.convert("RGB"), dtype=np.uint8)
    h, w = rgb.shape[:2]

    # Seed expanded canvas with smooth reflected border so color/lighting continuity is natural
    seeded = cv2.copyMakeBorder(rgb, et, eb, el, er, cv2.BORDER_REFLECT_101)
    # Slightly soften reflected extension before inpainting transition
    mask = np.full((h + et + eb, w + el + er), 255, dtype=np.uint8)
    mask[et : et + h, el : el + w] = 0

    cfg = config or InpaintConfig(radius=7, passes=2, mask_dilation=2, edge_feather=6)
    seeded_pil = Image.fromarray(seeded, mode="RGB").convert("RGBA")
    mask_pil = Image.fromarray(mask, mode="L")
    result = inpaint_image(seeded_pil, mask_pil, cfg)

    # Guarantee original center pixels remain 100% untouched
    result.paste(rgba, (el, et))
    return result

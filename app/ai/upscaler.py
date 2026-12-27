"""AI & Detail-Preserving Image Upscaling (Tiled Real-ESRGAN ONNX when installed + Lanczos Detail Enhancement)."""

from __future__ import annotations

import logging

import cv2
import numpy as np
from PIL import Image

from app.ai.model_manager import get_model_manager

logger = logging.getLogger(__name__)


def _run_realesrgan_tiled(rgb: np.ndarray, session, tile_size: int = 128, pad: int = 8) -> np.ndarray:
    """Memory-safe tiled Real-ESRGAN x4 ONNX inference so large images never exhaust RAM/VRAM."""
    h, w = rgb.shape[:2]
    scale = 4
    out = np.zeros((h * scale, w * scale, 3), dtype=np.uint8)
    input_name = session.get_inputs()[0].name

    for y in range(0, h, tile_size):
        for x in range(0, w, tile_size):
            y1 = max(0, y - pad)
            x1 = max(0, x - pad)
            y2 = min(h, y + tile_size + pad)
            x2 = min(w, x + tile_size + pad)

            tile = rgb[y1:y2, x1:x2]
            th, tw = tile.shape[:2]
            # Pad small edge tiles to tile_size if model expects fixed shape
            inp_shape = session.get_inputs()[0].shape
            fixed_h = inp_shape[2] if len(inp_shape) >= 4 and isinstance(inp_shape[2], int) else None
            fixed_w = inp_shape[3] if len(inp_shape) >= 4 and isinstance(inp_shape[3], int) else None

            work = tile
            if fixed_h and fixed_w and (th != fixed_h or tw != fixed_w):
                work = cv2.copyMakeBorder(
                    tile, 0, max(0, fixed_h - th), 0, max(0, fixed_w - tw), cv2.BORDER_REFLECT_101
                )[:fixed_h, :fixed_w]

            tensor = np.transpose(work.astype(np.float32) / 255.0, (2, 0, 1))[None, :, :, :]
            pred = session.run(None, {input_name: tensor})[0][0]
            pred_img = (np.clip(np.transpose(pred, (1, 2, 0)), 0.0, 1.0) * 255.0).astype(np.uint8)
            pred_img = pred_img[: th * scale, : tw * scale]

            # Crop away overlap padding
            oy1 = (y - y1) * scale
            ox1 = (x - x1) * scale
            oy2 = oy1 + min(tile_size, h - y) * scale
            ox2 = ox1 + min(tile_size, w - x) * scale
            out[y * scale : (y + min(tile_size, h - y)) * scale, x * scale : (x + min(tile_size, w - x)) * scale] = (
                pred_img[oy1:oy2, ox1:ox2]
            )
    return out


def upscale_image(
    image: Image.Image,
    target_width: int,
    target_height: int,
    enhance_details: bool = True,
    use_ai_model: bool = True,
    use_gpu: bool = True,
) -> Image.Image:
    """
    Upscale an RGBA image to (target_width, target_height).
    Uses Real-ESRGAN ONNX when installed and enlarging >= 1.5×, falling back cleanly
    to multi-stage Lanczos + edge-preserving bilateral/unsharp detail enhancement.
    """
    rgba = image.convert("RGBA")
    src_w, src_h = rgba.size
    if target_width == src_w and target_height == src_h:
        return rgba

    is_enlarging = target_width > src_w or target_height > src_h
    scale_factor = max(target_width / max(src_w, 1), target_height / max(src_h, 1))

    # Try neural Real-ESRGAN ONNX if installed and requested
    if is_enlarging and use_ai_model and scale_factor >= 1.5:
        sess = get_model_manager().get_onnx_session("realesrgan_x4", use_gpu=use_gpu)
        if sess is not None:
            try:
                rgb = np.array(rgba.convert("RGB"), dtype=np.uint8)
                alpha_up = rgba.getchannel("A").resize((target_width, target_height), Image.Resampling.LANCZOS)
                sr_rgb = _run_realesrgan_tiled(rgb, sess)
                sr_pil = Image.fromarray(sr_rgb, mode="RGB")
                if sr_pil.size != (target_width, target_height):
                    sr_pil = sr_pil.resize((target_width, target_height), Image.Resampling.LANCZOS)
                out_rgba = sr_pil.convert("RGBA")
                out_rgba.putalpha(alpha_up)
                return out_rgba
            except Exception as exc:
                logger.warning("Real-ESRGAN ONNX failed, falling back to detail-preserving Lanczos: %s", exc)

    resized = rgba.resize((target_width, target_height), Image.Resampling.LANCZOS)
    if not (is_enlarging and enhance_details):
        return resized

    arr = np.array(resized, dtype=np.uint8)
    rgb = arr[:, :, :3]
    alpha = arr[:, :, 3]

    smooth = cv2.bilateralFilter(rgb, d=5, sigmaColor=22, sigmaSpace=5)
    blur = cv2.GaussianBlur(smooth, (0, 0), sigmaX=1.2)
    amount = min(0.65, 0.24 + 0.16 * (scale_factor - 1.0))
    sharpened = cv2.addWeighted(smooth, 1.0 + amount, blur, -amount, 0)

    out = np.dstack([sharpened, alpha])
    return Image.fromarray(out, mode="RGBA")

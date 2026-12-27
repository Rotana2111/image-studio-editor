"""Real Image Enhancement Suite: Color Correction, Auto-WB, Denoise, Clarity, and Face-Region Restoration."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageEnhance


@dataclass
class EnhanceConfig:
    auto_white_balance: bool = False
    exposure: float = 0.0  # -1.0 .. +1.0
    contrast: float = 1.0  # 0.5 .. 1.8
    saturation: float = 1.0  # 0.0 .. 2.0
    vibrance: float = 0.0  # -1.0 .. +1.0
    temperature: float = 0.0  # -1.0 (cool) .. +1.0 (warm)
    clarity: float = 0.0  # 0.0 .. 1.0 (CLAHE local contrast)
    sharpen: float = 0.0  # 0.0 .. 1.5
    denoise: float = 0.0  # 0.0 .. 1.0
    face_restore: bool = False
    face_restore_strength: float = 0.6  # 0.0 .. 1.0
    fast_mode: bool = False


_FACE_CASCADE: Optional[cv2.CascadeClassifier] = None


def _get_face_cascade() -> Optional[cv2.CascadeClassifier]:
    global _FACE_CASCADE
    if _FACE_CASCADE is not None:
        return _FACE_CASCADE
    try:
        cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if cascade_path.exists():
            clf = cv2.CascadeClassifier(str(cascade_path))
            if not clf.empty():
                _FACE_CASCADE = clf
                return _FACE_CASCADE
    except Exception:
        pass
    return None


def _auto_white_balance_lab(rgb: np.ndarray) -> np.ndarray:
    """Gray-world chromaticity balancing in CIE Lab space (preserves natural luminance)."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    avg_a = float(np.mean(lab[:, :, 1]))
    avg_b = float(np.mean(lab[:, :, 2]))
    l_norm = lab[:, :, 0] / 255.0
    lab[:, :, 1] -= (avg_a - 128.0) * l_norm * 0.85
    lab[:, :, 2] -= (avg_b - 128.0) * l_norm * 0.85
    lab = np.clip(lab, 0, 255).astype(np.uint8)
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def _apply_temperature(rgb: np.ndarray, temp: float) -> np.ndarray:
    if abs(temp) < 0.01:
        return rgb
    f = rgb.astype(np.float32)
    shift = temp * 24.0
    f[:, :, 0] += shift  # Red
    f[:, :, 2] -= shift  # Blue
    return np.clip(f, 0, 255).astype(np.uint8)


def _apply_vibrance(rgb: np.ndarray, vibrance: float) -> np.ndarray:
    if abs(vibrance) < 0.01:
        return rgb
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
    s = hsv[:, :, 1] / 255.0
    # Boost less-saturated pixels more than already saturated ones (prevents clipping)
    boost = (1.0 - s) * vibrance * 0.65
    hsv[:, :, 1] = np.clip((s + boost) * 255.0, 0, 255)
    return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)


def _apply_face_restoration(rgb: np.ndarray, strength: float) -> Tuple[np.ndarray, int]:
    """
    Detect facial regions and apply gentle skin-smoothing + eye/feature detail recovery
    blended with a feathered elliptical mask.
    """
    clf = _get_face_cascade()
    if clf is None or strength <= 0.01:
        return rgb, 0

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    faces = clf.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=5, minSize=(48, 48))
    if len(faces) == 0:
        return rgb, 0

    out = rgb.copy()
    h, w = rgb.shape[:2]
    for (fx, fy, fw, fh) in faces:
        # Expand slightly around face box
        pad = int(max(fw, fh) * 0.12)
        x1, y1 = max(0, fx - pad), max(0, fy - pad)
        x2, y2 = min(w, fx + fw + pad), min(h, fy + fh + pad)
        roi = out[y1:y2, x1:x2]
        if roi.size == 0:
            continue

        # Edge-preserving skin denoise + crisp detail unsharp mask
        smooth = cv2.bilateralFilter(roi, d=9, sigmaColor=35, sigmaSpace=12)
        blur = cv2.GaussianBlur(smooth, (0, 0), sigmaX=1.3)
        restored = cv2.addWeighted(smooth, 1.35, blur, -0.35, 0)

        # Soft elliptical blend mask so transition around jaw/hair is invisible
        rh, rw = roi.shape[:2]
        mask = np.zeros((rh, rw), dtype=np.float32)
        cv2.ellipse(mask, (rw // 2, rh // 2), (int(rw * 0.45), int(rh * 0.48)), 0, 0, 360, 1.0, -1)
        mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=max(3.0, rw * 0.06))
        m3 = (mask * max(0.0, min(1.0, strength)))[:, :, None]

        blended = (roi.astype(np.float32) * (1.0 - m3) + restored.astype(np.float32) * m3).clip(0, 255).astype(np.uint8)
        out[y1:y2, x1:x2] = blended

    return out, len(faces)


def enhance_image(image: Image.Image, config: EnhanceConfig) -> Tuple[Image.Image, dict]:
    """Apply configured enhancements while preserving alpha transparency. Returns (image, stats)."""
    rgba = image.convert("RGBA")
    arr = np.array(rgba, dtype=np.uint8)
    rgb = arr[:, :, :3]
    alpha = arr[:, :, 3]
    stats = {"faces_restored": 0}

    # 1. Auto White Balance
    if config.auto_white_balance:
        rgb = _auto_white_balance_lab(rgb)

    # 2. Noise Reduction
    if config.denoise > 0.01:
        d = max(0.0, min(1.0, float(config.denoise)))
        if config.fast_mode:
            rgb = cv2.bilateralFilter(rgb, d=5, sigmaColor=20 + 45 * d, sigmaSpace=5 + 8 * d)
        else:
            h_lum = 2.0 + 10.0 * d
            h_col = 2.0 + 10.0 * d
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            bgr = cv2.fastNlMeansDenoisingColored(bgr, None, h_lum, h_col, 7, 15)
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)

    # 3. Exposure, Contrast & Saturation
    pil_rgb = Image.fromarray(rgb, mode="RGB")
    if abs(config.exposure) > 0.01:
        factor = max(0.2, 1.0 + config.exposure * 0.8)
        pil_rgb = ImageEnhance.Brightness(pil_rgb).enhance(factor)
    if abs(config.contrast - 1.0) > 0.01:
        pil_rgb = ImageEnhance.Contrast(pil_rgb).enhance(max(0.2, config.contrast))
    if abs(config.saturation - 1.0) > 0.01:
        pil_rgb = ImageEnhance.Color(pil_rgb).enhance(max(0.0, config.saturation))
    rgb = np.array(pil_rgb, dtype=np.uint8)

    # 4. Temperature & Vibrance
    rgb = _apply_temperature(rgb, config.temperature)
    rgb = _apply_vibrance(rgb, config.vibrance)

    # 5. Clarity (CLAHE local contrast on L channel)
    if config.clarity > 0.01:
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
        clip = 1.0 + 3.0 * float(config.clarity)
        clahe = cv2.createCLAHE(clipLimit=clip, tileGridSize=(8, 8))
        l_enh = clahe.apply(lab[:, :, 0])
        blend = min(0.85, float(config.clarity))
        lab[:, :, 0] = (lab[:, :, 0].astype(np.float32) * (1.0 - blend) + l_enh.astype(np.float32) * blend).clip(0, 255).astype(np.uint8)
        rgb = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)

    # 6. Face-region restoration
    if config.face_restore:
        rgb, n_faces = _apply_face_restoration(rgb, config.face_restore_strength)
        stats["faces_restored"] = n_faces

    # 7. Detail Sharpening (unsharp mask)
    if config.sharpen > 0.01:
        blur = cv2.GaussianBlur(rgb, (0, 0), sigmaX=1.2)
        amt = float(config.sharpen) * 0.85
        rgb = cv2.addWeighted(rgb, 1.0 + amt, blur, -amt, 0)

    out = Image.fromarray(np.dstack([rgb, alpha]), mode="RGBA")
    return out, stats

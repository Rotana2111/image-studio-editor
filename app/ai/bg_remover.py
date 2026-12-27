"""
AI Background Removal Engine.

Supports three seamless tiers:
1. rembg (if installed) with U2-Net / IS-Net models & alpha matting.
2. Direct ONNX Runtime inference (u2netp / u2net / isnet-general-use) with CUDA/DirectML/CPU.
3. Smart Local Studio Cutout Engine (OpenCV Lab-space border model + GrabCut +
   edge-aware refinement + edge color decontamination) so batch removal works
   out-of-the-box offline with zero required downloads.
"""

from __future__ import annotations

import logging
import threading
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from app.config import get_assets_dir, get_models_dir
from app.models.pipeline import BgRemovalConfig

logger = logging.getLogger(__name__)

MODEL_CATALOG: Dict[str, Dict[str, str | int]] = {
    "u2netp": {
        "label": "U2-Net Portable (Fast, ~4.7 MB)",
        "filename": "u2netp.onnx",
        "url": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx",
        "input_size": 320,
    },
    "u2net": {
        "label": "U2-Net High Accuracy (~176 MB)",
        "filename": "u2net.onnx",
        "url": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx",
        "input_size": 320,
    },
    "isnet-general-use": {
        "label": "IS-Net General Product (~170 MB)",
        "filename": "isnet-general-use.onnx",
        "url": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx",
        "input_size": 1024,
    },
}


class BackgroundRemover:
    """Thread-safe AI background removal manager with cached ONNX / rembg sessions."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._onnx_sessions: Dict[str, object] = {}
        self._rembg_sessions: Dict[str, object] = {}
        self._rembg_available: Optional[bool] = None

    def is_rembg_installed(self) -> bool:
        if self._rembg_available is None:
            try:
                import rembg  # noqa: F401

                self._rembg_available = True
            except Exception:
                self._rembg_available = False
        return self._rembg_available

    def find_onnx_model(self, model_name: str) -> Optional[Path]:
        info = MODEL_CATALOG.get(model_name, MODEL_CATALOG["u2netp"])
        fname = str(info["filename"])
        candidates = [
            get_models_dir() / fname,
            get_assets_dir() / "models" / fname,
            Path.home() / ".u2net" / fname,
            Path.cwd() / "models" / fname,
            Path.cwd() / "assets" / "models" / fname,
        ]
        for path in candidates:
            if path.exists() and path.stat().st_size > 100_000:
                return path
        return None

    def find_best_available_onnx(self, preferred_model: str) -> Tuple[Optional[str], Optional[Path]]:
        """Return preferred ONNX model if installed, otherwise fall back to any bundled/installed ONNX model."""
        preferred_path = self.find_onnx_model(preferred_model)
        if preferred_path is not None:
            return preferred_model, preferred_path
        for fallback_name in ("u2netp", "u2net", "isnet-general-use"):
            p = self.find_onnx_model(fallback_name)
            if p is not None:
                return fallback_name, p
        return None, None

    def list_model_status(self) -> List[Dict[str, object]]:
        rows = []
        for key, info in MODEL_CATALOG.items():
            path = self.find_onnx_model(key)
            rows.append(
                {
                    "name": key,
                    "label": info["label"],
                    "installed": path is not None,
                    "path": str(path) if path else "",
                    "url": info["url"],
                }
            )
        return rows

    def download_model(
        self,
        model_name: str,
        progress_cb: Optional[Callable[[int, int], None]] = None,
    ) -> Path:
        if model_name not in MODEL_CATALOG:
            raise ValueError(f"Unknown model: {model_name}")
        info = MODEL_CATALOG[model_name]
        dest = get_models_dir() / str(info["filename"])
        tmp = dest.with_suffix(".onnx.part")
        url = str(info["url"])

        def _reporthook(blocks: int, block_size: int, total_size: int) -> None:
            if progress_cb and total_size > 0:
                progress_cb(min(blocks * block_size, total_size), total_size)

        logger.info("Downloading AI model %s from %s", model_name, url)
        urllib.request.urlretrieve(url, str(tmp), reporthook=_reporthook)
        tmp.replace(dest)
        logger.info("Downloaded AI model %s to %s", model_name, dest)
        return dest

    def get_active_engine_label(self, config: BgRemovalConfig) -> str:
        if config.engine == "smart_local":
            return "Smart Local Cutout (OpenCV GrabCut + Edge Refinement)"
        if config.engine in ("auto", "rembg") and self.is_rembg_installed():
            return f"rembg AI ({config.model_name})"
        if config.engine == "onnx":
            model_path = self.find_onnx_model(config.model_name)
            if model_path:
                return f"ONNX AI ({config.model_name})"
            return f"ONNX AI ({config.model_name} — Not Downloaded)"
        if config.engine == "auto":
            best_name, best_path = self.find_best_available_onnx(config.model_name)
            if best_path and best_name:
                return f"ONNX AI ({best_name})"
        return "Smart Local Cutout (Offline AI Fallback)"

    def _select_ort_providers(self, use_gpu: bool) -> List[str]:
        import onnxruntime as ort

        avail = ort.get_available_providers()
        providers: List[str] = []
        if use_gpu:
            for p in ("CUDAExecutionProvider", "DmlExecutionProvider"):
                if p in avail:
                    providers.append(p)
        if "CPUExecutionProvider" in avail:
            providers.append("CPUExecutionProvider")
        return providers or avail

    def _get_onnx_session(self, model_name: str, use_gpu: bool):
        from app.ai.model_manager import get_model_manager

        sess = get_model_manager().get_onnx_session(model_name, use_gpu=use_gpu)
        if sess is not None:
            return sess
        key = f"{model_name}:{use_gpu}"
        with self._lock:
            if key in self._onnx_sessions:
                return self._onnx_sessions[key]
            model_path = self.find_onnx_model(model_name)
            if model_path is None:
                return None
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            providers = self._select_ort_providers(use_gpu)
            sess = ort.InferenceSession(str(model_path), sess_options=opts, providers=providers)
            self._onnx_sessions[key] = sess
            logger.info("Loaded ONNX session %s with providers %s", model_name, sess.get_providers())
            return sess

    def _get_rembg_session(self, model_name: str, use_gpu: bool):
        key = f"{model_name}:{use_gpu}"
        with self._lock:
            if key in self._rembg_sessions:
                return self._rembg_sessions[key]
            import rembg

            providers = self._select_ort_providers(use_gpu)
            sess = rembg.new_session(model_name, providers=providers)
            self._rembg_sessions[key] = sess
            return sess

    def remove_background(self, image: Image.Image, config: BgRemovalConfig) -> Image.Image:
        """Remove background from an image and return a crisp RGBA transparent PNG image."""
        rgba = image.convert("RGBA")

        # 1. Try rembg if requested/auto and installed
        if config.engine in ("auto", "rembg") and self.is_rembg_installed():
            try:
                return self._remove_with_rembg(rgba, config)
            except Exception as exc:
                logger.warning("rembg failed, falling back: %s", exc)
                if config.engine == "rembg":
                    raise

        # 2. Try direct ONNX Runtime inference if model file is available
        if config.engine in ("auto", "onnx"):
            if config.engine == "auto":
                chosen_model, _ = self.find_best_available_onnx(config.model_name)
            else:
                chosen_model = config.model_name
            sess = self._get_onnx_session(chosen_model, config.use_gpu) if chosen_model else None
            if sess is not None and chosen_model is not None:
                try:
                    return self._remove_with_onnx(rgba, sess, config, active_model_name=chosen_model)
                except Exception as exc:
                    logger.warning("ONNX removal failed, falling back: %s", exc)
                    if config.engine == "onnx":
                        raise
            elif config.engine == "onnx":
                raise FileNotFoundError(
                    f"ONNX model '{config.model_name}' not found. "
                    f"Download it in Settings or switch engine to Auto / Smart Local."
                )

        # 3. Smart Local Studio Cutout Engine (OpenCV + GrabCut + Edge Refinement)
        return self._remove_with_smart_local(rgba, config)

    def _remove_with_rembg(self, rgba: Image.Image, config: BgRemovalConfig) -> Image.Image:
        import rembg

        sess = self._get_rembg_session(config.model_name, config.use_gpu)
        out = rembg.remove(
            rgba,
            session=sess,
            alpha_matting=config.alpha_matting,
            alpha_matting_foreground_threshold=config.foreground_threshold,
            alpha_matting_background_threshold=config.background_threshold,
            post_process_mask=config.preserve_details,
        )
        if not isinstance(out, Image.Image):
            out = Image.fromarray(out)
        return out.convert("RGBA")

    def _remove_with_onnx(
        self, rgba: Image.Image, session, config: BgRemovalConfig, active_model_name: Optional[str] = None
    ) -> Image.Image:
        rgb = np.array(rgba.convert("RGB"), dtype=np.uint8)
        orig_h, orig_w = rgb.shape[:2]

        model_key = active_model_name or config.model_name
        info = MODEL_CATALOG.get(model_key, MODEL_CATALOG["u2netp"])
        inp_size = int(info.get("input_size", 320))

        resized = cv2.resize(rgb, (inp_size, inp_size), interpolation=cv2.INTER_AREA).astype(np.float32)
        if model_key == "isnet-general-use":
            norm = (resized / 255.0 - 0.5) / 1.0
        else:
            resized = resized / max(float(resized.max()), 1e-6)
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            norm = (resized - mean) / std
        tensor = np.transpose(norm, (2, 0, 1))[None, :, :, :].astype(np.float32)

        input_name = session.get_inputs()[0].name
        outputs = session.run(None, {input_name: tensor})
        pred = outputs[0][0, 0, :, :]

        ma, mi = float(pred.max()), float(pred.min())
        if ma - mi > 1e-6:
            pred = (pred - mi) / (ma - mi)
        else:
            pred = np.zeros_like(pred)

        mask_u8 = (pred * 255.0).clip(0, 255).astype(np.uint8)
        mask_full = cv2.resize(mask_u8, (orig_w, orig_h), interpolation=cv2.INTER_CUBIC)
        refined_alpha = self._refine_alpha_mask(rgb, mask_full, config)
        return self._compose_decontaminated_rgba(rgb, refined_alpha)

    def _remove_with_smart_local(self, rgba: Image.Image, config: BgRemovalConfig) -> Image.Image:
        """
        High-precision offline product background removal combining:
        - Existing alpha channel preservation (if image is already transparent)
        - Border color distribution modeling in CIE Lab space
        - Flood-fill background separation + OpenCV GrabCut refinement
        - Edge-aware bilateral mask refinement & background color decontamination
        """
        arr = np.array(rgba, dtype=np.uint8)
        orig_alpha = arr[:, :, 3]
        # If image already has substantial transparency (>10% transparent pixels), preserve & refine it
        if np.mean(orig_alpha < 20) > 0.10:
            return rgba.copy()

        rgb = arr[:, :, :3]
        h, w = rgb.shape[:2]

        # Work on a reasonable max dimension for fast GrabCut, then upsample & edge-refine to full resolution
        max_work = 640
        scale = min(1.0, max_work / float(max(h, w)))
        work_w = max(32, int(round(w * scale)))
        work_h = max(32, int(round(h * scale)))
        work_rgb = cv2.resize(rgb, (work_w, work_h), interpolation=cv2.INTER_AREA) if scale < 1.0 else rgb.copy()
        work_bgr = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2BGR)
        work_lab = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)

        # 1. Sample border pixels to estimate background color distribution
        bw = max(4, int(min(work_h, work_w) * 0.04))
        border_mask = np.zeros((work_h, work_w), dtype=bool)
        border_mask[:bw, :] = True
        border_mask[-bw:, :] = True
        border_mask[:, :bw] = True
        border_mask[:, -bw:] = True

        border_pixels = work_lab[border_mask]
        bg_median = np.median(border_pixels, axis=0)
        bg_std = np.std(border_pixels, axis=0)
        bg_uniformity = float(np.mean(bg_std))

        # Per-pixel color distance in Lab space from border background
        # Also evaluate nearest of 4 corner medians to handle gradient backgrounds
        c_sz = max(6, int(min(work_h, work_w) * 0.06))
        corners = [
            np.median(work_lab[:c_sz, :c_sz].reshape(-1, 3), axis=0),
            np.median(work_lab[:c_sz, -c_sz:].reshape(-1, 3), axis=0),
            np.median(work_lab[-c_sz:, :c_sz].reshape(-1, 3), axis=0),
            np.median(work_lab[-c_sz:, -c_sz:].reshape(-1, 3), axis=0),
        ]
        dist_maps = [np.linalg.norm(work_lab - c, axis=2) for c in corners]
        dist_maps.append(np.linalg.norm(work_lab - bg_median, axis=2))
        min_dist = np.min(np.stack(dist_maps, axis=0), axis=0)

        # Edge magnitude map helps protect product boundaries that match bg lightness
        gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        grad_mag = cv2.magnitude(gx, gy)
        grad_norm = grad_mag / (float(grad_mag.max()) + 1e-6)

        # 2. Build GrabCut trimap
        gc_mask = np.full((work_h, work_w), cv2.GC_PR_BGD, dtype=np.uint8)
        border_dists = min_dist[border_mask]
        bg_thresh = max(10.0, float(np.percentile(border_dists, 92)) + 6.0)
        fg_thresh = max(bg_thresh * 1.85, 22.0)

        if bg_uniformity < 18.0:
            # Clean studio / gradient background: border flood-fill gives sharp outer background
            bg_candidate = (min_dist < bg_thresh).astype(np.uint8)
            # Keep only background regions connected to the image edges
            num_labels, labels = cv2.connectedComponents(bg_candidate)
            edge_labels = set(np.unique(labels[border_mask])) - {0}
            connected_bg = np.isin(labels, list(edge_labels))

            gc_mask[:] = cv2.GC_PR_FGD
            gc_mask[connected_bg] = cv2.GC_PR_BGD
            # Sure background: deep inside connected border region
            eroded_bg = cv2.erode(connected_bg.astype(np.uint8), np.ones((5, 5), np.uint8), iterations=1)
            gc_mask[eroded_bg > 0] = cv2.GC_BGD
            # Sure foreground: strong non-background interior pixels
            sure_fg = (~connected_bg) & (min_dist > fg_thresh)
            sure_fg_eroded = cv2.erode(sure_fg.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=1)
            gc_mask[sure_fg_eroded > 0] = cv2.GC_FGD
        else:
            # Complex/textured background: use centered product prior + GrabCut
            margin_x = max(4, int(work_w * 0.08))
            margin_y = max(4, int(work_h * 0.08))
            gc_mask[:] = cv2.GC_BGD
            gc_mask[margin_y : work_h - margin_y, margin_x : work_w - margin_x] = cv2.GC_PR_FGD
            core_x = int(work_w * 0.25)
            core_y = int(work_h * 0.25)
            strong_fg = (min_dist > fg_thresh) | (grad_norm > 0.25)
            core_mask = np.zeros_like(strong_fg)
            core_mask[core_y : work_h - core_y, core_x : work_w - core_x] = True
            gc_mask[core_mask & strong_fg] = cv2.GC_FGD

        # Ensure GrabCut always has at least some BGD and FGD pixels
        has_bg = np.any((gc_mask == cv2.GC_BGD) | (gc_mask == cv2.GC_PR_BGD))
        has_fg = np.any((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD))

        if has_bg and has_fg:
            bgd_model = np.zeros((1, 65), np.float64)
            fgd_model = np.zeros((1, 65), np.float64)
            try:
                cv2.grabCut(
                    work_bgr,
                    gc_mask,
                    None,
                    bgd_model,
                    fgd_model,
                    5,
                    cv2.GC_INIT_WITH_MASK,
                )
            except cv2.error as exc:
                logger.debug("GrabCut fallback: %s", exc)

        fg_binary = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)

        # Fallback safeguard: if GrabCut accidentally erased everything, recover via Lab threshold
        if np.mean(fg_binary > 127) < 0.01:
            fg_binary = np.where(min_dist > bg_thresh, 255, 0).astype(np.uint8)

        # Clean isolated tiny noise specks while keeping significant product components
        fg_binary = self._clean_components(fg_binary)

        # Upsample mask cleanly to original image resolution
        if scale < 1.0:
            mask_full = cv2.resize(fg_binary, (w, h), interpolation=cv2.INTER_CUBIC)
        else:
            mask_full = fg_binary

        refined_alpha = self._refine_alpha_mask(rgb, mask_full, config)
        return self._compose_decontaminated_rgba(rgb, refined_alpha)

    def _clean_components(self, mask_u8: np.ndarray) -> np.ndarray:
        # Close tiny pinholes inside the product
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        closed = cv2.morphologyEx(mask_u8, cv2.MORPH_CLOSE, kernel, iterations=1)
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats((closed > 127).astype(np.uint8))
        if num_labels <= 1:
            return closed
        areas = stats[1:, cv2.CC_STAT_AREA]
        max_area = int(areas.max())
        min_keep = max(32, int(max_area * 0.02))
        cleaned = np.zeros_like(closed)
        for lbl in range(1, num_labels):
            if stats[lbl, cv2.CC_STAT_AREA] >= min_keep:
                cleaned[labels == lbl] = 255
        return cleaned

    def _refine_alpha_mask(
        self, rgb: np.ndarray, mask_u8: np.ndarray, config: BgRemovalConfig
    ) -> np.ndarray:
        """Apply edge-preserving smoothing and configurable alpha threshold/feathering."""
        alpha = mask_u8.copy()

        # Soft contrast stretch around thresholds
        if config.alpha_matting:
            bg_t = max(0, min(250, int(config.background_threshold)))
            fg_t = max(bg_t + 5, min(255, int(config.foreground_threshold)))
            alpha_f = (alpha.astype(np.float32) - bg_t) / float(fg_t - bg_t)
            alpha = (np.clip(alpha_f, 0.0, 1.0) * 255.0).astype(np.uint8)

        # Edge-aware smoothing along mask boundary using image gradients
        if config.edge_refinement > 0.01:
            sigma = 1.0 + 3.0 * float(config.edge_refinement)
            # Bilateral filter preserves crisp product edges while eliminating jaggedness
            alpha = cv2.bilateralFilter(alpha, d=5, sigmaColor=40 * sigma, sigmaSpace=3 * sigma)

        if config.feather_radius > 0.1:
            k = max(3, int(round(config.feather_radius * 2)) | 1)
            # Apply feathering only in a narrow band around edges to preserve interior sharpness
            edges = cv2.Canny(alpha, 50, 150)
            edge_band = cv2.dilate(edges, np.ones((k, k), np.uint8), iterations=1) > 0
            blurred = cv2.GaussianBlur(alpha, (k, k), config.feather_radius)
            alpha = np.where(edge_band, blurred, alpha)

        return alpha.astype(np.uint8)

    def _compose_decontaminated_rgba(self, rgb: np.ndarray, alpha: np.ndarray) -> Image.Image:
        """Reduce background color fringe on semi-transparent edge pixels."""
        out_rgb = rgb.copy()
        semi = (alpha > 8) & (alpha < 245)
        if np.any(semi):
            # Pull semi-transparent edge colors gently toward nearby solid foreground pixels
            solid_fg = alpha >= 245
            if np.any(solid_fg):
                dilated_rgb = cv2.dilate(
                    np.where(solid_fg[:, :, None], rgb, 0),
                    np.ones((5, 5), np.uint8),
                    iterations=1,
                )
                valid_dilate = cv2.dilate(solid_fg.astype(np.uint8), np.ones((5, 5), np.uint8), iterations=1) > 0
                blend_mask = semi & valid_dilate
                out_rgb[blend_mask] = (
                    0.55 * out_rgb[blend_mask].astype(np.float32)
                    + 0.45 * dilated_rgb[blend_mask].astype(np.float32)
                ).clip(0, 255).astype(np.uint8)

        rgba = np.dstack([out_rgb, alpha])
        return Image.fromarray(rgba, mode="RGBA")


_GLOBAL_REMOVER: BackgroundRemover | None = None


def get_background_remover() -> BackgroundRemover:
    global _GLOBAL_REMOVER
    if _GLOBAL_REMOVER is None:
        _GLOBAL_REMOVER = BackgroundRemover()
    return _GLOBAL_REMOVER

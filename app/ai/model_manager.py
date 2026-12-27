"""Central AI Model Registry, Compatibility Checker, Downloader, and LRU ONNX Session Cache."""

from __future__ import annotations

import logging
import shutil
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from app.config import get_assets_dir, get_models_dir
from app.core.hardware import detect_hardware, get_disk_free_gb, release_memory

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    name: str
    category: str  # background, inpainting, upscaling, generative
    version: str
    filename: str
    size_mb: float
    min_ram_gb: float
    min_vram_mb: int
    license_name: str
    license_note: str
    download_url: str
    description: str
    bundled: bool = False


MODEL_REGISTRY: Dict[str, ModelSpec] = {
    "u2netp": ModelSpec(
        model_id="u2netp",
        name="U2-Net Portable (Background Removal)",
        category="background",
        version="1.0",
        filename="u2netp.onnx",
        size_mb=4.6,
        min_ram_gb=2.0,
        min_vram_mb=512,
        license_name="Apache-2.0",
        license_note="Permissive open-source license; safe to bundle.",
        download_url="https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx",
        description="Fast lightweight AI salient object & product cutout model (bundled offline).",
        bundled=True,
    ),
    "u2net": ModelSpec(
        model_id="u2net",
        name="U2-Net Full (High-Accuracy Cutout)",
        category="background",
        version="1.0",
        filename="u2net.onnx",
        size_mb=176.0,
        min_ram_gb=4.0,
        min_vram_mb=1500,
        license_name="Apache-2.0",
        license_note="Downloaded on demand; kept separate from EXE.",
        download_url="https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx",
        description="Higher-detail background removal for fine edges, hair, and complex scenes.",
    ),
    "isnet-general-use": ModelSpec(
        model_id="isnet-general-use",
        name="IS-Net General (1024px Fine Detail Cutout)",
        category="background",
        version="1.0",
        filename="isnet-general-use.onnx",
        size_mb=170.0,
        min_ram_gb=6.0,
        min_vram_mb=2048,
        license_name="Apache-2.0",
        license_note="Downloaded on demand; kept separate from EXE.",
        download_url="https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx",
        description="1024×1024 dichotomous segmentation for hair, glass, and intricate product edges.",
    ),
    "lama_fp32": ModelSpec(
        model_id="lama_fp32",
        name="LaMa Inpainting ONNX (Object Removal)",
        category="inpainting",
        version="1.0",
        filename="lama_fp32.onnx",
        size_mb=208.0,
        min_ram_gb=6.0,
        min_vram_mb=2048,
        license_name="Apache-2.0",
        license_note="Downloaded on demand from Hugging Face; verify redistribution terms.",
        download_url="https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx",
        description="Large Mask Inpainting neural network for seamless object removal & outpainting.",
    ),
    "realesrgan_x4": ModelSpec(
        model_id="realesrgan_x4",
        name="Real-ESRGAN x4plus ONNX (AI Upscaler)",
        category="upscaling",
        version="4.0",
        filename="realesrgan_x4.onnx",
        size_mb=67.0,
        min_ram_gb=6.0,
        min_vram_mb=2048,
        license_name="BSD-3-Clause",
        license_note="Downloaded on demand; kept separate from EXE.",
        download_url="https://huggingface.co/qualcomm/Real-ESRGAN-x4plus/resolve/main/Real-ESRGAN-x4plus.onnx",
        description="4× neural super-resolution for sharp product textures and photo restoration.",
    ),
}


class ModelManager:
    """Manages AI model discovery, compatibility, user-confirmed downloads, and ONNX session caching."""

    def __init__(self, max_cached_sessions: int = 3) -> None:
        self._lock = threading.RLock()
        self._max_cached = max_cached_sessions
        self._sessions: Dict[str, object] = {}
        self._session_order: List[str] = []

    def list_specs(self) -> List[ModelSpec]:
        return list(MODEL_REGISTRY.values())

    def get_spec(self, model_id: str) -> Optional[ModelSpec]:
        return MODEL_REGISTRY.get(model_id)

    def find_model_path(self, model_id: str) -> Optional[Path]:
        spec = MODEL_REGISTRY.get(model_id)
        if not spec:
            return None
        candidates = [
            get_models_dir() / spec.filename,
            get_assets_dir() / "models" / spec.filename,
            Path.home() / ".u2net" / spec.filename,
            Path.cwd() / "assets" / "models" / spec.filename,
        ]
        for p in candidates:
            if p.exists() and p.is_file() and p.stat().st_size > 100_000:
                return p
        return None

    def is_installed(self, model_id: str) -> bool:
        return self.find_model_path(model_id) is not None

    def is_loaded_in_memory(self, model_id: str) -> bool:
        with self._lock:
            return any(k.startswith(f"{model_id}:") for k in self._sessions)

    def check_compatibility(self, model_id: str) -> Tuple[bool, str]:
        spec = MODEL_REGISTRY.get(model_id)
        if not spec:
            return False, "Unknown model"
        hw = detect_hardware()
        if hw.ram_total_gb < spec.min_ram_gb:
            return False, f"Needs ≥{spec.min_ram_gb:.0f} GB RAM (detected {hw.ram_total_gb:.1f} GB)"
        if hw.cuda_available and hw.gpu_vram_mb >= spec.min_vram_mb:
            return True, f"Compatible (CUDA GPU · {hw.gpu_vram_mb} MB VRAM)"
        if hw.dml_available:
            return True, "Compatible (DirectML GPU)"
        return True, f"Compatible (CPU Mode · {hw.cpu_cores_logical}T)"

    def check_disk_space(self, model_id: str) -> Tuple[bool, float, float]:
        """Return (has_enough_space, free_gb, required_gb)."""
        spec = MODEL_REGISTRY.get(model_id)
        req_gb = round((spec.size_mb * 1.5) / 1024.0, 2) if spec else 0.2
        free_gb = get_disk_free_gb(get_models_dir())
        return (free_gb >= req_gb, free_gb, req_gb)

    def get_model_status_list(self) -> List[Dict[str, object]]:
        rows: List[Dict[str, object]] = []
        for spec in MODEL_REGISTRY.values():
            path = self.find_model_path(spec.model_id)
            compat_ok, compat_msg = self.check_compatibility(spec.model_id)
            rows.append(
                {
                    "model_id": spec.model_id,
                    "name": spec.name,
                    "category": spec.category,
                    "version": spec.version,
                    "size_mb": spec.size_mb,
                    "license": spec.license_name,
                    "license_note": spec.license_note,
                    "description": spec.description,
                    "installed": path is not None,
                    "loaded": self.is_loaded_in_memory(spec.model_id),
                    "path": str(path) if path else "",
                    "compatible": compat_ok,
                    "compatibility_text": compat_msg,
                    "bundled": spec.bundled,
                }
            )
        return rows

    def download_model(
        self,
        model_id: str,
        progress_cb: Optional[Callable[[int, int], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Path:
        spec = MODEL_REGISTRY.get(model_id)
        if not spec:
            raise ValueError(f"Unknown model: {model_id}")

        ok_space, free_gb, req_gb = self.check_disk_space(model_id)
        if not ok_space:
            raise OSError(f"Insufficient disk space: {free_gb:.2f} GB free, need at least {req_gb:.2f} GB.")

        dest = get_models_dir() / spec.filename
        tmp = dest.with_suffix(".part")

        def _hook(blocks: int, block_size: int, total: int) -> None:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Download cancelled by user.")
            if progress_cb and total > 0:
                progress_cb(min(blocks * block_size, total), total)

        try:
            logger.info("Downloading model %s (%s MB) from %s", model_id, spec.size_mb, spec.download_url)
            urllib.request.urlretrieve(spec.download_url, str(tmp), reporthook=_hook)
            tmp.replace(dest)
            return dest
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

    def install_local_model(self, source_path: str, target_model_id: Optional[str] = None) -> Path:
        src = Path(source_path)
        if not src.exists() or not src.is_file():
            raise FileNotFoundError(f"Model file not found: {source_path}")
        if target_model_id and target_model_id in MODEL_REGISTRY:
            filename = MODEL_REGISTRY[target_model_id].filename
        else:
            filename = src.name
        dest = get_models_dir() / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        self.unload_model(target_model_id or src.stem)
        return dest

    def remove_model(self, model_id: str) -> bool:
        spec = MODEL_REGISTRY.get(model_id)
        if not spec:
            return False
        self.unload_model(model_id)
        user_path = get_models_dir() / spec.filename
        if user_path.exists():
            user_path.unlink()
            return True
        return False

    def select_ort_providers(self, use_gpu: bool = True) -> List[str]:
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

    def get_onnx_session(self, model_id: str, use_gpu: bool = True):
        key = f"{model_id}:{use_gpu}"
        with self._lock:
            if key in self._sessions:
                self._session_order.remove(key)
                self._session_order.append(key)
                return self._sessions[key]

            path = self.find_model_path(model_id)
            if path is None:
                return None

            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            providers = self.select_ort_providers(use_gpu)
            sess = ort.InferenceSession(str(path), sess_options=opts, providers=providers)

            # LRU eviction to protect RAM/VRAM
            while len(self._session_order) >= self._max_cached:
                oldest = self._session_order.pop(0)
                self._sessions.pop(oldest, None)
                release_memory()

            self._sessions[key] = sess
            self._session_order.append(key)
            logger.info("Cached ONNX session '%s' on %s", model_id, sess.get_providers())
            return sess

    def unload_model(self, model_id: str) -> None:
        with self._lock:
            keys = [k for k in self._sessions if k.startswith(f"{model_id}:")]
            for k in keys:
                self._sessions.pop(k, None)
                if k in self._session_order:
                    self._session_order.remove(k)
        release_memory()

    def unload_all(self) -> None:
        with self._lock:
            self._sessions.clear()
            self._session_order.clear()
        release_memory()


_GLOBAL_MM: Optional[ModelManager] = None


def get_model_manager() -> ModelManager:
    global _GLOBAL_MM
    if _GLOBAL_MM is None:
        _GLOBAL_MM = ModelManager()
    return _GLOBAL_MM

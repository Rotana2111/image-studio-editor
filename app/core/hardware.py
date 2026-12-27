"""Hardware telemetry, GPU/VRAM/CUDA detection, disk checks, and performance mode recommendation."""

from __future__ import annotations

import gc
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple

try:
    import psutil
except ImportError:
    psutil = None


@dataclass
class HardwareInfo:
    cpu_name: str
    cpu_cores_logical: int
    cpu_cores_physical: int
    ram_total_gb: float
    ram_available_gb: float
    gpu_detected: bool
    gpu_name: str
    gpu_vram_mb: int
    gpu_vram_free_mb: int = 0
    gpu_driver: str = ""
    onnx_providers: List[str] = field(default_factory=list)
    cuda_available: bool = False
    dml_available: bool = False
    recommended_workers: int = 4
    recommended_chunk_size: int = 24
    recommended_mode: str = "balanced"  # fast, balanced, high_quality

    @property
    def acceleration_label(self) -> str:
        if self.cuda_available:
            return f"CUDA GPU ({self.gpu_name} · {self.gpu_vram_mb} MB)"
        if self.dml_available:
            return f"DirectML GPU ({self.gpu_name})"
        if self.gpu_detected:
            return f"CPU ({self.cpu_cores_logical}T) · GPU Present: {self.gpu_name}"
        return f"CPU ({self.cpu_cores_logical} threads)"


_CACHED_HW: HardwareInfo | None = None


def query_live_vram_mb() -> Tuple[int, int]:
    """Return (total_vram_mb, free_vram_mb) for GPU 0, or (0, 0) if unavailable."""
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2,
            creationflags=creationflags,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 2:
                return (int(float(parts[0])), int(float(parts[1])))
    except Exception:
        pass
    return (0, 0)


def get_disk_free_gb(path: Path) -> float:
    """Return available disk space in GB for the drive containing `path`."""
    try:
        target = path if path.exists() else path.parent
        while not target.exists() and target != target.parent:
            target = target.parent
        usage = shutil.disk_usage(str(target))
        return round(usage.free / (1024**3), 2)
    except Exception:
        return 0.0


def release_memory() -> None:
    """Safely release unused CPU RAM and CUDA GPU VRAM caches."""
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except Exception:
        pass


def detect_hardware(force_refresh: bool = False) -> HardwareInfo:
    global _CACHED_HW
    if _CACHED_HW is not None and not force_refresh:
        return _CACHED_HW

    logical = os.cpu_count() or 4
    physical = psutil.cpu_count(logical=False) if psutil else max(1, logical // 2)
    if physical is None:
        physical = max(1, logical // 2)

    if psutil:
        vm = psutil.virtual_memory()
        ram_total = round(vm.total / (1024**3), 1)
        ram_avail = round(vm.available / (1024**3), 1)
    else:
        ram_total = 8.0
        ram_avail = 4.0

    onnx_providers: List[str] = []
    try:
        import onnxruntime as ort

        onnx_providers = list(ort.get_available_providers())
    except Exception:
        onnx_providers = []

    cuda_available = "CUDAExecutionProvider" in onnx_providers
    dml_available = "DmlExecutionProvider" in onnx_providers

    gpu_detected = False
    gpu_name = "None"
    gpu_vram_mb = 0
    gpu_vram_free_mb = 0
    gpu_driver = ""

    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=creationflags,
        )
        if res.returncode == 0 and res.stdout.strip():
            line = res.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in line.split(",")]
            if parts:
                gpu_detected = True
                gpu_name = parts[0]
                if len(parts) > 1:
                    gpu_vram_mb = int(float(parts[1]))
                if len(parts) > 2:
                    gpu_vram_free_mb = int(float(parts[2]))
                if len(parts) > 3:
                    gpu_driver = parts[3]
    except Exception:
        pass

    if not cuda_available:
        try:
            import torch

            if torch.cuda.is_available():
                cuda_available = True
                gpu_detected = True
                gpu_name = torch.cuda.get_device_name(0)
        except Exception:
            pass

    ram_worker_cap = max(2, int(ram_avail // 1.5))
    recommended_workers = max(2, min(logical - 1 if logical > 2 else 2, 8, ram_worker_cap))
    recommended_chunk_size = 32 if ram_total >= 16 else (20 if ram_total >= 8 else 12)

    # Recommend performance mode based on GPU/VRAM & RAM
    if (cuda_available or dml_available) and gpu_vram_mb >= 6000 and ram_total >= 16:
        recommended_mode = "high_quality"
    elif ram_total >= 12 and logical >= 6:
        recommended_mode = "balanced"
    else:
        recommended_mode = "fast"

    _CACHED_HW = HardwareInfo(
        cpu_name=platform.processor() or platform.machine() or "x86_64 CPU",
        cpu_cores_logical=logical,
        cpu_cores_physical=physical,
        ram_total_gb=ram_total,
        ram_available_gb=ram_avail,
        gpu_detected=gpu_detected,
        gpu_name=gpu_name,
        gpu_vram_mb=gpu_vram_mb,
        gpu_vram_free_mb=gpu_vram_free_mb,
        gpu_driver=gpu_driver,
        onnx_providers=onnx_providers,
        cuda_available=cuda_available,
        dml_available=dml_available,
        recommended_workers=recommended_workers,
        recommended_chunk_size=recommended_chunk_size,
        recommended_mode=recommended_mode,
    )
    return _CACHED_HW

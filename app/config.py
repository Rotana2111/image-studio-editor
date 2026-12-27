"""Application configuration, AIImageStudio/ directory layout, migration, and constants."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Dict

APP_NAME = "AI Image Studio"
APP_VERSION = "2.0.0"
APP_ORG = "AIImageStudio"

SUPPORTED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
SUPPORTED_LOGO_EXTENSIONS = {".png", ".svg", ".webp", ".jpg", ".jpeg"}

RESIZE_PRESETS = [
    ("500 × 500 (Square Small)", 500, 500),
    ("800 × 800 (E-Commerce Standard)", 800, 800),
    ("1000 × 1000 (Amazon / Marketplace)", 1000, 1000),
    ("1080 × 1080 (Instagram Square)", 1080, 1080),
    ("1200 × 1200 (HD Product Square)", 1200, 1200),
    ("1920 × 1080 (Full HD Landscape)", 1920, 1080),
    ("1080 × 1350 (Instagram Portrait)", 1080, 1350),
    ("1080 × 1920 (Story / Vertical)", 1080, 1920),
    ("2000 × 2000 (Zoomable Marketplace)", 2000, 2000),
]

SCALE_PRESETS = [25, 50, 75, 100, 125, 150, 200, 300]

ASPECT_RATIO_PRESETS = [
    ("1:1 Square (1024×1024)", 1024, 1024),
    ("1:1 Fast (512×512)", 512, 512),
    ("4:5 Portrait (832×1024)", 832, 1024),
    ("3:4 Portrait (768×1024)", 768, 1024),
    ("16:9 Landscape (1280×720)", 1280, 720),
    ("9:16 Vertical (720×1280)", 720, 1280),
    ("3:2 Photo (1152×768)", 1152, 768),
]

PERFORMANCE_MODES: Dict[str, Dict[str, object]] = {
    "fast": {
        "label": "Fast Mode",
        "description": "Quick previews & lightweight processing for rapid iteration.",
        "preview_max_dim": 640,
        "inpaint_radius": 3,
        "inpaint_passes": 1,
        "upscale_enhance": False,
        "default_steps": 16,
    },
    "balanced": {
        "label": "Balanced Mode",
        "description": "Optimal balance between image quality and processing speed.",
        "preview_max_dim": 960,
        "inpaint_radius": 5,
        "inpaint_passes": 2,
        "upscale_enhance": True,
        "default_steps": 25,
    },
    "high_quality": {
        "label": "High-Quality Mode",
        "description": "Maximum edge precision, multi-pass blending, and full-detail output.",
        "preview_max_dim": 1400,
        "inpaint_radius": 7,
        "inpaint_passes": 3,
        "upscale_enhance": True,
        "default_steps": 35,
    },
}

DEFAULT_STEP_ORDER = [
    "bg_removal",
    "bg_template",
    "resize_crop",
    "logo_overlay",
]

STEP_LABELS = {
    "bg_removal": "Remove Background",
    "bg_template": "Apply Background Template",
    "resize_crop": "Resize & Crop",
    "logo_overlay": "Apply Logo Templates",
}

WORKSPACE_SUBDIRS = (
    "Projects",
    "OriginalImages",
    "GeneratedImages",
    "Exports",
    "Models",
    "Cache",
    "Logs",
    "Settings",
)


def get_base_dir() -> Path:
    """Return runtime base directory (works both in dev and PyInstaller)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def _probe_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _bootstrap_root() -> Path:
    """Resolve base writable directory, honoring env overrides and portable fallback."""
    candidates: list[Path] = []
    for env_key in ("AI_IMAGE_STUDIO_DATA_DIR", "BATCH_IMAGE_STUDIO_DATA_DIR"):
        override = os.environ.get(env_key)
        if override:
            candidates.append(Path(override))

    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "AIImageStudio")
    candidates.append(Path.home() / "AIImageStudio")
    candidates.append(Path.cwd() / "AIImageStudio")

    for base in candidates:
        if _probe_writable(base):
            return base
    fallback = Path.cwd() / "AIImageStudio"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _load_bootstrap_settings(root: Path) -> dict:
    cfg_file = root / "Settings" / "storage.json"
    if cfg_file.exists():
        try:
            return json.loads(cfg_file.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_storage_preferences(custom_root: str = "", custom_models_dir: str = "") -> None:
    """Persist custom storage/model directory preferences inside Settings/storage.json."""
    root = _bootstrap_root()
    settings_dir = root / "Settings"
    settings_dir.mkdir(parents=True, exist_ok=True)
    cfg_file = settings_dir / "storage.json"
    data = _load_bootstrap_settings(root)
    if custom_root is not None:
        data["custom_root"] = custom_root.strip()
    if custom_models_dir is not None:
        data["custom_models_dir"] = custom_models_dir.strip()
    cfg_file.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _migrate_legacy_data(new_root: Path) -> None:
    """Preserve existing BatchImageStudio v1 SQLite database & models without deleting them."""
    new_db = new_root / "Projects" / "studio.db"
    if new_db.exists():
        return
    legacy_candidates = []
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        legacy_candidates.append(Path(local_app) / "BatchImageStudio")
    legacy_candidates.append(Path.home() / ".batch_image_studio")
    legacy_candidates.append(Path.cwd() / "studio_data")

    for leg in legacy_candidates:
        old_db = leg / "studio.db"
        if old_db.exists() and old_db.is_file():
            try:
                new_db.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(old_db, new_db)
                old_models = leg / "models"
                if old_models.exists():
                    dest_models = new_root / "Models"
                    dest_models.mkdir(parents=True, exist_ok=True)
                    for f in old_models.glob("*.onnx"):
                        target = dest_models / f.name
                        if not target.exists():
                            shutil.copy2(f, target)
                break
            except OSError:
                continue


def get_app_data_dir() -> Path:
    """Return active AIImageStudio/ root directory and ensure all structured subfolders exist."""
    root = _bootstrap_root()
    # Respect custom storage root unless explicit test env override is set
    if not (os.environ.get("AI_IMAGE_STUDIO_DATA_DIR") or os.environ.get("BATCH_IMAGE_STUDIO_DATA_DIR")):
        prefs = _load_bootstrap_settings(root)
        custom = prefs.get("custom_root", "")
        if custom and _probe_writable(Path(custom)):
            root = Path(custom)

    for sub in WORKSPACE_SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)

    _migrate_legacy_data(root)
    return root


def get_assets_dir() -> Path:
    return get_base_dir() / "assets"


def get_projects_dir() -> Path:
    d = get_app_data_dir() / "Projects"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_original_images_dir() -> Path:
    d = get_app_data_dir() / "OriginalImages"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_generated_images_dir() -> Path:
    d = get_app_data_dir() / "GeneratedImages"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_exports_dir() -> Path:
    d = get_app_data_dir() / "Exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_models_dir() -> Path:
    root = _bootstrap_root()
    if not (os.environ.get("AI_IMAGE_STUDIO_DATA_DIR") or os.environ.get("BATCH_IMAGE_STUDIO_DATA_DIR")):
        prefs = _load_bootstrap_settings(root)
        custom_m = prefs.get("custom_models_dir", "")
        if custom_m and _probe_writable(Path(custom_m)):
            return Path(custom_m)
    d = get_app_data_dir() / "Models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_cache_dir() -> Path:
    d = get_app_data_dir() / "Cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_logs_dir() -> Path:
    d = get_app_data_dir() / "Logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_settings_dir() -> Path:
    d = get_app_data_dir() / "Settings"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_db_path() -> Path:
    return get_projects_dir() / "studio.db"


def get_checkpoints_dir() -> Path:
    d = get_cache_dir() / "checkpoints"
    d.mkdir(parents=True, exist_ok=True)
    return d

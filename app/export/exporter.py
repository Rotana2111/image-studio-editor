"""Non-destructive image export, naming patterns, stage folders, ZIP bundling, and reports."""

from __future__ import annotations

import csv
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from PIL import Image, ImageColor

from app.models.pipeline import ExportConfig

FORMAT_EXT_MAP = {
    "PNG": ".png",
    "JPG": ".jpg",
    "JPEG": ".jpg",
    "WEBP": ".webp",
}


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", name.strip())
    return cleaned or "image"


def build_output_path(
    source_path: str,
    relative_path: str,
    export_cfg: ExportConfig,
    index: int,
    stage_name: Optional[str] = None,
    template_tag: str = "",
) -> Path:
    """
    Build a safe, non-destructive output file path that NEVER overwrites the source file.
    """
    src = Path(source_path).resolve()
    out_root = Path(export_cfg.output_folder).resolve()
    if stage_name:
        out_root = out_root / sanitize_filename(stage_name)

    if export_cfg.preserve_subfolder_structure and relative_path:
        rel_parent = Path(relative_path).parent
        if str(rel_parent) not in ("", "."):
            out_root = out_root / rel_parent

    out_root.mkdir(parents=True, exist_ok=True)

    fmt_key = (export_cfg.output_format or "PNG").upper()
    ext = FORMAT_EXT_MAP.get(fmt_key, ".png")
    stem = src.stem
    date_str = datetime.now().strftime("%Y%m%d")
    safe_tpl = sanitize_filename(template_tag) if template_tag else ""

    if export_cfg.naming_mode == "pattern" and export_cfg.naming_pattern.strip():
        pattern = export_cfg.naming_pattern.strip()
        try:
            rendered = pattern.format(
                name=stem,
                index=index,
                date=date_str,
                step=stage_name or "final",
                template=safe_tpl or "default",
            )
        except Exception:
            rendered = f"{stem}_{index:04d}"
        base_name = sanitize_filename(rendered)
    else:
        base_name = sanitize_filename(f"{stem}_{safe_tpl}" if safe_tpl else stem)

    candidate = out_root / f"{base_name}{ext}"

    # Hard guarantee: NEVER overwrite the original source file
    if candidate.resolve() == src:
        candidate = out_root / f"{base_name}_edited{ext}"

    # Prevent accidental overwriting of existing outputs
    if export_cfg.prevent_overwrite:
        counter = 1
        while candidate.exists() or candidate.resolve() == src:
            candidate = out_root / f"{base_name}_{counter}{ext}"
            counter += 1

    return candidate


def save_image(
    image: Image.Image,
    dest_path: Path,
    output_format: str = "PNG",
    quality: int = 92,
    jpg_bg_hex: str = "#FFFFFF",
    compression_level: int = 6,
) -> Path:
    """Save a Pillow image in PNG, JPG, or WebP with proper alpha handling, quality, and compression."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    fmt = (output_format or "PNG").upper()
    q = max(1, min(100, int(quality)))
    comp = max(0, min(9, int(compression_level)))

    if fmt in ("JPG", "JPEG"):
        try:
            bg_rgb = ImageColor.getrgb(jpg_bg_hex)[:3]
        except Exception:
            bg_rgb = (255, 255, 255)
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, bg_rgb)
        flat.paste(rgba, mask=rgba.getchannel("A"))
        flat.save(dest_path, format="JPEG", quality=q, optimize=True, subsampling=0)
    elif fmt == "WEBP":
        image.convert("RGBA").save(dest_path, format="WEBP", quality=q, method=4)
    else:
        # PNG (supports full alpha transparency)
        image.convert("RGBA").save(dest_path, format="PNG", compress_level=comp, optimize=True)

    return dest_path


def save_generated_version(
    image: Image.Image,
    prefix: str = "edit",
    output_format: str = "PNG",
    quality: int = 94,
    dest_dir: Optional[Path] = None,
) -> Path:
    """Save an intermediate/generated result as a new timestamped version without overwriting originals."""
    from app.config import get_generated_images_dir

    folder = dest_dir or get_generated_images_dir()
    folder.mkdir(parents=True, exist_ok=True)
    ext = FORMAT_EXT_MAP.get(output_format.upper(), ".png")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
    safe = sanitize_filename(prefix)
    path = folder / f"{safe}_{ts}{ext}"
    return save_image(image, path, output_format=output_format, quality=quality)


def write_processing_report(
    output_folder: str,
    summary: Dict[str, object],
    item_rows: List[Dict[str, str]],
) -> Path:
    """Write both JSON and CSV processing reports into the output folder and return JSON path."""
    out_dir = Path(output_folder)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    json_path = out_dir / f"batch_report_{ts}.json"
    csv_path = out_dir / f"batch_report_{ts}.csv"

    payload = {
        "summary": summary,
        "items": item_rows,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    fieldnames = ["source_path", "status", "output_path", "error"]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in item_rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})

    return json_path


def export_completed_as_zip(output_paths: List[str], zip_dest_path: str) -> Path:
    """Bundle all completed output images together into a single portable ZIP archive."""
    dest = Path(zip_dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    used_names: Dict[str, int] = {}
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p_str in output_paths:
            p = Path(p_str)
            if not p.exists() or not p.is_file():
                continue
            arcname = p.name
            if arcname in used_names:
                used_names[arcname] += 1
                arcname = f"{p.stem}_{used_names[arcname]}{p.suffix}"
            else:
                used_names[arcname] = 0
            zf.write(p, arcname=arcname)
    return dest

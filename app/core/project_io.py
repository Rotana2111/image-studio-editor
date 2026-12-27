"""Portable Project Archive (.aisproj) Import/Export & Non-Destructive Original Archival."""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import List, Tuple

from app.config import get_original_images_dir, get_projects_dir
from app.models.project import ImageItem, Project


def archive_original_image(src_path: str) -> Path:
    """Copy an original image into AIImageStudio/OriginalImages/ without ever altering the source."""
    src = Path(src_path)
    if not src.exists():
        raise FileNotFoundError(f"Original image not found: {src_path}")
    dest_dir = get_original_images_dir()
    dest = dest_dir / src.name
    if dest.exists() and dest.stat().st_size == src.stat().st_size:
        return dest
    counter = 1
    while dest.exists():
        dest = dest_dir / f"{src.stem}_{counter}{src.suffix}"
        counter += 1
    shutil.copy2(src, dest)
    return dest


def export_project_archive(
    project: Project,
    images: List[ImageItem],
    dest_path: str,
    include_images: bool = True,
) -> Path:
    """Export a project and its settings (and optionally images) into a portable .aisproj ZIP archive."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    manifest = {
        "schema_version": 2,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "project": {
            "name": project.name,
            "description": project.description,
            "include_subfolders": project.include_subfolders,
            "pipeline_json": project.pipeline_json,
        },
        "images": [],
    }

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, img in enumerate(images):
            p = Path(img.path)
            arc_rel = f"images/{idx:04d}_{p.name}"
            entry = img.to_dict()
            entry["archive_rel"] = arc_rel if (include_images and p.exists()) else ""
            manifest["images"].append(entry)
            if include_images and p.exists() and p.is_file():
                zf.write(p, arcname=arc_rel)
        zf.writestr("project.json", json.dumps(manifest, indent=2))
    return dest


def import_project_archive(archive_path: str) -> Tuple[Project, List[ImageItem]]:
    """Import a .aisproj archive into AIImageStudio/Projects/<name>/ with unbroken image references."""
    arc = Path(archive_path)
    if not arc.exists():
        raise FileNotFoundError(f"Project archive not found: {archive_path}")

    with zipfile.ZipFile(arc, "r") as zf:
        manifest = json.loads(zf.read("project.json").decode("utf-8"))
        p_meta = manifest.get("project", {})
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = "".join(c if c.isalnum() or c in "-_ " else "_" for c in p_meta.get("name", "Imported")).strip()
        extract_dir = get_projects_dir() / f"{safe_name or 'Imported'}_{ts}"
        img_dir = extract_dir / "images"
        img_dir.mkdir(parents=True, exist_ok=True)

        restored_images: List[ImageItem] = []
        for entry in manifest.get("images", []):
            arc_rel = entry.get("archive_rel", "")
            resolved_path = entry.get("path", "")
            if arc_rel and arc_rel in zf.namelist():
                out_file = img_dir / Path(arc_rel).name
                out_file.write_bytes(zf.read(arc_rel))
                resolved_path = str(out_file)
            if resolved_path and Path(resolved_path).exists():
                entry["path"] = resolved_path
                entry["filename"] = Path(resolved_path).name
                restored_images.append(ImageItem.from_dict(entry))

    proj = Project(
        name=p_meta.get("name", arc.stem),
        description=p_meta.get("description", ""),
        source_folder=str(img_dir) if restored_images else "",
        output_folder=str(extract_dir / "exports"),
        include_subfolders=bool(p_meta.get("include_subfolders", False)),
        pipeline_json=p_meta.get("pipeline_json", "{}"),
        total_images=len(restored_images),
    )
    return proj, restored_images

"""Memory-efficient folder scanner and image validator."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageOps

from app.config import SUPPORTED_IMAGE_EXTENSIONS, SUPPORTED_LOGO_EXTENSIONS
from app.models.project import ImageItem, ImageStatus

logger = logging.getLogger(__name__)


def scan_image_folder(
    folder_path: str,
    include_subfolders: bool = False,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> Tuple[List[ImageItem], List[Tuple[str, str]]]:
    """
    Scan a folder for supported images without loading full pixel arrays into RAM.
    Returns (valid_images, skipped_or_corrupted_list[(path, reason)]).
    """
    root = Path(folder_path)
    if not root.exists() or not root.is_dir():
        return [], [(folder_path, "Folder does not exist")]

    iterator = root.rglob("*") if include_subfolders else root.iterdir()
    candidate_files: List[Path] = []
    skipped: List[Tuple[str, str]] = []

    for entry in iterator:
        if not entry.is_file():
            continue
        ext = entry.suffix.lower()
        if ext in SUPPORTED_IMAGE_EXTENSIONS:
            candidate_files.append(entry)
        else:
            # Skip non-image files quietly unless they look like unsupported image extensions
            if ext in {".bmp", ".tiff", ".tif", ".gif", ".heic", ".avif", ".psd", ".raw"}:
                skipped.append((str(entry), f"Unsupported image format: {ext}"))

    candidate_files.sort(key=lambda p: str(p).lower())
    total = len(candidate_files)
    items: List[ImageItem] = []

    for idx, fpath in enumerate(candidate_files, start=1):
        rel = str(fpath.relative_to(root))
        try:
            size_bytes = fpath.stat().st_size
            if size_bytes == 0:
                skipped.append((str(fpath), "Empty file (0 bytes)"))
                continue
            with Image.open(fpath) as im:
                im.verify()  # Header integrity verification without decoding full pixels
            with Image.open(fpath) as im:
                width, height = im.size
                fmt = (im.format or fpath.suffix.lstrip(".")).upper()
            items.append(
                ImageItem(
                    path=str(fpath),
                    filename=fpath.name,
                    relative_path=rel,
                    width=width,
                    height=height,
                    file_size=size_bytes,
                    format=fmt,
                    status=ImageStatus.PENDING,
                    selected=True,
                )
            )
        except Exception as exc:
            logger.warning("Skipping corrupted image %s: %s", fpath, exc)
            skipped.append((str(fpath), f"Corrupted or unreadable: {exc}"))
        if progress_callback and (idx % 20 == 0 or idx == total):
            progress_callback(idx, total)

    return items, skipped


def scan_logo_folder(folder_path: str) -> List[Path]:
    """Scan a folder for logo files (PNG, SVG, WebP, JPG)."""
    root = Path(folder_path)
    if not root.exists() or not root.is_dir():
        return []
    logos = [
        p for p in root.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_LOGO_EXTENSIONS
    ]
    logos.sort(key=lambda p: p.name.lower())
    return logos


def load_image_safe(path: str) -> Image.Image:
    """Open an image, apply EXIF orientation, and convert to RGBA."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        return im.convert("RGBA")


def create_thumbnail_image(path: str, max_size: int = 200) -> Optional[Image.Image]:
    """Generate a memory-light thumbnail for gallery display."""
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            return im.convert("RGBA")
    except Exception:
        return None

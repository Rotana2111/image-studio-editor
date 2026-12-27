"""Build AIImageStudio.exe and a Portable Windows ZIP distribution via PyInstaller."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_VERSION = "2.0.0"


def package_portable_zip(dist_folder: Path, zip_path: Path) -> Path:
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in dist_folder.rglob("*"):
            if file_path.is_file():
                arcname = Path("AIImageStudio") / file_path.relative_to(dist_folder)
                zf.write(file_path, arcname=str(arcname))
    return zip_path


def main() -> int:
    gen_script = ROOT / "scripts" / "generate_samples.py"
    if not (ROOT / "assets" / "icons" / "app_icon.ico").exists() and gen_script.exists():
        subprocess.check_call([sys.executable, str(gen_script)])

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        str(ROOT / "ai_image_studio.spec"),
    ]
    print("Building AIImageStudio.exe:", " ".join(cmd))
    rc = subprocess.call(cmd, cwd=str(ROOT))
    if rc != 0:
        return rc

    dist_dir = ROOT / "dist" / "AIImageStudio"
    # Copy docs into portable bundle for end users
    for doc_name in ("README.md", "CHANGELOG.md"):
        doc = ROOT / doc_name
        if doc.exists():
            shutil.copy2(doc, dist_dir / doc_name)

    zip_dest = ROOT / "dist" / f"AIImageStudio_v{APP_VERSION}_Portable_Win64.zip"
    print(f"Creating portable ZIP distribution: {zip_dest}")
    package_portable_zip(dist_dir, zip_dest)
    print(f"Done! Executable: {dist_dir / 'AIImageStudio.exe'}")
    print(f"Portable ZIP: {zip_dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

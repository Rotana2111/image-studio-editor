# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for AI Image Studio v2.0 (Windows Standalone Distribution)."""

from pathlib import Path

block_cipher = None
project_root = Path(SPECPATH)

# Include OpenCV Haar cascade XML for local face-region restoration
import cv2
cv2_haar = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
extra_datas = [(str(project_root / "assets"), "assets")]
if cv2_haar.exists():
    extra_datas.append((str(cv2_haar), "cv2/data"))

a = Analysis(
    [str(project_root / "main.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=extra_datas,
    hiddenimports=[
        "PySide6.QtSvg",
        "PySide6.QtXml",
        "onnxruntime",
        "cv2",
        "PIL.Image",
        "PIL.ImageOps",
        "PIL.ImageFilter",
        "PIL.ImageEnhance",
        "PIL.ImageChops",
        "sqlite3",
        "psutil",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch",
        "torchaudio",
        "torchvision",
        "transformers",
        "gradio",
        "matplotlib",
        "pandas",
        "pyarrow",
        "scipy",
        "sklearn",
        "numba",
        "llvmlite",
        "librosa",
        "fastapi",
        "uvicorn",
        "pytest",
        "tkinter",
        "PySide6.QtWebEngine",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtDesigner",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AIImageStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(project_root / "assets" / "icons" / "app_icon.ico"),
    version=str(project_root / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AIImageStudio",
)

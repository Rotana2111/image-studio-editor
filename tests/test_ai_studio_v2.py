"""Comprehensive Phase 10 test suite for AI Image Studio v2.0 (AI engines, layers, projects, queue, 15 UI pages)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from app.ai.enhancer import EnhanceConfig, enhance_image
from app.ai.generative_engine import (
    apply_reference_images,
    enhance_prompt,
    generate_local_variations,
    get_generative_engine,
)
from app.ai.inpainting import InpaintConfig, inpaint_image, outpaint_image
from app.ai.model_manager import get_model_manager
from app.ai.upscaler import upscale_image
from app.config import WORKSPACE_SUBDIRS, get_app_data_dir
from app.core.hardware import detect_hardware, release_memory
from app.core.job_queue import StudioJobQueue
from app.database.db_manager import DatabaseManager
from app.processing.layer_engine import LayerDocument
from app.ui.app_state import AppState
from app.ui.main_window import MainWindow, NAV_ITEMS, PAGE_ALIASES


def test_structured_workspace_directories(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AI_IMAGE_STUDIO_DATA_DIR", str(tmp_path / "AIImageStudio"))
    root = get_app_data_dir()
    for sub in WORKSPACE_SUBDIRS:
        assert (root / sub).is_dir()


def test_layer_engine_non_destructive_and_undo():
    base = Image.new("RGBA", (300, 200), (40, 80, 160, 255))
    doc = LayerDocument()
    doc.load_image(base, name="Original")

    # Add solid overlay at 50% opacity with multiply blend
    doc.add_solid_layer((200, 100, 50, 255), name="Tint")
    doc.set_layer_opacity(1, 0.5)
    doc.set_layer_blend_mode(1, "multiply")

    # Apply half-image mask
    mask = Image.new("L", (300, 200), 0)
    ImageDraw.Draw(mask).rectangle([0, 0, 150, 200], fill=255)
    doc.apply_layer_mask(1, mask)

    rendered = doc.render()
    arr = np.array(rendered)
    # Right half untouched by mask
    assert tuple(arr[100, 250, :3]) == (40, 80, 160)
    # Left half blended
    assert tuple(arr[100, 50, :3]) != (40, 80, 160)

    # Transforms + Undo/Redo
    doc.rotate(90)
    assert doc.width == 200 and doc.height == 300
    assert doc.undo()
    assert doc.width == 300 and doc.height == 200
    doc.flip(horizontal=True)
    doc.crop((20, 20, 220, 120))
    assert doc.width == 200 and doc.height == 100
    # Original remains untouched
    assert doc.original_image.size == (300, 200)


def test_inpainting_and_outpainting():
    img = Image.new("RGBA", (300, 300), (220, 225, 230, 255))
    # Draw unwanted red spot in center
    ImageDraw.Draw(img).ellipse([120, 120, 180, 180], fill=(230, 30, 30, 255))

    mask = Image.new("L", (300, 300), 0)
    ImageDraw.Draw(mask).ellipse([115, 115, 185, 185], fill=255)

    cleaned = inpaint_image(img, mask, InpaintConfig(method="auto", radius=5, passes=2))
    arr = np.array(cleaned)
    # Red spot removed -> center pixel is now close to light gray background
    assert abs(int(arr[150, 150, 0]) - int(arr[150, 150, 2])) < 25
    # Unmasked corner preserved bit-exact
    assert tuple(arr[10, 10, :3]) == (220, 225, 230)

    expanded = outpaint_image(img, expand_top=30, expand_bottom=30, expand_left=40, expand_right=40)
    assert expanded.size == (380, 360)


def test_enhancer_and_upscaler_large_image():
    im = Image.new("RGBA", (800, 600), (140, 130, 110, 255))
    ImageDraw.Draw(im).rectangle([150, 120, 650, 480], fill=(60, 110, 190, 255))

    cfg = EnhanceConfig(
        auto_white_balance=True,
        exposure=0.1,
        contrast=1.15,
        saturation=1.1,
        vibrance=0.2,
        temperature=0.15,
        clarity=0.3,
        sharpen=0.4,
        denoise=0.2,
        face_restore=True,
        fast_mode=True,
    )
    enh, stats = enhance_image(im, cfg)
    assert enh.size == im.size
    assert "faces_restored" in stats

    up = upscale_image(enh, 1600, 1200, enhance_details=True, use_ai_model=False)
    assert up.size == (1600, 1200)


def test_reference_transfer_variations_and_prompt_enhancer():
    src = Image.new("RGBA", (240, 240), (180, 180, 180, 255))
    ImageDraw.Draw(src).rounded_rectangle([50, 50, 190, 190], radius=20, fill=(60, 100, 180, 255))
    ref = Image.new("RGBA", (240, 240), (240, 180, 120, 255))
    ImageDraw.Draw(ref).ellipse([40, 40, 200, 200], fill=(210, 110, 50, 255))

    out = apply_reference_images(src, [(ref, "color", 0.8), (ref, "style", 0.5)])
    assert out.size == src.size
    assert not np.array_equal(np.array(out), np.array(src))

    vars_out = generate_local_variations(src, count=4, strength=0.6, seed=99, reference_image=ref)
    assert len(vars_out) == 4
    assert len({seed for (_lbl, _im, seed) in vars_out}) == 4

    ep = enhance_prompt("perfume bottle on marble", "Studio Product Photo")
    assert "perfume bottle on marble" in ep and "studio lighting" in ep.lower()

    # Honest generative status check (never crashes when no SD server is running)
    ready, backend, msg = get_generative_engine().get_status()
    assert isinstance(ready, bool) and isinstance(msg, str) and len(msg) > 0


def test_model_manager_discovery_compatibility_and_memory():
    mm = get_model_manager()
    rows = mm.get_model_status_list()
    assert len(rows) >= 5
    u2 = next(r for r in rows if r["model_id"] == "u2netp")
    assert u2["installed"] is True  # Bundled u2netp.onnx
    assert u2["compatible"] is True

    # Load and safely unload session
    sess = mm.get_onnx_session("u2netp", use_gpu=False)
    assert sess is not None
    assert mm.is_loaded_in_memory("u2netp")
    mm.unload_all()
    assert not mm.is_loaded_in_memory("u2netp")
    release_memory()

    hw = detect_hardware(force_refresh=True)
    assert hw.recommended_mode in ("fast", "balanced", "high_quality")


def test_project_lifecycle_save_as_versions_and_portable_archive(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("AI_IMAGE_STUDIO_DATA_DIR", str(tmp_path / "AIImageStudio"))
    _app = QApplication.instance() or QApplication([])

    db = DatabaseManager(tmp_path / "lifecycle.db")
    state = AppState(db=db)

    src_dir = tmp_path / "products"
    src_dir.mkdir()
    Image.new("RGB", (200, 200), (120, 160, 220)).save(src_dir / "shoe.jpg")
    state.import_source_folder(str(src_dir))

    # Rename, Snapshot, Mutate, Restore
    state.rename_current_project("Summer Catalog")
    assert state.project.name == "Summer Catalog"
    vid = state.snapshot_project_version("Baseline 1000px")
    assert vid is not None

    state.pipeline.resize_crop.target_width = 1800
    state.commit_pipeline("Change 1800")
    assert state.restore_project_version(vid)
    assert state.pipeline.resize_crop.target_width == 1000

    # Duplicate & Save As
    dup = state.duplicate_current_project()
    assert dup is not None and "Copy" in dup.name
    state.save_project_as("Archive Export Ready")
    assert state.project.name == "Archive Export Ready"

    # Export .aisproj & Import cleanly
    arc_file = tmp_path / "catalog.aisproj"
    state.export_project_file(str(arc_file), include_images=True)
    assert arc_file.exists()

    imported = state.import_project_file(str(arc_file))
    assert imported.id is not None
    assert len(state.images) == 1
    assert Path(state.images[0].path).exists()


def test_job_queue_async_and_cancellation(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    queue = StudioJobQueue()

    done_vals = []
    queue.submit("Quick Task", "Test", lambda prog, _c: (prog(50, "Half"), 42)[1], on_complete=lambda v: done_vals.append(v))

    deadline = time.monotonic() + 5.0
    while not done_vals and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)
    assert done_vals == [42]

    # Cancellation test
    def _long_task(prog, cancel):
        for i in range(50):
            if cancel.is_set():
                return "cancelled"
            prog(i * 2, "Working...")
            time.sleep(0.02)
        return "finished"

    queue.submit("Cancellable Task", "Test", _long_task)
    time.sleep(0.06)
    queue.cancel_active()

    deadline2 = time.monotonic() + 5.0
    while queue.is_busy() and time.monotonic() < deadline2:
        app.processEvents()
        time.sleep(0.02)
    assert queue.list_jobs()[0].status == "cancelled"


def test_all_15_sidebar_pages_resize_and_fullscreen(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("AI_IMAGE_STUDIO_DATA_DIR", str(tmp_path / "AIImageStudio"))
    app = QApplication.instance() or QApplication([])

    db = DatabaseManager(tmp_path / "v2_ui.db")
    state = AppState(db=db)
    win = MainWindow(state=state)

    assert len(NAV_ITEMS) == 15
    for key, _lbl in NAV_ITEMS:
        win.navigate(key)
        assert win.stack.currentWidget() is not None

    # Test legacy route aliases
    for alias in PAGE_ALIASES:
        win.navigate(alias)
        assert win.stack.currentWidget() is not None

    # Test resizing and fullscreen toggle
    win.resize(1200, 760)
    win.toggle_fullscreen()
    win.toggle_fullscreen()

    win.close()
    app.processEvents()

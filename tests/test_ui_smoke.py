"""Headless PySide6 UI smoke test verifying MainWindow, all 9 pages, Undo/Redo, and folder import."""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from app.database.db_manager import DatabaseManager
from app.ui.app_state import AppState
from app.ui.main_window import MainWindow, NAV_ITEMS


def test_main_window_and_all_pages_boot(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("BATCH_IMAGE_STUDIO_DATA_DIR", str(tmp_path / "appdata"))
    app = QApplication.instance() or QApplication([])

    db = DatabaseManager(tmp_path / "ui_test.db")
    state = AppState(db=db)
    win = MainWindow(state=state)

    # Visit every sidebar page
    for key, _label in NAV_ITEMS:
        win.navigate(key)
        assert win.stack.currentWidget() is not None

    # Create sample source images and import
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    im = Image.new("RGB", (300, 300), (240, 240, 240))
    ImageDraw.Draw(im).rectangle([80, 80, 220, 220], fill=(99, 102, 241))
    im.save(src_dir / "sample.jpg")

    items, skipped = state.import_source_folder(str(src_dir))
    assert len(items) == 1
    assert skipped == []

    # Test Undo / Redo via state
    state.pipeline.resize_crop.target_width = 1200
    state.commit_pipeline("Set 1200")
    assert state.undo_manager.can_undo
    assert state.undo()
    assert state.pipeline.resize_crop.target_width == 1000
    assert state.redo()
    assert state.pipeline.resize_crop.target_width == 1200

    win.close()
    app.processEvents()


def test_bg_removal_page_single_folder_async_batch(tmp_path: Path, monkeypatch):
    import time
    import numpy as np
    from PySide6.QtWidgets import QMessageBox
    from app.ui.pages.bg_removal_page import BgRemovalPage

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("BATCH_IMAGE_STUDIO_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)

    app = QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "bg_test.db")
    state = AppState(db=db)
    page = BgRemovalPage(state=state)

    # Create a folder with 3 valid images + 1 corrupted file
    src_dir = tmp_path / "folder_one"
    src_dir.mkdir()
    for i in range(3):
        im = Image.new("RGB", (320, 320), (242, 244, 248))
        ImageDraw.Draw(im).rounded_rectangle([80, 60, 240, 260], radius=24, fill=(30 + i * 60, 110, 210))
        im.save(src_dir / f"prod_{i}.jpg")
    (src_dir / "broken.jpg").write_bytes(b"corrupt")

    # Directly set source folder on Background Removal page (no need to visit Projects page!)
    assert page.load_source_folder(str(src_dir), quiet=True)
    assert len(state.images) == 3
    assert state.project.output_folder != ""
    assert page.folder_bar.img_combo.count() == 3

    finished = []
    orig_finish = page._on_batch_finished

    def _capture(summary):
        finished.append(summary)
        orig_finish(summary)

    page._on_batch_finished = _capture
    page._start_batch()

    # Wait up to 30s for background QThread to finish
    deadline = time.monotonic() + 30.0
    while not finished and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.05)

    assert len(finished) == 1, "Background removal QThread did not finish in time"
    summary = finished[0]
    assert summary.succeeded == 3
    assert summary.failed == 0
    assert len(summary.output_paths) == 3

    for out_p in summary.output_paths:
        p = Path(out_p)
        assert p.exists() and p.suffix.lower() == ".png"
        with Image.open(p) as res:
            assert res.mode == "RGBA"
            alpha = np.array(res)[:, :, 3]
            assert alpha[5, 5] < 40  # Background removed
            assert alpha[160, 160] > 200  # Product preserved

    page.close()
    app.processEvents()

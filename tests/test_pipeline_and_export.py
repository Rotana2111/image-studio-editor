"""Tests for PipelineEngine reordering, scanner corrupted handling, non-destructive exporter, and BatchWorkerThread."""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from app.core.scanner import scan_image_folder
from app.database.db_manager import DatabaseManager
from app.export.batch_runner import BatchWorkerThread
from app.export.exporter import build_output_path, export_completed_as_zip
from app.models.pipeline import PipelineConfig
from app.models.templates import BackgroundTemplate, LogoPlacement, LogoTemplate


def _ensure_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_scanner_skips_corrupted_and_supports_nested(tmp_path: Path):
    src = tmp_path / "src"
    sub = src / "nested"
    sub.mkdir(parents=True)

    Image.new("RGB", (300, 300), (200, 50, 50)).save(src / "good1.jpg")
    Image.new("RGBA", (300, 300), (50, 200, 50, 255)).save(sub / "good2.png")
    (src / "corrupted.jpg").write_bytes(b"not a valid jpeg file!!!")
    (src / "empty.png").write_bytes(b"")

    items_flat, skipped_flat = scan_image_folder(str(src), include_subfolders=False)
    assert len(items_flat) == 1
    assert len(skipped_flat) == 2

    items_rec, skipped_rec = scan_image_folder(str(src), include_subfolders=True)
    assert len(items_rec) == 2
    assert len(skipped_rec) == 2


def test_non_destructive_output_path_never_overwrites_original(tmp_path: Path):
    src_file = tmp_path / "product.png"
    Image.new("RGBA", (100, 100), (10, 20, 30, 255)).save(src_file)

    cfg = PipelineConfig()
    cfg.export.output_folder = str(tmp_path)  # Even if user points output to same folder!
    cfg.export.output_format = "PNG"
    cfg.export.naming_mode = "original"
    cfg.export.prevent_overwrite = True

    out_path = build_output_path(str(src_file), "product.png", cfg.export, index=1)
    assert out_path.resolve() != src_file.resolve()


def test_end_to_end_batch_pipeline_stage_folders_reports_and_zip(tmp_path: Path):
    _ensure_qapp()
    src_dir = tmp_path / "products"
    out_dir = tmp_path / "output"
    src_dir.mkdir()

    for i in range(3):
        im = Image.new("RGB", (320, 320), (245, 245, 245))
        ImageDraw.Draw(im).rounded_rectangle([80, 70, 240, 250], radius=20, fill=(40 + i * 50, 90, 200))
        im.save(src_dir / f"item_{i}.jpg")

    logo_path = tmp_path / "brand.png"
    Image.new("RGBA", (80, 40), (255, 200, 0, 220)).save(logo_path)

    items, _ = scan_image_folder(str(src_dir))
    assert len(items) == 3

    db = DatabaseManager(tmp_path / "studio.db")
    cfg = PipelineConfig()
    cfg.step_order = ["bg_removal", "bg_template", "resize_crop", "logo_overlay"]
    cfg.bg_removal.enabled = True
    cfg.bg_removal.engine = "smart_local"
    cfg.bg_template.enabled = True
    cfg.bg_template.template_data = BackgroundTemplate(name="White", kind="solid", color_hex="#FFFFFF").to_dict()
    cfg.resize_crop.enabled = True
    cfg.resize_crop.resize_enabled = True
    cfg.resize_crop.target_width = 500
    cfg.resize_crop.target_height = 500
    cfg.logo_overlay.enabled = True
    cfg.logo_overlay.placements = [
        LogoPlacement(logo_path=str(logo_path), position="bottom_right", scale_percent=20.0).to_dict()
    ]
    cfg.export.output_folder = str(out_dir)
    cfg.export.output_format = "WEBP"
    cfg.export.naming_mode = "pattern"
    cfg.export.naming_pattern = "{name}_studio_{index:03d}"
    cfg.export.create_stage_folders = True
    cfg.export.generate_report = True

    results = []
    worker = BatchWorkerThread(
        images=items,
        config=cfg,
        db=db,
        project_name="E2E Test",
        operation_type="batch_pipeline",
        source_folder=str(src_dir),
    )
    worker.batch_finished.connect(lambda s: results.append(s))
    worker.run()  # Run synchronously inside test

    assert len(results) == 1
    summary = results[0]
    assert summary.succeeded == 3
    assert summary.failed == 0
    assert (out_dir / "01_bg_removal").exists()
    assert (out_dir / "02_bg_template").exists()
    assert (out_dir / "03_resize_crop").exists()
    assert (out_dir / "04_logo_overlay").exists()
    assert (out_dir / "final").exists()

    # Check report JSON
    assert summary.report_path and Path(summary.report_path).exists()
    report_data = json.loads(Path(summary.report_path).read_text(encoding="utf-8"))
    assert report_data["summary"]["succeeded"] == 3

    # Check final image dimensions
    with Image.open(summary.output_paths[0]) as final_im:
        assert final_im.size == (500, 500)

    # Check ZIP bundling
    zip_path = export_completed_as_zip(summary.output_paths, str(tmp_path / "bundle.zip"))
    with zipfile.ZipFile(zip_path) as zf:
        assert len(zf.namelist()) == 3


def test_sample_assets_full_pipeline(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BATCH_IMAGE_STUDIO_DATA_DIR", str(tmp_path / "appdata"))
    from app.config import get_assets_dir
    from app.core.scanner import load_image_safe, scan_image_folder, scan_logo_folder
    from app.models.pipeline import PipelineConfig
    from app.models.templates import BackgroundTemplate, LogoPlacement
    from app.processing.pipeline_engine import PipelineEngine

    samples = get_assets_dir() / "samples"
    products, skipped = scan_image_folder(str(samples / "products"))
    assert len(products) == 6
    assert skipped == []

    logos = scan_logo_folder(str(samples / "logos"))
    assert len(logos) == 3

    bg_file = samples / "backgrounds" / "marble_studio_sweep.jpg"
    assert bg_file.exists()

    cfg = PipelineConfig()
    cfg.step_order = ["bg_removal", "bg_template", "resize_crop", "logo_overlay"]
    cfg.bg_removal.enabled = True
    cfg.bg_removal.engine = "smart_local"
    cfg.bg_template.enabled = True
    cfg.bg_template.template_data = BackgroundTemplate(
        name="Marble", kind="image", image_path=str(bg_file)
    ).to_dict()
    cfg.resize_crop.enabled = True
    cfg.resize_crop.target_width = 1000
    cfg.resize_crop.target_height = 1000
    cfg.logo_overlay.enabled = True
    cfg.logo_overlay.placements = [
        LogoPlacement(logo_path=str(logos[0]), position="bottom_right", scale_percent=18.0).to_dict(),
        LogoPlacement(logo_path=str(logos[-1]), position="top_left", scale_percent=20.0).to_dict(),
    ]

    engine = PipelineEngine()
    res = engine.process_image(load_image_safe(products[0].path), cfg, capture_stages=True)
    assert res.final_image.size == (1000, 1000)
    assert set(res.stage_images.keys()) == {"bg_removal", "bg_template", "resize_crop", "logo_overlay"}

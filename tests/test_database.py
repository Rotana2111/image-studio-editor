"""Tests for SQLite DatabaseManager and UndoManager."""

from __future__ import annotations

from pathlib import Path

from app.core.undo_manager import UndoManager
from app.database.db_manager import DatabaseManager
from app.models.history import BatchCheckpoint, ExportRecord
from app.models.project import ImageItem, ImageStatus, Project
from app.models.templates import BackgroundTemplate, LogoAsset, LogoPlacement, LogoTemplate


def test_project_and_images_crud(tmp_path: Path):
    db = DatabaseManager(tmp_path / "test.db")
    p = db.create_project(Project(name="Catalog Q4", source_folder="C:/src", output_folder="C:/out"))
    assert p.id is not None

    imgs = [
        ImageItem(path="C:/src/a.jpg", filename="a.jpg", width=800, height=800, file_size=1234, format="JPEG"),
        ImageItem(path="C:/src/b.png", filename="b.png", width=1000, height=1000, file_size=2345, format="PNG"),
    ]
    db.replace_project_images(p.id, imgs)
    loaded = db.get_project_images(p.id)
    assert len(loaded) == 2

    db.update_image_status(p.id, "C:/src/a.jpg", ImageStatus.COMPLETED, "C:/out/a.png")
    loaded2 = db.get_project_images(p.id)
    assert loaded2[0].status == ImageStatus.COMPLETED
    assert loaded2[0].output_path == "C:/out/a.png"

    db.clear_project_images(p.id)
    assert db.get_project_images(p.id) == []

    db.delete_project(p.id)
    assert db.get_project(p.id) is None


def test_templates_logos_history_and_checkpoints(tmp_path: Path):
    db = DatabaseManager(tmp_path / "test2.db")
    # Default starter templates are seeded automatically
    assert len(db.list_background_templates()) >= 6

    tpl = db.save_background_template(BackgroundTemplate(name="My Marble", kind="solid", color_hex="#EEEEEE"))
    assert tpl.id is not None
    assert db.get_background_template(tpl.id).name == "My Marble"

    logo = db.add_logo_asset(LogoAsset(name="Brand", file_path="C:/logos/b.png", file_type="png", width=200, height=80))
    assert logo.id is not None

    lt = db.save_logo_template(
        LogoTemplate(
            name="Dual Badge",
            placements=[LogoPlacement(logo_path="C:/logos/b.png", position="top_left", scale_percent=15.0)],
        )
    )
    assert lt.id is not None
    fetched = db.get_logo_template(lt.id)
    assert len(fetched.placements) == 1

    rec = db.add_export_record(
        ExportRecord(project_name="Demo", operation_type="batch_pipeline", total_images=10, succeeded=9, failed=1)
    )
    assert rec.id is not None
    assert len(db.list_export_history()) == 1

    cp = BatchCheckpoint(
        job_id="job-123",
        project_id=None,
        project_name="Demo",
        operation_type="batch_pipeline",
        source_folder="C:/src",
        output_folder="C:/out",
        pipeline_json="{}",
        total_images=10,
        processed_paths=["a.jpg", "b.jpg"],
    )
    db.save_checkpoint(cp)
    assert len(db.list_incomplete_checkpoints()) == 1
    assert db.get_checkpoint("job-123").processed_paths == ["a.jpg", "b.jpg"]

    db.set_setting("last_source_folder", "D:/Photos")
    assert db.get_setting("last_source_folder") == "D:/Photos"


def test_undo_redo_manager():
    um = UndoManager()
    um.reset({"quality": 90}, "Init")
    assert not um.can_undo
    um.push({"quality": 85}, "Set 85")
    um.push({"quality": 70}, "Set 70")
    assert um.can_undo
    assert um.undo() == {"quality": 85}
    assert um.undo() == {"quality": 90}
    assert not um.can_undo
    assert um.can_redo
    assert um.redo() == {"quality": 85}

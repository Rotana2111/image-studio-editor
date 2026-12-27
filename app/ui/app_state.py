"""Shared application state controller synchronizing all Studio pages, Undo/Redo, and SQLite."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from app.config import PERFORMANCE_MODES
from app.core.hardware import detect_hardware
from app.core.job_queue import StudioJobQueue
from app.core.project_io import export_project_archive, import_project_archive
from app.core.scanner import scan_image_folder
from app.core.undo_manager import UndoManager
from app.database.db_manager import DatabaseManager
from app.models.pipeline import PipelineConfig
from app.models.project import ImageItem, ImageStatus, Project
from app.models.templates import BackgroundTemplate, LogoAsset, LogoTemplate

logger = logging.getLogger(__name__)


class AppState(QObject):
    """Central reactive state holder shared across all UI pages."""

    project_changed = Signal()
    images_changed = Signal()
    pipeline_changed = Signal()
    templates_changed = Signal()
    logos_changed = Signal()
    history_changed = Signal()
    undo_state_changed = Signal()
    current_preview_image_changed = Signal(object)  # ImageItem or None
    navigate_requested = Signal(str)  # page key
    editor_image_sent = Signal(object, str)  # PIL.Image, label
    performance_mode_changed = Signal(str)  # fast, balanced, high_quality

    def __init__(self, db: Optional[DatabaseManager] = None, parent=None) -> None:
        super().__init__(parent)
        self.db = db or DatabaseManager()
        self.project: Project = Project(name="Untitled Studio Project")
        self.images: List[ImageItem] = []
        self.pipeline: PipelineConfig = PipelineConfig()
        self.current_image: Optional[ImageItem] = None
        self.job_queue = StudioJobQueue(parent=self)
        self.undo_manager = UndoManager(max_depth=60)
        self.undo_manager.add_listener(lambda: self.undo_state_changed.emit())

        hw = detect_hardware()
        saved_mode = self.db.get_setting("performance_mode", "")
        self.performance_mode: str = saved_mode if saved_mode in PERFORMANCE_MODES else hw.recommended_mode

        # Autosave timer (60 seconds)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(60_000)
        self._autosave_timer.timeout.connect(self._autosave_tick)
        self._autosave_timer.start()

        # Restore most recent project or create a default one
        projects = self.db.list_projects(limit=1)
        if projects:
            self.load_project(projects[0].id)
        else:
            last_src = self.db.get_setting("last_source_folder", "")
            last_out = self.db.get_setting("last_output_folder", "")
            self.project.source_folder = last_src
            self.project.output_folder = last_out
            self.pipeline.export.output_folder = last_out
            self.project.pipeline_json = self.pipeline.to_json()
            self.project = self.db.create_project(self.project)
            self.undo_manager.reset(self.pipeline.to_dict(), "Initial State")

    # ------------------------------------------------------------------
    # Project lifecycle
    # ------------------------------------------------------------------
    def create_new_project(
        self,
        name: str,
        description: str = "",
        source_folder: str = "",
        output_folder: str = "",
        include_subfolders: bool = False,
    ) -> Project:
        self.pipeline = PipelineConfig()
        self.pipeline.export.output_folder = output_folder
        proj = Project(
            name=name.strip() or "Untitled Project",
            description=description.strip(),
            source_folder=source_folder,
            output_folder=output_folder,
            include_subfolders=include_subfolders,
            pipeline_json=self.pipeline.to_json(),
        )
        self.project = self.db.create_project(proj)
        self.images = []
        self.current_image = None
        self.undo_manager.reset(self.pipeline.to_dict(), "New Project")
        if source_folder and Path(source_folder).exists():
            self.import_source_folder(source_folder, include_subfolders)
        else:
            self.project_changed.emit()
            self.images_changed.emit()
            self.pipeline_changed.emit()
        if output_folder:
            self.db.set_setting("last_output_folder", output_folder)
        return self.project

    def load_project(self, project_id: int) -> bool:
        proj = self.db.get_project(project_id)
        if not proj:
            return False
        self.project = proj
        self.pipeline = PipelineConfig.from_json(proj.pipeline_json)
        if proj.output_folder and not self.pipeline.export.output_folder:
            self.pipeline.export.output_folder = proj.output_folder
        self.images = self.db.get_project_images(proj.id)
        # Filter out paths that no longer exist on disk
        self.images = [im for im in self.images if Path(im.path).exists()]
        self.current_image = self.images[0] if self.images else None
        self.undo_manager.reset(self.pipeline.to_dict(), f"Opened {proj.name}")
        self.project_changed.emit()
        self.images_changed.emit()
        self.pipeline_changed.emit()
        self.current_preview_image_changed.emit(self.current_image)
        return True

    def save_current_project(self) -> None:
        self.project.pipeline_json = self.pipeline.to_json()
        if self.pipeline.export.output_folder:
            self.project.output_folder = self.pipeline.export.output_folder
        self.project.total_images = len(self.images)
        self.project.completed_images = sum(1 for i in self.images if i.status == ImageStatus.COMPLETED)
        self.project.failed_images = sum(1 for i in self.images if i.status == ImageStatus.FAILED)
        self.project = self.db.update_project(self.project)
        if self.project.id is not None:
            self.db.replace_project_images(self.project.id, self.images)
        if self.project.source_folder:
            self.db.set_setting("last_source_folder", self.project.source_folder)
        if self.project.output_folder:
            self.db.set_setting("last_output_folder", self.project.output_folder)
        self.project_changed.emit()

    def clear_current_project(self) -> None:
        self.images = []
        self.current_image = None
        self.project.source_folder = ""
        self.project.total_images = 0
        self.project.completed_images = 0
        self.project.failed_images = 0
        self.pipeline = PipelineConfig()
        self.pipeline.export.output_folder = self.project.output_folder
        self.project.pipeline_json = self.pipeline.to_json()
        if self.project.id is not None:
            self.db.clear_project_images(self.project.id)
            self.db.update_project(self.project)
        self.undo_manager.reset(self.pipeline.to_dict(), "Cleared Project")
        self.project_changed.emit()
        self.images_changed.emit()
        self.pipeline_changed.emit()
        self.current_preview_image_changed.emit(None)

    def delete_project(self, project_id: int) -> None:
        was_active = self.project.id == project_id
        self.db.delete_project(project_id)
        if was_active:
            remaining = self.db.list_projects(limit=1)
            if remaining:
                self.load_project(remaining[0].id)
            else:
                self.create_new_project("Untitled Studio Project")
        else:
            self.project_changed.emit()

    def import_source_folder(self, folder_path: str, include_subfolders: bool = False):
        items, skipped = scan_image_folder(folder_path, include_subfolders=include_subfolders)
        self.project.source_folder = folder_path
        self.project.include_subfolders = include_subfolders
        self.images = items
        self.current_image = items[0] if items else None
        self.db.set_setting("last_source_folder", folder_path)
        # Auto-suggest a safe sibling output folder if none set
        if not self.project.output_folder:
            suggested_out = str(Path(folder_path).parent / f"{Path(folder_path).name}_output")
            self.project.output_folder = suggested_out
            self.pipeline.export.output_folder = suggested_out
            self.db.set_setting("last_output_folder", suggested_out)
        self.save_current_project()
        self.images_changed.emit()
        self.current_preview_image_changed.emit(self.current_image)
        return items, skipped

    def set_output_folder(self, folder_path: str) -> None:
        self.project.output_folder = folder_path
        self.pipeline.export.output_folder = folder_path
        self.db.set_setting("last_output_folder", folder_path)
        self.save_current_project()
        self.pipeline_changed.emit()

    def set_current_preview_image(self, item: Optional[ImageItem]) -> None:
        self.current_image = item
        self.current_preview_image_changed.emit(item)

    def get_target_images(self, selected_only: bool = True) -> List[ImageItem]:
        if selected_only:
            sel = [i for i in self.images if i.selected]
            return sel if sel else list(self.images)
        return list(self.images)

    def mark_image_status(self, path: str, status: ImageStatus, output_path: str = "", error: str = "") -> None:
        for img in self.images:
            if img.path == path:
                img.status = status
                img.output_path = output_path
                img.error_message = error
                break

    # ------------------------------------------------------------------
    # Pipeline mutations with Undo / Redo
    # ------------------------------------------------------------------
    def commit_pipeline(self, label: str = "Update Settings") -> None:
        self.undo_manager.push(self.pipeline.to_dict(), label)
        self.project.pipeline_json = self.pipeline.to_json()
        self.db.update_project(self.project)
        self.pipeline_changed.emit()

    def undo(self) -> bool:
        prev = self.undo_manager.undo()
        if prev is None:
            return False
        self.pipeline = PipelineConfig.from_dict(prev)
        self.project.pipeline_json = self.pipeline.to_json()
        self.db.update_project(self.project)
        self.pipeline_changed.emit()
        return True

    def redo(self) -> bool:
        nxt = self.undo_manager.redo()
        if nxt is None:
            return False
        self.pipeline = PipelineConfig.from_dict(nxt)
        self.project.pipeline_json = self.pipeline.to_json()
        self.db.update_project(self.project)
        self.pipeline_changed.emit()
        return True

    # ------------------------------------------------------------------
    # Template & Logo Helpers
    # ------------------------------------------------------------------
    def list_background_templates(self) -> List[BackgroundTemplate]:
        return self.db.list_background_templates()

    def list_logo_assets(self) -> List[LogoAsset]:
        return self.db.list_logo_assets()

    def list_logo_templates(self) -> List[LogoTemplate]:
        return self.db.list_logo_templates()

    # ------------------------------------------------------------------
    # Extended Project Lifecycle, Performance Mode & Cross-Tool Handoff
    # ------------------------------------------------------------------
    def _autosave_tick(self) -> None:
        try:
            if self.project.id is not None:
                self.project.pipeline_json = self.pipeline.to_json()
                self.db.update_project(self.project)
        except Exception:
            pass

    def set_performance_mode(self, mode: str) -> None:
        if mode not in PERFORMANCE_MODES:
            return
        self.performance_mode = mode
        self.db.set_setting("performance_mode", mode)
        self.performance_mode_changed.emit(mode)

    def send_image_to_editor(self, pil_image, label: str = "Imported Edit") -> None:
        self.editor_image_sent.emit(pil_image, label)
        self.navigate_requested.emit("ai_editor")

    def save_project_as(self, new_name: str) -> Project:
        self.save_current_project()
        if self.project.id is not None:
            dup = self.db.duplicate_project(self.project.id, new_name=new_name)
            if dup and dup.id is not None:
                self.load_project(dup.id)
                return self.project
        return self.create_new_project(new_name, source_folder=self.project.source_folder, output_folder=self.project.output_folder)

    def rename_current_project(self, new_name: str) -> None:
        if self.project.id is not None and new_name.strip():
            updated = self.db.rename_project(self.project.id, new_name.strip())
            if updated:
                self.project = updated
                self.project_changed.emit()

    def duplicate_current_project(self) -> Optional[Project]:
        if self.project.id is None:
            return None
        self.save_current_project()
        dup = self.db.duplicate_project(self.project.id)
        if dup and dup.id is not None:
            self.load_project(dup.id)
        return dup

    def snapshot_project_version(self, label: str = "Manual Snapshot") -> Optional[int]:
        if self.project.id is None:
            return None
        self.save_current_project()
        return self.db.save_project_version(self.project.id, label, self.pipeline.to_json())

    def restore_project_version(self, version_id: int) -> bool:
        ver = self.db.get_project_version(version_id)
        if not ver:
            return False
        self.pipeline = PipelineConfig.from_json(str(ver["pipeline_json"]))
        self.commit_pipeline(f"Restore Version: {ver['label']}")
        return True

    def export_project_file(self, dest_path: str, include_images: bool = True) -> Path:
        self.save_current_project()
        return export_project_archive(self.project, self.images, dest_path, include_images=include_images)

    def import_project_file(self, archive_path: str) -> Project:
        proj, imgs = import_project_archive(archive_path)
        proj = self.db.create_project(proj)
        if proj.id is not None and imgs:
            self.db.replace_project_images(proj.id, imgs)
        self.load_project(proj.id)
        return proj

"""Thread-safe SQLite database manager for projects, templates, history, and settings."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from app.config import get_db_path
from app.models.history import BatchCheckpoint, ExportRecord
from app.models.project import ImageItem, ImageStatus, Project
from app.models.templates import BackgroundTemplate, LogoAsset, LogoPlacement, LogoTemplate


class DatabaseManager:
    """Manages all persistent SQLite state for Batch Image Studio."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else get_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()
        self._seed_default_templates()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    source_folder TEXT DEFAULT '',
                    output_folder TEXT DEFAULT '',
                    include_subfolders INTEGER DEFAULT 0,
                    pipeline_json TEXT DEFAULT '{}',
                    total_images INTEGER DEFAULT 0,
                    completed_images INTEGER DEFAULT 0,
                    failed_images INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS project_images (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    path TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    relative_path TEXT DEFAULT '',
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    file_size INTEGER DEFAULT 0,
                    format TEXT DEFAULT '',
                    status TEXT DEFAULT 'pending',
                    error_message TEXT DEFAULT '',
                    output_path TEXT DEFAULT '',
                    selected INTEGER DEFAULT 1,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
                    UNIQUE(project_id, path)
                );

                CREATE INDEX IF NOT EXISTS idx_project_images_pid
                    ON project_images(project_id);

                CREATE TABLE IF NOT EXISTS background_templates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'solid',
                    image_path TEXT DEFAULT '',
                    color_hex TEXT DEFAULT '#FFFFFF',
                    gradient_end_hex TEXT DEFAULT '#E2E8F0',
                    gradient_angle REAL DEFAULT 135.0,
                    fit_mode TEXT DEFAULT 'cover',
                    blur_radius REAL DEFAULT 0.0,
                    brightness REAL DEFAULT 1.0,
                    opacity REAL DEFAULT 1.0,
                    category TEXT DEFAULT 'General',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS logo_assets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    file_path TEXT NOT NULL UNIQUE,
                    file_type TEXT DEFAULT 'png',
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS logo_templates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    placements_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS export_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER,
                    project_name TEXT DEFAULT '',
                    operation_type TEXT DEFAULT 'batch_pipeline',
                    source_folder TEXT DEFAULT '',
                    output_folder TEXT DEFAULT '',
                    output_format TEXT DEFAULT 'PNG',
                    total_images INTEGER DEFAULT 0,
                    succeeded INTEGER DEFAULT 0,
                    failed INTEGER DEFAULT 0,
                    skipped INTEGER DEFAULT 0,
                    duration_seconds REAL DEFAULT 0.0,
                    report_path TEXT DEFAULT '',
                    status TEXT DEFAULT 'completed',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS checkpoints (
                    job_id TEXT PRIMARY KEY,
                    project_id INTEGER,
                    project_name TEXT DEFAULT '',
                    operation_type TEXT DEFAULT 'batch_pipeline',
                    source_folder TEXT DEFAULT '',
                    output_folder TEXT DEFAULT '',
                    pipeline_json TEXT DEFAULT '{}',
                    total_images INTEGER DEFAULT 0,
                    processed_json TEXT DEFAULT '[]',
                    failed_json TEXT DEFAULT '{}',
                    output_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS project_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    label TEXT NOT NULL,
                    pipeline_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS generation_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    prompt TEXT DEFAULT '',
                    model_name TEXT DEFAULT '',
                    seed INTEGER DEFAULT 0,
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    source_path TEXT DEFAULT '',
                    output_path TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def _seed_default_templates(self) -> None:
        """Seed built-in starter solid/gradient background templates on first run."""
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM background_templates").fetchone()[0]
            if count > 0:
                return
            now = datetime.now().isoformat(timespec="seconds")
            defaults = [
                ("Pure Studio White", "solid", "", "#FFFFFF", "#FFFFFF", 0.0, "Studio"),
                ("Soft E-Commerce Gray", "solid", "", "#F4F6F9", "#F4F6F9", 0.0, "Studio"),
                ("Warm Cream Minimal", "solid", "", "#FAF5EE", "#FAF5EE", 0.0, "Lifestyle"),
                ("Matte Charcoal Dark", "solid", "", "#181B22", "#181B22", 0.0, "Luxury"),
                ("Studio Spotlight Gradient", "gradient", "", "#FFFFFF", "#DFE7F2", 135.0, "Studio"),
                ("Rose Champagne Gradient", "gradient", "", "#FDE8E8", "#F7D4BC", 120.0, "Beauty"),
                ("Midnight Obsidian Gradient", "gradient", "", "#232A3B", "#0E1118", 145.0, "Luxury"),
                ("Mint Fresh Pastel", "gradient", "", "#E6FAF5", "#CBECE6", 135.0, "Lifestyle"),
            ]
            conn.executemany(
                """
                INSERT INTO background_templates
                (name, kind, image_path, color_hex, gradient_end_hex, gradient_angle, category, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [(n, k, img, c1, c2, ang, cat, now) for (n, k, img, c1, c2, ang, cat) in defaults],
            )

    # ------------------------------------------------------------------
    # App Settings (last folders, hardware prefs, etc.)
    # ------------------------------------------------------------------
    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO app_settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
            return row["value"] if row else default

    def get_all_settings(self) -> Dict[str, str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------
    def create_project(self, project: Project) -> Project:
        now = datetime.now().isoformat(timespec="seconds")
        project.created_at = now
        project.updated_at = now
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO projects
                (name, description, source_folder, output_folder, include_subfolders,
                 pipeline_json, total_images, completed_images, failed_images, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project.name,
                    project.description,
                    project.source_folder,
                    project.output_folder,
                    int(project.include_subfolders),
                    project.pipeline_json,
                    project.total_images,
                    project.completed_images,
                    project.failed_images,
                    project.created_at,
                    project.updated_at,
                ),
            )
            project.id = cur.lastrowid
        return project

    def update_project(self, project: Project) -> Project:
        if project.id is None:
            return self.create_project(project)
        project.updated_at = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE projects SET
                    name=?, description=?, source_folder=?, output_folder=?,
                    include_subfolders=?, pipeline_json=?, total_images=?,
                    completed_images=?, failed_images=?, updated_at=?
                WHERE id=?
                """,
                (
                    project.name,
                    project.description,
                    project.source_folder,
                    project.output_folder,
                    int(project.include_subfolders),
                    project.pipeline_json,
                    project.total_images,
                    project.completed_images,
                    project.failed_images,
                    project.updated_at,
                    project.id,
                ),
            )
        return project

    def get_project(self, project_id: int) -> Optional[Project]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            return self._row_to_project(row) if row else None

    def list_projects(self, limit: int = 100) -> List[Project]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_project(r) for r in rows]

    def delete_project(self, project_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM projects WHERE id=?", (project_id,))

    def rename_project(self, project_id: int, new_name: str) -> Optional[Project]:
        proj = self.get_project(project_id)
        if not proj:
            return None
        proj.name = new_name.strip() or proj.name
        return self.update_project(proj)

    def duplicate_project(self, project_id: int, new_name: str = "") -> Optional[Project]:
        src = self.get_project(project_id)
        if not src:
            return None
        imgs = self.get_project_images(project_id)
        dup = Project(
            name=new_name.strip() or f"{src.name} (Copy)",
            description=src.description,
            source_folder=src.source_folder,
            output_folder=src.output_folder,
            include_subfolders=src.include_subfolders,
            pipeline_json=src.pipeline_json,
            total_images=src.total_images,
            completed_images=0,
            failed_images=0,
        )
        dup = self.create_project(dup)
        if dup.id is not None and imgs:
            for im in imgs:
                im.status = ImageStatus.PENDING
                im.output_path = ""
                im.error_message = ""
            self.replace_project_images(dup.id, imgs)
        return dup

    # ------------------------------------------------------------------
    # Project Version Snapshots & Generation History
    # ------------------------------------------------------------------
    def save_project_version(self, project_id: int, label: str, pipeline_json: str) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO project_versions (project_id, label, pipeline_json, created_at) VALUES (?, ?, ?, ?)",
                (project_id, label, pipeline_json, now),
            )
            return int(cur.lastrowid)

    def list_project_versions(self, project_id: int, limit: int = 30) -> List[Dict[str, object]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, project_id, label, pipeline_json, created_at FROM project_versions "
                "WHERE project_id=? ORDER BY id DESC LIMIT ?",
                (project_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_project_version(self, version_id: int) -> Optional[Dict[str, object]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id, project_id, label, pipeline_json, created_at FROM project_versions WHERE id=?",
                (version_id,),
            ).fetchone()
            return dict(row) if row else None

    def add_generation_record(
        self,
        kind: str,
        output_path: str,
        prompt: str = "",
        model_name: str = "",
        seed: int = 0,
        width: int = 0,
        height: int = 0,
        source_path: str = "",
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO generation_history
                (kind, prompt, model_name, seed, width, height, source_path, output_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (kind, prompt, model_name, seed, width, height, source_path, output_path, now),
            )
            return int(cur.lastrowid)

    def list_generation_history(self, limit: int = 200) -> List[Dict[str, object]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM generation_history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_generation_record(self, record_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM generation_history WHERE id=?", (record_id,))

    def _row_to_project(self, row: sqlite3.Row) -> Project:
        return Project(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            source_folder=row["source_folder"],
            output_folder=row["output_folder"],
            include_subfolders=bool(row["include_subfolders"]),
            pipeline_json=row["pipeline_json"],
            total_images=row["total_images"],
            completed_images=row["completed_images"],
            failed_images=row["failed_images"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    # ------------------------------------------------------------------
    # Project Images
    # ------------------------------------------------------------------
    def replace_project_images(self, project_id: int, images: List[ImageItem]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM project_images WHERE project_id=?", (project_id,))
            conn.executemany(
                """
                INSERT OR REPLACE INTO project_images
                (project_id, path, filename, relative_path, width, height, file_size,
                 format, status, error_message, output_path, selected)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        project_id,
                        img.path,
                        img.filename,
                        img.relative_path,
                        img.width,
                        img.height,
                        img.file_size,
                        img.format,
                        img.status.value,
                        img.error_message,
                        img.output_path,
                        int(img.selected),
                    )
                    for img in images
                ],
            )
            completed = sum(1 for i in images if i.status == ImageStatus.COMPLETED)
            failed = sum(1 for i in images if i.status == ImageStatus.FAILED)
            conn.execute(
                "UPDATE projects SET total_images=?, completed_images=?, failed_images=?, updated_at=? WHERE id=?",
                (len(images), completed, failed, datetime.now().isoformat(timespec="seconds"), project_id),
            )

    def get_project_images(self, project_id: int) -> List[ImageItem]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM project_images WHERE project_id=? ORDER BY id ASC", (project_id,)
            ).fetchall()
            return [
                ImageItem(
                    path=r["path"],
                    filename=r["filename"],
                    relative_path=r["relative_path"],
                    width=r["width"],
                    height=r["height"],
                    file_size=r["file_size"],
                    format=r["format"],
                    status=ImageStatus(r["status"]),
                    error_message=r["error_message"],
                    output_path=r["output_path"],
                    selected=bool(r["selected"]),
                )
                for r in rows
            ]

    def update_image_status(
        self,
        project_id: int,
        image_path: str,
        status: ImageStatus,
        output_path: str = "",
        error_message: str = "",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE project_images
                SET status=?, output_path=?, error_message=?
                WHERE project_id=? AND path=?
                """,
                (status.value, output_path, error_message, project_id, image_path),
            )

    def clear_project_images(self, project_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM project_images WHERE project_id=?", (project_id,))
            conn.execute(
                "UPDATE projects SET source_folder='', total_images=0, completed_images=0, failed_images=0, updated_at=? WHERE id=?",
                (datetime.now().isoformat(timespec="seconds"), project_id),
            )

    # ------------------------------------------------------------------
    # Background Templates
    # ------------------------------------------------------------------
    def save_background_template(self, tpl: BackgroundTemplate) -> BackgroundTemplate:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            if tpl.id is None:
                tpl.created_at = now
                cur = conn.execute(
                    """
                    INSERT INTO background_templates
                    (name, kind, image_path, color_hex, gradient_end_hex, gradient_angle,
                     fit_mode, blur_radius, brightness, opacity, category, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tpl.name,
                        tpl.kind,
                        tpl.image_path,
                        tpl.color_hex,
                        tpl.gradient_end_hex,
                        tpl.gradient_angle,
                        tpl.fit_mode,
                        tpl.blur_radius,
                        tpl.brightness,
                        tpl.opacity,
                        tpl.category,
                        tpl.created_at,
                    ),
                )
                tpl.id = cur.lastrowid
            else:
                conn.execute(
                    """
                    UPDATE background_templates SET
                        name=?, kind=?, image_path=?, color_hex=?, gradient_end_hex=?,
                        gradient_angle=?, fit_mode=?, blur_radius=?, brightness=?,
                        opacity=?, category=?
                    WHERE id=?
                    """,
                    (
                        tpl.name,
                        tpl.kind,
                        tpl.image_path,
                        tpl.color_hex,
                        tpl.gradient_end_hex,
                        tpl.gradient_angle,
                        tpl.fit_mode,
                        tpl.blur_radius,
                        tpl.brightness,
                        tpl.opacity,
                        tpl.category,
                        tpl.id,
                    ),
                )
        return tpl

    def list_background_templates(self) -> List[BackgroundTemplate]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM background_templates ORDER BY id DESC"
            ).fetchall()
            return [
                BackgroundTemplate(
                    id=r["id"],
                    name=r["name"],
                    kind=r["kind"],
                    image_path=r["image_path"],
                    color_hex=r["color_hex"],
                    gradient_end_hex=r["gradient_end_hex"],
                    gradient_angle=r["gradient_angle"],
                    fit_mode=r["fit_mode"],
                    blur_radius=r["blur_radius"],
                    brightness=r["brightness"],
                    opacity=r["opacity"],
                    category=r["category"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def get_background_template(self, template_id: int) -> Optional[BackgroundTemplate]:
        with self._lock, self._connect() as conn:
            r = conn.execute(
                "SELECT * FROM background_templates WHERE id=?", (template_id,)
            ).fetchone()
            if not r:
                return None
            return BackgroundTemplate(
                id=r["id"],
                name=r["name"],
                kind=r["kind"],
                image_path=r["image_path"],
                color_hex=r["color_hex"],
                gradient_end_hex=r["gradient_end_hex"],
                gradient_angle=r["gradient_angle"],
                fit_mode=r["fit_mode"],
                blur_radius=r["blur_radius"],
                brightness=r["brightness"],
                opacity=r["opacity"],
                category=r["category"],
                created_at=r["created_at"],
            )

    def delete_background_template(self, template_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM background_templates WHERE id=?", (template_id,))

    # ------------------------------------------------------------------
    # Logo Library & Logo Templates
    # ------------------------------------------------------------------
    def add_logo_asset(self, logo: LogoAsset) -> LogoAsset:
        now = datetime.now().isoformat(timespec="seconds")
        logo.created_at = now
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM logo_assets WHERE file_path=?", (logo.file_path,)
            ).fetchone()
            if existing:
                logo.id = existing["id"]
                conn.execute(
                    "UPDATE logo_assets SET name=?, file_type=?, width=?, height=? WHERE id=?",
                    (logo.name, logo.file_type, logo.width, logo.height, logo.id),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO logo_assets (name, file_path, file_type, width, height, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (logo.name, logo.file_path, logo.file_type, logo.width, logo.height, logo.created_at),
                )
                logo.id = cur.lastrowid
        return logo

    def list_logo_assets(self) -> List[LogoAsset]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM logo_assets ORDER BY id DESC").fetchall()
            return [
                LogoAsset(
                    id=r["id"],
                    name=r["name"],
                    file_path=r["file_path"],
                    file_type=r["file_type"],
                    width=r["width"],
                    height=r["height"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def delete_logo_asset(self, logo_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM logo_assets WHERE id=?", (logo_id,))

    def save_logo_template(self, template: LogoTemplate) -> LogoTemplate:
        now = datetime.now().isoformat(timespec="seconds")
        placements_json = json.dumps([p.to_dict() for p in template.placements])
        with self._lock, self._connect() as conn:
            if template.id is None:
                template.created_at = now
                cur = conn.execute(
                    "INSERT INTO logo_templates (name, placements_json, created_at) VALUES (?, ?, ?)",
                    (template.name, placements_json, template.created_at),
                )
                template.id = cur.lastrowid
            else:
                conn.execute(
                    "UPDATE logo_templates SET name=?, placements_json=? WHERE id=?",
                    (template.name, placements_json, template.id),
                )
        return template

    def list_logo_templates(self) -> List[LogoTemplate]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM logo_templates ORDER BY id DESC").fetchall()
            result = []
            for r in rows:
                raw = json.loads(r["placements_json"]) if r["placements_json"] else []
                result.append(
                    LogoTemplate(
                        id=r["id"],
                        name=r["name"],
                        placements=[LogoPlacement.from_dict(p) for p in raw],
                        created_at=r["created_at"],
                    )
                )
            return result

    def get_logo_template(self, template_id: int) -> Optional[LogoTemplate]:
        with self._lock, self._connect() as conn:
            r = conn.execute("SELECT * FROM logo_templates WHERE id=?", (template_id,)).fetchone()
            if not r:
                return None
            raw = json.loads(r["placements_json"]) if r["placements_json"] else []
            return LogoTemplate(
                id=r["id"],
                name=r["name"],
                placements=[LogoPlacement.from_dict(p) for p in raw],
                created_at=r["created_at"],
            )

    def delete_logo_template(self, template_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM logo_templates WHERE id=?", (template_id,))

    # ------------------------------------------------------------------
    # Export History
    # ------------------------------------------------------------------
    def add_export_record(self, rec: ExportRecord) -> ExportRecord:
        rec.created_at = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO export_history
                (project_id, project_name, operation_type, source_folder, output_folder,
                 output_format, total_images, succeeded, failed, skipped, duration_seconds,
                 report_path, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.project_id,
                    rec.project_name,
                    rec.operation_type,
                    rec.source_folder,
                    rec.output_folder,
                    rec.output_format,
                    rec.total_images,
                    rec.succeeded,
                    rec.failed,
                    rec.skipped,
                    rec.duration_seconds,
                    rec.report_path,
                    rec.status,
                    rec.created_at,
                ),
            )
            rec.id = cur.lastrowid
        return rec

    def list_export_history(self, limit: int = 200) -> List[ExportRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM export_history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                ExportRecord(
                    id=r["id"],
                    project_id=r["project_id"],
                    project_name=r["project_name"],
                    operation_type=r["operation_type"],
                    source_folder=r["source_folder"],
                    output_folder=r["output_folder"],
                    output_format=r["output_format"],
                    total_images=r["total_images"],
                    succeeded=r["succeeded"],
                    failed=r["failed"],
                    skipped=r["skipped"],
                    duration_seconds=r["duration_seconds"],
                    report_path=r["report_path"],
                    status=r["status"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def delete_export_record(self, record_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM export_history WHERE id=?", (record_id,))

    def get_dashboard_stats(self) -> Dict[str, int]:
        with self._lock, self._connect() as conn:
            proj_count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            hist = conn.execute(
                "SELECT COALESCE(SUM(succeeded), 0) AS s, COALESCE(SUM(failed), 0) AS f FROM export_history"
            ).fetchone()
            return {
                "projects": proj_count,
                "lifetime_processed": hist["s"],
                "lifetime_failed": hist["f"],
            }

    # ------------------------------------------------------------------
    # Checkpoints for Resume
    # ------------------------------------------------------------------
    def save_checkpoint(self, cp: BatchCheckpoint) -> None:
        cp.updated_at = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO checkpoints
                (job_id, project_id, project_name, operation_type, source_folder, output_folder,
                 pipeline_json, total_images, processed_json, failed_json, output_json,
                 created_at, updated_at, completed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    processed_json=excluded.processed_json,
                    failed_json=excluded.failed_json,
                    output_json=excluded.output_json,
                    updated_at=excluded.updated_at,
                    completed=excluded.completed
                """,
                (
                    cp.job_id,
                    cp.project_id,
                    cp.project_name,
                    cp.operation_type,
                    cp.source_folder,
                    cp.output_folder,
                    cp.pipeline_json,
                    cp.total_images,
                    json.dumps(cp.processed_paths),
                    json.dumps(cp.failed_map),
                    json.dumps(cp.output_map),
                    cp.created_at,
                    cp.updated_at,
                    int(cp.completed),
                ),
            )

    def list_incomplete_checkpoints(self) -> List[BatchCheckpoint]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM checkpoints WHERE completed=0 ORDER BY updated_at DESC"
            ).fetchall()
            return [self._row_to_checkpoint(r) for r in rows]

    def get_checkpoint(self, job_id: str) -> Optional[BatchCheckpoint]:
        with self._lock, self._connect() as conn:
            r = conn.execute("SELECT * FROM checkpoints WHERE job_id=?", (job_id,)).fetchone()
            return self._row_to_checkpoint(r) if r else None

    def delete_checkpoint(self, job_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM checkpoints WHERE job_id=?", (job_id,))

    def _row_to_checkpoint(self, r: sqlite3.Row) -> BatchCheckpoint:
        return BatchCheckpoint(
            job_id=r["job_id"],
            project_id=r["project_id"],
            project_name=r["project_name"],
            operation_type=r["operation_type"],
            source_folder=r["source_folder"],
            output_folder=r["output_folder"],
            pipeline_json=r["pipeline_json"],
            total_images=r["total_images"],
            processed_paths=json.loads(r["processed_json"] or "[]"),
            failed_map=json.loads(r["failed_json"] or "{}"),
            output_map=json.loads(r["output_json"] or "{}"),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
            completed=bool(r["completed"]),
        )

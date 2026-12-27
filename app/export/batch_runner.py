"""
Memory-bounded multi-threaded batch processing runner with Pause, Resume,
Cancel, real-time progress signals, and SQLite checkpointing.
"""

from __future__ import annotations

import gc
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QThread, Signal

from app.core.hardware import detect_hardware
from app.core.scanner import load_image_safe
from app.database.db_manager import DatabaseManager
from app.export.exporter import build_output_path, save_image, write_processing_report
from app.models.history import BatchCheckpoint, ExportRecord
from app.models.pipeline import PipelineConfig
from app.models.project import ImageItem, ImageStatus
from app.models.templates import BackgroundTemplate, LogoTemplate
from app.processing.pipeline_engine import PipelineEngine

logger = logging.getLogger(__name__)


@dataclass
class BatchSummary:
    job_id: str
    operation_type: str
    total: int
    succeeded: int
    failed: int
    skipped: int
    cancelled: bool
    duration_seconds: float
    output_folder: str
    report_path: str = ""
    output_paths: List[str] = field(default_factory=list)
    errors: Dict[str, str] = field(default_factory=dict)


class BatchWorkerThread(QThread):
    """
    Runs batch processing off the GUI thread using chunked parallel worker threads.
    Never loads all images into RAM at once — processes chunk by chunk and saves checkpoints.
    """

    progress_changed = Signal(int, int, int, int, str)  # done, total, succeeded, failed, current_file
    image_processed = Signal(str, str, str, str)  # source_path, status, output_path, error_msg
    log_message = Signal(str)
    state_changed = Signal(str)  # running, paused, cancelling, finished
    batch_finished = Signal(object)  # BatchSummary

    def __init__(
        self,
        images: List[ImageItem],
        config: PipelineConfig,
        db: DatabaseManager,
        project_id: Optional[int] = None,
        project_name: str = "Batch Job",
        operation_type: str = "batch_pipeline",
        source_folder: str = "",
        bg_templates: Optional[List[BackgroundTemplate]] = None,
        logo_templates: Optional[List[LogoTemplate]] = None,
        resume_checkpoint: Optional[BatchCheckpoint] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.images = list(images)
        self.config = config
        self.db = db
        self.project_id = project_id
        self.project_name = project_name
        self.operation_type = operation_type
        self.source_folder = source_folder
        self.bg_templates = bg_templates or []
        self.logo_templates = logo_templates or []
        self.resume_checkpoint = resume_checkpoint

        self._pause_event = threading.Event()
        self._pause_event.set()  # Not paused initially
        self._cancel_event = threading.Event()
        self._engine = PipelineEngine()

    def pause(self) -> None:
        self._pause_event.clear()
        self.state_changed.emit("paused")
        self.log_message.emit("Batch processing paused.")

    def resume(self) -> None:
        self._pause_event.set()
        self.state_changed.emit("running")
        self.log_message.emit("Batch processing resumed.")

    def cancel(self) -> None:
        self._cancel_event.set()
        self._pause_event.set()  # Unblock if paused
        self.state_changed.emit("cancelling")
        self.log_message.emit("Cancellation requested — finishing active image(s)...")

    def _process_one(
        self,
        item: ImageItem,
        index: int,
    ) -> Tuple[str, ImageStatus, List[str], str]:
        """Process a single image (possibly across multiple bg/logo template variants)."""
        try:
            src_img = load_image_safe(item.path)
        except Exception as exc:
            return (item.path, ImageStatus.FAILED, [], f"Failed to open image: {exc}")

        out_cfg = self.config.export
        produced_paths: List[str] = []

        # Determine template variant combinations if user selected multiple templates
        bg_variants: List[Tuple[str, Optional[BackgroundTemplate]]] = [("", None)]
        if self.config.bg_template.enabled and len(self.bg_templates) > 1:
            bg_variants = [(t.name, t) for t in self.bg_templates]

        logo_variants: List[Tuple[str, Optional[List]]] = [("", None)]
        if (
            self.config.logo_overlay.enabled
            and self.config.logo_overlay.apply_mode == "variants"
            and len(self.logo_templates) > 1
        ):
            logo_variants = [(lt.name, lt.placements) for lt in self.logo_templates]

        try:
            for bg_tag, bg_tpl in bg_variants:
                for lg_tag, lg_placements in logo_variants:
                    combined_tag = "_".join(t for t in (bg_tag, lg_tag) if t)
                    result = self._engine.process_image(
                        src_img,
                        self.config,
                        capture_stages=out_cfg.create_stage_folders,
                        override_bg_template=bg_tpl,
                        override_logo_placements=lg_placements,
                    )

                    # Save per-stage outputs if requested
                    if out_cfg.create_stage_folders and result.stage_images:
                        for stage_idx, (stage_key, stage_img) in enumerate(result.stage_images.items(), start=1):
                            stage_folder = f"{stage_idx:02d}_{stage_key}"
                            stage_fmt = "PNG" if stage_key == "bg_removal" else out_cfg.output_format
                            stage_path = build_output_path(
                                item.path,
                                item.relative_path,
                                out_cfg,
                                index=index,
                                stage_name=stage_folder,
                                template_tag=combined_tag,
                            )
                            # Ensure transparent PNG for bg_removal stage
                            if stage_key == "bg_removal" and stage_path.suffix.lower() != ".png":
                                stage_path = stage_path.with_suffix(".png")
                            save_image(
                                stage_img,
                                stage_path,
                                output_format=stage_fmt,
                                quality=out_cfg.quality,
                                jpg_bg_hex=out_cfg.jpg_background_hex,
                            )

                    # Save final output
                    final_stage = "final" if out_cfg.create_stage_folders else None
                    final_path = build_output_path(
                        item.path,
                        item.relative_path,
                        out_cfg,
                        index=index,
                        stage_name=final_stage,
                        template_tag=combined_tag,
                    )
                    save_image(
                        result.final_image,
                        final_path,
                        output_format=out_cfg.output_format,
                        quality=out_cfg.quality,
                        jpg_bg_hex=out_cfg.jpg_background_hex,
                    )
                    produced_paths.append(str(final_path))
            return (item.path, ImageStatus.COMPLETED, produced_paths, "")
        except Exception as exc:
            logger.exception("Error processing %s", item.path)
            return (item.path, ImageStatus.FAILED, [], str(exc))
        finally:
            src_img.close()

    def run(self) -> None:
        start_time = time.perf_counter()
        self.state_changed.emit("running")

        out_folder = self.config.export.output_folder
        if not out_folder:
            summary = BatchSummary(
                job_id="",
                operation_type=self.operation_type,
                total=len(self.images),
                succeeded=0,
                failed=len(self.images),
                skipped=0,
                cancelled=False,
                duration_seconds=0.0,
                output_folder="",
                errors={"*": "Output folder is not configured."},
            )
            self.batch_finished.emit(summary)
            return

        Path(out_folder).mkdir(parents=True, exist_ok=True)

        hw = detect_hardware()
        workers = self.config.export.max_workers or hw.recommended_workers
        workers = max(1, min(workers, 16))
        chunk_size = max(4, self.config.export.batch_chunk_size or hw.recommended_chunk_size)

        # Resume from checkpoint if provided
        if self.resume_checkpoint:
            cp = self.resume_checkpoint
            already_done = set(cp.processed_paths)
            failed_map = dict(cp.failed_map)
            output_map = dict(cp.output_map)
            self.log_message.emit(
                f"Resuming checkpoint {cp.job_id[:8]} ({len(already_done)} already completed)."
            )
        else:
            cp = BatchCheckpoint(
                job_id=uuid.uuid4().hex,
                project_id=self.project_id,
                project_name=self.project_name,
                operation_type=self.operation_type,
                source_folder=self.source_folder,
                output_folder=out_folder,
                pipeline_json=self.config.to_json(),
                total_images=len(self.images),
            )
            already_done = set()
            failed_map = {}
            output_map = {}

        total = len(self.images)
        succeeded = len(already_done)
        failed = len(failed_map)
        skipped = 0
        all_output_paths: List[str] = list(output_map.values())
        report_rows: List[Dict[str, str]] = []

        # Build work queue skipping previously completed files
        pending_items: List[Tuple[int, ImageItem]] = []
        for idx, img in enumerate(self.images, start=1):
            if img.path in already_done:
                report_rows.append(
                    {
                        "source_path": img.path,
                        "status": "completed (resumed)",
                        "output_path": output_map.get(img.path, ""),
                        "error": "",
                    }
                )
            else:
                pending_items.append((idx, img))

        self.log_message.emit(
            f"Starting {self.operation_type}: {len(pending_items)} image(s) queued | "
            f"{workers} worker(s) | chunk size {chunk_size} | {hw.acceleration_label}"
        )

        # Process in RAM-safe chunks
        for chunk_start in range(0, len(pending_items), chunk_size):
            if self._cancel_event.is_set():
                break

            # Respect pause before submitting next chunk
            while not self._pause_event.is_set():
                if self._cancel_event.is_set():
                    break
                time.sleep(0.1)

            if self._cancel_event.is_set():
                break

            chunk = pending_items[chunk_start : chunk_start + chunk_size]
            with ThreadPoolExecutor(max_workers=workers) as pool:
                future_map = {
                    pool.submit(self._process_one, item, idx): (idx, item)
                    for idx, item in chunk
                }
                for fut in as_completed(future_map):
                    _, item = future_map[fut]
                    # Honor pause between completions too
                    while not self._pause_event.is_set():
                        if self._cancel_event.is_set():
                            break
                        time.sleep(0.1)

                    src_path, status, out_paths, err = fut.result()
                    primary_out = out_paths[0] if out_paths else ""

                    if status == ImageStatus.COMPLETED:
                        succeeded += 1
                        already_done.add(src_path)
                        output_map[src_path] = primary_out
                        all_output_paths.extend(out_paths)
                        failed_map.pop(src_path, None)
                    else:
                        failed += 1
                        failed_map[src_path] = err

                    report_rows.append(
                        {
                            "source_path": src_path,
                            "status": status.value,
                            "output_path": "; ".join(out_paths),
                            "error": err,
                        }
                    )

                    if self.project_id is not None:
                        self.db.update_image_status(
                            self.project_id, src_path, status, primary_out, err
                        )

                    self.image_processed.emit(src_path, status.value, primary_out, err)
                    done_count = succeeded + failed + skipped
                    self.progress_changed.emit(done_count, total, succeeded, failed, item.filename)

                    if self._cancel_event.is_set():
                        # Cancel any not-yet-started futures in this chunk
                        for f in future_map:
                            f.cancel()
                        break

            # Persist checkpoint after every chunk and release chunk memory
            cp.processed_paths = sorted(already_done)
            cp.failed_map = failed_map
            cp.output_map = output_map
            cp.completed = False
            self.db.save_checkpoint(cp)
            gc.collect()

        elapsed = round(time.perf_counter() - start_time, 2)
        cancelled = self._cancel_event.is_set()
        cp.completed = not cancelled
        self.db.save_checkpoint(cp)

        # Write processing report
        report_path = ""
        if self.config.export.generate_report:
            summary_dict = {
                "job_id": cp.job_id,
                "project_name": self.project_name,
                "operation_type": self.operation_type,
                "source_folder": self.source_folder,
                "output_folder": out_folder,
                "output_format": self.config.export.output_format,
                "total_images": total,
                "succeeded": succeeded,
                "failed": failed,
                "skipped": skipped,
                "cancelled": cancelled,
                "duration_seconds": elapsed,
            }
            report_path = str(write_processing_report(out_folder, summary_dict, report_rows))

        status_str = "cancelled" if cancelled else ("completed" if failed == 0 else "partial")
        self.db.add_export_record(
            ExportRecord(
                project_id=self.project_id,
                project_name=self.project_name,
                operation_type=self.operation_type,
                source_folder=self.source_folder,
                output_folder=out_folder,
                output_format=self.config.export.output_format,
                total_images=total,
                succeeded=succeeded,
                failed=failed,
                skipped=skipped,
                duration_seconds=elapsed,
                report_path=report_path,
                status=status_str,
            )
        )

        # Refresh project counters in DB
        if self.project_id is not None:
            proj = self.db.get_project(self.project_id)
            if proj:
                proj.completed_images = succeeded
                proj.failed_images = failed
                self.db.update_project(proj)

        summary = BatchSummary(
            job_id=cp.job_id,
            operation_type=self.operation_type,
            total=total,
            succeeded=succeeded,
            failed=failed,
            skipped=skipped,
            cancelled=cancelled,
            duration_seconds=elapsed,
            output_folder=out_folder,
            report_path=report_path,
            output_paths=all_output_paths,
            errors=failed_map,
        )
        self.log_message.emit(
            f"Batch {status_str}: {succeeded}/{total} succeeded, {failed} failed in {elapsed:.1f}s."
        )
        self.state_changed.emit("finished")
        self.batch_finished.emit(summary)

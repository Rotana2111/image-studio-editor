"""Composable multi-step batch processing pipeline with arbitrary step reordering."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from PIL import Image

from app.ai.bg_remover import BackgroundRemover, get_background_remover
from app.models.pipeline import PipelineConfig
from app.models.templates import BackgroundTemplate, LogoPlacement
from app.processing.bg_template import apply_background_template
from app.processing.logo_overlay import apply_logo_placements
from app.processing.resize_crop import apply_resize_and_crop


@dataclass
class PipelineResult:
    final_image: Image.Image
    stage_images: Dict[str, Image.Image] = field(default_factory=dict)
    applied_steps: List[str] = field(default_factory=list)


class PipelineEngine:
    """Runs enabled processing steps in the exact order configured by the user."""

    def __init__(self, bg_remover: Optional[BackgroundRemover] = None) -> None:
        self.bg_remover = bg_remover or get_background_remover()

    def process_image(
        self,
        image: Image.Image,
        config: PipelineConfig,
        capture_stages: bool = False,
        override_bg_template: Optional[BackgroundTemplate] = None,
        override_logo_placements: Optional[List[LogoPlacement]] = None,
        preview_max_dim: int = 0,
    ) -> PipelineResult:
        """
        Execute the configured pipeline on a single PIL Image.
        If preview_max_dim > 0, downscales huge source images first for snappy live UI previews.
        """
        current = image.convert("RGBA")
        if preview_max_dim > 0 and max(current.size) > preview_max_dim:
            current = current.copy()
            current.thumbnail((preview_max_dim, preview_max_dim), Image.Resampling.LANCZOS)

        stages: Dict[str, Image.Image] = {}
        applied: List[str] = []

        for step in config.step_order:
            if not config.is_step_enabled(step):
                continue

            if step == "bg_removal":
                current = self.bg_remover.remove_background(current, config.bg_removal)
                applied.append(step)
                if capture_stages:
                    stages[step] = current.copy()

            elif step == "bg_template":
                current = apply_background_template(
                    current, config.bg_template, override_template=override_bg_template
                )
                applied.append(step)
                if capture_stages:
                    stages[step] = current.copy()

            elif step == "resize_crop":
                current = apply_resize_and_crop(current, config.resize_crop)
                applied.append(step)
                if capture_stages:
                    stages[step] = current.copy()

            elif step == "logo_overlay":
                placements = (
                    override_logo_placements
                    if override_logo_placements is not None
                    else config.logo_overlay.get_placements()
                )
                current = apply_logo_placements(current, placements)
                applied.append(step)
                if capture_stages:
                    stages[step] = current.copy()

        return PipelineResult(final_image=current, stage_images=stages, applied_steps=applied)

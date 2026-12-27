"""AI Image Studio — Modern Guided Dashboard."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.config import PERFORMANCE_MODES, get_assets_dir
from app.core.hardware import detect_hardware
from app.models.project import ImageStatus
from app.ui.app_state import AppState
from app.ui.widgets.stat_card import StatCard


class DashboardPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._build_ui()
        self.state.project_changed.connect(self.refresh)
        self.state.images_changed.connect(self.refresh)
        self.state.history_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(18)

        # Hero Card
        hero = QFrame()
        hero.setObjectName("HeroCard")
        hl = QVBoxLayout(hero)
        hl.setContentsMargins(24, 22, 24, 22)
        hl.setSpacing(10)

        hw = detect_hardware()
        top_row = QHBoxLayout()
        title = QLabel("AI Image Editing Studio")
        title.setStyleSheet("font-size: 24px; font-weight: 800; color: #FFFFFF;")
        top_row.addWidget(title)
        top_row.addStretch()
        hw_pill = QLabel(f"⚡ {hw.acceleration_label}  •  {PERFORMANCE_MODES[self.state.performance_mode]['label']}")
        hw_pill.setObjectName("BadgeSuccess")
        top_row.addWidget(hw_pill)
        hl.addLayout(top_row)

        sub = QLabel(
            "Non-destructive AI photo editing, interactive layers, object removal, enhancement, 4× upscaling, "
            "reference transfer, and high-speed bulk folder processing — originals are never modified."
        )
        sub.setStyleSheet("font-size: 13px; color: #CBD5E1;")
        sub.setWordWrap(True)
        hl.addWidget(sub)

        btns = QHBoxLayout()
        btns.setSpacing(10)

        open_ed = QPushButton("🎨  Open AI Image Editor")
        open_ed.setObjectName("PrimaryButton")
        open_ed.setMinimumHeight(42)
        open_ed.setCursor(Qt.CursorShape.PointingHandCursor)
        open_ed.clicked.connect(lambda: self.state.navigate_requested.emit("ai_editor"))
        btns.addWidget(open_ed)

        pick_btn = QPushButton("📁  Import Image Folder")
        pick_btn.setMinimumHeight(42)
        pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pick_btn.clicked.connect(self._pick_source_folder)
        btns.addWidget(pick_btn)

        sample_btn = QPushButton("✨  Load Sample Studio")
        sample_btn.setObjectName("SuccessButton")
        sample_btn.setMinimumHeight(42)
        sample_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sample_btn.clicked.connect(self._load_sample_studio)
        btns.addWidget(sample_btn)

        self.hero_status_lbl = QLabel("")
        self.hero_status_lbl.setStyleSheet("color: #A5B4FC; font-weight: 600; padding-left: 8px;")
        btns.addWidget(self.hero_status_lbl, 1)
        hl.addLayout(btns)
        root.addWidget(hero)

        # Studio Tool Launchers Grid (6 core workspaces)
        sec1 = QLabel("Creative Studio Tools")
        sec1.setStyleSheet("font-size: 16px; font-weight: 700;")
        root.addWidget(sec1)

        grid = QGridLayout()
        grid.setSpacing(12)
        tools = [
            ("✂️  Background Studio", "AI U2-Net cutout, transparent PNG export, and studio backdrop replacement.", "bg_studio"),
            ("🪄  Object Removal & Inpainting", "Paint over unwanted objects to erase seamlessly, or outpaint borders.", "object_removal"),
            ("🌟  Image Enhancement", "Auto White Balance, color grading, denoise, clarity & face restoration.", "enhancement"),
            ("🚀  AI Upscaling (2×–4×)", "Detail-preserving & Real-ESRGAN neural upscaling for single or batch folders.", "upscaling"),
            ("🎭  Variations & Reference Transfer", "Create seeded lighting variations or transfer color & style from references.", "variations"),
            ("⚡  Templates & Bulk Batch", "Batch Resize/Crop, multi-logo PNG/SVG overlays, and reorderable pipelines.", "templates"),
        ]
        for idx, (lbl, desc, target) in enumerate(tools):
            b = QPushButton(f"{lbl}\n\n{desc}")
            b.setObjectName("ToolCardButton")
            b.setMinimumHeight(94)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, t=target: self.state.navigate_requested.emit(t))
            grid.addWidget(b, idx // 3, idx % 3)
        root.addLayout(grid)

        # KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self.card_total = StatCard("Active Folder", "0", "Images loaded", "#6366F1")
        self.card_processed = StatCard("Completed", "0", "Processed cleanly", "#10B981")
        self.card_remaining = StatCard("Remaining", "0", "Pending in queue", "#06B6D4")
        self.card_failed = StatCard("Failed", "0", "Skipped / errored", "#EF4444")
        for c in (self.card_total, self.card_processed, self.card_remaining, self.card_failed):
            kpi_row.addWidget(c)
        root.addLayout(kpi_row)

        # Recent Projects
        rec_card = QFrame()
        rec_card.setObjectName("Card")
        rl = QVBoxLayout(rec_card)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(8)
        rh = QHBoxLayout()
        rh.addWidget(QLabel("Recent Projects"))
        rh.addStretch()
        self.lifetime_lbl = QLabel("")
        self.lifetime_lbl.setObjectName("MutedLabel")
        rh.addWidget(self.lifetime_lbl)
        open_p = QPushButton("Manage Projects →")
        open_p.clicked.connect(lambda: self.state.navigate_requested.emit("projects"))
        rh.addWidget(open_p)
        rl.addLayout(rh)

        self.recent_table = QTableWidget(0, 5)
        self.recent_table.setHorizontalHeaderLabels(["Project", "Source Folder", "Images", "Completed", "Action"])
        self.recent_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (0, 2, 3, 4):
            self.recent_table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.recent_table.verticalHeader().setVisible(False)
        self.recent_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.recent_table.setMinimumHeight(130)
        rl.addWidget(self.recent_table)
        root.addWidget(rec_card)

        root.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll)

    def refresh(self) -> None:
        imgs = self.state.images
        total = len(imgs)
        done = sum(1 for i in imgs if i.status == ImageStatus.COMPLETED)
        failed = sum(1 for i in imgs if i.status == ImageStatus.FAILED)
        rem = max(0, total - done - failed)

        self.card_total.set_value(str(total))
        self.card_processed.set_value(str(done))
        self.card_remaining.set_value(str(rem))
        self.card_failed.set_value(str(failed))

        p = self.state.project
        if p.source_folder and total > 0:
            self.hero_status_lbl.setText(f"✓  {total} image(s) ready from {Path(p.source_folder).name}")
        else:
            self.hero_status_lbl.setText("Drop any folder onto the window or click Load Sample Studio")

        stats = self.state.db.get_dashboard_stats()
        self.lifetime_lbl.setText(f"{stats['projects']} project(s)  •  {stats['lifetime_processed']} lifetime exports")

        projects = self.state.db.list_projects(limit=15)
        self.recent_table.setRowCount(len(projects))
        for r, proj in enumerate(projects):
            self.recent_table.setItem(r, 0, QTableWidgetItem(proj.name))
            self.recent_table.setItem(r, 1, QTableWidgetItem(proj.source_folder or "—"))
            self.recent_table.setItem(r, 2, QTableWidgetItem(str(proj.total_images)))
            self.recent_table.setItem(r, 3, QTableWidgetItem(str(proj.completed_images)))
            btn = QPushButton("Active" if proj.id == p.id else "Open")
            btn.setEnabled(proj.id != p.id)
            btn.clicked.connect(lambda _c=False, pid=proj.id: self.state.load_project(pid))
            self.recent_table.setCellWidget(r, 4, btn)

    def _pick_source_folder(self) -> None:
        start = self.state.project.source_folder or self.state.db.get_setting("last_source_folder", str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Choose Folder of Images", start)
        if not folder:
            return
        items, skipped = self.state.import_source_folder(folder, self.state.project.include_subfolders)
        if not items:
            QMessageBox.warning(self, "No Images Found", f"No PNG/JPG/WebP images found in:\n{folder}")
            return
        extra = f"\n(Skipped {len(skipped)} unsupported/corrupted file(s).)" if skipped else ""
        QMessageBox.information(self, "Folder Loaded", f"Loaded {len(items)} image(s) from:\n{folder}{extra}")

    def _load_sample_studio(self) -> None:
        samples_root = get_assets_dir() / "samples"
        products_dir = samples_root / "products"
        bg_dir = samples_root / "backgrounds"
        logos_dir = samples_root / "logos"
        if not products_dir.exists():
            QMessageBox.information(self, "Samples Not Found", f"Sample folder not found at:\n{products_dir}")
            return

        out_dir = Path.cwd() / "sample_output"
        self.state.create_new_project(
            name="Sample AI Studio Project",
            description="Bundled sample products, studio backdrops, and PNG/SVG logos.",
            source_folder=str(products_dir),
            output_folder=str(out_dir),
            include_subfolders=False,
        )

        from app.models.templates import BackgroundTemplate, LogoAsset, LogoPlacement, LogoTemplate
        from app.processing.logo_overlay import inspect_logo_dimensions

        existing = {t.image_path for t in self.state.list_background_templates()}
        if bg_dir.exists():
            for bg_file in sorted(bg_dir.iterdir()):
                if bg_file.is_file() and bg_file.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} and str(bg_file) not in existing:
                    self.state.db.save_background_template(
                        BackgroundTemplate(name=bg_file.stem.replace("_", " ").title(), kind="image", image_path=str(bg_file), category="Sample")
                    )

        loaded_logos = []
        if logos_dir.exists():
            for lg_file in sorted(logos_dir.iterdir()):
                if lg_file.is_file() and lg_file.suffix.lower() in {".png", ".svg", ".webp"}:
                    w, h = inspect_logo_dimensions(str(lg_file))
                    loaded_logos.append(
                        self.state.db.add_logo_asset(
                            LogoAsset(name=lg_file.stem.replace("_", " ").title(), file_path=str(lg_file), file_type=lg_file.suffix.lstrip(".").lower(), width=w, height=h)
                        )
                    )

        if loaded_logos and not self.state.list_logo_templates():
            placements = [
                LogoPlacement(logo_path=loaded_logos[0].file_path, logo_name=loaded_logos[0].name, position="bottom_right", scale_percent=18.0)
            ]
            if len(loaded_logos) > 1:
                placements.append(
                    LogoPlacement(logo_path=loaded_logos[1].file_path, logo_name=loaded_logos[1].name, position="top_left", scale_percent=15.0)
                )
            self.state.db.save_logo_template(LogoTemplate(name="Brand + Badge Combo", placements=placements))

        self.state.templates_changed.emit()
        self.state.logos_changed.emit()
        QMessageBox.information(
            self,
            "Sample Studio Loaded",
            f"Loaded {len(self.state.images)} product photos, studio backgrounds, and PNG/SVG logos!",
        )
        self.state.navigate_requested.emit("ai_editor")

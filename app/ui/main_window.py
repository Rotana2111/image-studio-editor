"""AI Image Studio v2.0 — Main Desktop Window with 15-Module Sidebar, Top Studio Bar, Fullscreen & Queue Dock."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from app.config import APP_NAME, APP_VERSION, PERFORMANCE_MODES, get_assets_dir
from app.core.hardware import detect_hardware
from app.models.project import ImageStatus
from app.ui.app_state import AppState
from app.ui.pages.ai_editor_page import AIImageEditorPage
from app.ui.pages.bg_studio_page import BackgroundStudioPage
from app.ui.pages.dashboard_page import DashboardPage
from app.ui.pages.enhancement_page import EnhancementPage
from app.ui.pages.export_history_page import ExportHistoryPage
from app.ui.pages.image_to_image_page import ImageToImagePage
from app.ui.pages.inpainting_page import InpaintingPage
from app.ui.pages.model_manager_page import ModelManagerPage
from app.ui.pages.object_removal_page import ObjectRemovalPage
from app.ui.pages.projects_page import ProjectsPage
from app.ui.pages.settings_page import SettingsPage
from app.ui.pages.templates_batch_page import TemplatesBatchPage
from app.ui.pages.text_to_image_page import TextToImagePage
from app.ui.pages.upscaling_page import UpscalingPage
from app.ui.pages.variations_page import VariationsPage
from app.ui.theme import DARK_STUDIO_QSS
from app.ui.widgets.queue_dock import QueueDockWidget

NAV_GROUPS = [
    (
        "STUDIO",
        [
            ("dashboard", "🏠  Dashboard"),
            ("ai_editor", "🎨  AI Image Editor"),
        ],
    ),
    (
        "GENERATIVE AI",
        [
            ("text_to_image", "✨  Text to Image"),
            ("image_to_image", "🔁  Image to Image"),
            ("variations", "🎭  Image Variations"),
        ],
    ),
    (
        "AI EDITING & ENHANCE",
        [
            ("bg_studio", "✂️  Background Studio"),
            ("object_removal", "🪄  Object Removal"),
            ("inpainting", "🖌️  AI Inpainting"),
            ("enhancement", "🌟  Image Enhancement"),
            ("upscaling", "🚀  AI Upscaling"),
        ],
    ),
    (
        "BATCH & WORKSPACE",
        [
            ("templates", "⚡  Templates & Batch"),
            ("projects", "🗂️  Projects"),
            ("model_manager", "🧠  AI Model Manager"),
            ("history", "🕘  History"),
            ("settings", "⚙️  Settings"),
        ],
    ),
]

NAV_ITEMS = [item for _section, items in NAV_GROUPS for item in items]

# Backward-compatible aliases so any internal jump links keep working seamlessly
PAGE_ALIASES = {
    "bg_removal": ("bg_studio", 0),
    "bg_templates": ("bg_studio", 1),
    "batch_workflow": ("templates", 0),
    "resize_crop": ("templates", 1),
    "logo_studio": ("templates", 2),
    "export_history": ("history", None),
}


class MainWindow(QMainWindow):
    def __init__(self, state: AppState | None = None) -> None:
        super().__init__()
        self.state = state or AppState()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1460, 900)
        self.setMinimumSize(1120, 700)
        self.setAcceptDrops(True)

        icon_path = get_assets_dir() / "icons" / "app_icon.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.setStyleSheet(DARK_STUDIO_QSS)

        self._nav_buttons: Dict[str, QPushButton] = {}
        self._page_indices: Dict[str, int] = {}
        self._page_widgets: Dict[str, QWidget] = {}

        self._build_ui()
        self._setup_shortcuts()
        self._connect_signals()
        self.navigate("dashboard")
        self._sync_topbar()

    def _build_ui(self) -> None:
        root_widget = QWidget()
        root_widget.setObjectName("RootWindow")
        root_layout = QHBoxLayout(root_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ---- Left Scrollable 15-Module Sidebar ----
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(232)
        sb_outer = QVBoxLayout(sidebar)
        sb_outer.setContentsMargins(10, 14, 10, 10)
        sb_outer.setSpacing(6)

        brand_title = QLabel("AI Image Studio")
        brand_title.setStyleSheet(
            "font-size: 17px; font-weight: 800; color: #FFFFFF; padding-left: 8px;"
        )
        brand_sub = QLabel(f"Pro Creative Suite v{APP_VERSION}")
        brand_sub.setStyleSheet("font-size: 11px; color: #A78BFA; padding-left: 8px; margin-bottom: 4px;")
        sb_outer.addWidget(brand_title)
        sb_outer.addWidget(brand_sub)

        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_inner = QWidget()
        nav_lay = QVBoxLayout(nav_inner)
        nav_lay.setContentsMargins(0, 0, 2, 0)
        nav_lay.setSpacing(3)

        for section_title, items in NAV_GROUPS:
            sec_lbl = QLabel(section_title)
            sec_lbl.setObjectName("NavSection")
            nav_lay.addWidget(sec_lbl)
            for key, label in items:
                btn = QPushButton(label)
                btn.setObjectName("NavButton")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setProperty("active", False)
                btn.clicked.connect(lambda _c=False, k=key: self.navigate(k))
                nav_lay.addWidget(btn)
                self._nav_buttons[key] = btn

        nav_lay.addStretch()
        nav_scroll.setWidget(nav_inner)
        sb_outer.addWidget(nav_scroll, 1)

        tip = QLabel("💡 Drop folder/image anywhere\n     Press F11 for Fullscreen")
        tip.setStyleSheet(
            "background-color: rgba(139, 92, 246, 0.10); color: #94A3B8; "
            "border: 1px dashed #334155; border-radius: 8px; padding: 7px; font-size: 11px;"
        )
        sb_outer.addWidget(tip)
        root_layout.addWidget(sidebar)

        # ---- Right Main Column (TopBar + Pages + Bottom Queue Dock) ----
        right_col = QWidget()
        right_lay = QVBoxLayout(right_col)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(50)
        tb_lay = QHBoxLayout(topbar)
        tb_lay.setContentsMargins(16, 6, 16, 6)
        tb_lay.setSpacing(8)

        self.active_proj_lbl = QLabel("Untitled Project")
        self.active_proj_lbl.setStyleSheet("font-weight: 700; font-size: 13px;")
        tb_lay.addWidget(self.active_proj_lbl)

        self.counts_badge = QLabel("0 images")
        self.counts_badge.setObjectName("BadgeAccent")
        tb_lay.addWidget(self.counts_badge)

        tb_lay.addStretch()

        self.undo_btn = QPushButton("↶ Undo")
        self.undo_btn.clicked.connect(self._on_undo)
        self.redo_btn = QPushButton("↷ Redo")
        self.redo_btn.clicked.connect(self._on_redo)
        self.save_btn = QPushButton("Save")
        self.save_btn.clicked.connect(self._on_save)
        self.fs_btn = QPushButton("⛶")
        self.fs_btn.setToolTip("Toggle Fullscreen (F11)")
        self.fs_btn.setFixedWidth(34)
        self.fs_btn.clicked.connect(self.toggle_fullscreen)

        hw = detect_hardware()
        self.mode_pill = QLabel(PERFORMANCE_MODES[self.state.performance_mode]["label"])
        self.mode_pill.setObjectName("BadgeAccent")
        self.hw_pill = QLabel("NVIDIA GPU" if hw.gpu_detected else f"{hw.cpu_cores_logical}T CPU")
        self.hw_pill.setToolTip(hw.acceleration_label)
        self.hw_pill.setObjectName("BadgeSuccess")

        for w in (self.undo_btn, self.redo_btn, self.save_btn, self.fs_btn, self.mode_pill, self.hw_pill):
            tb_lay.addWidget(w)
        right_lay.addWidget(topbar)

        # 15 Stacked Studio Pages
        self.stack = QStackedWidget()
        ai_editor = AIImageEditorPage(self.state)
        obj_removal = ObjectRemovalPage(self.state)
        inpaint = InpaintingPage(self.state)
        for p in (ai_editor, obj_removal, inpaint):
            p.fullscreen_requested.connect(self.toggle_fullscreen)

        pages = [
            ("dashboard", DashboardPage(self.state)),
            ("ai_editor", ai_editor),
            ("text_to_image", TextToImagePage(self.state)),
            ("image_to_image", ImageToImagePage(self.state)),
            ("bg_studio", BackgroundStudioPage(self.state)),
            ("object_removal", obj_removal),
            ("inpainting", inpaint),
            ("enhancement", EnhancementPage(self.state)),
            ("upscaling", UpscalingPage(self.state)),
            ("variations", VariationsPage(self.state)),
            ("templates", TemplatesBatchPage(self.state)),
            ("projects", ProjectsPage(self.state)),
            ("model_manager", ModelManagerPage(self.state)),
            ("history", ExportHistoryPage(self.state)),
            ("settings", SettingsPage(self.state)),
        ]
        for key, page in pages:
            idx = self.stack.addWidget(page)
            self._page_indices[key] = idx
            self._page_widgets[key] = page
        right_lay.addWidget(self.stack, 1)

        # Bottom Processing Queue Dock
        self.queue_dock = QueueDockWidget(self.state.job_queue)
        right_lay.addWidget(self.queue_dock)

        root_layout.addWidget(right_col, 1)
        self.setCentralWidget(root_widget)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ready — Non-destructive studio. Original images are never modified.")

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                p = Path(url.toLocalFile())
                if p.is_dir() or p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                    event.acceptProposedAction()
                    return

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if not urls:
            return
        first = Path(urls[0].toLocalFile())
        if first.is_dir():
            items, _ = self.state.import_source_folder(str(first), self.state.project.include_subfolders)
            if items:
                self.status_bar.showMessage(f"Loaded {len(items)} image(s) from {first}", 5000)
        elif first.is_file() and first.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            ed: AIImageEditorPage = self._page_widgets["ai_editor"]  # type: ignore[assignment]
            ed.load_image_path(str(first))
            self.navigate("ai_editor")

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self._on_undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self._on_redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self._on_redo)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._on_save)
        QShortcut(QKeySequence("F11"), self, activated=self.toggle_fullscreen)

    def _connect_signals(self) -> None:
        self.state.navigate_requested.connect(self.navigate)
        self.state.project_changed.connect(self._sync_topbar)
        self.state.images_changed.connect(self._sync_topbar)
        self.state.undo_state_changed.connect(self._sync_undo_buttons)
        self.state.performance_mode_changed.connect(self._on_mode_changed)

    def _on_mode_changed(self, mode: str) -> None:
        self.mode_pill.setText(PERFORMANCE_MODES.get(mode, {}).get("label", mode))

    def navigate(self, page_key: str) -> None:
        tab_idx = None
        if page_key in PAGE_ALIASES:
            page_key, tab_idx = PAGE_ALIASES[page_key]
        idx = self._page_indices.get(page_key)
        if idx is None:
            return
        self.stack.setCurrentIndex(idx)
        if tab_idx is not None:
            widget = self._page_widgets.get(page_key)
            if widget is not None and hasattr(widget, "tabs"):
                widget.tabs.setCurrentIndex(tab_idx)
        for key, btn in self._nav_buttons.items():
            btn.setProperty("active", key == page_key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _sync_topbar(self) -> None:
        p = self.state.project
        self.active_proj_lbl.setText(p.name)
        total = len(self.state.images)
        done = sum(1 for i in self.state.images if i.status == ImageStatus.COMPLETED)
        self.counts_badge.setText(f"{total} images · {done} done" if total else "No folder loaded")
        if p.source_folder:
            self.status_bar.showMessage(f"Input: {p.source_folder}   →   Output: {p.output_folder or 'Auto'}")
        self._sync_undo_buttons()

    def _sync_undo_buttons(self) -> None:
        um = self.state.undo_manager
        self.undo_btn.setEnabled(um.can_undo)
        self.redo_btn.setEnabled(um.can_redo)
        self.undo_btn.setToolTip(f"Undo: {um.undo_label} (Ctrl+Z)" if um.can_undo else "Nothing to undo")
        self.redo_btn.setToolTip(f"Redo: {um.redo_label} (Ctrl+Y)" if um.can_redo else "Nothing to redo")

    def _on_undo(self) -> None:
        if self.state.undo():
            self.status_bar.showMessage("Undid last change.", 2500)

    def _on_redo(self) -> None:
        if self.state.redo():
            self.status_bar.showMessage("Redid change.", 2500)

    def _on_save(self) -> None:
        self.state.save_current_project()
        self.status_bar.showMessage(f"Saved '{self.state.project.name}'.", 2500)

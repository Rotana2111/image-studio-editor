"""Unified Background Studio hub combining AI Background Removal and Background Replacement."""

from __future__ import annotations

from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from app.ui.app_state import AppState
from app.ui.pages.bg_removal_page import BgRemovalPage
from app.ui.pages.bg_templates_page import BgTemplatesPage


class BackgroundStudioPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        self.bg_removal_page = BgRemovalPage(state)
        self.bg_templates_page = BgTemplatesPage(state)
        self.tabs.addTab(self.bg_removal_page, "✂️  AI Background Removal (Transparent PNG)")
        self.tabs.addTab(self.bg_templates_page, "🖼️  Background Replacement & Studio Backdrops")
        lay.addWidget(self.tabs)

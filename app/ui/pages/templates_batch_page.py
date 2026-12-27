"""Unified Templates & Batch Processing hub preserving Resize & Crop, Logo Studio, and All-in-One Batch."""

from __future__ import annotations

from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from app.ui.app_state import AppState
from app.ui.pages.batch_workflow_page import BatchWorkflowPage
from app.ui.pages.logo_studio_page import LogoStudioPage
from app.ui.pages.resize_crop_page import ResizeCropPage


class TemplatesBatchPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        self.batch_workflow_page = BatchWorkflowPage(state)
        self.resize_crop_page = ResizeCropPage(state)
        self.logo_studio_page = LogoStudioPage(state)
        self.tabs.addTab(self.batch_workflow_page, "⚡  All-in-One Batch Workflow")
        self.tabs.addTab(self.resize_crop_page, "📐  Batch Resize & Crop")
        self.tabs.addTab(self.logo_studio_page, "🏷️  Logo & Watermark Templates")
        lay.addWidget(self.tabs)

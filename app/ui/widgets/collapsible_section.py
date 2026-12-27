"""Clean collapsible accordion section widget for progressive disclosure (Simple vs Advanced UI)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QPushButton, QVBoxLayout, QWidget


class CollapsibleSection(QFrame):
    """Expandable/collapsible card that hides advanced options until needed."""

    def __init__(self, title: str, expanded: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._title = title
        self._expanded = expanded

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.toggle_btn = QPushButton()
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.setChecked(expanded)
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.setStyleSheet(
            """
            QPushButton {
                background: transparent;
                border: none;
                text-align: left;
                padding: 10px 14px;
                font-weight: 600;
                color: #CBD5E1;
            }
            QPushButton:hover {
                color: #FFFFFF;
                background-color: rgba(255, 255, 255, 0.04);
                border-radius: 8px;
            }
            """
        )
        self.toggle_btn.toggled.connect(self._on_toggled)
        root.addWidget(self.toggle_btn)

        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(14, 4, 14, 14)
        self.content_layout.setSpacing(8)
        root.addWidget(self.content)

        self._on_toggled(expanded)

    def _on_toggled(self, checked: bool) -> None:
        self._expanded = checked
        arrow = "▾" if checked else "▸"
        self.toggle_btn.setText(f"{arrow}  {self._title}")
        self.content.setVisible(checked)

    def set_expanded(self, expanded: bool) -> None:
        self.toggle_btn.setChecked(expanded)

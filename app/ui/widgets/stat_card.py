"""Dashboard KPI stat card widget."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class StatCard(QFrame):
    def __init__(self, title: str, value: str = "0", subtitle: str = "", accent: str = "#6366F1", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumHeight(96)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)

        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")

        self.value_lbl = QLabel(value)
        self.value_lbl.setStyleSheet(f"color: {accent}; font-size: 26px; font-weight: 700;")

        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setStyleSheet("color: #64748B; font-size: 11px;")

        layout.addWidget(self.title_lbl)
        layout.addWidget(self.value_lbl)
        layout.addWidget(self.sub_lbl)
        layout.addStretch()

    def set_value(self, value: str, subtitle: str | None = None) -> None:
        self.value_lbl.setText(str(value))
        if subtitle is not None:
            self.sub_lbl.setText(subtitle)

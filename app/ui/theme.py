"""Modern Canva/Photoshop-inspired dark studio theme and image conversion helpers."""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPixmap

COLORS = {
    "bg_root": "#0F1117",
    "bg_sidebar": "#131620",
    "bg_panel": "#171B26",
    "bg_card": "#1D2230",
    "bg_card_hover": "#242A3B",
    "bg_input": "#12151E",
    "border": "#2A3042",
    "border_focus": "#6366F1",
    "text_primary": "#F1F5F9",
    "text_secondary": "#94A3B8",
    "text_muted": "#64748B",
    "accent": "#6366F1",
    "accent_hover": "#7578F5",
    "accent_pressed": "#4F46E5",
    "cyan": "#06B6D4",
    "success": "#10B981",
    "warning": "#F59E0B",
    "danger": "#EF4444",
}

DARK_STUDIO_QSS = f"""
* {{
    font-family: "Segoe UI", "Inter", -apple-system, sans-serif;
    font-size: 13px;
    color: {COLORS["text_primary"]};
}}

QMainWindow, QWidget#RootWindow {{
    background-color: {COLORS["bg_root"]};
}}

QFrame#Sidebar {{
    background-color: {COLORS["bg_sidebar"]};
    border-right: 1px solid {COLORS["border"]};
}}

QFrame#TopBar {{
    background-color: {COLORS["bg_sidebar"]};
    border-bottom: 1px solid {COLORS["border"]};
}}

QFrame#Card, QGroupBox {{
    background-color: {COLORS["bg_card"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 10px;
}}

QGroupBox {{
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: {COLORS["text_secondary"]};
    background-color: {COLORS["bg_card"]};
}}

QLabel#PageTitle {{
    font-size: 20px;
    font-weight: 700;
    color: {COLORS["text_primary"]};
}}

QLabel#PageSubtitle {{
    font-size: 12px;
    color: {COLORS["text_secondary"]};
}}

QLabel#SectionHeader {{
    font-size: 14px;
    font-weight: 600;
    color: {COLORS["text_primary"]};
}}

QLabel#MutedLabel {{
    color: {COLORS["text_secondary"]};
    font-size: 12px;
}}

QLabel#BadgeAccent {{
    background-color: rgba(99, 102, 241, 0.18);
    color: #A5B4FC;
    border: 1px solid rgba(99, 102, 241, 0.4);
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}}

QLabel#BadgeSuccess {{
    background-color: rgba(16, 185, 129, 0.16);
    color: #6EE7B7;
    border: 1px solid rgba(16, 185, 129, 0.35);
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}}

QPushButton {{
    background-color: {COLORS["bg_card_hover"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: #2C3449;
    border-color: #3E4863;
}}

QPushButton:pressed {{
    background-color: #1A1F2E;
}}

QPushButton:disabled {{
    background-color: #171B26;
    color: {COLORS["text_muted"]};
    border-color: #222736;
}}

QPushButton#PrimaryButton {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6366F1, stop:1 #7C3AED);
    border: 1px solid #6366F1;
    color: #FFFFFF;
    font-weight: 600;
}}

QPushButton#PrimaryButton:hover {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7578F5, stop:1 #8B5CF6);
    border-color: #8B5CF6;
}}

QPushButton#PrimaryButton:pressed {{
    background-color: {COLORS["accent_pressed"]};
}}

QPushButton#PrimaryButton:disabled {{
    background-color: #2B2F52;
    border-color: #2B2F52;
    color: #7D83A8;
}}

QPushButton#SuccessButton {{
    background-color: {COLORS["success"]};
    border: 1px solid {COLORS["success"]};
    color: #FFFFFF;
    font-weight: 600;
}}

QPushButton#SuccessButton:hover {{
    background-color: #059669;
}}

QPushButton#DangerButton {{
    background-color: rgba(239, 68, 68, 0.16);
    border: 1px solid rgba(239, 68, 68, 0.45);
    color: #FCA5A5;
    font-weight: 600;
}}

QPushButton#DangerButton:hover {{
    background-color: {COLORS["danger"]};
    color: #FFFFFF;
}}

QPushButton#NavButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    text-align: left;
    padding: 9px 14px;
    color: {COLORS["text_secondary"]};
    font-weight: 500;
}}

QPushButton#NavButton:hover {{
    background-color: {COLORS["bg_card"]};
    color: {COLORS["text_primary"]};
}}

QPushButton#NavButton[active="true"] {{
    background-color: rgba(99, 102, 241, 0.20);
    border: 1px solid rgba(99, 102, 241, 0.48);
    color: #FFFFFF;
    font-weight: 600;
}}

QLabel#NavSection {{
    color: {COLORS["text_muted"]};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
    padding: 10px 0 4px 10px;
}}

QPushButton#ChipButton {{
    background-color: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 15px;
    padding: 5px 12px;
    font-size: 12px;
    color: {COLORS["text_secondary"]};
}}

QPushButton#ChipButton:hover {{
    border-color: {COLORS["accent"]};
    color: #FFFFFF;
}}

QPushButton#ChipButton:checked {{
    background-color: rgba(99, 102, 241, 0.25);
    border-color: {COLORS["accent"]};
    color: #FFFFFF;
    font-weight: 600;
}}

QFrame#HeroCard {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1D2236, stop:1 #161B2B);
    border: 1px solid rgba(99, 102, 241, 0.38);
    border-radius: 14px;
}}

QPushButton#ToolCardButton {{
    background-color: {COLORS["bg_card"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 12px;
    text-align: left;
    padding: 16px;
}}

QPushButton#ToolCardButton:hover {{
    background-color: #242B3E;
    border-color: {COLORS["accent"]};
}}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit {{
    background-color: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 6px;
    padding: 6px 9px;
    color: {COLORS["text_primary"]};
    selection-background-color: {COLORS["accent"]};
}}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{
    border-color: {COLORS["border_focus"]};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background-color: {COLORS["bg_card"]};
    border: 1px solid {COLORS["border"]};
    selection-background-color: {COLORS["accent"]};
    outline: none;
}}

QCheckBox {{
    spacing: 8px;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {COLORS["border"]};
    background-color: {COLORS["bg_input"]};
}}

QCheckBox::indicator:checked {{
    background-color: {COLORS["accent"]};
    border-color: {COLORS["accent"]};
}}

QSlider::groove:horizontal {{
    height: 6px;
    background: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {COLORS["accent"]};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 2px solid {COLORS["accent"]};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}}

QProgressBar {{
    background-color: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 7px;
    text-align: center;
    height: 20px;
    font-weight: 600;
}}

QProgressBar::chunk {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6366F1, stop:1 #06B6D4);
    border-radius: 6px;
}}

QListWidget, QTableWidget, QTreeWidget {{
    background-color: {COLORS["bg_panel"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 8px;
    outline: none;
}}

QListWidget::item {{
    border-radius: 6px;
    padding: 4px;
}}

QListWidget::item:selected {{
    background-color: rgba(99, 102, 241, 0.25);
    border: 1px solid {COLORS["accent"]};
}}

QListWidget::item:hover {{
    background-color: {COLORS["bg_card_hover"]};
}}

QHeaderView::section {{
    background-color: {COLORS["bg_card"]};
    color: {COLORS["text_secondary"]};
    border: none;
    border-bottom: 1px solid {COLORS["border"]};
    padding: 7px 10px;
    font-weight: 600;
}}

QTableWidget {{
    gridline-color: {COLORS["border"]};
}}

QTableWidget::item {{
    padding: 6px;
}}

QTabWidget::pane {{
    border: 1px solid {COLORS["border"]};
    border-radius: 8px;
    background-color: {COLORS["bg_panel"]};
}}

QTabBar::tab {{
    background-color: {COLORS["bg_panel"]};
    border: 1px solid {COLORS["border"]};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 3px;
    color: {COLORS["text_secondary"]};
}}

QTabBar::tab:selected {{
    background-color: {COLORS["bg_card"]};
    color: {COLORS["text_primary"]};
    font-weight: 600;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}

QScrollBar:vertical {{
    background: {COLORS["bg_root"]};
    width: 10px;
    border-radius: 5px;
}}

QScrollBar::handle:vertical {{
    background: #2F364B;
    min-height: 24px;
    border-radius: 5px;
}}

QScrollBar::handle:vertical:hover {{
    background: #475270;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: {COLORS["bg_root"]};
    height: 10px;
    border-radius: 5px;
}}

QScrollBar::handle:horizontal {{
    background: #2F364B;
    min-width: 24px;
    border-radius: 5px;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QSplitter::handle {{
    background-color: {COLORS["border"]};
}}

QStatusBar {{
    background-color: {COLORS["bg_sidebar"]};
    border-top: 1px solid {COLORS["border"]};
    color: {COLORS["text_secondary"]};
}}
"""


def pil_to_qpixmap(pil_img: Image.Image) -> QPixmap:
    """Convert a Pillow Image cleanly to a QPixmap (preserving full RGBA alpha)."""
    rgba = pil_img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


def make_checkerboard_brush(tile: int = 12) -> QBrush:
    """Create a Photoshop-style transparency checkerboard QBrush."""
    pix = QPixmap(tile * 2, tile * 2)
    pix.fill(QColor("#2A2F3D"))
    painter = QPainter(pix)
    painter.fillRect(0, 0, tile, tile, QColor("#373E50"))
    painter.fillRect(tile, tile, tile, tile, QColor("#373E50"))
    painter.end()
    return QBrush(pix)

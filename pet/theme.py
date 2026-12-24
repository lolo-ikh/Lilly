"""Shared pink pixel-style theme for Lilly's popups, dialogs and menus."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QWidget

PINK_BG = "#fff0f7"
PINK_PANEL = "#ffd6e9"
PINK_BORDER = "#d94d92"
PINK_ACCENT = "#e85fa3"
PINK_HOVER = "#f7a3cb"
PINK_PRESSED = "#e675ae"
PINK_TEXT = "#5c2142"
PINK_TITLE_BG = "#f9b6d4"
PINK_TITLE_TEXT = "#6b1f48"
PINK_FIELD_BG = "#fff8fb"
PINK_MUTED = "#b06e90"

# Bubble colors drawn directly on Lilly's transparent window.
BUBBLE_BG = QColor(255, 224, 239)
BUBBLE_BORDER = QColor(214, 65, 134)
BUBBLE_TEXT = QColor(98, 30, 66)
BUBBLE_SHADOW = QColor(120, 30, 75, 90)

WIDGET_QSS = f"""
QWidget, QDialog, QMessageBox {{
    background: {PINK_BG};
    color: {PINK_TEXT};
    font-family: Consolas, "Segoe UI", sans-serif;
    font-size: 12px;
}}
QLabel#title {{
    background: {PINK_TITLE_BG};
    color: {PINK_TITLE_TEXT};
    padding: 8px;
    border: 2px solid {PINK_BORDER};
    font-weight: bold;
}}
QPushButton {{
    background: {PINK_PANEL};
    color: {PINK_TEXT};
    border: 2px solid {PINK_BORDER};
    padding: 6px 10px;
    text-align: left;
}}
QPushButton:hover {{ background: {PINK_HOVER}; border-color: {PINK_TITLE_TEXT}; }}
QPushButton:pressed {{ background: {PINK_PRESSED}; }}
QPushButton#primary {{
    background: {PINK_ACCENT};
    color: white;
    font-weight: bold;
    text-align: center;
}}
QPushButton#primary:hover {{ background: {PINK_PRESSED}; }}
QPushButton#close {{
    background: {PINK_PANEL};
    color: {PINK_TITLE_TEXT};
    padding: 2px 8px;
    text-align: center;
}}
QLineEdit, QPlainTextEdit, QListWidget, QTextEdit {{
    background: {PINK_FIELD_BG};
    color: {PINK_TEXT};
    border: 2px solid {PINK_BORDER};
    padding: 5px;
    selection-background-color: {PINK_HOVER};
}}
QListWidget::item:selected {{ background: {PINK_HOVER}; color: {PINK_TEXT}; }}
QProgressBar {{
    background: {PINK_FIELD_BG};
    border: 2px solid {PINK_BORDER};
    height: 18px;
    text-align: center;
    color: {PINK_TEXT};
}}
QProgressBar::chunk {{ background: {PINK_ACCENT}; }}
QScrollBar:vertical {{
    background: {PINK_BG};
    border: 1px solid {PINK_BORDER};
    width: 10px;
}}
QScrollBar::handle:vertical {{ background: {PINK_HOVER}; border: 1px solid {PINK_BORDER}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
"""

MENU_QSS = f"""
QMenu {{
    background: {PINK_BG};
    color: {PINK_TEXT};
    border: 2px solid {PINK_BORDER};
    padding: 4px;
}}
QMenu::item {{ padding: 5px 22px 5px 14px; }}
QMenu::item:selected {{ background: {PINK_HOVER}; }}
QMenu::item:disabled {{ color: {PINK_MUTED}; }}
QMenu::separator {{ height: 1px; background: {PINK_PANEL}; margin: 3px 6px; }}
"""


def apply_pink_theme(widget: QWidget, extra: str = "") -> None:
    """Apply Lilly's pink theme to a widget and its children."""
    widget.setStyleSheet(WIDGET_QSS + ("\n" + extra if extra else ""))
    # Native Windows dialogs paint their background from the palette rather
    # than the stylesheet, so set the palette too.
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(PINK_BG))
    palette.setColor(QPalette.ColorRole.Base, QColor(PINK_FIELD_BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(PINK_TEXT))
    palette.setColor(QPalette.ColorRole.Text, QColor(PINK_TEXT))
    widget.setPalette(palette)

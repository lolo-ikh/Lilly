"""Lilly's pink toolbox popup and the cleanup confirmation dialog.

Every button performs its action directly (no nested menus), closes the popup
first, and lets Lilly stay visible on the taskbar.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QGuiApplication, QImage, QKeyEvent, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .helpers import open_favorite
from .theme import PINK_BORDER, PINK_FIELD_BG, apply_pink_theme

CATEGORY_LABELS = {
    "temp": "temp files",
    "recycle_bin": "Recycle Bin",
    "windows_temp": "Windows temp",
    "browser_cache": "browser cache",
}

# Cap the preview list so the dialog stays snappy even with thousands of files.
PREVIEW_LIMIT = 250


def human_bytes(num: float) -> str:
    value = float(num or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


class ToolboxPopup(QWidget):
    """Small frameless pink popup that sits beside Lilly."""

    def __init__(self, config: dict, callbacks: dict) -> None:
        super().__init__(None)
        self.config = config
        self.callbacks = callbacks
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, False)
        apply_pink_theme(self)
        self.setFixedWidth(224)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        header = QHBoxLayout()
        header.setSpacing(4)
        title = QLabel("Lilly's toolbox", self)
        title.setObjectName("title")
        close_button = QPushButton("x", self)
        close_button.setObjectName("close")
        close_button.setToolTip("Close (Esc)")
        close_button.clicked.connect(self.close)
        header.addWidget(title, 1)
        header.addWidget(close_button)
        layout.addLayout(header)

        def add(label: str, callback, tooltip: str | None = None) -> None:
            button = QPushButton(label, self)
            if tooltip:
                button.setToolTip(tooltip)
            button.clicked.connect(lambda checked=False, cb=callback: self._run(cb))
            layout.addWidget(button)

        # Every button does real work right away - one click, no submenus.
        add("Clean up", lambda: self._call("cleanup"), "Scan first, then ask before deleting")
        focus_cfg = self.config.get("focus", {}) or {}
        add(
            f"Focus {focus_cfg.get('focus_minutes', 25):g} min",
            lambda: self._call("focus_start"),
        )
        add(
            f"Short break {focus_cfg.get('short_break_minutes', 5):g} min",
            lambda: self._call("focus_break"),
        )
        add("Stop timer", lambda: self._call("focus_stop"))
        add("Screenshot: full", lambda: self._call("screenshot_full"))
        add("Select region", lambda: self._call("screenshot_region"))
        add("Notes", lambda: self._call("notes"))
        for entry in self.config.get("favorites", []) or []:
            name = str(entry.get("name", "Favourite"))
            add(
                f"* {name}",
                lambda checked=False, e=entry: self._favorite(e),
                str(entry.get("path_or_url", "")),
            )
        add("Stats", lambda: self._call("stats"))
        add("Feed me", lambda: self._call("feed"))

        self.setFixedHeight(self.sizeHint().height())

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    # -- placement / closing -------------------------------------------
    def place_near(self, point: QPoint) -> None:
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        if screen is None:
            self.move(point.x() + 16, point.y() - self.height() - 12)
            return
        area = screen.availableGeometry()
        x = point.x() + 18
        if x + self.width() > area.right() - 4:
            x = point.x() - self.width() - 18
        y = point.y() - self.height() // 2
        # Flip above Lilly when she is near the bottom taskbar, and below if
        # there is no room above either.
        if y + self.height() > area.bottom() - 4:
            y = point.y() - self.height() - 14
        if y < area.top() + 4:
            y = point.y() + 14
        y = max(area.top() + 4, min(y, area.bottom() - self.height() - 4))
        x = max(area.left() + 4, min(x, area.right() - self.width() - 4))
        self.move(x, y)

    def eventFilter(self, obj, event) -> bool:
        if not self.isVisible():
            return super().eventFilter(obj, event)
        if isinstance(event, QMouseEvent) and event.type() == QEvent.MouseButtonPress:
            global_pos = event.globalPosition().toPoint()
            if obj is not self and not self.frameGeometry().contains(global_pos):
                self.close()
        elif isinstance(event, QKeyEvent) and event.key() == Qt.Key_Escape:
            self.close()
        return super().eventFilter(obj, event)

    def closeEvent(self, event) -> None:
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        super().closeEvent(event)

    # -- direct callbacks ----------------------------------------------
    def _run(self, callback) -> None:
        # Close before acting so the screenshot is clean and Lilly is never
        # hidden behind a popup or skipped by the top-most reassertion.
        self.close()
        if callable(callback):
            callback()

    def _call(self, name: str) -> None:
        self._run(self.callbacks.get(name))

    def _favorite(self, entry: dict) -> None:
        callback = self.callbacks.get("favorite")
        if callable(callback):
            self._run(lambda: callback(entry))
        else:
            self._run(lambda: open_favorite(entry))


class CleanupDialog(QDialog):
    """Pink confirm dialog showing the exact scan result before deleting."""

    def __init__(self, plan: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Lilly's cleanup")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        apply_pink_theme(self)
        self.setFixedWidth(540)

        cats = plan.get("categories", {}) or {}
        total = float(plan.get("total_bytes", 0) or 0)
        parts = []
        breakdown_lines = []
        for key in ("temp", "recycle_bin", "windows_temp", "browser_cache"):
            cat = cats.get(key) or {}
            files = int(cat.get("files", 0) or 0)
            amount = human_bytes(cat.get("bytes", 0))
            if files:
                parts.append(f"{CATEGORY_LABELS.get(key, key)} {amount}")
            breakdown_lines.append(f"{CATEGORY_LABELS.get(key, key)}: {amount} ({files} item(s))")
        detail = ", ".join(parts) if parts else "nothing"
        message = QLabel(f"I can free {human_bytes(total)}: {detail}.\nClean?", self)
        message.setWordWrap(True)
        message.setObjectName("title")
        breakdown = QLabel("\n".join(breakdown_lines), self)
        breakdown.setWordWrap(True)

        preview_label = QLabel("What Lilly will eat (allowlisted old temp/cache files):", self)
        preview = QListWidget(self)
        self._fill_preview(plan, preview)
        preview.setMaximumHeight(190)
        preview.setToolTip("Only these scanned files will be deleted after you press Clean.")

        clean_btn = QPushButton("Clean", self)
        clean_btn.setObjectName("primary")
        clean_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel", self)
        cancel_btn.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(clean_btn)
        buttons.addWidget(cancel_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)
        layout.addWidget(message)
        layout.addWidget(breakdown)
        layout.addWidget(preview_label)
        layout.addWidget(preview)
        layout.addLayout(buttons)

    @staticmethod
    def _fill_preview(plan: dict, preview: QListWidget) -> None:
        categories = plan.get("categories", {}) or {}
        lines: list[str] = []
        for key in ("temp", "windows_temp", "browser_cache"):
            cat = categories.get(key) or {}
            label = CATEGORY_LABELS.get(key, key)
            items = cat.get("items") or []
            if items:
                for item in items[:PREVIEW_LIMIT]:
                    lines.append(
                        f"{human_bytes(item.get('bytes', 0)):>9}  {label}: {item.get('path', '')}"
                    )
                remaining = len(items) - PREVIEW_LIMIT
                if remaining > 0:
                    lines.append(f"... and {remaining} more {label} file(s)")
            else:
                for path in (cat.get("paths") or [])[:PREVIEW_LIMIT]:
                    lines.append(f"{label}: {path}")
        rb = categories.get("recycle_bin") or {}
        if int(rb.get("files", 0) or 0):
            lines.append(
                f"<Recycle Bin>  {human_bytes(rb.get('bytes', 0))} "
                f"({int(rb.get('files', 0))} items; original paths are not enumerable)"
            )
        if not lines:
            lines.append("(nothing to preview)")
        preview.addItems(lines)


class ScreenshotPreviewDialog(QDialog):
    """Pink preview of a screenshot with Save / Save & open folder / Don't save.

    Nothing is written to disk until the user chooses one of the Save buttons.
    Dismissing the dialog (Don't save, Esc or the x button) leaves Lilly
    running and visible.
    """

    def __init__(self, image: QImage, parent=None) -> None:
        super().__init__(parent)
        self.image = image
        self.choice = "discard"  # "save", "save_open", or "discard"
        self.setWindowTitle("Lilly's screenshot")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        apply_pink_theme(self)
        self.setFixedWidth(580)

        title = QLabel("Lilly's screenshot", self)
        title.setObjectName("title")
        info = QLabel(
            f"{image.width()} x {image.height()} px - "
            "Save it to Pictures\\Lilly Screenshots (and copy to clipboard), or discard:"
        )
        info.setWordWrap(True)

        scaled = image.scaled(540, 340, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        preview = QLabel(self)
        preview.setPixmap(QPixmap.fromImage(scaled))
        preview.setAlignment(Qt.AlignCenter)
        preview.setStyleSheet(
            f"border: 2px solid {PINK_BORDER}; background: {PINK_FIELD_BG}; padding: 2px;"
        )

        save_btn = QPushButton("Save", self)
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(lambda: self._choose("save"))
        save_open_btn = QPushButton("Save and open folder", self)
        save_open_btn.clicked.connect(lambda: self._choose("save_open"))
        discard_btn = QPushButton("Don't save", self)
        discard_btn.clicked.connect(lambda: self._choose("discard"))

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        buttons.addWidget(save_btn)
        buttons.addWidget(save_open_btn)
        buttons.addWidget(discard_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)
        layout.addWidget(title)
        layout.addWidget(info)
        layout.addWidget(preview)
        layout.addLayout(buttons)

    def _choose(self, choice: str) -> None:
        self.choice = choice
        if choice == "discard":
            self.reject()
        else:
            self.accept()

    def reject(self) -> None:
        self.choice = "discard"
        super().reject()

    def place_near(self, point: QPoint) -> None:
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        if screen is None:
            self.move(point.x() + 16, point.y() - self.height() - 12)
            return
        area = screen.availableGeometry()
        x = max(area.left() + 6, min(point.x() - self.width() // 2, area.right() - self.width() - 6))
        y = max(area.top() + 6, min(point.y() - self.height() - 16, area.bottom() - self.height() - 6))
        self.move(x, y)

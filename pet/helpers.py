"""Quick helpers: screenshots, notes and favourites.

Everything here is Windows-friendly, uses only PySide6/stdlib, and never
elevates.  Failures are logged and turned into friendly bubbles by the window.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .config import ROOT
from .logutil import log_exc
from .theme import apply_pink_theme

_URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", re.I)


class HelpersError(RuntimeError):
    """A user-friendly error message from a helper."""


def open_favorite(entry: dict) -> bool:
    """Open a configured favourite path, app or URL. Returns success."""
    target = os.path.expandvars(str(entry.get("path_or_url", ""))).strip()
    if not target:
        return False
    try:
        if _URL_RE.match(target) or target.lower().startswith("mailto:"):
            return bool(QDesktopServices.openUrl(QUrl(target)))

        path = Path(target).expanduser()
        # Bare command (e.g. notepad.exe): let the OS resolve it from PATH.
        if not path.is_absolute() and not path.parent.parts:
            subprocess.Popen([target], shell=False)
            return True
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen([str(path)], shell=False)
        return True
    except Exception as exc:  # noqa: BLE001 - never crash Lilly
        log_exc(f"could not open favourite {entry.get('name', target)!r}", exc)
        return False


class RegionSelectOverlay(QDialog):
    """Dim, frameless full-desktop overlay for dragging a capture rectangle."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.CrossCursor)

        rect = QRect()
        for screen in QGuiApplication.screens():
            rect = rect.united(screen.geometry())
        if rect.isNull():
            rect = QRect(0, 0, 1920, 1080)
        self.setGeometry(rect)
        self._start = self.mapFromGlobal(QCursor.pos())
        self._end = self._start
        self._dragging = False

    def selection(self) -> QRect:
        return QRect(self._start, self._end).normalized()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._start = event.position().toPoint()
        self._end = self._start
        self._dragging = True
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if not self._dragging:
            return
        self._end = event.position().toPoint()
        self._dragging = False
        if self.selection().width() > 4 and self.selection().height() > 4:
            self.accept()
        else:
            self.reject()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        # Pink-tinted dim overlay, then clear the chosen rectangle so the real
        # desktop shows through while dragging.
        painter.fillRect(self.rect(), QColor(110, 30, 75, 95))
        if self._dragging:
            rect = self.selection()
            painter.setCompositionMode(QPainter.CompositionMode_Clear)
            painter.fillRect(rect, Qt.white)
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            painter.setPen(QPen(QColor(255, 155, 205), 3, Qt.DashLine))
            painter.drawRect(rect)
            label = f"{rect.width()} x {rect.height()}"
            painter.setPen(QColor(255, 235, 246))
            painter.drawText(rect.adjusted(4, -22, 0, 0), label)
        painter.end()


class Helpers:
    def __init__(self, config: dict, stats=None) -> None:
        self.config = config
        self.stats = stats
        cfg = config.get("helpers", {}) or {}
        self.screenshot_setting = str(cfg.get("screenshot_dir", "Pictures/Lilly Screenshots"))
        self.notes_setting = str(cfg.get("notes_dir", "notes"))
        self._notes_window: NotesWindow | None = None

    # ------------------------------------------------------------------
    # screenshots
    def _folder(self, setting: str, home_default: bool) -> Path:
        expanded = Path(os.path.expandvars(os.path.expanduser(setting)))
        if expanded.is_absolute():
            return expanded
        return (Path.home() if home_default else ROOT) / expanded

    @property
    def screenshot_folder(self) -> Path:
        return self._folder(self.screenshot_setting, True)

    @property
    def notes_folder(self) -> Path:
        return self._folder(self.notes_setting, False)

    @staticmethod
    def _capture_screen(region: QRect | None = None) -> QImage:
        screens = [s for s in QGuiApplication.screens() if s is not None]
        if not screens:
            raise HelpersError("No screen available to capture.")
        primary = QGuiApplication.primaryScreen()
        dpr = float(primary.devicePixelRatio() or 1.0) if primary else 1.0

        logical = QRect()
        physical = QRect()
        for screen in screens:
            geo = screen.geometry()
            logical = logical.united(geo)
            sd = float(screen.devicePixelRatio() or 1.0)
            physical = physical.united(
                QRect(
                    round(geo.left() * sd),
                    round(geo.top() * sd),
                    round(geo.width() * sd),
                    round(geo.height() * sd),
                )
            )
        if physical.isNull():
            raise HelpersError("The desktop has no visible area.")

        image = QImage(physical.width(), physical.height(), QImage.Format_ARGB32)
        image.fill(Qt.black)
        painter = QPainter(image)
        for screen in screens:
            shot = screen.grabWindow(0).toImage().convertToFormat(QImage.Format_ARGB32)
            geo = screen.geometry()
            sd = float(screen.devicePixelRatio() or 1.0)
            painter.drawImage(
                round(geo.left() * sd) - physical.left(),
                round(geo.top() * sd) - physical.top(),
                shot,
            )
        painter.end()

        if region is not None:
            cropped = QRect(
                round((region.left() - logical.left()) * dpr),
                round((region.top() - logical.top()) * dpr),
                round(region.width() * dpr),
                round(region.height() * dpr),
            ).intersected(image.rect())
            if cropped.isEmpty():
                raise HelpersError("The selected area was empty.")
            image = image.copy(cropped)
        return image

    def _save_image(self, image: QImage) -> Path:
        folder = self.screenshot_folder
        folder.mkdir(parents=True, exist_ok=True)
        name = f"Lilly_{datetime.now():%Y%m%d_%H%M%S}.png"
        path = folder / name
        suffix = 1
        while path.exists():
            path = folder / f"{path.stem}_{suffix}{path.suffix}"
            suffix += 1
        if not image.save(str(path), "PNG"):
            raise HelpersError("Could not save the screenshot.")
        try:
            clipboard = QGuiApplication.clipboard()
            if clipboard is not None:
                clipboard.setImage(image)
        except Exception as exc:  # noqa: BLE001
            log_exc("could not copy screenshot to clipboard", exc)
        if self.stats is not None:
            try:
                self.stats.add_screenshot()
            except Exception:
                pass
        return path

    def _with_cat_hidden(self, pet_window, work):
        was_visible = bool(pet_window and pet_window.isVisible())
        try:
            if was_visible:
                pet_window.hide()
                QApplication.processEvents()
                time.sleep(0.05)
            return work()
        finally:
            if was_visible:
                pet_window.show()
                pet_window.raise_()
                pet_window.update()
                # Re-apply Win32 top-most immediately so she never stays hidden
                # behind the region overlay or the app that was just opened.
                reassert = getattr(pet_window, "_reassert_topmost", None)
                if callable(reassert):
                    try:
                        reassert(force=True)
                    except TypeError:
                        reassert()
                QApplication.processEvents()

    def save_image(self, image: QImage) -> Path:
        """Save a captured image only after the user chooses Save."""
        return self._save_image(image)

    def capture_full_image(self, pet_window=None) -> QImage:
        """Capture the screen without saving; Lilly is hidden only for the grab."""
        return self._with_cat_hidden(pet_window, self._capture_screen)

    def capture_region_image(self, pet_window=None) -> QImage | None:
        """Let the user drag a region, then return the capture without saving."""

        def work() -> QImage | None:
            overlay = RegionSelectOverlay()
            if overlay.exec() != QDialog.Accepted:
                return None
            region = overlay.selection()
            QApplication.processEvents()
            return self._capture_screen(region)

        return self._with_cat_hidden(pet_window, work)

    def capture_full(self, pet_window=None) -> Path:
        """Compatibility helper: capture and save immediately."""
        return self.save_image(self.capture_full_image(pet_window))

    def capture_region(self, pet_window=None) -> Path | None:
        """Compatibility helper: capture a region and save immediately."""
        image = self.capture_region_image(pet_window)
        return None if image is None else self.save_image(image)

    def open_screenshots_folder(self) -> bool:
        folder = self.screenshot_folder
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            else:
                subprocess.Popen([str(folder)], shell=False)
            return True
        except Exception as exc:  # noqa: BLE001
            log_exc("could not open screenshots folder", exc)
            return False

    # ------------------------------------------------------------------
    # notes
    def notes_window(self) -> "NotesWindow":
        if self._notes_window is None:
            self._notes_window = NotesWindow(self.notes_folder)
        return self._notes_window

    def open_notes(self) -> None:
        window = self.notes_window()
        window.show()
        window.raise_()
        window.activateWindow()


class NotesWindow(QWidget):
    """A tiny always-on-top notepad that autosaves to notes/notes.md."""

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = Path(folder)
        self.path = self.folder / "notes.md"
        self.setWindowTitle("Lilly's notes")
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint
        )
        self.setFixedSize(360, 340)
        apply_pink_theme(self)

        self.title = QLabel("Lilly's notes  (Esc to close)", self)
        self.title.setObjectName("title")
        self.editor = QPlainTextEdit(self)
        self.editor.setPlaceholderText("Type a note... it saves itself.")
        self.recent = QListWidget(self)
        self.recent.setMaximumHeight(92)
        self.recent.itemClicked.connect(self._load_note)

        buttons = QHBoxLayout()
        new_btn = QPushButton("New note", self)
        new_btn.clicked.connect(self.new_note)
        save_btn = QPushButton("Save now", self)
        save_btn.clicked.connect(self.save_now)
        close_btn = QPushButton("Close", self)
        close_btn.clicked.connect(self.close)
        buttons.addWidget(new_btn)
        buttons.addWidget(save_btn)
        buttons.addWidget(close_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addWidget(self.title)
        layout.addWidget(self.editor, 1)
        layout.addWidget(QLabel("Recent notes:"))
        layout.addWidget(self.recent)
        layout.addLayout(buttons)

        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(700)
        self._autosave.timeout.connect(self.save_now)
        self.editor.textChanged.connect(self._autosave.start)

        self._notes: list[tuple[str, str]] = []
        self._last_saved = ""
        self._drag_pos = None
        self._load_recent()

    # -- dragging ------------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self.title.geometry().contains(event.position().toPoint()):
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self.save_now()
            self.close()
        else:
            super().keyPressEvent(event)

    # -- persistence ---------------------------------------------------
    def _load_recent(self) -> None:
        self._notes = []
        try:
            if not self.path.exists():
                return
            text = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log_exc("could not read notes", exc)
            return
        for chunk in text.split("\n---\n"):
            lines = chunk.strip().splitlines()
            if lines and lines[0].startswith("## "):
                header = lines[0][3:].strip()
                body = "\n".join(lines[1:]).strip("\n")
                self._notes.append((header, body))
        self._refresh_list()

    def _refresh_list(self) -> None:
        self.recent.clear()
        for header, body in self._notes[:20]:
            first = next((line for line in body.splitlines() if line.strip()), "")
            self.recent.addItem(f"{header}  {first[:28]}")

    def _load_note(self, item) -> None:
        index = self.recent.row(item)
        if 0 <= index < len(self._notes):
            self.editor.setPlainText(self._notes[index][1])
            self._last_saved = self._notes[index][1]

    def save_now(self) -> None:
        self._autosave.stop()
        text = self.editor.toPlainText().strip()
        if not text or text == self._last_saved:
            return
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(f"## {stamp}\n\n{text}\n\n---\n")
        except OSError as exc:
            log_exc("could not save note", exc)
            return
        self._last_saved = text
        self._notes.insert(0, (stamp, text))
        self._refresh_list()

    def new_note(self) -> None:
        self.save_now()
        self._autosave.stop()
        self.editor.clear()
        self._last_saved = ""

    def closeEvent(self, event) -> None:
        self.save_now()
        super().closeEvent(event)

"""Transparent, always-on-top, per-pixel click-through cat window."""
from __future__ import annotations

import ctypes
import os
import shutil
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QThread, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QPainter,
    QPen,
    QPolygon,
    QRegion,
)
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QWidget

from .behavior import PetBrain, PetView
from .cleanup import CleanupManager
from .focus import FocusManager
from .helpers import Helpers, open_favorite
from .logutil import log_exc
from .sprites import SpriteLibrary
from .stats import StatsStore, StatsWindow
from .theme import (
    BUBBLE_BG,
    BUBBLE_BORDER,
    BUBBLE_SHADOW,
    BUBBLE_TEXT,
    MENU_QSS,
    apply_pink_theme,
)
from .toolbox import CleanupDialog, ScreenshotPreviewDialog, ToolboxPopup, human_bytes

IS_WINDOWS = sys.platform == "win32"
DEBUG_HIT = bool(os.environ.get("LILLY_DEBUG_HIT") or os.environ.get("PIXELCAT_DEBUG_HIT"))
# Optional state trace for desktop checks (off unless the env var is set).
STATE_LOG = os.environ.get("LILLY_STATE_LOG")
WM_NCHITTEST = 0x0084
WM_MOUSEACTIVATE = 0x0021
HTTRANSPARENT = -1
MA_NOACTIVATE = 3

# Qt sets WS_EX_TOPMOST when a window has WindowStaysOnTopHint, but other
# top-most windows can still cover it.  Re-asserting top-most from Win32 every
# second keeps Lilly visibly above every application without stealing focus.
Z_RAISE_INTERVAL = 1.0
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

if IS_WINDOWS:
    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _user32.ScreenToClient.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.POINT),
    ]
    _user32.ScreenToClient.restype = wintypes.BOOL
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    _kernel32.GetSystemPowerStatus.argtypes = [ctypes.c_void_p]
    _kernel32.GetSystemPowerStatus.restype = wintypes.BOOL


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("Reserved1", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


class CleanupWorker(QObject):
    """Runs scan/clean off the GUI thread so Lilly never freezes."""

    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, manager: CleanupManager, action: str, plan: dict | None = None):
        super().__init__()
        self.manager = manager
        self.action = action
        self.plan = plan or {}

    @Slot()
    def run(self) -> None:
        try:
            result = self.manager.clean(self.plan) if self.action == "clean" else self.manager.scan()
        except Exception as exc:  # noqa: BLE001 - report, never crash
            log_exc(f"cleanup {self.action} failed", exc)
            self.failed.emit(str(exc))
            return
        self.finished.emit({"action": self.action, "result": result or {}})


class PetWindow(QWidget):
    def __init__(
        self,
        config: dict,
        sprites: SpriteLibrary,
        brain: PetBrain,
        sound,
        stats: StatsStore | None = None,
        cleanup: CleanupManager | None = None,
        focus: FocusManager | None = None,
        helpers: Helpers | None = None,
    ) -> None:
        super().__init__()
        self.config = config
        self.sprites = sprites
        self.brain = brain
        self.sound = sound
        self.stats = stats or StatsStore(config)
        self.cleanup = cleanup or CleanupManager(config)
        self.focus = focus or FocusManager(config)
        self.helpers = helpers or Helpers(config, self.stats)
        self.brain.stats = self.stats
        if self.brain.on_purr is None and sound is not None:
            self.brain.on_purr = sound.play_purr
        self.name = str(config.get("name", "Lilly"))
        self.taskbar_offset = float(config.get("behavior", {}).get("taskbar_offset", 0))

        # Fractional scales are allowed so the pet can be tuned in fine steps
        # (e.g. 1.75); sprites are still scaled with nearest-neighbour.
        self.scale = max(1.0, float(config.get("scale", 2.0)))
        self.frame_w = int(config.get("frame_width", 64))
        self.frame_h = int(config.get("frame_height", 64))
        self.fw = max(1, round(self.frame_w * self.scale))
        self.fh = max(1, round(self.frame_h * self.scale))

        self.side_pad = max(24, self.fw // 6)
        self.top_pad = max(64, self.fh // 2)
        self.bottom_pad = max(4, round(self.scale * 2))

        # Visible cat pixels inside a frame: rows 18..63 (top row is empty in
        # every animation).
        self.content_top_rows = 18
        self.content_bottom_rows = 63

        self.bubble_font_pt = max(9, round(self.scale * 3))
        bubble_fm = QFontMetrics(QFont("Consolas", self.bubble_font_pt, QFont.Bold))
        self.bubble_base_h = bubble_fm.height() + 12
        self.bubble_below_space = self.bubble_base_h + 14

        self.win_w = self.fw + self.side_pad * 2
        self.win_h = self.fh + self.top_pad + self.bottom_pad + self.bubble_below_space

        self.cat_x = self.side_pad
        self.cat_y = self.top_pad
        self.cat_rect = QRect(self.cat_x, self.cat_y, self.fw, self.fh)

        self._image: QImage | None = None
        self._bubble: str | None = None
        self._state = ""
        self._view: PetView | None = None
        self._window_pos: tuple[int, int] | None = None

        self._pressed = False
        self._dragging = False
        self._press_pos = QPoint()
        self._press_time = 0.0
        self._menu: QMenu | None = None

        # Click vs. double-click vs. drag arbitration.
        self._double_click_ms = max(120, int(config.get("interaction", {}).get("double_click_ms", 260)))
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._single_click_pet)
        self._last_click_release = 0.0

        self._toolbox: ToolboxPopup | None = None
        self._stats_window: StatsWindow | None = None
        self._cleanup_thread = None
        self._cleanup_worker = None
        self._cleanup_plan: dict | None = None
        self._flash_until = 0.0
        self._eat_until = 0.0
        self._eating = False
        self._eat_next_react = 0.0
        self._sad_until = 0.0
        self._last_env_check = 0.0
        self._last_reminder_check = 0.0

        self._last_tick = time.monotonic()
        self._last_z_raise = 0.0
        self._bounds_cache: tuple[float, float] | None = None
        self._bounds_stamp = -1.0

        self.setWindowTitle(self.name)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
            | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setCursor(Qt.OpenHandCursor)
        self.setFixedSize(self.win_w, self.win_h)

        # initial position: centred on the primary screen's taskbar line
        v = self._virtual_rect()
        start_x = v.center().x()
        line = self._line_y_for(start_x)
        self.brain.set_bounds(self._anchor_bounds())
        self.brain.set_position(start_x, line)
        self._apply_view(
            self.brain.update(time.monotonic(), QCursor.pos(), self._anchor_bounds(), 0.0, line)
        )
        self._move_to_anchor(self.brain.pos[0], self.brain.pos[1])

        fps = max(5, int(config.get("behavior", {}).get("fps", 30)))
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(max(15, round(1000 / fps)))
        self.timer.timeout.connect(self._tick)
        self.timer.start()

        app = QGuiApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._screens_changed)
            app.screenRemoved.connect(self._screens_changed)
            app.aboutToQuit.connect(self.stats.save)

        self._wire_focus()

    # ------------------------------------------------------------------
    # focus / stats callbacks
    def _wire_focus(self) -> None:
        callbacks = {
            "on_start": self._focus_started,
            "on_complete": self._focus_completed,
            "on_tick": self._focus_tick,
            "on_reminder": self._focus_reminder,
        }
        if hasattr(self.focus, "_callbacks"):
            self.focus._callbacks.update(callbacks)

    def _focus_started(self, mode: str, long_break: bool = False) -> None:
        now = time.monotonic()
        self.brain.focus_lock = mode == "focus"
        if mode == "focus":
            self.brain.sleep_now(now)
            self.brain.show_bubble("Focusing...", now, duration=3600)
            self._set_anim_only("sleep")
        else:
            self.brain.focus_lock = False
            self.brain._wake(now)
            label = "Long break!" if long_break else "Break time!"
            self.brain.react("happy", label, now)
            if self.sound is not None:
                self.sound.play_alert()
        self.update()

    def _focus_completed(self, mode: str, long_break: bool = False) -> None:
        now = time.monotonic()
        self.brain.focus_lock = False
        if mode == "focus":
            try:
                self.stats.add_focus_session()
                if self.stats.feed(
                    float(self.config.get("stats", {}).get("feed_amount", {}).get("focus", 12.0)),
                    "focus",
                ):
                    self.brain.show_bubble("Yum! Break time!", now)
                    self._celebrate_eat(1.2)
            except Exception as exc:  # noqa: BLE001
                log_exc("focus completion stats", exc)
        self.brain._wake(now)
        self.brain.react("meow", "Break time!" if mode == "focus" else "Focus time!", now)
        if self.sound is not None:
            self.sound.play_alert()
        self.update()

    def _focus_tick(self, remaining: float, mode: str | None) -> None:
        # The bubble is rebuilt in _tick; this just keeps the tooltip current.
        if mode:
            self.setToolTip(f"Lilly: {mode} {self._format_time(remaining)}")
        else:
            self.setToolTip("")

    def _focus_reminder(self, text: str) -> None:
        self.brain.react("sit_look_up", text, time.monotonic(), duration=3.0)
        if self.sound is not None:
            self.sound.play_alert()
        self._sad_until = time.monotonic() + 2.0
        self.update()

    @staticmethod
    def _format_time(seconds: float) -> str:
        total = max(0, int(round(float(seconds))))
        return f"{total // 60:02d}:{total % 60:02d}"

    def _set_anim_only(self, name: str) -> None:
        now = time.monotonic()
        self.brain._set_anim(name, now)
        self.brain.state = "sleep" if name == "sleep" else self.brain.state

    # ------------------------------------------------------------------
    # geometry
    def _virtual_rect(self) -> QRect:
        rect = QRect()
        for screen in QGuiApplication.screens():
            rect = rect.united(screen.geometry())
        if rect.isNull():
            screen = QGuiApplication.primaryScreen()
            rect = screen.geometry() if screen else QRect(0, 0, 1920, 1080)
        return rect

    def _screen_for_x(self, x: float):
        """Screen whose horizontal span contains x."""
        for screen in QGuiApplication.screens():
            geo = screen.availableGeometry()
            if geo.left() <= x <= geo.right():
                return screen
        screen = QGuiApplication.screenAt(
            QPoint(round(x), QCursor.pos().y())
        )
        return screen or QGuiApplication.primaryScreen()

    def _line_y_for(self, x: float) -> float:
        """The taskbar line: her feet baseline under horizontal position x.

        The work area's bottom edge is exactly the top edge of a bottom
        taskbar, so this puts her feet on the taskbar.  With the taskbar on
        the left, right or top of the screen it resolves to the bottom edge of
        the usable desktop, which keeps her on the same visual line.
        """
        screen = self._screen_for_x(x)
        if screen is None:
            return float(self._virtual_rect().bottom())
        work = screen.availableGeometry()
        return float(work.bottom() + 1 - self.taskbar_offset)

    def _anchor_bounds(self) -> tuple[float, float]:
        now = time.monotonic()
        if self._bounds_cache is not None and now - self._bounds_stamp < 1.0:
            return self._bounds_cache
        v = self._virtual_rect()
        minx = v.left() + self.win_w / 2.0
        maxx = v.right() - self.win_w / 2.0
        if minx > maxx:
            minx = maxx = v.center().x()
        self._bounds_cache = (minx, maxx)
        self._bounds_stamp = now
        return self._bounds_cache

    def _screens_changed(self, *_args) -> None:
        self._bounds_cache = None
        self._bounds_stamp = -1.0
        self.brain.set_bounds(self._anchor_bounds())

    def _move_to_anchor(self, ax: float, ay: float) -> None:
        """Move the window so her feet rest at (ax, ay).

        ``ay`` is the taskbar line normally, or the pointer position while she
        is being dragged; on release the brain snaps her back to the line.
        """
        v = self._virtual_rect()
        wx = round(ax - self.win_w / 2.0)
        wx = max(v.left(), min(wx, v.right() - self.win_w + 1))
        wy = round(ay) - (self.cat_y + self.fh)
        # While dragging, keep the cat reachable.  In normal play the window
        # deliberately extends a little below the taskbar line (the empty
        # padding reserved for a bubble that flips below), so it must not be
        # clamped then.
        if self.brain.dragging:
            wy = max(v.top(), min(wy, v.bottom() - self.cat_y - self.fh))
        if self._window_pos != (wx, wy):
            self._window_pos = (wx, wy)
            self.move(wx, wy)

    # ------------------------------------------------------------------
    # frame loop
    def _tick(self) -> None:
        now = time.monotonic()
        dt = max(0.0, min(now - self._last_tick, 0.1))
        self._last_tick = now
        cursor = QCursor.pos()
        line_y = self._line_y_for(self.brain.pos[0])
        # While she is actually deleting files, keep her munching visibly.
        if self._eating and not (self.focus is not None and self.focus.active):
            if now >= self._eat_next_react:
                self._eat_next_react = now + 1.4
                self.brain.react("lick_paw", "Nom nom...", now, duration=1.4)
                self._eat_until = now + 1.3
        view = self.brain.update(now, cursor, self._anchor_bounds(), dt, line_y)
        if self.focus is not None and self.focus.active:
            self.brain.focus_lock = self.focus.mode == "focus"
            countdown = self._format_time(self.focus.remaining())
            view.bubble = countdown
            self.setToolTip(f"Lilly: {self.focus.mode} {countdown}")
        else:
            self.brain.focus_lock = False
            self.setToolTip("")
        self._apply_view(view)
        self._move_to_anchor(view.anchor_x, view.anchor_y)

        # Idle reminders only while the PC is actually in use.
        if self.focus is not None and now - self._last_reminder_check >= 1.0:
            self._last_reminder_check = now
            try:
                self.focus.check_reminders(now - self.brain.last_move_time < 60.0)
            except Exception as exc:  # noqa: BLE001
                log_exc("reminder check", exc)

        # Healthy-habit feeding checks run occasionally, never every frame.
        interval = float(self.config.get("stats", {}).get("check_interval_minutes", 30)) * 60.0
        if now - self._last_env_check >= interval:
            self._last_env_check = now
            self._check_environment()

        if (
            now < self._flash_until
            or now < self._eat_until
            or now < self._sad_until
            or self._eating
            or (self.focus is not None and self.focus.active)
        ):
            self.update()

        # Keep Lilly genuinely above other applications, not just top-most at
        # startup.  The Win32 call re-applies WS_EX_TOPMOST in place (no move,
        # no resize, no activation), so she never jumps or steals focus.
        if IS_WINDOWS and now - self._last_z_raise >= Z_RAISE_INTERVAL:
            self._last_z_raise = now
            self._reassert_topmost()

        if STATE_LOG:
            try:
                with open(STATE_LOG, "a", encoding="utf-8") as fh:
                    fh.write(
                        f"{now:.3f} {view.state} {view.anim} mirror={int(view.mirror)} "
                        f"facing={self.brain.facing} x={view.anchor_x:.1f} "
                        f"y={view.anchor_y:.1f} line={line_y:.1f} "
                        f"cursor={cursor.x()},{cursor.y()} bubble={view.bubble or ''}\n"
                    )
            except OSError:
                pass

    def _reassert_topmost(self, force: bool = False) -> None:
        """Put Lilly back above other windows without activating her."""
        if not IS_WINDOWS:
            return
        # Let an open menu or toolbox stay above her until it closes, unless
        # we are restoring her right after a screenshot.
        if not force:
            if self._menu is not None and self._menu.isVisible():
                return
            if self._toolbox is not None and self._toolbox.isVisible():
                return
        try:
            _user32.SetWindowPos(
                wintypes.HWND(int(self.winId())),
                wintypes.HWND(HWND_TOPMOST),
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
        except (OSError, TypeError, ValueError):
            # Non-critical: Qt's WindowStaysOnTopHint is still in place.
            pass

    def _apply_view(self, view: PetView) -> None:
        image = self.sprites.frame(view.anim, view.index, self.scale, view.mirror)
        image_changed = image is not self._image
        bubble_changed = view.bubble != self._bubble
        self._image = image
        self._bubble = view.bubble
        self._state = view.state
        self._view = view
        if image_changed or bubble_changed:
            if not IS_WINDOWS:
                self._update_mask()
            self.update()

    def _update_mask(self) -> None:
        """Non-Windows fallback: a window mask gives per-pixel clicks."""
        if self._image is None:
            self.setMask(QRegion())
            return
        region = QRegion()
        for r in self.sprites.opaque_runs(self._image):
            region = region.united(QRegion(r.translated(self.cat_x, self.cat_y)))
        if self._bubble:
            region = region.united(QRegion(self._bubble_rect()))
        self.setMask(region)

    # ------------------------------------------------------------------
    # painting
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
        if self._image is not None:
            painter.drawImage(self.cat_x, self.cat_y, self._image)
        if self._bubble:
            self._draw_bubble(painter)

        now = time.monotonic()
        if now < self._eat_until:
            self._draw_eat(painter, now)
        if now < self._sad_until:
            self._draw_sad(painter)
        if now < self._flash_until:
            left = max(0.0, min(1.0, (self._flash_until - now) / 0.22))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 240, 250, int(210 * left)))
            painter.drawRect(self.cat_rect)
        painter.end()

    def _draw_eat(self, painter: QPainter, now: float) -> None:
        """Tiny pink 'nom' crumbs near her mouth while she eats."""
        u = max(2, round(self.scale * 2))
        phase = int(now * 8) % 3
        mx = self.cat_x + self.fw // 2 + (6 if self.brain.facing >= 0 else -6) * u
        my = self.cat_y + round(self.fh * 0.62)
        painter.setPen(Qt.NoPen)
        crumbs = [
            QColor(255, 145, 195),
            QColor(255, 190, 220),
            QColor(225, 85, 150),
        ]
        for i in range(3):
            dx = (i - 1) * u * 2
            bob = ((phase + i) % 3) * u
            painter.setBrush(crumbs[i])
            painter.drawRect(QRect(mx + dx, my - bob - u, u, u))

    def _draw_sad(self, painter: QPainter) -> None:
        u = max(3, round(self.scale * 2))
        x = self.cat_x + self.fw // 2 - u
        y = self.cat_y + round(self.fh * 0.32)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(120, 190, 255))
        painter.drawRect(QRect(x, y, u, u * 2))

    def _bubble_font(self) -> QFont:
        return QFont("Consolas", self.bubble_font_pt, QFont.Bold)

    def _bubble_below(self, height: int) -> bool:
        """True when there is no room above the cat (cursor near the top edge)."""
        above_y = self.cat_y + 8 - height
        point = self.mapToGlobal(QPoint(self.cat_x + self.fw // 2, self.cat_y))
        screen = QGuiApplication.screenAt(point) or self.screen()
        if screen is None:
            return False
        return self.mapToGlobal(QPoint(0, above_y)).y() < screen.geometry().top()

    def _bubble_rect(self) -> QRect:
        text = self._bubble or ""
        fm = QFontMetrics(self._bubble_font())
        tw = fm.horizontalAdvance(text)
        bh = fm.height() + 12
        bw = max(46, tw + 18)
        bx = max(2, min(self.cat_x + self.fw // 2 - bw // 2, self.win_w - bw - 2))
        if self._bubble_below(bh):
            by = self.cat_y + self.fh + 8
        else:
            by = max(2, self.cat_y + 8 - bh)
        return QRect(bx, by, bw, bh)

    def _draw_bubble(self, painter: QPainter) -> None:
        text = self._bubble or ""
        rect = self._bubble_rect()
        below = self._bubble_below(rect.height())
        painter.setFont(self._bubble_font())

        # pixel shadow + pink body
        painter.setPen(Qt.NoPen)
        painter.setBrush(BUBBLE_SHADOW)
        painter.drawRect(rect.translated(2, 2))
        painter.setBrush(BUBBLE_BG)
        painter.setPen(QPen(BUBBLE_BORDER, 2))
        painter.drawRect(rect)

        # little tail pointing at the cat
        cx = rect.center().x()
        if below:
            tail = QPolygon(
                [
                    QPoint(cx - 5, rect.top()),
                    QPoint(cx + 5, rect.top()),
                    QPoint(cx, rect.top() - 6),
                ]
            )
            painter.setBrush(BUBBLE_BG)
            painter.drawPolygon(tail)
            painter.setPen(QPen(BUBBLE_BORDER, 2))
            painter.drawLine(cx - 5, rect.top(), cx, rect.top() - 6)
            painter.drawLine(cx + 5, rect.top(), cx, rect.top() - 6)
        else:
            tail = QPolygon(
                [
                    QPoint(cx - 5, rect.bottom()),
                    QPoint(cx + 5, rect.bottom()),
                    QPoint(cx, rect.bottom() + 6),
                ]
            )
            painter.setBrush(BUBBLE_BG)
            painter.drawPolygon(tail)
            painter.setPen(QPen(BUBBLE_BORDER, 2))
            painter.drawLine(cx - 5, rect.bottom(), cx, rect.bottom() + 6)
            painter.drawLine(cx + 5, rect.bottom(), cx, rect.bottom() + 6)

        painter.setPen(BUBBLE_TEXT)
        painter.drawText(rect, Qt.AlignCenter, text)

    # ------------------------------------------------------------------
    # Windows per-pixel hit testing
    def nativeEvent(self, eventType, message):
        if not IS_WINDOWS:
            return super().nativeEvent(eventType, message)
        try:
            if bytes(eventType) not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                return super().nativeEvent(eventType, message)
        except Exception:
            return super().nativeEvent(eventType, message)

        try:
            msg = wintypes.MSG.from_address(int(message))
        except Exception:
            return super().nativeEvent(eventType, message)

        if DEBUG_HIT and msg.message in (WM_NCHITTEST, WM_MOUSEACTIVATE):
            if msg.message == WM_NCHITTEST:
                x = ctypes.c_short(msg.lParam & 0xFFFF).value
                y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                local = self._screen_to_local(msg.hWnd, x, y)
                print(
                    f"HIT screen=({x},{y}) local=({local.x()},{local.y()}) "
                    f"image={self._image is not None} pos={self.pos().toTuple()} "
                    f"opaque={self._is_opaque(local)}",
                    flush=True,
                )

        if msg.message == WM_MOUSEACTIVATE:
            # Clicking the cat should not steal keyboard focus from the real app.
            return True, MA_NOACTIVATE

        if msg.message == WM_NCHITTEST:
            x = ctypes.c_short(msg.lParam & 0xFFFF).value
            y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
            local = self._screen_to_local(msg.hWnd, x, y)
            if not self._is_opaque(local):
                return True, HTTRANSPARENT
        return super().nativeEvent(eventType, message)

    def _screen_to_local(self, hwnd, x: int, y: int) -> QPoint:
        """Convert physical screen pixels from WM_NCHITTEST to Qt logical pixels."""
        dpr = self.devicePixelRatioF() or 1.0
        pt = wintypes.POINT(x, y)
        try:
            if _user32.ScreenToClient(wintypes.HWND(hwnd), ctypes.byref(pt)):
                return QPoint(int(round(pt.x / dpr)), int(round(pt.y / dpr)))
        except Exception:
            pass
        return self.mapFromGlobal(QPoint(int(round(x / dpr)), int(round(y / dpr))))

    def _is_opaque(self, local: QPoint) -> bool:
        if self._image is None:
            return False
        if not self.cat_rect.contains(local):
            return False
        ix = local.x() - self.cat_x
        iy = local.y() - self.cat_y
        if ix < 0 or iy < 0 or ix >= self._image.width() or iy >= self._image.height():
            return False
        return self._image.pixelColor(ix, iy).alpha() > 0

    # ------------------------------------------------------------------
    # mouse / menu
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self._dragging = False
            self._press_pos = event.globalPosition().toPoint()
            self._press_time = time.monotonic()
            self.setCursor(Qt.ClosedHandCursor if self._dragging else Qt.OpenHandCursor)
            event.accept()
            return
        if event.button() == Qt.RightButton:
            self._show_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not (event.buttons() & Qt.LeftButton) or not self._pressed:
            return super().mouseMoveEvent(event)
        g = event.globalPosition().toPoint()
        if not self._dragging and (g - self._press_pos).manhattanLength() > 5:
            self._dragging = True
            self._click_timer.stop()
            self._last_click_release = 0.0
            self.setCursor(Qt.ClosedHandCursor)
            self.brain.start_drag(self._press_pos)
        if self._dragging:
            self.brain.drag_to(g)
            self._tick()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._pressed:
            if self._dragging:
                # A drag is never a click, and never a double-click.
                self.brain.end_drag()
                self._click_timer.stop()
                self._last_click_release = 0.0
            else:
                now = time.monotonic()
                if 0 < now - self._last_click_release <= self._double_click_ms / 1000.0:
                    self._click_timer.stop()
                    self._last_click_release = 0.0
                    self._open_toolbox()
                else:
                    self._last_click_release = now
                    self._click_timer.start(self._double_click_ms)
            self._pressed = False
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _single_click_pet(self) -> None:
        self._last_click_release = 0.0
        accepted = True
        try:
            accepted = bool(self.stats.pet())
        except Exception as exc:  # noqa: BLE001
            log_exc("pet stats", exc)
        # The happy sprite already contains hearts; no extra hearts are drawn.
        self.brain.click(purr=accepted)
        low = self._low_stat()
        if low:
            self._sad_until = time.monotonic() + 1.6
        self.update()

    def _cat_center_global(self) -> QPoint:
        return self.mapToGlobal(QPoint(self.cat_x + self.fw // 2, self.cat_y + self.fh // 2))

    def _open_toolbox(self, global_pos: QPoint | None = None) -> None:
        if self._toolbox is None:
            self._toolbox = ToolboxPopup(
                self.config,
                {
                    "cleanup": self._action_cleanup,
                    "focus_start": self._action_focus_start,
                    "focus_break": self._action_focus_break,
                    "focus_stop": self._action_focus_stop,
                    "screenshot_full": self._action_screenshot_full,
                    "screenshot_region": self._action_screenshot_region,
                    "notes": self._action_notes,
                    "stats": self._action_stats,
                    "feed": self._action_feed,
                    "favorite": self._action_favorite,
                },
            )
        if self._toolbox.isVisible():
            self._toolbox.close()
            return
        self._toolbox.place_near(global_pos or self._cat_center_global())
        self._toolbox.show()
        self._toolbox.raise_()
        self.brain.react("sit_look_up", "What can I do?", time.monotonic(), duration=1.6)

    def _low_stat(self) -> bool:
        try:
            low = float(self.config.get("stats", {}).get("thresholds", {}).get("low_stat_threshold", 35))
            return any(float(v) < low for v in self.stats.values.values())
        except Exception:
            return False

    def _show_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(MENU_QSS)

        def add(label: str, callback) -> None:
            action = QAction(label, menu)
            action.triggered.connect(callback)
            menu.addAction(action)

        title_action = QAction(f"* {self.name} *", menu)
        title_action.setEnabled(False)
        menu.addAction(title_action)
        menu.addSeparator()

        # Flat, direct actions: one click does the work, with her reaction.
        add("Lilly's toolbox", lambda checked=False: self._open_toolbox(global_pos))
        add("Clean up", self._action_cleanup)
        focus_cfg = self.config.get("focus", {}) or {}
        add(f"Focus {focus_cfg.get('focus_minutes', 25):g} min", self._action_focus_start)
        add(
            f"Short break {focus_cfg.get('short_break_minutes', 5):g} min",
            self._action_focus_break,
        )
        add("Stop timer", self._action_focus_stop)
        add("Screenshot: full", self._action_screenshot_full)
        add("Select region", self._action_screenshot_region)
        add("Notes", self._action_notes)
        add("Stats", self._action_stats)
        add("Feed me", self._action_feed)

        for entry in self.config.get("favorites", []) or []:
            add(
                f"* {entry.get('name', 'Favourite')}",
                lambda checked=False, e=entry: self._action_favorite(e),
            )

        menu.addSeparator()
        add("Sleep now", lambda checked=False: self.brain.sleep_now())
        add("Roll over", lambda checked=False: self.brain.roll_over())

        menu.addSeparator()
        mute_action = QAction("Mute sounds", menu, checkable=True)
        mute_action.setChecked(self.sound.muted if self.sound else False)
        mute_action.toggled.connect(self._set_muted)
        menu.addAction(mute_action)

        follow_action = QAction("Follow cursor", menu, checkable=True)
        follow_action.setChecked(self.brain.follow_enabled)
        follow_action.toggled.connect(lambda checked: self._set_follow(checked))
        menu.addAction(follow_action)

        menu.addSeparator()
        add("Quit", QApplication.quit)

        self._menu = menu
        menu.exec(global_pos)
        self._menu = None

    def _set_muted(self, muted: bool) -> None:
        if self.sound is not None:
            self.sound.set_muted(muted)

    def _set_follow(self, checked: bool) -> None:
        if checked != self.brain.follow_enabled:
            self.brain.toggle_follow()

    # ------------------------------------------------------------------
    # toolbox / menu actions
    def _friendly_error(self, context: str, exc: BaseException) -> None:
        log_exc(context, exc)
        self.brain.react("sit_look_up", "Oops, try that again?", time.monotonic(), duration=2.0)

    def _celebrate_eat(self, duration: float = 1.2) -> None:
        """Show the little pixel 'nom' crumbs when she eats or is fed."""
        self._eat_until = time.monotonic() + duration
        self.update()

    def _action_cleanup(self) -> None:
        if not self.cleanup.enabled:
            self.brain.react("sit_look_up", "Cleanup is off in config.", time.monotonic(), duration=2.2)
            return
        if self._cleanup_thread is not None and self._cleanup_thread.isRunning():
            self.brain.react("sit_look_up", "I'm still scanning!", time.monotonic(), duration=1.8)
            return
        self._cleanup_plan = None
        self.brain.react("sit_look_up", "Scanning...", time.monotonic(), duration=2.0)
        self._start_cleanup("scan")

    def _start_cleanup(self, action: str, plan: dict | None = None) -> None:
        thread = QThread(self)
        worker = CleanupWorker(self.cleanup, action, plan)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._cleanup_finished)
        worker.failed.connect(self._cleanup_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._cleanup_thread = thread
        self._cleanup_worker = worker
        thread.start()

    def _cleanup_failed(self, message: str) -> None:
        self._eating = False
        log_exc("cleanup worker", RuntimeError(message))
        action = getattr(self._cleanup_worker, "action", "scan")
        text = "Clean didn't work." if action == "clean" else "Scan didn't work."
        self.brain.react("sit_look_up", text, time.monotonic(), duration=2.2)

    def _cleanup_finished(self, payload: dict) -> None:
        action = payload.get("action")
        result = payload.get("result", {}) or {}
        if action == "scan":
            total = float(result.get("total_bytes", 0) or 0)
            self._cleanup_plan = result
            if total <= 0:
                self.brain.react(
                    "happy", "Nothing to clean, you're tidy!", time.monotonic(), duration=2.4
                )
                return
            self.brain.react(
                "meow", f"I can free {human_bytes(total)}!", time.monotonic(), duration=2.0
            )
            dialog = CleanupDialog(result, self)
            dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowStaysOnTopHint)
            if dialog.exec() == QDialog.Accepted:
                # She visibly munches while the real deletion runs in the worker.
                self._eating = True
                self._eat_next_react = 0.0
                self.brain.react("lick_paw", "Nom nom...", time.monotonic(), duration=1.4)
                self._celebrate_eat(1.3)
                self._start_cleanup("clean", result)
            else:
                self.brain.react("sit_look_up", "Maybe later!", time.monotonic(), duration=1.8)
            return

        self._eating = False
        deleted = float(result.get("deleted_bytes", 0) or 0)
        failures = result.get("failed") or []
        if deleted > 0:
            try:
                self.stats.add_gb_freed(deleted / (1024.0 ** 3))
                amount = float(
                    self.config.get("stats", {})
                    .get("feed_amount", {})
                    .get("cleanup", 25.0)
                )
                self.stats.feed(amount, "cleanup")
            except Exception as exc:  # noqa: BLE001
                log_exc("cleanup stats", exc)
            self.brain.react(
                "happy", f"I freed {human_bytes(deleted)}! Yum!", time.monotonic(), duration=2.8
            )
            self._celebrate_eat(1.4)
            if self.sound is not None:
                self.sound.play_alert()
        else:
            self.brain.react(
                "happy", "Nothing to clean, you're tidy!", time.monotonic(), duration=2.4
            )
        if failures:
            log_exc("cleanup skipped entries", RuntimeError(f"{len(failures)} file(s) skipped"))

    def _action_focus_start(self) -> None:
        if self.focus.active:
            self.brain.react("sit_look_up", "A timer is already running!", time.monotonic(), duration=1.8)
            return
        self.focus.start_focus()

    def _action_focus_break(self) -> None:
        if self.focus.active:
            self.brain.react("sit_look_up", "A timer is already running!", time.monotonic(), duration=1.8)
            return
        self.focus.start_break()

    def _action_focus_stop(self) -> None:
        if not self.focus.active:
            self.brain.react("sit_look_up", "No timer running.", time.monotonic(), duration=1.6)
            return
        self.focus.stop()
        self.brain.focus_lock = False
        self.brain._wake(time.monotonic())
        self.brain.react("sit_look_up", "Timer stopped.", time.monotonic(), duration=1.8)
        self.setToolTip("")

    def _action_screenshot_full(self) -> None:
        try:
            image = self.helpers.capture_full_image(self)
        except Exception as exc:  # noqa: BLE001
            self._friendly_error("full screenshot", exc)
            self._reassert_topmost(force=True)
            return
        self._show_screenshot_preview(image)

    def _action_screenshot_region(self) -> None:
        try:
            image = self.helpers.capture_region_image(self)
        except Exception as exc:  # noqa: BLE001
            self._friendly_error("region screenshot", exc)
            self._reassert_topmost(force=True)
            return
        if image is None:
            self.brain.react("sit_look_up", "No region selected.", time.monotonic(), duration=1.6)
            self._reassert_topmost(force=True)
            return
        self._show_screenshot_preview(image)

    def _show_screenshot_preview(self, image) -> None:
        """Let the user see the capture and choose Save or Don't save.

        Lilly stays visible and top-most no matter which button is pressed.
        """
        self._reassert_topmost(force=True)
        dialog = ScreenshotPreviewDialog(image, self)
        dialog.place_near(self._cat_center_global())
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowStaysOnTopHint)
        dialog.exec()
        choice = dialog.choice
        self._reassert_topmost(force=True)
        if choice in ("save", "save_open"):
            try:
                self.helpers.save_image(image)
            except Exception as exc:  # noqa: BLE001
                self._friendly_error("screenshot save", exc)
                return
            self.brain.react("pounce", "Got it!", time.monotonic(), duration=1.6)
            self._flash_until = time.monotonic() + 0.22
            self.update()
            if choice == "save_open":
                self.helpers.open_screenshots_folder()
                self._reassert_topmost(force=True)
        else:
            self.brain.react("sit_look_up", "No screenshot saved.", time.monotonic(), duration=1.6)
            self._reassert_topmost(force=True)

    def _action_notes(self) -> None:
        try:
            self.helpers.open_notes()
        except Exception as exc:  # noqa: BLE001
            self._friendly_error("notes", exc)
            return
        self.brain.react("lick_paw", "Note taken!", time.monotonic(), duration=1.6)

    def _action_favorite(self, entry: dict) -> None:
        try:
            opened = open_favorite(entry)
        except Exception as exc:  # noqa: BLE001
            self._friendly_error("favorite", exc)
            return
        name = str(entry.get("name", "Favourite"))
        if opened:
            self.brain.react("pounce", f"Opening {name}!", time.monotonic(), duration=1.8)
        else:
            self.brain.react("sit_look_up", f"Can't open {name}.", time.monotonic(), duration=2.0)

    def _action_stats(self) -> None:
        try:
            if self._stats_window is None:
                self._stats_window = StatsWindow(self.stats)
            self._stats_window.refresh()
            self._stats_window.show()
            self._stats_window.raise_()
        except Exception as exc:  # noqa: BLE001
            self._friendly_error("stats window", exc)
            return
        self.brain.react("happy", self.stats.mood(), time.monotonic(), duration=2.0)

    def _action_feed(self) -> None:
        self.brain.react("lick_paw", "Yum, help me feed!", time.monotonic(), duration=2.2)
        box = QMessageBox(self)
        box.setWindowTitle("How to feed Lilly")
        box.setIcon(QMessageBox.Information)
        box.setText(
            "Lilly eats good laptop habits:\n\n"
            "- clean temporary files with me\n"
            "- keep plenty of free disk space\n"
            "- restart your PC once in a while\n"
            "- stay plugged in or keep the battery healthy\n"
            "- finish a focus session\n\n"
            "No guilt, no billing - just a little game."
        )
        apply_pink_theme(box, "QMessageBox QPushButton { text-align: center; }")
        box.setWindowFlags(box.windowFlags() | Qt.WindowStaysOnTopHint)
        box.addButton(QMessageBox.Ok)
        QTimer.singleShot(9000, box.accept)
        box.exec()

    def _check_environment(self) -> None:
        thresholds = (self.config.get("stats", {}) or {}).get("thresholds", {}) or {}
        amounts = (self.config.get("stats", {}) or {}).get("feed_amount", {}) or {}
        fed = []
        try:
            free_gb = shutil.disk_usage(Path.home()).free / (1024.0 ** 3)
            if free_gb >= float(thresholds.get("free_disk_gb", 20)):
                if self.stats.feed(float(amounts.get("free_disk", 10)), "free_disk"):
                    fed.append("Yum, roomy disk!")
        except Exception as exc:  # noqa: BLE001
            log_exc("free disk check", exc)

        if IS_WINDOWS:
            try:
                uptime_h = _kernel32.GetTickCount64() / 3600000.0
                if uptime_h <= float(thresholds.get("max_uptime_hours", 24)):
                    if self.stats.feed(float(amounts.get("uptime", 10)), "uptime"):
                        fed.append("Yum, fresh start!")
            except Exception as exc:  # noqa: BLE001
                log_exc("uptime check", exc)
            try:
                status = SYSTEM_POWER_STATUS()
                if _kernel32.GetSystemPowerStatus(ctypes.byref(status)):
                    plugged = status.ACLineStatus == 1
                    percent = int(status.BatteryLifePercent)
                    healthy = plugged or percent >= int(thresholds.get("healthy_battery_percent", 60))
                    if healthy and self.stats.feed(float(amounts.get("battery", 10)), "battery"):
                        fed.append("Yum, healthy battery!")
            except Exception as exc:  # noqa: BLE001
                log_exc("battery check", exc)

        if fed:
            self.brain.react("lick_paw", fed[0], time.monotonic(), duration=1.8)
            self._celebrate_eat(1.2)
            if self.sound is not None:
                self.sound.play_purr()

    def closeEvent(self, event) -> None:
        self.timer.stop()
        self._click_timer.stop()
        if self.focus is not None:
            try:
                self.focus.stop()
            except Exception:
                pass
        try:
            self.stats.save()
        except Exception:
            pass
        if self._cleanup_thread is not None and self._cleanup_thread.isRunning():
            self._cleanup_thread.quit()
        super().closeEvent(event)

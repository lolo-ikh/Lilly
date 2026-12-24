from __future__ import annotations

import random
import time
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer


_DEFAULT_REMINDERS = [
    "Drink some water!",
    "Stretch your back!",
    "Look away from the screen for 20 seconds!",
]


class FocusTimer:
    """Pure focus/break timer logic with injectable clock for tests."""

    def __init__(self, config: dict | None = None):
        config = config or {}
        focus_cfg = config.get("focus", {}) if isinstance(config.get("focus", {}), dict) else {}

        self._focus_minutes = float(focus_cfg.get("focus_minutes", 25))
        self._short_break_minutes = float(focus_cfg.get("short_break_minutes", 5))
        self._long_break_minutes = float(focus_cfg.get("long_break_minutes", 15))
        self._long_break_every = int(focus_cfg.get("long_break_every", 4))
        self._pomodoro = bool(focus_cfg.get("pomodoro", False))

        focus_seconds = focus_cfg.get("focus_seconds", None)
        break_seconds = focus_cfg.get("break_seconds", None)
        self._focus_seconds_override = float(focus_seconds) if focus_seconds is not None else None
        self._break_seconds_override = float(break_seconds) if break_seconds is not None else None

        self._mode: str | None = None
        self._active = False
        self._end_time: float = 0.0
        self._round = 0
        self._current_break_long = False

    def _now(self, now: float | None) -> float:
        return time.monotonic() if now is None else float(now)

    def _focus_duration(self) -> float:
        if self._focus_seconds_override is not None:
            return max(0.0, self._focus_seconds_override)
        return max(0.0, self._focus_minutes * 60.0)

    def _break_duration(self, long: bool) -> float:
        if self._break_seconds_override is not None:
            return max(0.0, self._break_seconds_override)
        minutes = self._long_break_minutes if long else self._short_break_minutes
        return max(0.0, minutes * 60.0)

    def start_focus(self, now: float | None = None) -> None:
        now = self._now(now)
        self._mode = "focus"
        self._active = True
        self._current_break_long = False
        self._end_time = now + self._focus_duration()

    def start_break(self, now: float | None = None, long: bool = False) -> None:
        now = self._now(now)
        self._mode = "break"
        self._active = True
        self._current_break_long = bool(long)
        self._end_time = now + self._break_duration(self._current_break_long)

    def stop(self) -> None:
        self._mode = None
        self._active = False
        self._end_time = 0.0
        self._current_break_long = False

    def update(self, now: float | None = None) -> list[dict]:
        now = self._now(now)
        if not self._active or self._mode is None:
            return []
        if now < self._end_time:
            return []

        events: list[dict] = []
        if self._mode == "focus":
            self._round += 1
            events.append({"type": "complete", "mode": "focus"})
            if self._pomodoro:
                long_break = self._long_break_every > 0 and (self._round % self._long_break_every == 0)
                self.start_break(now=now, long=long_break)
                events.append({"type": "started", "mode": "break", "long": bool(long_break)})
            else:
                self.stop()
            return events

        # break completion
        was_long = bool(self._current_break_long)
        events.append({"type": "complete", "mode": "break", "long": was_long})
        if self._pomodoro:
            self.start_focus(now=now)
            events.append({"type": "started", "mode": "focus"})
        else:
            self.stop()
        return events

    def remaining(self, now: float | None = None) -> float:
        if not self._active:
            return 0.0
        now = self._now(now)
        return max(0.0, self._end_time - now)

    @property
    def active(self) -> bool:
        return self._active

    @property
    def mode(self) -> str | None:
        return self._mode

    @property
    def round(self) -> int:
        return self._round


class FocusManager(QObject):
    """Qt wrapper around FocusTimer with 1-second ticking and idle reminders."""

    def __init__(self, config: dict | None = None, callbacks: dict | None = None):
        super().__init__()
        config = config or {}
        focus_cfg = config.get("focus", {}) if isinstance(config.get("focus", {}), dict) else {}

        self._timer = FocusTimer(config)
        self._callbacks: dict[str, Callable[..., Any]] = dict(callbacks or {})

        self._reminders_enabled = bool(focus_cfg.get("reminders_enabled", True))
        self._reminder_interval = max(0.0, float(focus_cfg.get("reminder_interval_minutes", 45)) * 60.0)
        reminders = focus_cfg.get("reminders", _DEFAULT_REMINDERS)
        if isinstance(reminders, list) and reminders:
            self._reminders = [str(r) for r in reminders]
        else:
            self._reminders = list(_DEFAULT_REMINDERS)
        self._next_reminder: float | None = None

        self._qtimer = QTimer(self)
        self._qtimer.setInterval(1000)
        self._qtimer.timeout.connect(self._on_timeout)

    def _emit(self, name: str, *args: Any) -> None:
        cb = self._callbacks.get(name)
        if not callable(cb):
            return
        try:
            cb(*args)
        except Exception:
            # Swallow callback errors so Lilly never crashes.
            return

    def _dispatch_event(self, event: dict) -> None:
        etype = event.get("type")
        mode = event.get("mode")
        long = bool(event.get("long", False))
        if etype == "complete":
            self._emit("on_complete", mode, long)
        elif etype == "started":
            self._emit("on_start", mode, long)
        elif etype == "reminder":
            text = event.get("text", "")
            self._emit("on_reminder", str(text))

    def _on_timeout(self) -> None:
        now = time.monotonic()
        events = self._timer.update(now)
        for event in events:
            self._dispatch_event(event)

        # Emit tick about once per second while active. If the timer stopped
        # (non-pomodoro completion), emit a final zero tick for the completed mode.
        if self._timer.active:
            self._emit("on_tick", self._timer.remaining(now), self._timer.mode)
            return

        # No active timer: stop ticking.
        if self._qtimer.isActive():
            self._qtimer.stop()
        # If we just emitted completion events, provide a terminal tick.
        if events:
            last_mode = None
            for ev in reversed(events):
                if ev.get("type") == "complete":
                    last_mode = ev.get("mode")
                    break
            if last_mode is not None:
                self._emit("on_tick", 0.0, last_mode)

    def start_focus(self) -> None:
        self._timer.start_focus()
        if not self._qtimer.isActive():
            self._qtimer.start()
        # Starting a focus session pauses reminder cadence until idle again.
        self._next_reminder = None
        self._emit("on_start", "focus", False)
        self._emit("on_tick", self._timer.remaining(), self._timer.mode)

    def start_break(self, long: bool = False) -> None:
        is_long = bool(long)
        self._timer.start_break(long=is_long)
        if not self._qtimer.isActive():
            self._qtimer.start()
        self._next_reminder = None
        self._emit("on_start", "break", is_long)
        self._emit("on_tick", self._timer.remaining(), self._timer.mode)

    def stop(self) -> None:
        mode = self._timer.mode
        self._timer.stop()
        if self._qtimer.isActive():
            self._qtimer.stop()
        self._next_reminder = None
        # No completion callback on manual stop; emit a terminal tick for UI sync.
        if mode is not None:
            self._emit("on_tick", 0.0, None)

    def check_reminders(self, active: bool, now: float | None = None) -> None:
        if not self._reminders_enabled:
            return
        now = time.time() if now is None else float(now)
        # Reminders only while PC is in use and no focus/break timer is running.
        if (not active) or self._timer.active:
            self._next_reminder = now + self._reminder_interval
            return
        if self._next_reminder is None:
            self._next_reminder = now + self._reminder_interval
            return
        if now >= self._next_reminder:
            text = random.choice(self._reminders) if self._reminders else random.choice(_DEFAULT_REMINDERS)
            self._next_reminder = now + self._reminder_interval
            self._emit("on_reminder", text)

    def remaining(self) -> float:
        return self._timer.remaining()

    @property
    def active(self) -> bool:
        return self._timer.active

    @property
    def mode(self) -> str | None:
        return self._timer.mode

    @property
    def round(self) -> int:
        return self._timer.round

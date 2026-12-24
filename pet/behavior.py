"""Lilly's behaviour state machine.

Lilly lives on the taskbar line: her feet always rest on the top edge of the
Windows taskbar, and she only ever moves left and right along that line.

The controller is deliberately Qt-free (except for ``QPoint``) so it is easy
to test and extend.  Add a new animation by adding it to config.json, then add
a state or an idle/play choice below.

Coordinate model
----------------
``self.pos[0]`` is the horizontal anchor (centre of the cat).
``self.pos[1]`` is the taskbar line (the y where her feet rest).  It is only
different from the line while she is being dragged; releasing the mouse snaps
her back down onto it.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

from PySide6.QtCore import QPoint


@dataclass
class PetView:
    anim: str
    index: int
    mirror: bool
    anchor_x: float
    anchor_y: float
    bubble: str | None
    state: str


@dataclass
class AnimMeta:
    name: str
    frames: int
    fps: float
    loop: bool


#: Animations she plays when the cursor is down near the taskbar with her.
PLAY_ACTIONS = ("pounce", "happy", "roll_over", "lick_paw", "meow")
PLAY_WEIGHTS = (30, 25, 15, 15, 15)


class PetBrain:
    """Taskbar-anchored following, playtime, idle actions and sleeping."""

    def __init__(
        self,
        config: dict,
        start_pos: tuple[float, float] | None = None,
        on_meow=None,
        on_purr=None,
        stats=None,
    ):
        self.config = config
        self.behavior = config["behavior"]
        self.bubble_cfg = config.get("bubble", {})
        self.animations: dict[str, AnimMeta] = {}
        for name, meta in config["animations"].items():
            self.animations[name] = AnimMeta(
                name=name,
                frames=int(meta.get("frames", 1)),
                fps=float(meta.get("fps", 8)),
                loop=bool(meta.get("loop", True)),
            )
        self.on_meow = on_meow
        self.on_purr = on_purr
        self.stats = stats
        self.focus_lock = False  # true while a focus session is running
        self.rng = random.Random()

        px, py = start_pos if start_pos else (500.0, 500.0)
        self.pos = [float(px), float(py)]
        self.line_y = float(py)
        self.facing = 1
        self.follow_enabled = True
        self.state = "idle"
        self.anim_name = "idle_sit"
        self.anim_start = time.monotonic()

        self.bounds: tuple[float, float] | None = None

        now = time.monotonic()
        self.last_cursor = QPoint(int(px), int(py))
        self.last_cursor_time = now
        self.last_move_time = now
        self.cursor_speed = 0.0

        self.idle_next = now + self._uniform(
            self.behavior.get("idle_action_min", 5.0),
            self.behavior.get("idle_action_max", 12.0),
        )
        self.meow_next = now + self._uniform(
            self.behavior.get("meow_min", 30.0), self.behavior.get("meow_max", 120.0)
        )
        self.play_ready_at = 0.0
        self._last_stats_check = 0.0
        self.distract_next = now + self._uniform(
            self.behavior.get("distract_min", 8.0),
            self.behavior.get("distract_max", 18.0),
        )

        self.action_name: str | None = None
        self.action_end = 0.0
        self.action_target_x: float | None = None

        self.drag_offset = (0.0, 0.0)
        self.dragging = False

        self.bubble_text: str | None = None
        self.bubble_until = 0.0
        self._last_idle_choice: str | None = None
        self._first_update = True

    # ------------------------------------------------------------------
    # helpers
    def _uniform(self, a: float, b: float) -> float:
        return self.rng.uniform(float(a), float(b))

    def _stat_threshold(self, name: str, default: float) -> float:
        stats_cfg = self.config.get("stats", {}) or {}
        thresholds = stats_cfg.get("thresholds", {}) or {}
        try:
            return float(thresholds.get(name, default))
        except (TypeError, ValueError):
            return float(default)

    def _meta(self, name: str) -> AnimMeta:
        return self.animations.get(name, AnimMeta(name, 1, 8, True))

    def _set_anim(self, name: str, now: float) -> None:
        if name not in self.animations:
            name = "idle_sit"
        if name != self.anim_name:
            self.anim_name = name
            self.anim_start = now

    def _clamp_x(self) -> None:
        if not self.bounds:
            return
        minx, maxx = self.bounds
        self.pos[0] = min(max(self.pos[0], minx), maxx)

    def set_bounds(self, bounds) -> None:
        """Horizontal walk limits.  Accepts (min_x, max_x) or a legacy 4-tuple."""
        if bounds is None:
            self.bounds = None
            return
        self.bounds = (float(bounds[0]), float(bounds[1]))
        self._clamp_x()

    def set_line(self, y: float) -> None:
        """Set the taskbar line (her feet baseline)."""
        self.line_y = float(y)
        if not self.dragging:
            self.pos[1] = float(y)

    def set_position(self, x: float, y: float | None = None) -> None:
        self.pos[0] = float(x)
        self.pos[1] = float(self.line_y if y is None else y)
        self._clamp_x()

    @property
    def distance_to_cursor(self) -> float:
        return math.hypot(self.last_cursor.x() - self.pos[0], self.last_cursor.y() - self.pos[1])

    @property
    def horizontal_gap(self) -> float:
        return abs(self.last_cursor.x() - self.pos[0])

    # ------------------------------------------------------------------
    # public actions
    def click(self, now: float | None = None, purr: bool = True) -> None:
        now = now or time.monotonic()
        if self.state == "drag":
            return
        # Single clicks are pets: the happy sprite already has hearts, so no
        # extra hearts are drawn over her.
        self.react("happy", "purr~", now, purr=purr)
        self.last_move_time = now

    def roll_over(self, now: float | None = None) -> None:
        now = now or time.monotonic()
        if self.state == "drag":
            return
        self._start_action("roll_over", now)

    def sleep_now(self, now: float | None = None) -> None:
        now = now or time.monotonic()
        if self.state == "drag":
            return
        self.state = "sleep"
        self._set_anim("sleep", now)
        self.bubble_text = None

    def toggle_follow(self) -> bool:
        self.follow_enabled = not self.follow_enabled
        if self.state not in ("drag", "sleep", "action"):
            self.state = "follow" if self.follow_enabled else "idle"
        return self.follow_enabled

    def play(self, name: str, now: float | None = None) -> None:
        """Play an animation once (also useful for testing/extending)."""
        now = now or time.monotonic()
        if name == "sleep":
            self.sleep_now(now)
        elif name == "meow":
            self._start_action("meow", now, with_bubble=True)
        elif name in self.animations:
            self._start_action(name, now, duration=max(self._duration(name), 0.25))

    def start_drag(self, cursor: QPoint, now: float | None = None) -> None:
        now = now or time.monotonic()
        self.dragging = True
        self.state = "drag"
        self.drag_offset = (self.pos[0] - cursor.x(), self.pos[1] - cursor.y())
        self._set_anim("idle_sit", now)
        self.bubble_text = None

    def drag_to(self, cursor: QPoint) -> None:
        if not self.dragging:
            return
        self.pos[0] = cursor.x() + self.drag_offset[0]
        self.pos[1] = cursor.y() + self.drag_offset[1]
        self._clamp_x()

    def end_drag(self, now: float | None = None) -> None:
        now = now or time.monotonic()
        self.dragging = False
        # Drop back down onto the taskbar line.
        self.pos[1] = self.line_y
        self.state = "follow" if self.follow_enabled else "idle"
        self._set_anim("idle_sit", now)
        self.last_move_time = now

    def show_bubble(self, text: str, now: float, duration: float | None = None) -> None:
        self.bubble_text = text
        self.bubble_until = now + (
            duration if duration is not None else float(self.bubble_cfg.get("duration", 1.4))
        )

    def react(
        self,
        anim: str,
        text: str,
        now: float | None = None,
        duration: float | None = None,
        purr: bool = False,
    ) -> None:
        """Play one animation with a specific bubble (for toolbox actions)."""
        now = now or time.monotonic()
        if anim == "sleep":
            self.sleep_now(now)
        else:
            self._start_action(anim, now, bubble_text=text, duration=duration)
        if text:
            self.show_bubble(text, now, duration=duration)
        if purr and self.on_purr:
            try:
                self.on_purr()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # state machine
    def update(
        self,
        now: float,
        cursor: QPoint,
        bounds=None,
        dt: float = 1 / 30,
        line_y: float | None = None,
    ) -> PetView:
        dt = max(0.0, min(float(dt), 0.1))
        if bounds is not None:
            self.set_bounds(bounds)
        if line_y is not None:
            self.set_line(line_y)

        if self.stats is not None and now - self._last_stats_check >= 5.0:
            self._last_stats_check = now
            try:
                self.stats.decay()
            except Exception:
                pass

        if self._first_update:
            self._first_update = False
            self.last_cursor = QPoint(cursor)
            self.last_cursor_time = now
            self.last_move_time = now
            self.cursor_speed = 0.0
            moved = False
        else:
            moved = (cursor - self.last_cursor).manhattanLength() > 2
            if moved:
                dist = math.hypot(
                    cursor.x() - self.last_cursor.x(), cursor.y() - self.last_cursor.y()
                )
                self.cursor_speed = dist / max(dt, 1e-3)
                self.last_cursor = QPoint(cursor)
                self.last_cursor_time = now
                self.last_move_time = now
                if self.state == "sleep" and not self.focus_lock:
                    self._wake(now)
            else:
                self.cursor_speed *= 0.55

        if self.state == "drag":
            return self._view(now)

        if self.state == "action":
            if self.action_name == "pounce":
                self._update_pounce(now, dt)
            if now >= self.action_end:
                self._finish_action(now)
            return self._view(now)

        if self.state == "sleep":
            return self._view(now)

        # meow timer (quiet during focus sessions, louder when she is hungry)
        if now >= self.meow_next and not self.focus_lock:
            self._schedule_meow(now)
            if self.state not in ("action", "sleep", "drag"):
                self._start_action("meow", now, with_bubble=True)
                return self._view(now)

        idle_for = now - self.last_move_time
        sleep_after = float(self.behavior.get("sleep_after", 90.0))
        if self.stats is not None:
            try:
                if float(self.stats.values.get("energy", 100)) < float(
                    self._stat_threshold("low_stat_threshold", 35)
                ):
                    sleep_after *= 0.55
            except Exception:
                pass
        if idle_for >= sleep_after:
            self.state = "sleep"
            self._set_anim("sleep", now)
            return self._view(now)

        # --- geometry relative to the taskbar line ------------------------
        dx = cursor.x() - self.pos[0]
        if abs(dx) > 1.0:
            self.facing = 1 if dx > 0 else -1
        hgap = abs(dx)
        above = self.line_y - cursor.y()  # positive when the cursor is above her
        follow_gap = float(self.behavior.get("follow_gap", 120))
        follow_height = float(self.behavior.get("follow_height", 300))
        play_radius = float(self.behavior.get("play_radius", 160))

        play_zone = self.follow_enabled and above <= play_radius and hgap <= play_radius

        # --- playtime: cursor is down near the taskbar with her ----------
        if play_zone and now >= self.play_ready_at and self._wants_to_play():
            self._start_play(now, cursor)
            return self._view(now)

        # --- horizontal following (sometimes she has other plans) ---------
        if self.follow_enabled and above <= follow_height and hgap > follow_gap:
            if now >= self.distract_next:
                self._random_idle(now)
                self.distract_next = now + self._uniform(
                    self.behavior.get("distract_min", 8.0),
                    self.behavior.get("distract_max", 18.0),
                )
                return self._view(now)
            before = self.pos[0]
            self._move_toward_x(dx, hgap, follow_gap, now, dt)
            if self.pos[0] == before:
                # Pinned against a screen edge: sit and look instead of
                # walking in place forever.
                self.state = "sit_look"
                self._set_anim("sit_look_up", now)
            return self._view(now)

        # --- stationary: sit and watch, or live her idle life ------------
        watching = self.follow_enabled and (
            play_zone or (above <= follow_height and hgap <= follow_gap)
        )
        self.state = "sit_look" if watching else "idle"

        if idle_for >= float(self.behavior.get("idle_after", 3.0)) and now >= self.idle_next:
            self.idle_next = now + self._uniform(
                self.behavior.get("idle_action_min", 5.0),
                self.behavior.get("idle_action_max", 12.0),
            )
            self._random_idle(now)
            return self._view(now)

        if self.state == "sit_look":
            self._set_anim("sit_look_up", now)
        else:
            self._set_anim("idle_sit", now)
        return self._view(now)

    # ------------------------------------------------------------------
    def _wake(self, now: float) -> None:
        self.state = "follow" if self.follow_enabled else "idle"
        self._set_anim("idle_sit", now)
        self.last_move_time = now
        self.idle_next = now + self._uniform(
            self.behavior.get("idle_action_min", 5.0),
            self.behavior.get("idle_action_max", 12.0),
        )
        # Let her react to the cursor again before getting lost in thought.
        self.distract_next = now + self._uniform(
            self.behavior.get("distract_min", 8.0),
            self.behavior.get("distract_max", 18.0),
        )

    def _move_toward_x(self, dx: float, hgap: float, follow_gap: float, now: float, dt: float) -> None:
        run_at = float(self.behavior.get("walk_distance", 260))
        speed = (
            float(self.behavior.get("run_speed", 220))
            if hgap > run_at
            else float(self.behavior.get("walk_speed", 85))
        )
        step = min(speed * dt, max(0.0, hgap - follow_gap))
        if hgap > 1e-6:
            self.pos[0] += math.copysign(step, dx)
        self._clamp_x()
        self.state = "follow"
        # The source frames are drawn facing left.  A single walk/run animation
        # is used for both directions; _view() mirrors it when she faces right,
        # so her nose always points the way she is moving.
        if speed > float(self.behavior.get("walk_speed", 85)):
            self._set_anim("run_right", now)
        else:
            self._set_anim("walk_right", now)

    # ------------------------------------------------------------------
    def _duration(self, name: str) -> float:
        meta = self._meta(name)
        return max(0.05, meta.frames / max(meta.fps, 0.01))

    def _start_action(
        self,
        name: str,
        now: float,
        with_bubble: bool = False,
        duration: float | None = None,
        bubble_text: str | None = None,
    ) -> None:
        if name not in self.animations:
            return
        self.state = "action"
        self.action_name = name
        self.action_end = now + (duration if duration is not None else self._duration(name))
        self._set_anim(name, now)
        if with_bubble or bubble_text is not None:
            text = bubble_text or self.rng.choice(self.bubble_cfg.get("texts") or ["meow"])
            self.show_bubble(text, now, duration=duration)
            if name == "meow" and self.on_meow:
                try:
                    self.on_meow()
                except Exception:
                    pass

    def _finish_action(self, now: float) -> None:
        self.action_name = None
        self.action_target_x = None
        self.state = "follow" if self.follow_enabled else "idle"
        self._set_anim("idle_sit", now)
        self.idle_next = now + self._uniform(
            self.behavior.get("idle_action_min", 5.0),
            self.behavior.get("idle_action_max", 12.0),
        )

    def _random_idle(self, now: float) -> None:
        choices = [
            ("idle_sit", 35),
            ("lick_paw", 20),
            ("meow", 20),
            ("roll_over", 10),
            ("happy", 15),
        ]
        if self.stats is not None:
            try:
                vals = self.stats.values
                low = self._stat_threshold("low_stat_threshold", 35)
                high = self._stat_threshold("high_stat_threshold", 70)
                if float(vals.get("energy", 100)) < low:
                    # Tired Lilly curls up instead of pouncing around.
                    choices = [("idle_sit", 20), ("sleep", 70), ("lick_paw", 10)]
                elif float(vals.get("hunger", 100)) < low:
                    # Hungry Lilly meows more often and asks nicely.
                    choices = [("meow", 55), ("sit_look", 20), ("lick_paw", 25)]
                elif float(vals.get("happiness", 50)) >= high:
                    choices = [
                        ("happy", 30),
                        ("roll_over", 25),
                        ("pounce", 15),
                        ("lick_paw", 15),
                        ("meow", 15),
                    ]
            except Exception:
                pass
        names = [c[0] for c in choices]
        weights = [c[1] for c in choices]
        name = self.rng.choices(names, weights=weights, k=1)[0]
        if name == self._last_idle_choice and self.rng.random() < 0.5:
            name = self.rng.choice([n for n in names if n != name])
        self._last_idle_choice = name

        if name == "sleep":
            self.sleep_now(now)
        elif name == "sit_look" or name == "idle_sit":
            self.state = "idle"
            self._set_anim("idle_sit", now)
            self.idle_next = now + self._uniform(3.0, 7.0)
        elif name == "meow":
            self._start_action("meow", now, with_bubble=True)
        else:
            self._start_action(name, now)

        # Gently ask for help when something is low; never guilt-trip.
        if self.stats is not None and self.rng.random() < 0.3:
            try:
                vals = self.stats.values
                low = float(self._stat_threshold("low_stat_threshold", 35))
                if any(float(vals.get(k, 100)) < low for k in ("happiness", "hunger", "energy")):
                    self.show_bubble(self.stats.mood(), now)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # playtime near the taskbar
    def _wants_to_play(self) -> bool:
        chance = float(self.behavior.get("play_chance", 0.7))
        if self.stats is not None:
            try:
                vals = self.stats.values
                high = self._stat_threshold("high_stat_threshold", 70)
                low = self._stat_threshold("low_stat_threshold", 35)
                if float(vals.get("happiness", 50)) >= high:
                    chance += 0.2
                if float(vals.get("energy", 100)) < low:
                    chance *= 0.25
            except Exception:
                pass
        chance = max(0.0, min(1.0, chance))
        fast = self.cursor_speed >= float(self.behavior.get("pounce_speed", 900))
        if fast:
            return self.rng.random() < max(chance, 0.85)
        return self.rng.random() < chance

    def _start_play(self, now: float, cursor: QPoint) -> None:
        dx = cursor.x() - self.pos[0]
        if abs(dx) > 1:
            self.facing = 1 if dx > 0 else -1
        if self.cursor_speed >= float(self.behavior.get("pounce_speed", 900)):
            name = "pounce"
        else:
            name = self.rng.choices(PLAY_ACTIONS, weights=PLAY_WEIGHTS, k=1)[0]
        if name not in self.animations:
            name = "happy"
        self.play_ready_at = now + self._uniform(
            self.behavior.get("play_cooldown_min", 3.0),
            self.behavior.get("play_cooldown_max", 7.0),
        )
        if name == "pounce":
            self.action_target_x = float(cursor.x())
            self._start_action("pounce", now)
        elif name == "meow":
            self._start_action("meow", now, with_bubble=True)
        else:
            self._start_action(name, now)

    def _update_pounce(self, now: float, dt: float) -> None:
        if self.action_target_x is None:
            return
        dx = self.action_target_x - self.pos[0]
        dist = abs(dx)
        speed = max(float(self.behavior.get("run_speed", 220)) * 2.2, 500.0)
        step = min(speed * dt, dist)
        if dist > 1e-6:
            self.pos[0] += math.copysign(step, dx)
        # A pounce is a hop along the taskbar: she never leaves the line.
        self.pos[1] = self.line_y
        self._clamp_x()

    def _schedule_meow(self, now: float) -> None:
        interval = self._uniform(
            self.behavior.get("meow_min", 30.0), self.behavior.get("meow_max", 120.0)
        )
        if self.stats is not None:
            try:
                low = float(self._stat_threshold("low_stat_threshold", 35))
                if float(self.stats.values.get("hunger", 100)) < low:
                    interval *= 0.55
            except Exception:
                pass
        self.meow_next = now + interval

    # ------------------------------------------------------------------
    def _view(self, now: float) -> PetView:
        meta = self._meta(self.anim_name)
        elapsed = max(0.0, now - self.anim_start)
        index = int(elapsed * max(meta.fps, 0.01))
        if meta.loop and meta.frames > 0:
            index %= meta.frames
        else:
            index = min(max(index, 0), max(meta.frames - 1, 0))
        # Every source frame is drawn facing left; mirroring when she faces
        # right makes her look the way she walks/runs/pounces, including the
        # sit-look-up and play poses.
        mirror = self.facing > 0
        bubble = self.bubble_text if (self.bubble_text and now < self.bubble_until) else None
        return PetView(
            anim=self.anim_name,
            index=index,
            mirror=mirror,
            anchor_x=self.pos[0],
            anchor_y=self.pos[1],
            bubble=bubble,
            state=self.state,
        )

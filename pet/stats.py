"""Pet stats and progression state for Lilly, plus her stats window."""
from __future__ import annotations

import copy
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from .theme import apply_pink_theme

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_STATS = {
    "decay_per_hour": {
        "happiness": 2.0,
        "hunger": 3.0,
        "energy": 1.5,
    },
    "max_away_hours": 12.0,
    "min_value": 15.0,
    "pet_cooldown_seconds": 2.0,
    "feed_cooldown_hours": 6.0,
    "feed_amount": {
        "cleanup": 25.0,
        "habits": 10.0,
        "focus": 12.0,
        "free_disk": 20.0,
        "uptime": 8.0,
        "battery": 8.0,
    },
    "feed_energy_gain_ratio": 0.35,
    "pet_gain": {
        "happiness": 4.0,
        "hunger": 0.0,
        "energy": 1.0,
    },
    "thresholds": {
        "free_disk_gb": 20.0,
        "max_uptime_hours": 24.0,
        "healthy_battery_percent": 60.0,
        "low_stat_threshold": 35.0,
        "high_stat_threshold": 70.0,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _now(now: float | None = None) -> float:
    return float(time.time() if now is None else now)


class StatsStore:
    def __init__(self, config: dict, data_dir: Path | None = None):
        stats_cfg = config.get("stats", {}) if isinstance(config, dict) else {}
        if not isinstance(stats_cfg, dict):
            stats_cfg = {}
        self._config = _deep_merge(DEFAULT_STATS, stats_cfg)

        base_dir = Path(data_dir) if data_dir is not None else ROOT / "data"
        self._path = base_dir / "stats.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)

        self._state = self._default_state()
        self._load()

    @property
    def values(self) -> dict:
        return dict(self._state["values"])

    @property
    def counters(self) -> dict:
        return dict(self._state["counters"])

    def _default_state(self, now: float | None = None) -> dict:
        ts = _now(now)
        today = datetime.fromtimestamp(ts).date().isoformat()
        return {
            "version": 1,
            "values": {
                "happiness": 75.0,
                "hunger": 75.0,
                "energy": 75.0,
            },
            "counters": {
                "pets": 0,
                "feeds": 0,
                "cleanups": 0,
                "gb_freed": 0.0,
                "focus_sessions": 0,
                "screenshots": 0,
                "streak_days": 1,
            },
            "last_decay": ts,
            "last_save": ts,
            "last_pet": 0.0,
            "last_feed": {},
            "last_used_date": today,
        }

    def _load(self) -> None:
        if not self._path.exists():
            self.save()
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            self._state = self._default_state()
            self.save()
            return
        if not isinstance(raw, dict):
            self._state = self._default_state()
            self.save()
            return

        state = self._default_state()
        raw_values = raw.get("values", {})
        if isinstance(raw_values, dict):
            for key in ("happiness", "hunger", "energy"):
                if key in raw_values:
                    state["values"][key] = self._clamp_stat(raw_values[key])
        raw_counters = raw.get("counters", {})
        if isinstance(raw_counters, dict):
            for key, default in state["counters"].items():
                if key in raw_counters:
                    if isinstance(default, float):
                        state["counters"][key] = max(0.0, _safe_float(raw_counters[key], default))
                    else:
                        try:
                            state["counters"][key] = max(0, int(raw_counters[key]))
                        except (TypeError, ValueError):
                            state["counters"][key] = default
        for key in ("last_decay", "last_save", "last_pet"):
            if key in raw:
                state[key] = max(0.0, _safe_float(raw[key], state[key]))
        raw_last_feed = raw.get("last_feed", {})
        if isinstance(raw_last_feed, dict):
            cleaned: dict[str, float] = {}
            for reason, ts in raw_last_feed.items():
                if isinstance(reason, str) and reason:
                    cleaned[reason] = max(0.0, _safe_float(ts, 0.0))
            state["last_feed"] = cleaned
        last_used = raw.get("last_used_date")
        if isinstance(last_used, str) and last_used:
            state["last_used_date"] = last_used
        # Normalize loaded values into bounds.
        for key in ("happiness", "hunger", "energy"):
            state["values"][key] = self._clamp_stat(state["values"][key])
        self._state = state

    def _clamp_stat(self, value: Any) -> float:
        min_value = _safe_float(self._config.get("min_value", 15.0), 15.0)
        min_value = _clamp(min_value, 0.0, 100.0)
        return _clamp(_safe_float(value, min_value), min_value, 100.0)

    def _update_streak(self, now: float) -> None:
        today = datetime.fromtimestamp(now).date()
        last_raw = self._state.get("last_used_date")
        last_date = None
        if isinstance(last_raw, str) and last_raw:
            try:
                last_date = datetime.fromisoformat(last_raw).date()
            except ValueError:
                last_date = None
        if last_date is None:
            self._state["counters"]["streak_days"] = 1
        elif today == last_date:
            pass
        elif (today.toordinal() - last_date.toordinal()) == 1:
            self._state["counters"]["streak_days"] = int(self._state["counters"].get("streak_days", 1)) + 1
        elif today > last_date:
            self._state["counters"]["streak_days"] = 1
        # If system clock went backwards, keep existing streak but don't corrupt date.
        if last_date is None or today >= last_date:
            self._state["last_used_date"] = today.isoformat()

    def decay(self, now: float | None = None) -> None:
        ts = _now(now)
        last = _safe_float(self._state.get("last_decay", ts), ts)
        elapsed = max(0.0, ts - last)
        max_away = max(0.0, _safe_float(self._config.get("max_away_hours", 12.0), 12.0))
        capped = min(elapsed, max_away * 3600.0)

        changed = False
        if capped > 0:
            hours = capped / 3600.0
            decay_cfg = self._config.get("decay_per_hour", {})
            if not isinstance(decay_cfg, dict):
                decay_cfg = {}
            for key in ("happiness", "hunger", "energy"):
                rate = max(0.0, _safe_float(decay_cfg.get(key, 0.0), 0.0))
                if rate <= 0:
                    continue
                before = float(self._state["values"][key])
                after = self._clamp_stat(before - rate * hours)
                if after != before:
                    self._state["values"][key] = after
                    changed = True

        # Advance the decay clock by the actual elapsed time (not capped) so we don't
        # repeatedly apply "away" decay after the cap has been reached.
        if ts != last:
            self._state["last_decay"] = ts
            changed = True

        streak_before = int(self._state["counters"].get("streak_days", 1))
        date_before = self._state.get("last_used_date")
        self._update_streak(ts)
        if int(self._state["counters"].get("streak_days", 1)) != streak_before or self._state.get("last_used_date") != date_before:
            changed = True

        if changed:
            self.save(ts)

    def save(self, now: float | None = None) -> None:
        ts = _now(now)
        self._state["last_save"] = ts
        payload = copy.deepcopy(self._state)
        # Ensure persisted values are clean.
        for key in ("happiness", "hunger", "energy"):
            payload["values"][key] = round(self._clamp_stat(payload["values"][key]), 3)
        tmp = self._path.with_suffix(".json.tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp.replace(self._path)
        except OSError:
            # Persistence failure should not crash the pet.
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

    def pet(self, now: float | None = None) -> bool:
        ts = _now(now)
        self.decay(ts)
        cooldown = max(0.0, _safe_float(self._config.get("pet_cooldown_seconds", 2.0), 2.0))
        last_pet = _safe_float(self._state.get("last_pet", 0.0), 0.0)
        if cooldown > 0 and (ts - last_pet) < cooldown:
            return False

        gains = self._config.get("pet_gain", {})
        if not isinstance(gains, dict):
            gains = {}
        happiness_gain = _safe_float(gains.get("happiness", 4.0), 4.0)
        hunger_gain = _safe_float(gains.get("hunger", 0.0), 0.0)
        energy_gain = _safe_float(gains.get("energy", 1.0), 1.0)

        self._state["values"]["happiness"] = self._clamp_stat(self._state["values"]["happiness"] + happiness_gain)
        self._state["values"]["hunger"] = self._clamp_stat(self._state["values"]["hunger"] + hunger_gain)
        self._state["values"]["energy"] = self._clamp_stat(self._state["values"]["energy"] + energy_gain)
        self._state["last_pet"] = ts
        self._state["counters"]["pets"] = int(self._state["counters"].get("pets", 0)) + 1
        self.save(ts)
        return True

    def feed(self, amount: float, reason: str, now: float | None = None) -> bool:
        ts = _now(now)
        self.decay(ts)
        reason_key = str(reason or "").strip().lower()
        if not reason_key:
            return False

        cooldown_hours = max(0.0, _safe_float(self._config.get("feed_cooldown_hours", 6.0), 6.0))
        cooldown_seconds = cooldown_hours * 3600.0
        last_feed = self._state.get("last_feed", {})
        if not isinstance(last_feed, dict):
            last_feed = {}
            self._state["last_feed"] = last_feed
        last_ts = _safe_float(last_feed.get(reason_key, 0.0), 0.0)
        if last_ts > 0 and cooldown_seconds > 0 and (ts - last_ts) < cooldown_seconds:
            return False

        feed_amount = max(0.0, _safe_float(amount, 0.0))
        if feed_amount <= 0:
            return False

        energy_ratio = _safe_float(self._config.get("feed_energy_gain_ratio", 0.35), 0.35)
        energy_ratio = _clamp(energy_ratio, 0.0, 2.0)
        hunger_before = float(self._state["values"]["hunger"])
        energy_before = float(self._state["values"]["energy"])
        self._state["values"]["hunger"] = self._clamp_stat(hunger_before + feed_amount)
        self._state["values"]["energy"] = self._clamp_stat(energy_before + feed_amount * energy_ratio)

        last_feed[reason_key] = ts
        self._state["counters"]["feeds"] = int(self._state["counters"].get("feeds", 0)) + 1
        if reason_key == "cleanup":
            self._state["counters"]["cleanups"] = int(self._state["counters"].get("cleanups", 0)) + 1
        self.save(ts)
        return True

    def add_gb_freed(self, gb: float) -> None:
        amount = max(0.0, _safe_float(gb, 0.0))
        if amount <= 0:
            return
        self._state["counters"]["gb_freed"] = round(
            max(0.0, _safe_float(self._state["counters"].get("gb_freed", 0.0), 0.0)) + amount,
            4,
        )
        self.save()

    def add_focus_session(self) -> None:
        self._state["counters"]["focus_sessions"] = int(self._state["counters"].get("focus_sessions", 0)) + 1
        self.save()

    def add_screenshot(self) -> None:
        self._state["counters"]["screenshots"] = int(self._state["counters"].get("screenshots", 0)) + 1
        self.save()

    def mood(self) -> str:
        thresholds = self._config.get("thresholds", {})
        if not isinstance(thresholds, dict):
            thresholds = {}
        low = _safe_float(thresholds.get("low_stat_threshold", 35.0), 35.0)
        high = _safe_float(thresholds.get("high_stat_threshold", 70.0), 70.0)
        values = self._state["values"]
        happiness = float(values.get("happiness", 0.0))
        hunger = float(values.get("hunger", 0.0))
        energy = float(values.get("energy", 0.0))
        lowest = min(happiness, hunger, energy)
        average = (happiness + hunger + energy) / 3.0

        if lowest < low:
            if hunger <= energy and hunger <= happiness:
                return "Could use a snack..."
            if energy <= hunger and energy <= happiness:
                return "A little sleepy..."
            return "Feeling low, but hanging in there."
        if average >= high and lowest >= low:
            return "Happy and playful!"
        if energy < 50.0:
            return "A bit tuckered out, but okay."
        if hunger < 50.0:
            return "Getting a little peckish."
        return "Doing alright."

    def snapshot(self) -> dict:
        ts = _now()
        # Report cooldowns based on current state without mutating decay-sensitive meaning.
        pet_cd = max(0.0, _safe_float(self._config.get("pet_cooldown_seconds", 2.0), 2.0))
        last_pet = _safe_float(self._state.get("last_pet", 0.0), 0.0)
        pet_remaining = max(0.0, pet_cd - max(0.0, ts - last_pet))

        feed_cd_hours = max(0.0, _safe_float(self._config.get("feed_cooldown_hours", 6.0), 6.0))
        feed_cd_seconds = feed_cd_hours * 3600.0
        last_feed = self._state.get("last_feed", {})
        if not isinstance(last_feed, dict):
            last_feed = {}
        feed_remaining: dict[str, float] = {}
        for reason, last_ts in last_feed.items():
            if not isinstance(reason, str):
                continue
            remaining = max(0.0, feed_cd_seconds - max(0.0, ts - _safe_float(last_ts, 0.0)))
            feed_remaining[reason] = round(remaining, 3)

        return {
            "values": {k: round(float(v), 3) for k, v in self.values.items()},
            "counters": self.counters,
            "mood": self.mood(),
            "cooldowns": {
                "pet_seconds_remaining": round(pet_remaining, 3),
                "feed_seconds_remaining": feed_remaining,
                "feed_cooldown_hours": feed_cd_hours,
                "pet_cooldown_seconds": pet_cd,
            },
            "last_used_date": self._state.get("last_used_date"),
            "last_decay": self._state.get("last_decay"),
            "last_save": self._state.get("last_save"),
        }


class StatsWindow(QWidget):
    """A small, friendly pixel-style stats panel (just for fun)."""

    def __init__(self, store: StatsStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Lilly's stats")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setFixedWidth(300)
        apply_pink_theme(self)

        header = QHBoxLayout()
        header.setSpacing(4)
        self.title = QLabel("Lilly's stats", self)
        self.title.setObjectName("title")
        close_btn = QPushButton("x", self)
        close_btn.setObjectName("close")
        close_btn.setToolTip("Close (Esc)")
        close_btn.clicked.connect(self.close)
        header.addWidget(self.title, 1)
        header.addWidget(close_btn)

        self.mood = QLabel("", self)
        self.bars: dict[str, QProgressBar] = {}
        self.detail = QLabel("", self)
        self.detail.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addLayout(header)
        layout.addWidget(self.mood)
        for name, label in (
            ("happiness", "Happiness"),
            ("hunger", "Hunger"),
            ("energy", "Energy"),
        ):
            layout.addWidget(QLabel(label, self))
            bar = QProgressBar(self)
            bar.setRange(0, 100)
            self.bars[name] = bar
            layout.addWidget(bar)
        layout.addWidget(self.detail)
        self.refresh()

    def refresh(self) -> None:
        snap = self.store.snapshot()
        values = snap["values"]
        counters = snap["counters"]
        self.mood.setText(f"Mood: {snap['mood']}")
        for key, bar in self.bars.items():
            bar.setValue(round(float(values.get(key, 0))))
        self.detail.setText(
            f"Streak: {counters.get('streak_days', 1)} day(s)\n"
            f"Pets: {counters.get('pets', 0)}   Focus sessions: {counters.get('focus_sessions', 0)}\n"
            f"Screenshots: {counters.get('screenshots', 0)}\n"
            f"Freed so far: {float(counters.get('gb_freed', 0)):.2f} GB"
        )
        self.setFixedHeight(self.sizeHint().height())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

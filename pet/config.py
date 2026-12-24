"""Configuration loading for Lilly."""
from __future__ import annotations

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEFAULTS = {
    "name": "Lilly",
    "sheet": "sprites/spritesheet.png",
    "frames_dir": "sprites/frames",
    "frame_width": 64,
    "frame_height": 64,
    "scale": 2.0,
    "magenta": [255, 0, 255],
    "magenta_tolerance": 160,
    "sheet_columns": 8,
    "sheet_rows": 10,
    "animations": {
        "idle_sit": {"frames": 6, "fps": 5, "loop": True},
        "walk_right": {"frames": 6, "fps": 10, "loop": True},
        "run_right": {"frames": 6, "fps": 14, "loop": True},
        "roll_over": {"frames": 8, "fps": 12, "loop": False},
        "meow": {"frames": 4, "fps": 8, "loop": False},
        "sleep": {"frames": 4, "fps": 3, "loop": True},
        "lick_paw": {"frames": 6, "fps": 8, "loop": False},
        "pounce": {"frames": 6, "fps": 12, "loop": False},
        "happy": {"frames": 4, "fps": 8, "loop": False},
        "sit_look_up": {"frames": 2, "fps": 2, "loop": True},
    },
    "behavior": {
        "taskbar_offset": 0,
        "follow_gap": 120,
        "follow_height": 300,
        "play_radius": 160,
        "play_chance": 0.7,
        "play_cooldown_min": 3.0,
        "play_cooldown_max": 7.0,
        "walk_distance": 260,
        "walk_speed": 85,
        "run_speed": 220,
        "idle_after": 3.0,
        "sleep_after": 90.0,
        "idle_action_min": 6.0,
        "idle_action_max": 14.0,
        "distract_min": 8.0,
        "distract_max": 18.0,
        "pounce_speed": 900,
        "meow_min": 30,
        "meow_max": 120,
        "fps": 30,
    },
    "interaction": {
        "double_click_ms": 260,
        "pet_cooldown_seconds": 2.0,
    },
    "bubble": {"texts": ["meow", "mrrp", "mew", "prrr"], "duration": 1.4},
    "sound": {
        "muted": False,
        "volume": 0.2,
        "purr_volume": 0.12,
        "alert_volume": 0.2,
        "files": ["sounds/meow.wav", "sounds/meow.mp3"],
        "purr_files": ["sounds/purr.wav"],
    },
    "cleanup": {
        "enabled": True,
        "min_file_age_hours": 24,
        "log_file": "logs/cleanup.log",
        "targets": {
            "temp": True,
            "recycle_bin": True,
            "windows_temp": False,
            "browser_cache": True,
        },
        "allowlist": [
            {"name": "temp", "path": "%TEMP%", "kind": "tree"},
            {"name": "windows_temp", "path": "%WINDIR%\\Temp", "kind": "tree"},
            {
                "name": "chrome_cache",
                "path": "%LOCALAPPDATA%\\Google\\Chrome\\User Data",
                "kind": "browser_cache",
            },
            {
                "name": "edge_cache",
                "path": "%LOCALAPPDATA%\\Microsoft\\Edge\\User Data",
                "kind": "browser_cache",
            },
            {
                "name": "firefox_cache",
                "path": "%LOCALAPPDATA%\\Mozilla\\Firefox\\Profiles",
                "kind": "browser_cache",
            },
        ],
    },
    "focus": {
        "focus_minutes": 25,
        "short_break_minutes": 5,
        "long_break_minutes": 15,
        "long_break_every": 4,
        "pomodoro": False,
        "focus_seconds": None,
        "break_seconds": None,
        "reminders_enabled": True,
        "reminder_interval_minutes": 45,
        "reminders": [
            "Drink some water!",
            "Stretch your back!",
            "Look away from the screen for 20 seconds!",
        ],
    },
    "helpers": {
        "screenshot_dir": "Pictures/Lilly Screenshots",
        "notes_dir": "notes",
    },
    "favorites": [
        {"name": "Downloads", "path_or_url": "%USERPROFILE%\\Downloads"},
        {"name": "Notepad", "path_or_url": "notepad.exe"},
        {"name": "Example website", "path_or_url": "https://example.com"},
    ],
    "stats": {
        "decay_per_hour": {"happiness": 1.5, "hunger": 2.0, "energy": 1.2},
        "max_away_hours": 12.0,
        "min_value": 15.0,
        "pet_cooldown_seconds": 2.0,
        "feed_cooldown_hours": 6.0,
        "pet_gain": {"happiness": 4.0, "hunger": 0.0, "energy": 1.0},
        "feed_amount": {
            "cleanup": 25.0,
            "free_disk": 10.0,
            "uptime": 10.0,
            "battery": 10.0,
            "focus": 12.0,
        },
        "feed_energy_gain_ratio": 0.35,
        "thresholds": {
            "free_disk_gb": 20.0,
            "max_uptime_hours": 24.0,
            "healthy_battery_percent": 60.0,
            "low_stat_threshold": 35.0,
            "high_stat_threshold": 70.0,
        },
        "check_interval_minutes": 30.0,
    },
}


def _merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config(path: str | Path | None = None) -> dict:
    config_path = Path(path) if path else ROOT / "config.json"
    if not config_path.exists():
        return copy.deepcopy(DEFAULTS)
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Could not read {config_path}: {exc}; using defaults")
        return copy.deepcopy(DEFAULTS)
    return _merge(DEFAULTS, raw)


def resolve(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p

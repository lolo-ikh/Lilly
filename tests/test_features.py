"""Safety and logic tests for Lilly's new features.

Run with:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from pet.cleanup import CleanupManager  # noqa: E402
from pet.focus import FocusTimer  # noqa: E402
from pet.stats import StatsStore  # noqa: E402


def _cleanup_config(tmp: Path, allowlist: list[dict], *, enabled: bool = True) -> dict:
    return {
        "cleanup": {
            "enabled": enabled,
            "min_file_age_hours": 24,
            "log_file": "logs/cleanup.log",
            "targets": {
                "temp": True,
                "windows_temp": False,
                "browser_cache": True,
                "recycle_bin": False,
            },
            "allowlist": allowlist,
        }
    }


def _old(path: Path, hours: float = 48) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("old", encoding="utf-8")
    stamp = time.time() - hours * 3600
    os.utime(path, (stamp, stamp))


class CleanupSafetyTests(unittest.TestCase):
    def test_allowlist_age_filter_and_logging(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            allowed = tmp / "allowed"
            outside = tmp / "outside"
            old = allowed / "old.tmp"
            new = allowed / "new.tmp"
            foreign = outside / "old.tmp"
            _old(old)
            _old(foreign)
            new.parent.mkdir(parents=True, exist_ok=True)
            new.write_text("new", encoding="utf-8")

            cfg = _cleanup_config(
                tmp,
                [{"name": "temp", "path": str(allowed), "kind": "tree"}],
            )
            manager = CleanupManager(cfg, root=tmp)

            self.assertTrue(manager.is_allowed_path(old))
            self.assertFalse(manager.is_allowed_path(foreign))

            plan = manager.scan()
            temp = plan["categories"]["temp"]
            self.assertEqual(temp["files"], 1)
            self.assertEqual(temp["bytes"], old.stat().st_size)
            self.assertIn(str(old.resolve()), temp["paths"])
            self.assertEqual(len(temp["items"]), 1)
            self.assertEqual(temp["items"][0]["path"], str(old.resolve()))
            self.assertEqual(temp["items"][0]["bytes"], old.stat().st_size)
            # Scan must never delete.
            self.assertTrue(old.exists())
            self.assertTrue(new.exists())
            self.assertTrue(foreign.exists())

            result = manager.clean(plan)
            self.assertEqual(result["deleted_files"], 1)
            self.assertFalse(old.exists())
            self.assertTrue(new.exists(), "recent file was deleted")
            self.assertTrue(foreign.exists(), "outside-allowlist file was deleted")
            log = (tmp / "logs" / "cleanup.log").read_text(encoding="utf-8")
            self.assertIn("DELETED", log)
            self.assertIn(str(old.resolve()), log)

    def test_personal_folders_are_refused(self) -> None:
        personal = Path.home() / "Downloads"
        cfg = _cleanup_config(
            Path(tempfile.gettempdir()),
            [{"name": "temp", "path": str(personal), "kind": "tree"}],
        )
        manager = CleanupManager(cfg)
        self.assertFalse(manager.is_allowed_path(personal / "photo.jpg"))

    def test_symlink_junction_escape_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            allowed = tmp / "allowed"
            outside = tmp / "outside"
            allowed.mkdir()
            secret = outside / "secret.tmp"
            _old(secret)
            link = allowed / "escape"

            made = False
            try:
                link.symlink_to(outside, target_is_directory=True)
                made = True
            except (OSError, NotImplementedError):
                if sys.platform == "win32":
                    proc = subprocess.run(
                        ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    made = proc.returncode == 0 and link.exists()
            if not made:
                self.skipTest("this environment cannot create a symlink/junction")

            cfg = _cleanup_config(
                tmp,
                [{"name": "temp", "path": str(allowed), "kind": "tree"}],
            )
            manager = CleanupManager(cfg, root=tmp)
            self.assertFalse(manager.is_allowed_path(link / "secret.tmp"))
            plan = manager.scan()
            self.assertEqual(plan["categories"]["temp"]["files"], 0)
            self.assertTrue(secret.exists())

    def test_browser_cache_only_touches_cache_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = tmp / "profile"
            cache = root / "Default" / "Cache" / "data_0"
            cookies = root / "Default" / "Cookies"
            _old(cache)
            _old(cookies)
            cfg = _cleanup_config(
                tmp,
                [{"name": "chrome_cache", "path": str(root), "kind": "browser_cache"}],
            )
            manager = CleanupManager(cfg, root=tmp)
            plan = manager.scan()
            browser = plan["categories"]["browser_cache"]
            self.assertEqual(browser["files"], 1)
            self.assertIn(str(cache.resolve()), browser["paths"])
            self.assertNotIn(str(cookies.resolve()), browser["paths"])


class FocusTimerTests(unittest.TestCase):
    def test_countdown_completion_rounds_and_long_break(self) -> None:
        cfg = {
            "focus": {
                "focus_seconds": 10,
                "break_seconds": 5,
                "pomodoro": True,
                "long_break_every": 2,
            }
        }
        timer = FocusTimer(cfg)
        timer.start_focus(now=0)
        self.assertTrue(timer.active)
        self.assertEqual(timer.mode, "focus")
        self.assertEqual(timer.remaining(now=4), 6)
        self.assertEqual(timer.update(now=9), [])

        events = timer.update(now=10)
        self.assertEqual(
            events,
            [
                {"type": "complete", "mode": "focus"},
                {"type": "started", "mode": "break", "long": False},
            ],
        )
        self.assertEqual(timer.round, 1)
        self.assertEqual(timer.mode, "break")

        events = timer.update(now=15)
        self.assertEqual(events[0]["type"], "complete")
        self.assertEqual(events[0]["mode"], "break")
        self.assertEqual(timer.mode, "focus")

        events = timer.update(now=25)
        self.assertEqual(events[-1], {"type": "started", "mode": "break", "long": True})
        self.assertEqual(timer.round, 2)


class StatsTests(unittest.TestCase):
    def _cfg(self) -> dict:
        return {
            "stats": {
                "pet_cooldown_seconds": 2.0,
                "feed_cooldown_hours": 6.0,
                "min_value": 15.0,
                "max_away_hours": 1.0,
                "decay_per_hour": {
                    "happiness": 10.0,
                    "hunger": 10.0,
                    "energy": 10.0,
                },
            }
        }

    def test_pet_cooldown_feed_cooldown_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            now = time.time()
            store = StatsStore(self._cfg(), data_dir=tmp)
            self.assertTrue(store.pet(now=now))
            self.assertFalse(store.pet(now=now + 1))
            self.assertTrue(store.pet(now=now + 3))
            self.assertTrue(store.feed(20, "cleanup", now=now))
            self.assertFalse(store.feed(20, "cleanup", now=now + 60))
            self.assertTrue(store.feed(20, "cleanup", now=now + 7 * 3600))
            store.save(now=now + 7 * 3600)

            reopened = StatsStore(self._cfg(), data_dir=tmp)
            self.assertEqual(reopened.counters["pets"], 2)
            self.assertEqual(reopened.counters["feeds"], 2)
            self.assertGreaterEqual(reopened.values["hunger"], 75.0)
            self.assertTrue((tmp / "stats.json").exists())

    def test_decay_is_capped_and_never_reaches_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            store = StatsStore(self._cfg(), data_dir=tmp)
            now = time.time()
            store._state["values"] = {
                "happiness": 50.0,
                "hunger": 50.0,
                "energy": 50.0,
            }
            store._state["last_decay"] = now - 48 * 3600
            store.decay(now=now)
            values = store.values
            for key in ("happiness", "hunger", "energy"):
                self.assertGreaterEqual(values[key], 15.0)
                self.assertLessEqual(values[key], 50.0)
                self.assertGreaterEqual(values[key], 40.0)  # one-hour cap
            self.assertIsInstance(store.mood(), str)
            self.assertTrue(store.mood())


class NotesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_notes_autosave_file(self) -> None:
        from pet.helpers import NotesWindow

        with tempfile.TemporaryDirectory() as td:
            window = NotesWindow(Path(td))
            window.editor.setPlainText("test note")
            window.save_now()
            text = (Path(td) / "notes.md").read_text(encoding="utf-8")
            self.assertIn("test note", text)
            window.close()


if __name__ == "__main__":
    unittest.main()

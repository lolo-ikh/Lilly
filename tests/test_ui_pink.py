"""Tests for Lilly's pink UI, direct toolbox actions and cleanup preview."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QPushButton  # noqa: E402

from pet.behavior import PetBrain  # noqa: E402
from pet.config import load_config  # noqa: E402
from pet.helpers import Helpers  # noqa: E402
from pet.sound import SoundPlayer  # noqa: E402
from pet.sprites import SpriteLibrary  # noqa: E402
from pet.stats import StatsStore  # noqa: E402
from pet.theme import PINK_BG, PINK_BORDER  # noqa: E402
from pet.toolbox import CleanupDialog, ScreenshotPreviewDialog, ToolboxPopup, human_bytes  # noqa: E402
from pet.window import PetWindow  # noqa: E402


class PinkUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_toolbox_buttons_perform_actions_directly(self) -> None:
        cfg = load_config()
        cfg["focus"]["focus_minutes"] = 25
        cfg["focus"]["short_break_minutes"] = 5
        calls: list[tuple[str, object]] = []
        callbacks = {
            name: (lambda n=name: calls.append((n, None)))
            for name in (
                "cleanup",
                "focus_start",
                "focus_break",
                "focus_stop",
                "screenshot_full",
                "screenshot_region",
                "notes",
                "stats",
                "feed",
            )
        }
        callbacks["favorite"] = lambda entry: calls.append(("favorite", entry))

        popup = ToolboxPopup(cfg, callbacks)
        self.assertIn(PINK_BG, popup.styleSheet())
        self.assertIn(PINK_BORDER, popup.styleSheet())
        buttons = {b.text(): b for b in popup.findChildren(QPushButton)}
        for label in (
            "Clean up",
            "Focus 25 min",
            "Short break 5 min",
            "Stop timer",
            "Screenshot: full",
            "Select region",
            "Notes",
            "Stats",
            "Feed me",
            "* Downloads",
            "* Notepad",
            "* Example website",
        ):
            self.assertIn(label, buttons, f"missing direct button {label}")

        # Clicking any button closes the popup and performs the action at once.
        buttons["Notes"].click()
        self.assertFalse(popup.isVisible())
        self.assertIn(("notes", None), calls)

        popup.show()
        buttons["Focus 25 min"].click()
        self.assertFalse(popup.isVisible())
        self.assertIn(("focus_start", None), calls)

        popup.show()
        buttons["* Downloads"].click()
        self.assertFalse(popup.isVisible())
        self.assertTrue(any(name == "favorite" for name, _ in calls))
        popup.close()

    def test_cleanup_dialog_previews_what_will_be_deleted(self) -> None:
        plan = {
            "total_bytes": 123456,
            "categories": {
                "temp": {
                    "bytes": 123456,
                    "files": 1,
                    "paths": [r"C:\Temp\old.tmp"],
                    "items": [{"path": r"C:\Temp\old.tmp", "bytes": 123456, "category": "temp"}],
                },
                "recycle_bin": {"bytes": 2048, "files": 2, "paths": ["<Recycle Bin>"], "items": []},
                "windows_temp": {"bytes": 0, "files": 0, "paths": [], "items": []},
                "browser_cache": {"bytes": 0, "files": 0, "paths": [], "items": []},
            },
        }
        dialog = CleanupDialog(plan)
        self.assertIn(PINK_BG, dialog.styleSheet())
        self.assertIn("I can free", dialog.findChild(QLabel).text())
        preview = dialog.findChild(QListWidget)
        text = "\n".join(preview.item(i).text() for i in range(preview.count()))
        self.assertIn(r"C:\Temp\old.tmp", text)
        self.assertIn(human_bytes(123456), text)
        self.assertIn("Recycle Bin", text)
        dialog.close()

    def test_petting_adds_no_extra_hearts_and_bubble_is_pink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = load_config()
            stats = StatsStore(cfg, data_dir=Path(td))
            sprites = SpriteLibrary(cfg)
            brain = PetBrain(cfg, stats=stats)
            win = PetWindow(
                cfg,
                sprites,
                brain,
                SoundPlayer(cfg["sound"]),
                stats=stats,
                helpers=Helpers(cfg, stats),
            )
            win.show()
            self.app.processEvents()
            win._single_click_pet()
            self.app.processEvents()
            self.assertEqual(brain.anim_name, "happy")
            self.assertNotIn("♥", brain.bubble_text or "")
            self.assertFalse(hasattr(win, "_hearts_until"))
            self.assertFalse(hasattr(win, "_draw_hearts"))

            # Bubble body should actually be painted in pink.
            brain.show_bubble("purr~", time.monotonic(), 10.0)
            win._tick()
            self.app.processEvents()
            img = win.grab().toImage()
            rect = win._bubble_rect()
            sx = img.width() / win.width()
            sy = img.height() / win.height()
            pink_samples = 0
            for y in range(int(rect.top() * sy) + 2, int(rect.bottom() * sy) - 2, 3):
                for x in range(int(rect.left() * sx) + 2, int(rect.right() * sx) - 2, 3):
                    c = img.pixelColor(x, y)
                    if c.alpha() > 0 and c.red() > c.green() and c.blue() > c.green():
                        pink_samples += 1
            self.assertGreater(pink_samples, 10, "bubble does not look pink")
            win.close()

    def test_lilly_stays_visible_after_screenshot(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = load_config()
            stats = StatsStore(cfg, data_dir=Path(td))
            helpers = Helpers(cfg, stats)
            helpers.screenshot_setting = str(Path(td) / "shots")
            brain = PetBrain(cfg, stats=stats)
            win = PetWindow(
                cfg,
                SpriteLibrary(cfg),
                brain,
                SoundPlayer(cfg["sound"]),
                stats=stats,
                helpers=helpers,
            )
            win.show()
            self.app.processEvents()
            path = helpers.capture_full(win)
            self.assertTrue(path.exists())
            self.assertTrue(win.isVisible(), "Lilly disappeared after screenshot")
            win.close()

    def _click_preview_button(self, label: str) -> None:
        def run() -> None:
            for w in QApplication.topLevelWidgets():
                if isinstance(w, ScreenshotPreviewDialog) and w.isVisible():
                    self.assertIn(PINK_BG, w.styleSheet())
                    for button in w.findChildren(QPushButton):
                        if button.text() == label:
                            button.click()
                            return
            self.fail(f"preview dialog button {label} did not appear")

        QTimer.singleShot(250, run)

    def test_preview_discard_and_save_keep_lilly_visible(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = load_config()
            shots = Path(td) / "shots"
            stats = StatsStore(cfg, data_dir=Path(td))
            helpers = Helpers(cfg, stats)
            helpers.screenshot_setting = str(shots)
            brain = PetBrain(cfg, stats=stats)
            win = PetWindow(
                cfg,
                SpriteLibrary(cfg),
                brain,
                SoundPlayer(cfg["sound"]),
                stats=stats,
                helpers=helpers,
            )
            win.show()
            self.app.processEvents()

            # Discard: nothing saved and Lilly stays on the taskbar.
            self._click_preview_button("Don't save")
            win._action_screenshot_full()
            self.assertEqual(brain.bubble_text, "No screenshot saved.")
            self.assertTrue(win.isVisible(), "Lilly disappeared after discarding")
            self.assertFalse(shots.exists(), "discarded screenshot was written to disk")

            # Save: file written, counter incremented, Lilly still visible.
            self._click_preview_button("Save")
            win._action_screenshot_full()
            self.assertEqual(brain.bubble_text, "Got it!")
            self.assertTrue(win.isVisible(), "Lilly disappeared after saving")
            saved = list(shots.glob("Lilly_*.png"))
            self.assertEqual(len(saved), 1)
            self.assertEqual(stats.counters.get("screenshots"), 1)
            win.close()


if __name__ == "__main__":
    unittest.main()

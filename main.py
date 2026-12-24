#!/usr/bin/env python3
"""Lilly - a tiny pixel cat who lives on your Windows taskbar.

Run with:  python main.py
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from pet.behavior import PetBrain
from pet.cleanup import CleanupManager
from pet.config import load_config
from pet.focus import FocusManager
from pet.helpers import Helpers
from pet.sound import SoundPlayer
from pet.sprites import SpriteLibrary
from pet.stats import StatsStore
from pet.window import PetWindow

APP_NAME = "Lilly"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = APP_NAME


def install_startup() -> int:
    if sys.platform != "win32":
        print("Startup installation is only implemented for Windows.")
        return 1
    import winreg

    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        exe = pythonw
    command = f'"{exe}" "{ROOT / "main.py"}"'
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command)
    except OSError as exc:
        print(f"Could not install startup entry: {exc}")
        return 1
    print("Installed startup entry:")
    print(f"  {command}")
    print(f"{APP_NAME} will start automatically at your next login.")
    return 0


def remove_startup() -> int:
    if sys.platform != "win32":
        print("Startup removal is only implemented for Windows.")
        return 1
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, RUN_VALUE)
    except FileNotFoundError:
        print("No startup entry found.")
        return 0
    except OSError as exc:
        print(f"Could not remove startup entry: {exc}")
        return 1
    print(f"Removed {APP_NAME} from startup.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Lilly - a tiny pixel cat who lives on your taskbar."
    )
    ap.add_argument("--config", default=None, help="path to config.json")
    ap.add_argument("--install-startup", action="store_true", help="start the cat at login")
    ap.add_argument("--remove-startup", action="store_true", help="remove the login entry")
    ap.add_argument("--selftest", action="store_true", help="cycle all animations and exit")
    args = ap.parse_args()

    if args.install_startup:
        return install_startup()
    if args.remove_startup:
        return remove_startup()

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    # Lilly is a desktop companion: closing a dialog (e.g. dismissing a
    # screenshot preview) must never end the app. Only Quit or --selftest do.
    app.setQuitOnLastWindowClosed(False)

    config = load_config(args.config)
    sprites = SpriteLibrary(config)
    if sprites.missing:
        print("Missing animation frames (using placeholders):")
        for name in sprites.missing:
            print(f"  - {name}")
        print("Run: python tools/slice_sprites.py")
    for notice in sprites.notices:
        print(f"notice: {notice}")

    sound = SoundPlayer(config.get("sound", {}))
    if not sound.available:
        print("notice: no sounds/meow.wav or .mp3 found; running silently")

    stats = StatsStore(config)
    brain = PetBrain(config, on_meow=sound.play_meow, on_purr=sound.play_purr, stats=stats)
    cleanup = CleanupManager(config)
    focus = FocusManager(config)
    helpers = Helpers(config, stats)
    window = PetWindow(
        config,
        sprites,
        brain,
        sound,
        stats=stats,
        cleanup=cleanup,
        focus=focus,
        helpers=helpers,
    )
    window.show()

    if args.selftest:
        _run_selftest(app, brain, window)

    return app.exec()


def _run_selftest(app: QApplication, brain: PetBrain, window: PetWindow) -> None:
    """Short headless smoke test: play every animation once, then quit."""
    names = [n for n in brain.animations if n not in ("walk_left", "run_left")]
    state = {"i": 0}

    def step() -> None:
        if state["i"] >= len(names):
            app.quit()
            return
        name = names[state["i"]]
        state["i"] += 1
        if name == "sleep":
            brain.sleep_now()
        else:
            brain.play(name)
        window.update()

    if brain.follow_enabled:
        brain.toggle_follow()
    timer = QTimer(window)
    timer.timeout.connect(step)
    timer.start(550)
    window._selftest_timer = timer  # keep a reference alive
    print(f"selftest: cycling {len(names)} animations", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())

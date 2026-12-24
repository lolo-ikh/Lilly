"""Offscreen rendering + behaviour smoke test for Lilly."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
from PySide6.QtCore import QPoint
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from pet.behavior import PLAY_ACTIONS, PetBrain
from pet.config import load_config
from pet.palette import count_magenta
from pet.sound import SoundPlayer
from pet.sprites import SpriteLibrary
from pet.window import PetWindow

cfg = load_config()
app = QApplication([sys.argv[0]])
sprites = SpriteLibrary(cfg)

print("=== sprites ===")
for name, anim in sprites.animations.items():
    print(f"  {name:14s} frames={len(anim.frames)} fps={anim.fps} loop={anim.loop} size={anim.frames[0].size().toTuple()}")
print("missing:", sprites.missing)
print("notices:", sprites.notices)

# check every frame is non-empty and has no magenta shades left
print("=== frame check ===")
bad_magenta = 0
empty = 0
magenta_total = 0
for name, anim in sprites.animations.items():
    for i, img in enumerate(anim.frames):
        img = img.convertToFormat(QImage.Format_ARGB32)
        w, h = img.width(), img.height()
        arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(h, img.bytesPerLine() // 4, 4)[:, :w, :]
        alpha = arr[:, :, 3]
        if int((alpha > 0).sum()) == 0:
            empty += 1
            print(f"  EMPTY: {name}[{i}]")
        rgb = arr[:, :, [2, 1, 0]]  # BGRA -> RGB
        n = count_magenta(rgb, alpha, tuple(cfg.get("magenta", [251, 5, 251])), float(cfg.get("magenta_tolerance", 160)))
        magenta_total += n
        if n:
            bad_magenta += 1
            print(f"  MAGENTA: {name}[{i}] -> {n}")
print(f"empty frames: {empty}, frames with magenta: {bad_magenta}, magenta pixels: {magenta_total}")
assert empty == 0, "empty sprite frames"
assert magenta_total == 0, "magenta pixels survived slicing"

sound = SoundPlayer(cfg.get("sound", {}))
brain = PetBrain(cfg, on_meow=sound.play_meow)
win = PetWindow(cfg, sprites, brain, sound)
win.timer.stop()

print("=== window ===")
line = win._line_y_for(brain.pos[0])
print("  size", win.size().toTuple(), "scale", win.scale, "cat_rect", win.cat_rect.getRect())
print("  taskbar line", line, "feet", win.y() + win.cat_y + win.fh)
assert abs((win.y() + win.cat_y + win.fh) - round(line)) <= 1, "cat is not on the taskbar line"

# Render each animation's midpoint to a widget-sized image and count cat pixels.
print("=== paint check ===")
for name, anim in sprites.animations.items():
    if name in ("walk_left", "run_left"):
        continue
    mid = len(anim.frames) // 2
    brain.anim_name = name
    brain.anim_start = time.monotonic()
    brain.state = "action"
    brain.action_name = name
    brain.action_end = time.monotonic() + 100
    view = brain._view(time.monotonic())
    win._apply_view(view)
    img = win.grab().toImage().convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(h, img.bytesPerLine() // 4, 4)[:, :w, :]
    visible = int((arr[:, :, 3] > 0).sum())
    print(f"  {name:14s} painted non-transparent px={visible}")
    assert visible > 500, f"{name} painted nothing"

# Hit-testing on the rendered cat
img = sprites.frame("idle_sit", 0, win.scale, False)
ys, xs = [], []
for y in range(img.height()):
    for x in range(img.width()):
        if img.pixelColor(x, y).alpha() > 0:
            ys.append(y)
            xs.append(x)
cy = int(np.median(ys))
cx = int(np.median(xs))
print("=== hit test ===")
print("  opaque cat pixel (local):", (win.cat_x + cx, win.cat_y + cy), "->", win._is_opaque(QPoint(win.cat_x + cx, win.cat_y + cy)))
print("  corner (local): (2,2) ->", win._is_opaque(QPoint(2, 2)))
assert win._is_opaque(QPoint(win.cat_x + cx, win.cat_y + cy))
assert not win._is_opaque(QPoint(2, 2))
print("  bubble is painted above the cat and is not part of the hit region")

print("=== taskbar line (every screen) ===")
from PySide6.QtGui import QGuiApplication

for screen in QGuiApplication.screens():
    work = screen.availableGeometry()
    mid_x = work.center().x()
    got = win._line_y_for(mid_x)
    expected = work.bottom() + 1 - win.taskbar_offset
    print(f"  {screen.name()}: work bottom {work.bottom()}, line {got}")
    assert abs(got - expected) <= 1, (screen.name(), got, expected)

print("=== behaviour cycle ===")
names = ["idle_sit", "walk_right", "run_right", "roll_over", "meow", "sleep", "lick_paw", "pounce", "happy", "sit_look_up"]
now = time.monotonic()
line = win._line_y_for(500)
for name in names:
    if name == "sleep":
        brain.sleep_now(now)
    else:
        brain.play(name, now)
    view = brain.update(now, QPoint(500, line - 400), None, 1 / 30, line)
    print(f"  {name:14s} -> state={view.state} anim={view.anim} index={view.index} bubble={view.bubble}")
    assert view.anchor_y == line, "left the taskbar line"
    now += 0.1

# wake from sleep on cursor movement
brain.sleep_now(now)
now += 0.1
brain._first_update = True
brain.update(now, QPoint(10, line - 600), None, 1 / 30, line)
now += 0.1
v = brain.update(now, QPoint(400, line - 300), None, 1 / 30, line)
print("  wake -> state=", v.state, "anim=", v.anim)
assert v.state != "sleep"

print("=== intermittent following + sleep ===")
b = PetBrain(cfg)
b.set_bounds((0, 2000))
now = time.monotonic()
line_y = 700.0
cursor = QPoint(1500, line_y - 100)
b.set_position(500, line_y)
b._first_update = True
b.update(now, cursor, None, 1 / 30, line_y)
b.distract_next = now  # force a distraction instead of following
start_x = b.pos[0]
now += 1 / 30
v = b.update(now, cursor, None, 1 / 30, line_y)
print("  distracted -> state=", v.state, "anim=", v.anim, "x=", round(v.anchor_x, 1))
assert v.anchor_x == start_x, "a distraction should pause following"
assert v.anim in ("idle_sit", "lick_paw", "meow", "roll_over", "happy")
# With the distraction timer pushed out, she follows again.
b.state = "follow"
b.action_end = 0.0
b.distract_next = now + 100.0
now += 1 / 30
v = b.update(now, cursor, None, 1 / 30, line_y)
print("  following -> state=", v.state, "anim=", v.anim, "x=", round(v.anchor_x, 1))
assert v.anchor_x > start_x, "she should follow when not distracted"
assert v.anchor_y == line_y
# Long cursor inactivity puts her to sleep.
b.last_move_time = now - 1000.0
now += 1 / 30
v = b.update(now, cursor, None, 1 / 30, line_y)
print("  inactive -> state=", v.state, "anim=", v.anim)
assert v.state == "sleep"

print("OK")

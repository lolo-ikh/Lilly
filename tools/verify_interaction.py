"""Real-platform interaction probe for Lilly: click / drag / bubble / taskbar.

Uses posted Win32 mouse messages so the full path (Windows -> Qt -> our
handlers -> PetBrain) is exercised, then checks the brain state and that she
stays on the taskbar line.
"""
from __future__ import annotations

import ctypes
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from pet.behavior import PLAY_ACTIONS, PetBrain
from pet.config import load_config
from pet.sound import SoundPlayer
from pet.sprites import SpriteLibrary
from pet.window import PetWindow

app = QApplication([sys.argv[0]])
cfg = load_config()
sprites = SpriteLibrary(cfg)
brain = PetBrain(cfg)
win = PetWindow(cfg, sprites, brain, SoundPlayer(cfg["sound"]))
win.show()
for _ in range(20):
    app.processEvents()
    time.sleep(0.01)
win.timer.stop()
win._tick()
for _ in range(5):
    app.processEvents()

hwnd = int(win.winId())
user32 = ctypes.windll.user32
user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001

dpr = win.devicePixelRatioF()
line = win._line_y_for(brain.pos[0])
print("dpr", dpr, "win", win.pos().toTuple(), win.size().toTuple())
print("scale", win.scale, "cat", (win.fw, win.fh), "taskbar line", line)
print("window feet", win.y() + win.cat_y + win.fh)


def post(msg, x, y, wparam=0):
    lp = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
    user32.PostMessageW(hwnd, msg, wparam, lp)


def pump(n=20):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.01)


def assert_on_line(label: str) -> None:
    line_now = win._line_y_for(brain.pos[0])
    feet = win.y() + win.cat_y + win.fh
    print(f"{label}: feet {feet}, line {line_now}, brain y {brain.pos[1]}")
    assert abs(brain.pos[1] - line_now) < 0.6, (label, brain.pos[1], line_now)
    assert abs(feet - round(line_now)) <= 1, (label, feet, line_now)


assert_on_line("at startup")
assert win.scale == float(cfg["scale"]), win.scale

# pick an opaque pixel of the current image
img = win._image
pts = [(x, y) for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 0]
cx = sum(p[0] for p in pts) // len(pts)
cy = sum(p[1] for p in pts) // len(pts)
client = (round((win.cat_x + cx) * dpr), round((win.cat_y + cy) * dpr))
print("click client px", client, "local", (win.cat_x + cx, win.cat_y + cy))

# --- single click = pet (after the short double-click delay) ---
pets_before = win.stats.counters.get("pets", 0)
post(WM_MOUSEMOVE, *client)
pump(3)
post(WM_LBUTTONDOWN, *client, wparam=MK_LBUTTON)
pump(3)
post(WM_LBUTTONUP, *client)
pump(40)
print("after click: state=", brain.state, "anim=", brain.anim_name)
assert brain.state == "action" and brain.anim_name == "happy", "click did not trigger happy"
assert win.stats.counters.get("pets", 0) == pets_before + 1, "click did not count as a pet"

# let the action finish
brain.action_end = time.monotonic()
pump(5)

# --- double click = toolbox, not two pets ---
pets_before_double = win.stats.counters.get("pets", 0)
for _ in range(2):
    post(WM_LBUTTONDOWN, *client, wparam=MK_LBUTTON)
    pump(2)
    post(WM_LBUTTONUP, *client)
    pump(2)
pump(5)
print("after double click: toolbox visible=", bool(win._toolbox and win._toolbox.isVisible()))
assert win._toolbox is not None and win._toolbox.isVisible(), "double click did not open toolbox"
assert win.stats.counters.get("pets", 0) == pets_before_double, "double click counted as a pet"
win._toolbox.close()
pump(5)
brain.action_end = 0.0

# --- drag: she follows the pointer, then drops back onto the taskbar ---
pets_before_drag = win.stats.counters.get("pets", 0)
start = client
end = (client[0] + 120, client[1] + 40)
before = tuple(brain.pos)
post(WM_LBUTTONDOWN, *start, wparam=MK_LBUTTON)
pump(3)
for i in range(1, 6):
    mx = start[0] + (end[0] - start[0]) * i // 5
    my = start[1] + (end[1] - start[1]) * i // 5
    post(WM_MOUSEMOVE, mx, my, wparam=MK_LBUTTON)
    pump(3)
during = tuple(brain.pos)
print("drag pos", before, "->", during, "state=", brain.state)
assert brain.state == "drag"
assert abs(during[0] - before[0]) > 20 and abs(during[1] - before[1]) > 5, "drag did not move her"
post(WM_LBUTTONUP, *end)
pump(5)
win._tick()
pump(3)
print("after drop: pos", tuple(brain.pos), "state=", brain.state)
assert_on_line("after drop")
assert win.stats.counters.get("pets", 0) == pets_before_drag, "drag counted as a click"
assert not (win._toolbox and win._toolbox.isVisible()), "drag opened the toolbox"

# --- bubble ---
brain.follow_enabled = True
brain.show_bubble("mew", time.monotonic(), 10.0)
win._tick()
pump(2)
bubble_img = win.grab().toImage()
rect = win._bubble_rect()
sx = bubble_img.width() / win.width()
sy = bubble_img.height() / win.height()
painted = 0
for y in range(int(rect.top() * sy), int((rect.bottom() + 1) * sy), 2):
    for x in range(int(rect.left() * sx), int((rect.right() + 1) * sx), 2):
        if bubble_img.pixelColor(x, y).alpha() > 0:
            painted += 1
print("bubble rect", rect.getRect(), "grab", bubble_img.size().toTuple(), "painted samples", painted)
assert painted > 20, "bubble not painted"

# --- horizontal following (never up) ---
brain.bubble_text = None
line = win._line_y_for(500)
brain.set_position(300, line)
brain.last_move_time = time.monotonic()
brain.follow_enabled = True
now = time.monotonic()
v = brain.update(now, QPoint(900, line - 40), None, 0.033, line)
print("far cursor -> anim", v.anim, "state", v.state, "y", v.anchor_y)
assert v.anim in ("run_right", "run_left"), v.anim
assert v.anchor_y == line
brain.play_ready_at = now + 100.0  # keep playtime out of the walking check
v = brain.update(now + 0.033, QPoint(360, line - 40), None, 0.033, line)
print("close cursor -> anim", v.anim, "state", v.state)
assert v.anim == "sit_look_up" and v.state == "sit_look", (v.anim, v.state)

# --- cursor far above: idle, not following ---
brain.set_position(500, line)
brain.last_move_time = time.monotonic()
brain.idle_next = time.monotonic() + 100
now = time.monotonic()
v = brain.update(now, QPoint(1400, line - 700), None, 0.033, line)
print("far above -> anim", v.anim, "state", v.state)
assert v.state == "idle" and v.anim == "idle_sit", (v.state, v.anim)

# --- playtime: cursor low and close ---
brain.follow_enabled = True
brain.behavior["play_chance"] = 1.0
brain.play_ready_at = 0.0
brain.last_move_time = time.monotonic()
now = time.monotonic()
v = brain.update(now, QPoint(540, line - 30), None, 0.033, line)
print("near taskbar -> anim", v.anim, "state", v.state)
assert v.state == "action" and v.anim in PLAY_ACTIONS, (v.state, v.anim)
assert v.anchor_y == line

# --- pounce stays on the line ---
brain._start_action("pounce", now)
brain.action_target_x = brain.pos[0] + 150
x0 = brain.pos[0]
v = brain.update(now + 0.05, QPoint(540, line - 30), None, 0.05, line)
print("pounce -> anim", v.anim, "x", x0, "->", v.anchor_x, "y", v.anchor_y)
assert v.anim == "pounce"
assert v.anchor_x > x0
assert v.anchor_y == line
brain.action_end = 0.0

# --- sleep and wake ---
brain.sleep_now()
v = brain.update(time.monotonic(), QPoint(540, line - 30), None, 0.033, line)
assert v.state == "sleep"
now = time.monotonic()
brain.update(now, QPoint(700, line - 120), None, 0.033, line)
v = brain.update(now + 0.033, QPoint(760, line - 140), None, 0.033, line)
print("wake -> state", v.state, "anim", v.anim)
assert v.state != "sleep"

print("ALL OK")

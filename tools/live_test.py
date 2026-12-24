"""End-to-end smoke test for the cat window on Windows.

Launches the real app, checks the window flags, and verifies that per-pixel
click-through works by posting WM_NCHITTEST messages across the cat area and
reading the app's own decisions from the debug log.

Usage:
    python tools/live_test.py
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = ROOT / "tools" / "_live_test.log"

# The app is per-monitor DPI aware (Qt).  Make this test process aware too so
# Win32 coordinates are physical pixels instead of DPI-virtualised ones.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

WM_NCHITTEST = 0x0084
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001

user32 = ctypes.windll.user32
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]


def main() -> int:
    env = os.environ.copy()
    env.pop("QT_QPA_PLATFORM", None)
    env["LILLY_DEBUG_HIT"] = "1"

    log = LOG_PATH.open("w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        [sys.executable, "-u", str(ROOT / "main.py")],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    failures: list[str] = []

    def check(label: str, ok: bool) -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
        if not ok:
            failures.append(label)

    try:
        hwnd = 0
        for _ in range(40):
            time.sleep(0.2)
            hwnd = user32.FindWindowW(None, "Lilly")
            if hwnd:
                break
        print(f"window handle: {hwnd}")
        check("window created", bool(hwnd))
        if not hwnd:
            return 1

        time.sleep(0.5)

        exstyle = user32.GetWindowLongW(hwnd, -20)
        style = user32.GetWindowLongW(hwnd, -16)
        check("always on top", bool(exstyle & 0x00000008))
        check("layered (translucent)", bool(exstyle & 0x00080000))
        check("no title bar", not (style & 0x00C00000))

        # wait for the cat to settle near the cursor so the window stops moving
        last = None
        stable_since = None
        for _ in range(60):
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            current = (r.left, r.top)
            if current == last:
                if stable_since is None:
                    stable_since = time.time()
                elif time.time() - stable_since > 0.6:
                    break
            else:
                stable_since = None
            last = current
            time.sleep(0.2)

        client = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(client))
        origin = wintypes.POINT(client.left, client.top)
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        w, h = client.right - client.left, client.bottom - client.top
        import json

        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        scale = float(cfg.get("scale", 2.0))
        frame = int(cfg.get("frame_width", 64))
        cat_w = round(frame * scale)
        side = max(24, cat_w // 6)
        top = max(64, cat_w // 2)
        win_w_logical = cat_w + side * 2
        dpr = w / win_w_logical
        print(f"client area: {w}x{h} at {origin.x},{origin.y} (dpr {dpr:.2f}, scale {scale})")

        posted = 0
        for y in range(top, top + cat_w, 4):
            for x in range(side, side + cat_w, 4):
                px = origin.x + round(x * dpr)
                py = origin.y + round(y * dpr)
                user32.PostMessageW(hwnd, WM_NCHITTEST, 0, ((py & 0xFFFF) << 16) | (px & 0xFFFF))
                posted += 1
        user32.PostMessageW(hwnd, WM_NCHITTEST, 0, ((origin.y + 3) & 0xFFFF) << 16 | ((origin.x + 3) & 0xFFFF))
        time.sleep(0.8)

        text = LOG_PATH.read_text(encoding="utf-8", errors="replace")
        opaque = text.count("opaque=True")
        transparent = text.count("opaque=False")
        import re

        corner_lines = [
            line
            for line in text.splitlines()
            if re.search(r"local=\([0-3],[0-3]\)", line) and "opaque=False" in line
        ]
        print(f"hit tests: {posted} posted over the cat area, {opaque} clickable, {transparent} transparent")
        check("cat pixels are clickable", opaque > 150)
        check("window corner is click-through", bool(corner_lines))

        # click the middle of the cat and make sure the app survives
        cx = origin.x + round((side + cat_w // 2) * dpr)
        cy = origin.y + round((top + cat_w // 2) * dpr)
        lp = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
        user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lp)
        user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp)
        user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lp)
        time.sleep(0.8)
        check("app alive after click", proc.poll() is None)

        print()
        if failures:
            print(f"{len(failures)} check(s) failed")
            return 1
        print("all live checks passed")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


if __name__ == "__main__":
    raise SystemExit(main())

"""Measure Lilly's sprite bounds and palette so scale can be tuned by numbers.

    python tools/measure_cat.py

Prints the alpha bounding box of every frame, counts visible pixels that do not
fit any of the cat's colour families (and any magenta leftovers), and suggests
the scale that gives a 110 px tall cat on a 150% DPI desktop.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pet.palette import count_magenta  # noqa: E402


def dpr() -> float:
    """Effective DPI of the primary monitor (Qt uses this same ratio)."""
    try:
        import ctypes
        from ctypes import wintypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        user32 = ctypes.windll.user32
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        monitor = user32.MonitorFromWindow(None, 1)  # MONITOR_DEFAULTTOPRIMARY
        x, y = wintypes.UINT(), wintypes.UINT()
        ctypes.windll.shcore.GetDpiForMonitor.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.POINTER(wintypes.UINT),
            ctypes.POINTER(wintypes.UINT),
        ]
        ctypes.windll.shcore.GetDpiForMonitor(monitor, 0, ctypes.byref(x), ctypes.byref(y))
        return x.value / 96.0
    except Exception:
        return 1.5


def family(r: np.ndarray, g: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Broad colour families present in the sprite sheet, including blends."""
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    cream = (r > 190) & (g > 150) & (b > 120) & (r >= g - 5)
    orange = (r > 120) & (g > 45) & (g < 200) & (b < 165) & (r > g * 1.2)
    pink = (r > 170) & (g > 80) & (b > 140) & (b <= r + 20) & (g < r - 10)
    white = mn > 220
    dark = mx < 135
    return cream | orange | pink | white | dark


def main() -> int:
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    frames_dir = ROOT / cfg.get("frames_dir", "sprites/frames")
    ratio = dpr()
    magenta = tuple(cfg.get("magenta", [255, 0, 255]))
    tol = float(cfg.get("magenta_tolerance", 160))

    print(f"DPI ratio: {ratio:.2f}   configured scale: {cfg.get('scale')}")
    print(f"{'animation':14s} {'frames':>6s} {'bbox h (src px)':>16s} "
          f"{'on-screen h (px)':>17s} {'off-palette':>11s} {'magenta':>8s}")
    heights = []
    for folder in sorted(p for p in frames_dir.iterdir() if p.is_dir()):
        paths = sorted(folder.glob("frame_*.png"))
        hs: list[int] = []
        off = 0
        bad = 0
        for path in paths:
            a = np.array(Image.open(path).convert("RGBA"))
            rgb, alpha = a[:, :, :3], a[:, :, 3]
            vis = alpha > 0
            ys, xs = np.nonzero(vis)
            if len(ys):
                hs.append(int(ys.max() - ys.min() + 1))
            r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
            off += int((vis & ~family(r, g, b)).sum())
            bad += count_magenta(rgb, alpha, magenta, tol)
        if hs:
            heights.append((folder.name, int(round(float(np.median(hs))))))
        scale = float(cfg.get("scale", 2.0))
        typical = int(round(float(np.median(hs)))) if hs else 0
        print(f"{folder.name:14s} {len(paths):6d} {typical:16d} "
              f"{typical * scale * ratio:17.1f} {off:11d} {bad:8d}")

    if heights:
        # idle_sit is the normal standing pose used for the visible height.
        base = next((h for n, h in heights if n == "idle_sit"), heights[0][1])
        suggested = 110.0 / (ratio * base)
        print(f"\nStanding cat: {base} source px of visible pixels.")
        print(f"Suggested scale for 110 px on screen: {suggested:.3f} "
              f"(rounded: {round(suggested, 2):.2f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

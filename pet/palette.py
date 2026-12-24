"""Magenta background detection shared by the slicer and the verifiers.

The sprite sheet uses a magenta background, but anti-aliased edges blend that
magenta with the cat's outline and body, producing a whole family of dark and
pale magenta shades that a plain RGB distance test misses.  Detection is
therefore hue based:

* magenta/pink-purple hues (about 270-336 degrees), with
* a low green channel relative to red/blue, and
* enough saturation and brightness to be a real colour.

The cat's own pinks (nose, inner ears, tongue, hearts) sit around hue 321-323
with a green channel of roughly half the red channel, so they are explicitly
excluded by the green-ratio test.  ``magenta_masks`` returns two masks:

``strict``
    Pixels that are definitely background/fringe and are removed outright
    (including enclosed pockets of background between legs or under the tail).

``semi``
    Pixels that are only slightly magenta-tinted (blends at the silhouette).
    These are removed only when they touch the background; otherwise they are
    recoloured with the neighbouring cat colour so the outline stays solid.
"""
from __future__ import annotations

import numpy as np


def hsv_arrays(rgb: np.ndarray):
    """Vectorised HSV for an (H, W, 3) uint8/float RGB array."""
    rgb = rgb.astype(np.float32)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    delta = mx - mn
    sat = np.where(mx > 0, delta / np.maximum(mx, 1.0), 0.0)

    hue = np.zeros_like(mx)
    d = np.maximum(delta, 1e-6)
    m = (mx == r) & (delta > 0)
    hue[m] = (60.0 * ((g[m] - b[m]) / d[m])) % 360.0
    m = (mx == g) & (delta > 0) & (mx != r)
    hue[m] = 60.0 * ((b[m] - r[m]) / d[m]) + 120.0
    m = (mx == b) & (delta > 0) & (mx != r) & (mx != g)
    hue[m] = 60.0 * ((r[m] - g[m]) / d[m]) + 240.0
    return hue, sat, mx, mn


def green_ratio(rgb: np.ndarray) -> np.ndarray:
    rgb = rgb.astype(np.float32)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    return g / np.maximum(np.maximum(r, b), 1.0)


def magenta_masks(
    rgb: np.ndarray,
    magenta: tuple[int, int, int] = (251, 5, 251),
    tolerance: float = 160.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (strict, semi) boolean masks of magenta-like pixels."""
    rgb = rgb.astype(np.float32)
    hue, sat, mx, _mn = hsv_arrays(rgb)
    ratio = green_ratio(rgb)

    target = np.array(magenta, dtype=np.float32)
    dist = np.sqrt(((rgb - target) ** 2).sum(axis=2))

    bright = mx >= 80.0
    saturated = sat >= 0.28

    # The configured distance catches near-exact background shades; the green
    # guard keeps real pinks (which are also close in RGB distance) alive.
    near_bg = (dist <= float(tolerance)) & (ratio <= 0.45)

    # All hue-based magenta variants: dark anti-aliased fringe, light blends
    # with the background, and purple-tinted shadow pixels.
    hue_magenta = bright & saturated & (
        ((hue >= 262.0) & (hue <= 318.0) & (ratio <= 0.72)) |
        ((hue > 318.0) & (hue <= 336.0) & (ratio <= 0.36))
    )

    strict = near_bg | hue_magenta

    # Wider net for blends at the silhouette.  Only used next to transparency.
    semi = (mx >= 60.0) & (sat >= 0.20) & (
        ((hue >= 255.0) & (hue <= 322.0) & (ratio <= 0.85)) |
        ((hue > 322.0) & (hue <= 345.0) & (ratio <= 0.55))
    )
    semi &= ~strict
    return strict, semi


def defringe(
    rgb: np.ndarray,
    alpha: np.ndarray,
    semi: np.ndarray,
    passes: int = 2,
) -> int:
    """Recolour/clear semi-magenta pixels touching transparent pixels.

    ``rgb`` and ``alpha`` are modified in place.  Returns the number of pixels
    that were cleaned.
    """
    h, w = alpha.shape
    fixed = 0
    offs = (-1, 0, 1)
    for _ in range(max(1, passes)):
        vis = alpha > 0
        # transparent neighbours (4-connected) of visible pixels
        pad = np.pad(vis, 1, constant_values=False)
        touch = ~vis & (
            pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]
        )
        pad_t = np.pad(touch, 1, constant_values=False)
        exposed = vis & (
            pad_t[:-2, 1:-1] | pad_t[2:, 1:-1] | pad_t[1:-1, :-2] | pad_t[1:-1, 2:]
        )
        todo = np.argwhere(exposed & semi)
        if todo.size == 0:
            break
        # Work on a copy of visibility so pixels fixed during this pass are not
        # immediately reused as neighbours.
        vis_snapshot = vis.copy()
        for y, x in todo:
            best = None
            best_key = None
            for dy in offs:
                for dx in offs:
                    if dy == 0 and dx == 0:
                        continue
                    ny, nx = y + dy, x + dx
                    if ny < 0 or nx < 0 or ny >= h or nx >= w:
                        continue
                    if not vis_snapshot[ny, nx] or semi[ny, nx]:
                        continue
                    key = (dy * dy + dx * dx, float(np.max(rgb[ny, nx])))
                    if best_key is None or key < best_key:
                        best_key = key
                        best = (ny, nx)
            if best is None:
                alpha[y, x] = 0
            else:
                rgb[y, x] = rgb[best[0], best[1]]
            semi[y, x] = False
            fixed += 1
    return fixed


def count_magenta(rgb: np.ndarray, alpha: np.ndarray | None = None, magenta=(251, 5, 251), tolerance=160.0) -> int:
    """Number of visible magenta-ish pixels (should be zero after slicing)."""
    strict, _ = magenta_masks(rgb, magenta, tolerance)
    if alpha is not None:
        strict &= alpha > 0
    return int(strict.sum())

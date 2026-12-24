#!/usr/bin/env python3
"""Slice the cat sprite sheet into individual animation frames.

The sheet is expected to be a grid of animation rows.  The slicer first looks
for dark grid lines; if there are none (ChatGPT sheets often forget them) it
falls back to content-aware row/frame detection.  Detached bits such as hearts,
"Z" marks and little meow marks are kept with their frame.

Usage:
    python tools/slice_sprites.py
    python tools/slice_sprites.py --sheet sprites/spritesheet.png
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

try:
    from scipy import ndimage
except ImportError:  # pragma: no cover - scipy is in requirements
    ndimage = None

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pet.palette import count_magenta, defringe, magenta_masks  # noqa: E402


# ---------------------------------------------------------------------------
# small helpers


def load_config(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def runs_of_true(values: np.ndarray, min_len: int = 1) -> list[tuple[int, int]]:
    """Return [start, end] runs of True values, inclusive."""
    out: list[tuple[int, int]] = []
    start = None
    for i, v in enumerate(values):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= min_len:
                out.append((start, i - 1))
            start = None
    if start is not None and len(values) - start >= min_len:
        out.append((start, len(values) - 1))
    return out


def median(values):
    values = sorted(values)
    if not values:
        return 0
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


# ---------------------------------------------------------------------------
# background / line detection


def build_foreground(rgb: np.ndarray, magenta: tuple[int, int, int], tol: float) -> np.ndarray:
    """True where the pixel is not magenta background or a magenta fringe."""
    strict, _semi = magenta_masks(rgb, magenta, tol)
    return ~strict


def detect_grid_lines(dark: np.ndarray, min_frac: float = 0.55):
    """Find horizontal and vertical dark line runs.

    Returns (row_line_centers, col_line_centers, row_runs, col_runs).
    """
    h, w = dark.shape
    row_counts = dark.sum(axis=1)
    col_counts = dark.sum(axis=0)
    row_runs = runs_of_true(row_counts > w * min_frac, 1)
    col_runs = runs_of_true(col_counts > h * min_frac, 1)
    row_centers = [(a + b) // 2 for a, b in row_runs]
    col_centers = [(a + b) // 2 for a, b in col_runs]
    return row_centers, col_centers, row_runs, col_runs


def strip_line_pixels(fg: np.ndarray, row_runs, col_runs, radius: int = 1) -> np.ndarray:
    """Remove a thin strip around detected grid lines from the content mask."""
    if not row_runs and not col_runs:
        return fg
    out = fg.copy()
    h, w = out.shape
    for a, b in row_runs:
        y0 = max(0, a - radius)
        y1 = min(h - 1, b + radius)
        out[y0 : y1 + 1, :] = False
    for a, b in col_runs:
        x0 = max(0, a - radius)
        x1 = min(w - 1, b + radius)
        out[:, x0 : x1 + 1] = False
    return out


# ---------------------------------------------------------------------------
# content-aware layout


def find_row_bands(fg: np.ndarray) -> list[tuple[int, int]]:
    proj = fg.sum(axis=1)
    threshold = max(3, int(fg.shape[1] * 0.0015))
    bands = runs_of_true(proj > threshold, 4)
    if not bands:
        return [(0, fg.shape[0] - 1)]

    # merge bands separated by tiny gaps
    merged: list[list[int]] = []
    for a, b in bands:
        if merged and a - merged[-1][1] <= 3:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    bands = [tuple(x) for x in merged]

    med_h = median([b - a + 1 for a, b in bands])
    split_bands: list[tuple[int, int]] = []

    def split_band(a: int, b: int) -> None:
        height = b - a + 1
        if height <= max(12, int(med_h * 1.55)):
            split_bands.append((a, b))
            return
        seg = proj[a : b + 1].astype(np.float64)
        margin = max(4, int(len(seg) * 0.08))
        if len(seg) <= margin * 2:
            split_bands.append((a, b))
            return
        inner = seg[margin : len(seg) - margin]
        idx = int(np.argmin(inner)) + margin
        valley = seg[idx]
        if valley < max(5, seg.max() * 0.13):
            split_band(a, a + idx - 1)
            split_band(a + idx, b)
        else:
            split_bands.append((a, b))

    for a, b in bands:
        split_band(a, b)
    split_bands.sort()
    return split_bands


def components_in_band(fg_band: np.ndarray, min_area: int = 40):
    """Connected components in a band; returns list of dicts."""
    if ndimage is None:
        # fallback: one component per column projection run
        proj = fg_band.sum(axis=0)
        runs = runs_of_true(proj > 0, 2)
        comps = []
        for a, b in runs:
            comps.append(
                {
                    "x0": a,
                    "x1": b,
                    "y0": 0,
                    "y1": fg_band.shape[0] - 1,
                    "area": int(fg_band[:, a : b + 1].sum()),
                }
            )
        return comps

    lab, n = ndimage.label(fg_band, structure=np.ones((3, 3), dtype=np.uint8))
    comps = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        ys, xs = sl
        area = int((lab[sl] == i).sum())
        if area < min_area:
            continue
        comps.append(
            {
                "x0": int(xs.start),
                "x1": int(xs.stop - 1),
                "y0": int(ys.start),
                "y1": int(ys.stop - 1),
                "area": area,
            }
        )
    comps.sort(key=lambda c: (c["x0"], c["y0"]))
    return comps


def group_components(comps, merge_gap: int = 28) -> list[dict]:
    """Merge components that clearly belong to the same frame.

    Frames are separated by a much larger gap than a cat and its detached
    heart / Z mark, so a small horizontal gap is the main signal.
    """
    groups: list[dict] = []
    for c in comps:
        if not groups:
            groups.append(
                {
                    "x0": c["x0"],
                    "x1": c["x1"],
                    "y0": c["y0"],
                    "y1": c["y1"],
                    "area": c["area"],
                    "parts": [c],
                }
            )
            continue
        g = groups[-1]
        hgap = max(0, c["x0"] - g["x1"] - 1)
        vgap = max(0, max(g["y0"], c["y0"]) - min(g["y1"], c["y1"]) - 1)
        if hgap <= merge_gap and (vgap <= 35 or hgap <= 10):
            g["x0"] = min(g["x0"], c["x0"])
            g["x1"] = max(g["x1"], c["x1"])
            g["y0"] = min(g["y0"], c["y0"])
            g["y1"] = max(g["y1"], c["y1"])
            g["area"] += c["area"]
            g["parts"].append(c)
        else:
            groups.append(
                {
                    "x0": c["x0"],
                    "x1": c["x1"],
                    "y0": c["y0"],
                    "y1": c["y1"],
                    "area": c["area"],
                    "parts": [c],
                }
            )
    # choose the largest part as the cat body (used for alignment)
    for g in groups:
        main = max(g["parts"], key=lambda c: c["area"])
        g["main"] = main
    return groups


# ---------------------------------------------------------------------------
# slicing


def remove_magenta(img: Image.Image, magenta, tol: float):
    """Remove every magenta shade, including anti-aliased fringe pixels.

    Real pinks (nose, inner ears, tongue, hearts) are hue-321-ish with a
    healthy green channel and are protected by the green-ratio test in
    :func:`pet.palette.magenta_masks`.  Fringe pixels that only partly blend
    into the background are recoloured with their nearest cat-coloured
    neighbour so the silhouette stays solid.
    """
    rgba = np.array(img.convert("RGBA"))
    rgb = rgba[:, :, :3]
    alpha = rgba[:, :, 3].copy()
    strict, semi = magenta_masks(rgb, magenta, tol)
    alpha[strict] = 0
    cleaned = defringe(rgb, alpha, semi)
    rgba[:, :, :3] = rgb
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba, "RGBA"), cleaned


def clear_outer_ring(img: Image.Image, ring: int = 1) -> Image.Image:
    """Clear the outer ring of a crop so leftover grid-line pixels vanish."""
    rgba = np.array(img.convert("RGBA"))
    if ring <= 0:
        return img
    h, w = rgba.shape[:2]
    rgba[:ring, :, 3] = 0
    rgba[-ring:, :, 3] = 0
    rgba[:, :ring, 3] = 0
    rgba[:, -ring:, 3] = 0
    return Image.fromarray(rgba, "RGBA")


def slice_frames(
    rgba_source: Image.Image,
    assignments,
    target_w: int,
    target_h: int,
    pad: int,
    debug_dir: Path,
    magenta=(251, 5, 251),
    tol: float = 160.0,
):
    # global content size so every frame uses the same scale
    max_w = 1
    max_h = 1
    for _, groups, _ in assignments:
        for g in groups:
            max_w = max(max_w, g["x1"] - g["x0"] + 3)  # + 1px margin each side
            max_h = max(max_h, g["y1"] - g["y0"] + 3)
    usable_w = max(1, target_w - pad * 2)
    usable_h = max(1, target_h - pad * 2)
    scale = min(usable_w / max_w, usable_h / max_h)

    results = {}
    warnings = []
    magenta_report: dict[str, int] = {}
    for anim_name, groups, expected in assignments:
        out_dir = debug_dir / anim_name
        out_dir.mkdir(parents=True, exist_ok=True)
        frame_meta = []
        anim_bad = 0
        for idx, g in enumerate(groups):
            # crop with a one pixel safety margin
            cx0 = max(0, g["x0"] - 1)
            cy0 = max(0, g["y0"] - 1)
            cx1 = min(rgba_source.width, g["x1"] + 2)
            cy1 = min(rgba_source.height, g["y1"] + 2)
            crop = rgba_source.crop((cx0, cy0, cx1, cy1))
            crop = clear_outer_ring(crop, 1)

            sw = max(1, round(crop.width * scale))
            sh = max(1, round(crop.height * scale))
            crop_s = crop.resize((sw, sh), Image.Resampling.NEAREST)

            main = g["main"]
            main_cx = ((main["x0"] + main["x1"]) / 2.0 - cx0) * scale
            main_bottom = (main["y1"] - cy0) * scale

            paste_x = round(target_w / 2.0 - main_cx)
            paste_y = round(target_h - pad - main_bottom)

            canvas = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
            canvas.paste(crop_s, (paste_x, paste_y), crop_s)

            # verify no magenta shades survived
            arr = np.array(canvas)
            bad = count_magenta(arr[:, :, :3], arr[:, :, 3], magenta, tol)
            anim_bad += bad
            if bad:
                warnings.append(
                    f"{anim_name} frame {idx}: {bad} magenta-ish pixels remain"
                )

            filename = out_dir / f"frame_{idx:02d}.png"
            canvas.save(filename)
            alpha_bbox = canvas.getchannel("A").getbbox()
            frame_meta.append(
                {
                    "index": idx,
                    "file": str(filename.relative_to(ROOT)).replace("\\", "/"),
                    "source_bbox": [cx0, cy0, cx1 - 1, cy1 - 1],
                    "main_bbox": [main["x0"], main["y0"], main["x1"], main["y1"]],
                    "paste": [paste_x, paste_y],
                    "alpha_bbox": list(alpha_bbox) if alpha_bbox else None,
                }
            )
        results[anim_name] = {
            "expected": expected,
            "actual": len(groups),
            "folder": str(out_dir.relative_to(ROOT)).replace("\\", "/"),
            "frames": frame_meta,
        }
        magenta_report[anim_name] = anim_bad
    return results, scale, warnings, magenta_report


# ---------------------------------------------------------------------------
# debug image


def draw_debug(
    source: Image.Image,
    even_grid,
    row_bands,
    assignments,
    row_centers,
    col_centers,
    path: Path,
):
    debug = source.convert("RGB").copy()
    draw = ImageDraw.Draw(debug)

    # even-division reference grid (faint)
    cols, rows = even_grid
    cw = debug.width / cols
    ch = debug.height / rows
    for i in range(cols + 1):
        x = round(i * cw)
        draw.line([(x, 0), (x, debug.height)], fill=(120, 120, 120), width=1)
    for j in range(rows + 1):
        y = round(j * ch)
        draw.line([(0, y), (debug.width, y)], fill=(120, 120, 120), width=1)

    # detected lines (red)
    for y in row_centers:
        draw.line([(0, y), (debug.width, y)], fill=(255, 0, 0), width=2)
    for x in col_centers:
        draw.line([(x, 0), (x, debug.height)], fill=(255, 0, 0), width=2)

    # content row bands (blue)
    for a, b in row_bands:
        draw.line([(0, a), (debug.width, a)], fill=(40, 100, 255), width=2)
        draw.line([(0, b), (debug.width, b)], fill=(40, 100, 255), width=2)

    # assigned frame boxes (green) and labels
    for anim_name, groups, expected in assignments:
        for idx, g in enumerate(groups):
            draw.rectangle(
                [g["x0"], g["y0"], g["x1"], g["y1"]],
                outline=(0, 230, 0),
                width=2,
            )
            draw.text((g["x0"] + 2, max(0, g["y0"] - 11)), f"{anim_name}[{idx}]", fill=(0, 160, 0))
        draw.text((4, max(0, groups[0]["y0"] - 11) if groups else 0), anim_name, fill=(0, 0, 0))

    path.parent.mkdir(parents=True, exist_ok=True)
    debug.save(path)


# ---------------------------------------------------------------------------
# main


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--sheet", default=None, help="override the sheet path in config.json")
    ap.add_argument("--frames-dir", default=None, help="override the output directory")
    ap.add_argument("--no-debug", action="store_true")
    args = ap.parse_args()

    cfg = load_config(Path(args.config))
    sheet_path = Path(args.sheet) if args.sheet else ROOT / cfg["sheet"]
    frames_dir = Path(args.frames_dir) if args.frames_dir else ROOT / cfg["frames_dir"]
    target_w = int(cfg.get("frame_width", 64))
    target_h = int(cfg.get("frame_height", 64))
    magenta = tuple(cfg.get("magenta", [255, 0, 255]))
    tol = float(cfg.get("magenta_tolerance", 160))
    pad = max(1, min(target_w, target_h) // 32)

    if not sheet_path.exists():
        print(f"ERROR: sheet not found: {sheet_path}", file=sys.stderr)
        return 2

    source = Image.open(sheet_path).convert("RGB")
    rgb = np.array(source)
    print(f"Sheet: {sheet_path}")
    print(f"Size:  {source.width} x {source.height}")

    fg = build_foreground(rgb, magenta, tol)
    # dark pixels for grid-line detection (pure black-ish)
    dark = rgb.max(axis=2) < 90
    row_centers, col_centers, row_runs, col_runs = detect_grid_lines(dark)
    print(f"Detected black grid lines: {len(row_runs)} horizontal, {len(col_runs)} vertical")
    if row_centers or col_centers:
        print(f"  horizontal centers: {row_centers}")
        print(f"  vertical centers:   {col_centers}")

    fg = strip_line_pixels(fg, row_runs, col_runs, 1)

    # content-aware row bands (also used when no grid lines exist)
    row_bands = find_row_bands(fg)
    print(f"Content row bands ({len(row_bands)}):")
    for i, (a, b) in enumerate(row_bands, 1):
        print(f"  {i}: y {a}-{b} (height {b - a + 1})")

    # expected animations (skip mirror-only entries)
    expected = [
        (name, int(meta.get("frames", 1)))
        for name, meta in cfg["animations"].items()
        if "mirror_of" not in meta
    ]

    # detect frames per band and assign to animations
    assignments = []
    warnings: list[str] = []
    ai = 0
    for band_index, (a, b) in enumerate(row_bands):
        band_fg = fg[a : b + 1, :]
        comps = components_in_band(band_fg, min_area=40)
        # offset y back to sheet coordinates
        for c in comps:
            c["y0"] += a
            c["y1"] += a
        groups = group_components(comps, merge_gap=28)
        groups = [g for g in groups if (g["x1"] - g["x0"] + 1) >= 8 and g["area"] >= 200]
        if not groups:
            warnings.append(f"row band {band_index + 1} had no usable frames")
            continue
        if ai >= len(expected):
            warnings.append(
                f"extra content row band {band_index + 1} with {len(groups)} frames (no animation left)"
            )
            continue

        group_count = len(groups)
        split_k = None
        for k in range(2, min(5, len(expected) - ai + 1)):
            if sum(expected[ai + j][1] for j in range(k)) == group_count:
                split_k = k
                break

        if split_k is not None:
            offset = 0
            for j in range(split_k):
                name, exp = expected[ai + j]
                take = groups[offset : offset + exp]
                assignments.append((name, take, exp))
                offset += exp
                if len(take) != exp:
                    warnings.append(
                        f"{name}: expected {exp} frames, got {len(take)}"
                    )
            ai += split_k
        else:
            name, exp = expected[ai]
            assignments.append((name, groups, exp))
            if group_count != exp:
                warnings.append(f"{name}: expected {exp} frames, got {group_count}")
            ai += 1

    if ai < len(expected):
        for name, exp in expected[ai:]:
            warnings.append(f"missing animation row: {name} (expected {exp} frames)")

    print("\nAnimation assignment:")
    for name, groups, exp in assignments:
        note = "" if len(groups) == exp else f"  <-- expected {exp}"
        print(f"  {name:14s} {len(groups):2d} frames{note}")

    # clear old frame folders (but do not delete unrelated files)
    frames_dir.mkdir(parents=True, exist_ok=True)
    for name, _, _ in assignments:
        out = frames_dir / name
        if out.exists():
            for old in out.glob("frame_*.png"):
                old.unlink()

    # make all frame crops transparent (removes every magenta shade)
    rgba_source, defringed = remove_magenta(source, magenta, tol)

    results, scale, slice_warnings, magenta_report = slice_frames(
        rgba_source, assignments, target_w, target_h, pad, frames_dir, magenta, tol
    )
    warnings.extend(slice_warnings)

    cols = int(cfg.get("sheet_columns", 8))
    rows = int(cfg.get("sheet_rows", 10))
    if not args.no_debug:
        draw_debug(
            source,
            (cols, rows),
            row_bands,
            assignments,
            row_centers,
            col_centers,
            ROOT / "tools" / "debug_grid.png",
        )

    layout = {
        "source": str(sheet_path.relative_to(ROOT)).replace("\\", "/")
        if sheet_path.is_relative_to(ROOT)
        else str(sheet_path),
        "image_size": [source.width, source.height],
        "grid_lines": {
            "horizontal_centers": row_centers,
            "vertical_centers": col_centers,
        },
        "row_bands": row_bands,
        "even_grid_reference": [cols, rows],
        "target_frame": [target_w, target_h],
        "scale": scale,
        "animations": results,
        "magenta_pixels_remaining": magenta_report,
        "fringe_pixels_cleaned": defringed,
        "warnings": warnings,
    }
    layout_path = frames_dir / "layout.json"
    layout_path.write_text(json.dumps(layout, indent=2), encoding="utf-8")

    print(f"\nWrote {len(assignments)} animation folders to {frames_dir}")
    print(f"Wrote {layout_path}")
    if not args.no_debug:
        print(f"Wrote {ROOT / 'tools' / 'debug_grid.png'}")

    print(f"\nMagenta/fringe pixels cleaned at the silhouette: {defringed}")
    print("Magenta-ish pixels left per animation (must be 0):")
    for name, bad in magenta_report.items():
        flag = "" if bad == 0 else "  <-- FAIL"
        print(f"  {name:14s} {bad}{flag}")
    leftovers = sum(magenta_report.values())
    if leftovers:
        warnings.append(f"{leftovers} magenta-ish pixels remain after slicing")
    else:
        print("  all animations clean: 0 magenta-ish pixels")

    if warnings:
        print("\nWarnings:")
        for w in warnings:
            print(f"  ! {w}")
    else:
        print("\nNo layout warnings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Build a contact sheet of the sliced animations for quick visual review.

    python tools/preview_frames.py

Writes tools/preview.png: one row per animation, frames left to right, drawn
at 2x over a checkerboard so transparency and edge quality are visible.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
PREVIEW_SCALE = 2
CELL_PAD = 6
LABEL_W = 120
HEADER_H = 22


def checker(size: tuple[int, int], box: int = 8) -> Image.Image:
    img = Image.new("RGB", size, (58, 58, 62))
    draw = ImageDraw.Draw(img)
    for y in range(0, size[1], box):
        for x in range(0, size[0], box):
            if (x // box + y // box) % 2:
                draw.rectangle([x, y, x + box - 1, y + box - 1], fill=(72, 72, 78))
    return img


def main() -> int:
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    frames_dir = ROOT / cfg["frames_dir"]
    anims = cfg["animations"]
    order = [name for name in anims if "mirror_of" not in anims[name]]
    mirrored = [name for name in anims if "mirror_of" in anims[name]]

    src_cache: dict[str, list[Image.Image]] = {}
    for name in order:
        folder = frames_dir / name
        src_cache[name] = [
            Image.open(p).convert("RGBA") for p in sorted(folder.glob("frame_*.png"))
        ]
    for name in mirrored:
        source = anims[name]["mirror_of"]
        take = int(anims[name].get("frames", len(src_cache.get(source, []))))
        src_cache[name] = [im.transpose(Image.FLIP_LEFT_RIGHT) for im in src_cache[source][:take]]

    rows = order + mirrored
    frame_w, frame_h = int(cfg["frame_width"]), int(cfg["frame_height"])
    cell_w = frame_w * PREVIEW_SCALE + CELL_PAD * 2
    cell_h = frame_h * PREVIEW_SCALE + CELL_PAD * 2
    cols = max(len(src_cache.get(r, [])) for r in rows) if rows else 1
    width = LABEL_W + cols * cell_w + 10
    height = HEADER_H + len(rows) * cell_h + 10

    sheet = checker((width, height))
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 5), "sliced animations (2x, magenta removed)", fill=(230, 230, 230))

    for row_index, name in enumerate(rows):
        y = HEADER_H + row_index * cell_h + CELL_PAD
        draw.text((8, y + frame_h), name, fill=(220, 220, 220))
        for col, img in enumerate(src_cache.get(name, [])):
            x = LABEL_W + col * cell_w + CELL_PAD
            cell = checker((frame_w * PREVIEW_SCALE, frame_h * PREVIEW_SCALE), 8)
            big = img.resize(
                (frame_w * PREVIEW_SCALE, frame_h * PREVIEW_SCALE),
                Image.Resampling.NEAREST,
            )
            cell.paste(big, (0, 0), big)
            sheet.paste(cell, (x, y))
            draw.rectangle(
                [x - 1, y - 1, x + big.width, y + big.height],
                outline=(110, 110, 120),
            )

    out = ROOT / "tools" / "preview.png"
    sheet.save(out)
    print(f"wrote {out} ({width}x{height})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

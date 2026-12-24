"""Render docs/lilly.png, the hero picture of Lilly used in README.md.

Uses only PySide6 and her existing sprite frames (no extra dependencies).
"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter, QPen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "lilly.png"
FRAMES = ROOT / "sprites" / "frames"

BG = QColor("#fff0f7")
GRID = QColor("#ffe1ee")
PINK = QColor("#e85fa3")
BORDER = QColor("#d94d92")
TEXT = QColor("#6b1f48")
BUBBLE_BG = QColor(255, 224, 239)
BUBBLE_BORDER = QColor(214, 65, 134)
BUBBLE_TEXT = QColor(98, 30, 66)


def load_frame(anim: str, index: int = 0) -> QImage:
    img = QImage(str(FRAMES / anim / f"frame_{index:02d}.png"))
    if img.isNull():
        raise RuntimeError(f"missing sprite frame: {anim} frame {index}")
    return img.convertToFormat(QImage.Format_ARGB32)


def upscale(img: QImage, factor: int) -> QImage:
    return img.scaled(
        img.width() * factor,
        img.height() * factor,
        Qt.IgnoreAspectRatio,
        Qt.FastTransformation,
    )


def draw_bubble(painter: QPainter, rect: QRect, text: str, font: QFont) -> None:
    painter.setFont(font)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(120, 30, 75, 70))
    painter.drawRect(rect.translated(3, 3))
    painter.setBrush(BUBBLE_BG)
    painter.setPen(QPen(BUBBLE_BORDER, 3))
    painter.drawRect(rect)
    cx = rect.center().x()
    tail = [
        QPoint(cx - 8, rect.bottom()),
        QPoint(cx + 8, rect.bottom()),
        QPoint(cx, rect.bottom() + 10),
    ]
    painter.setBrush(BUBBLE_BG)
    painter.drawPolygon(tail)
    painter.setPen(QPen(BUBBLE_BORDER, 3))
    painter.drawLine(tail[0], tail[2])
    painter.drawLine(tail[1], tail[2])
    painter.setPen(BUBBLE_TEXT)
    painter.drawText(rect, Qt.AlignCenter, text)


def main() -> None:
    app = QGuiApplication([])  # needed for QFontMetrics
    w, h = 800, 380
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(BG)

    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing, False)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, False)

    # Gentle pink pixel grid and a pixel-style border.
    painter.setPen(Qt.NoPen)
    painter.setBrush(GRID)
    for y in range(0, h, 24):
        for x in range(0, w, 24):
            if ((x // 24) + (y // 24)) % 2 == 0:
                painter.drawRect(x, y, 24, 24)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(BORDER, 6))
    painter.drawRect(3, 3, w - 6, h - 6)

    # Title.
    title_font = QFont("Consolas", 44, QFont.Bold)
    painter.setFont(title_font)
    painter.setPen(TEXT)
    painter.drawText(QRect(32, 22, 400, 70), Qt.AlignLeft | Qt.AlignVCenter, "Lilly")
    sub_font = QFont("Consolas", 15)
    painter.setFont(sub_font)
    painter.setPen(BUBBLE_BORDER)
    painter.drawText(
        QRect(34, 88, 460, 30),
        Qt.AlignLeft | Qt.AlignVCenter,
        "a tiny pixel cat on your Windows taskbar",
    )

    # A pink speech bubble above the happy Lilly.
    bubble_font = QFont("Consolas", 17, QFont.Bold)
    fm = QFontMetrics(bubble_font)
    tw = fm.horizontalAdvance("purr~")
    bubble = QRect(520 - tw // 2 - 18, 108, tw + 36, 44)
    draw_bubble(painter, bubble, "purr~", bubble_font)

    # Three real poses from her sprite frames, drawn large with nearest-neighbour.
    # Frame row 63 is her feet at 4x = 252 px, so top=100 puts them on y=352
    # (the top edge of the pink taskbar strip below).
    poses = [
        ("idle_sit", 80, 100),
        ("happy", 360, 100),
        ("sleep", 640, 100),
    ]
    for anim, cx, top in poses:
        frame = upscale(load_frame(anim), 4)
        painter.drawImage(cx - frame.width() // 2, top, frame)

    # Taskbar line at her feet, in Lilly's pink palette.
    painter.setPen(Qt.NoPen)
    painter.setBrush(PINK)
    painter.drawRect(6, h - 28, w - 12, 22)
    painter.setBrush(BG)
    for x in range(28, w - 40, 32):
        painter.drawRect(x, h - 20, 18, 6)

    painter.end()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if not img.save(str(OUT), "PNG"):
        raise RuntimeError(f"could not save {OUT}")
    print(f"wrote {OUT} ({img.width()}x{img.height()})")


if __name__ == "__main__":
    main()

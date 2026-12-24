"""Sprite loading, mirroring, nearest-neighbour scaling and placeholders."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

from .config import resolve


@dataclass
class Animation:
    name: str
    frames: list[QImage]
    fps: float
    loop: bool


@dataclass
class SpriteLibrary:
    config: dict
    animations: dict[str, Animation] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    _cache: dict = field(default_factory=dict)
    _cache_limit: int = 240

    def __post_init__(self) -> None:
        self.frame_w = int(self.config.get("frame_width", 64))
        self.frame_h = int(self.config.get("frame_height", 64))
        self._load_all()

    # ------------------------------------------------------------------
    def _load_all(self) -> None:
        self._raw_frames: dict[str, list[QImage]] = {}
        for name, meta in self.config["animations"].items():
            if "mirror_of" in meta:
                source = meta["mirror_of"]
                src_frames = self._raw_frames.get(source)
                if not src_frames:
                    frames = [self._placeholder(name) for _ in range(int(meta.get("frames", 1)))]
                    self.missing.append(name)
                else:
                    take = min(int(meta.get("frames", len(src_frames))), len(src_frames))
                    frames = [img.mirrored(True, False) for img in src_frames[:take]]
                    if take < int(meta.get("frames", take)):
                        self.notices.append(
                            f"{name}: using {take} mirrored frames from {source}"
                        )
            else:
                frames = self._load_animation(name, meta)
            self.animations[name] = Animation(
                name=name,
                frames=frames,
                fps=float(meta.get("fps", 8)),
                loop=bool(meta.get("loop", True)),
            )
            self._raw_frames[name] = frames

    def _load_animation(self, name: str, meta: dict) -> list[QImage]:
        folder = resolve(self.config["frames_dir"]) / name
        expected = int(meta.get("frames", 1))
        paths = sorted(folder.glob("frame_*.png")) if folder.is_dir() else []
        if not paths:
            self.missing.append(name)
            return [self._placeholder(name) for _ in range(expected)]

        if len(paths) < expected:
            self.notices.append(
                f"{name}: config says {expected} frames, only {len(paths)} PNGs found"
            )
        paths = paths[:expected]
        frames: list[QImage] = []
        for path in paths:
            img = QImage(str(path))
            if img.isNull():
                self.notices.append(f"{name}: could not read {path.name}")
                continue
            img = img.convertToFormat(QImage.Format_ARGB32)
            if img.width() != self.frame_w or img.height() != self.frame_h:
                img = img.scaled(
                    self.frame_w,
                    self.frame_h,
                    Qt.IgnoreAspectRatio,
                    Qt.FastTransformation,
                )
            frames.append(img)
        if not frames:
            self.missing.append(name)
            return [self._placeholder(name) for _ in range(expected)]
        if len(frames) < expected:
            self.notices.append(f"{name}: using {len(frames)} of {expected} frames")
        return frames

    # ------------------------------------------------------------------
    def _placeholder(self, name: str) -> QImage:
        img = QImage(self.frame_w, self.frame_h, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        digest = hashlib.md5(name.encode("utf-8")).digest()
        color = QColor(120 + digest[0] % 100, 90 + digest[1] % 100, 120 + digest[2] % 100)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.fillRect(4, 4, self.frame_w - 8, self.frame_h - 8, color)
        painter.setPen(QPen(QColor(30, 30, 30), 3))
        painter.drawRect(4, 4, self.frame_w - 8, self.frame_h - 8)
        painter.setPen(Qt.white)
        painter.setFont(QFont("Consolas", max(10, self.frame_h // 4), QFont.Bold))
        painter.drawText(img.rect(), Qt.AlignCenter, "?")
        painter.end()
        return img

    # ------------------------------------------------------------------
    def frame(self, name: str, index: int, scale: float = 1.0, mirror: bool = False) -> QImage:
        anim = self.animations.get(name)
        if anim is None or not anim.frames:
            anim = self.animations.get("idle_sit")
        if anim is None or not anim.frames:
            return QImage(self.frame_w, self.frame_h, QImage.Format_ARGB32)
        index = max(0, min(index, len(anim.frames) - 1))
        scale = max(1.0, float(scale))
        key = (name, index, round(scale, 3), mirror)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        img = anim.frames[index]
        if mirror:
            img = img.mirrored(True, False)
        if scale != 1.0:
            img = img.scaled(
                max(1, round(img.width() * scale)),
                max(1, round(img.height() * scale)),
                Qt.IgnoreAspectRatio,
                Qt.FastTransformation,
            )
        if len(self._cache) > self._cache_limit:
            self._cache.clear()
        self._cache[key] = img
        return img

    def frame_count(self, name: str) -> int:
        anim = self.animations.get(name)
        return len(anim.frames) if anim else 0

    def anim(self, name: str) -> Animation | None:
        return self.animations.get(name)

    def opaque_runs(self, image: QImage) -> list[QRect]:
        """Return rectangles covering visible pixels (used by the non-Windows mask)."""
        rects: list[QRect] = []
        for y in range(image.height()):
            start = None
            for x in range(image.width()):
                opaque = image.pixelColor(x, y).alpha() > 0
                if opaque and start is None:
                    start = x
                elif not opaque and start is not None:
                    rects.append(QRect(start, y, x - start, 1))
                    start = None
            if start is not None:
                rects.append(QRect(start, y, image.width() - start, 1))
        return rects

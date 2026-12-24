"""Optional meow/purr sound support.

Looks for sounds/meow.wav or .mp3 and sounds/purr.wav.  If neither exists the
pet stays completely silent.  QtMultimedia handles the playback; winsound is
used as a fallback for WAV files on Windows if QtMultimedia is unavailable.
"""
from __future__ import annotations

import sys
from pathlib import Path

from .config import resolve

try:
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

    _HAS_QT_MEDIA = True
except Exception:  # pragma: no cover
    _HAS_QT_MEDIA = False


class SoundPlayer:
    def __init__(self, config: dict) -> None:
        self.config = config
        self.volume = float(config.get("volume", 0.2))
        self.purr_volume = float(config.get("purr_volume", 0.12))
        self.alert_volume = float(config.get("alert_volume", 0.2))
        self.muted = bool(config.get("muted", False))

        self.path = self._find(config.get("files", []))
        self.purr_path = self._find(config.get("purr_files", []))

        self._player = self._make_player(self.path, self.volume)
        self._purr_player = self._make_player(self.purr_path, self.purr_volume)

    @staticmethod
    def _find(candidates) -> Path | None:
        for candidate in candidates or []:
            p = resolve(candidate)
            if p.exists():
                return p
        return None

    @staticmethod
    def _make_player(path: Path | None, volume: float):
        if path is None or not _HAS_QT_MEDIA:
            return None
        try:
            audio = QAudioOutput()
            audio.setVolume(max(0.0, min(1.0, volume)))
            player = QMediaPlayer()
            player.setAudioOutput(audio)
            player.setSource(QUrl.fromLocalFile(str(path)))
            return player
        except Exception:
            return None

    def set_muted(self, muted: bool) -> None:
        self.muted = muted

    def toggle_muted(self) -> bool:
        self.muted = not self.muted
        return self.muted

    def _play(self, player, path: Path | None) -> None:
        if self.muted or path is None:
            return
        if player is not None:
            try:
                if player.playbackState() == QMediaPlayer.PlayingState:
                    player.stop()
                player.setPosition(0)
                player.play()
                return
            except Exception:
                pass
        # Windows WAV fallback
        if sys.platform == "win32" and path.suffix.lower() == ".wav":
            try:
                import winsound

                winsound.PlaySound(
                    str(path),
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
            except Exception:
                pass

    def play_meow(self) -> None:
        self._play(self._player, self.path)

    def play_purr(self) -> None:
        self._play(self._purr_player, self.purr_path)

    def play_alert(self) -> None:
        """A slightly louder meow for timer completion and reminders."""
        old_volume = self.volume
        player = self._player
        if player is not None:
            try:
                player.audioOutput().setVolume(max(0.0, min(1.0, self.alert_volume)))
            except Exception:
                pass
        self._play(player, self.path)
        if player is not None:
            # Restore the normal volume shortly after playback starts.
            from PySide6.QtCore import QTimer

            QTimer.singleShot(
                1200,
                lambda: self._restore_volume(player, old_volume),
            )

    @staticmethod
    def _restore_volume(player, volume: float) -> None:
        try:
            player.audioOutput().setVolume(max(0.0, min(1.0, volume)))
        except Exception:
            pass

    @property
    def available(self) -> bool:
        return self.path is not None or self.purr_path is not None

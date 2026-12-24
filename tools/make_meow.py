"""Generate a soft, short synthesized "mew" with no external downloads.

    python tools/make_meow.py

Writes sounds/meow.wav and sounds/purr.wav (mono, 22.05 kHz, 16-bit).  The
sounds are deliberately quiet: the waveforms peak well below full scale and
config.json applies additional volume multipliers.
"""
from __future__ import annotations

import math
import struct
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "sounds" / "meow.wav"
PURR_OUT = ROOT / "sounds" / "purr.wav"

RATE = 22050
DURATION = 0.42
PEAK = 0.16  # fraction of full scale before config volume is applied
PURR_DURATION = 0.9
PURR_PEAK = 0.09


def pitch(t: float) -> float:
    """A rising-then-falling feline 'mew' glide, with a little vibrato."""
    if t < 0.14:
        f = 520.0 + (880.0 - 520.0) * (t / 0.14)
    else:
        u = (t - 0.14) / (DURATION - 0.14)
        f = 880.0 - 300.0 * (u**0.8)
    return f * (1.0 + 0.012 * math.sin(2.0 * math.pi * 6.0 * t))


def envelope(t: float) -> float:
    attack = min(1.0, t / 0.025)
    release = min(1.0, (DURATION - t) / 0.12)
    return max(0.0, attack) * max(0.0, release) ** 1.5


def make_purr() -> None:
    """A soft, low rumble with a gentle amplitude wobble (a purr)."""
    phase = 0.0
    samples: list[int] = []
    count = int(RATE * PURR_DURATION)
    for i in range(count):
        t = i / RATE
        phase += 2.0 * math.pi * 48.0 / RATE
        rumble = math.sin(phase) + 0.35 * math.sin(2.0 * phase) + 0.1 * math.sin(3.0 * phase)
        wobble = 0.72 + 0.28 * math.sin(2.0 * math.pi * 17.0 * t)
        fade = min(1.0, t / 0.08, (PURR_DURATION - t) / 0.15)
        value = PURR_PEAK * max(0.0, fade) * wobble * rumble
        samples.append(int(max(-1.0, min(1.0, value)) * 32767))
    with wave.open(str(PURR_OUT), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(b"".join(struct.pack("<h", s) for s in samples))


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    phase = 0.0
    lowpass = 0.0
    samples: list[int] = []
    for i in range(int(RATE * DURATION)):
        t = i / RATE
        phase += 2.0 * math.pi * pitch(t) / RATE
        # A mellow two-harmonic tone; the one-pole filter softens the edge.
        tone = math.sin(phase) + 0.22 * math.sin(2.0 * phase)
        lowpass += 0.35 * (tone - lowpass)
        value = PEAK * envelope(t) * lowpass
        samples.append(int(max(-1.0, min(1.0, value)) * 32767))

    with wave.open(str(OUT), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(b"".join(struct.pack("<h", s) for s in samples))

    make_purr()
    print(f"wrote {OUT} ({DURATION:.2f}s, {RATE} Hz, peak={PEAK})")
    print(f"wrote {PURR_OUT} ({PURR_DURATION:.2f}s, {RATE} Hz, peak={PURR_PEAK})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

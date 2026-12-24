"""Tiny shared logger: every failure lands in logs/lilly.log, never in a crash."""
from __future__ import annotations

import time
import traceback
from pathlib import Path

from .config import ROOT

LOG_PATH = ROOT / "logs" / "lilly.log"


def log(message: str, *, exc: BaseException | None = None) -> None:
    """Append a timestamped line, optionally with a traceback."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {message}\n")
            if exc is not None:
                fh.write(traceback.format_exc())
    except OSError:
        pass


def log_exc(context: str, exc: BaseException) -> None:
    log(f"{context}: {exc}", exc=exc)

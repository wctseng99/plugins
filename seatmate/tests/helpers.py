"""Shared test utilities for seatmate."""
from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
REPO = PLUGIN.parent
CLI_BIN = str(PLUGIN / "bin" / "seatmate")
FIXTURES = Path(__file__).resolve().parent / "fixtures"

_SOURCES = {
    "tone": "sine=frequency=440:sample_rate=16000",
    "silence": "anullsrc=r=16000:cl=mono",
}


@contextlib.contextmanager
def temp_home():
    """Point SEATMATE_HOME at a fresh temporary directory for the duration."""
    old = os.environ.get("SEATMATE_HOME")
    with tempfile.TemporaryDirectory() as d:
        os.environ["SEATMATE_HOME"] = d
        try:
            yield Path(d)
        finally:
            if old is None:
                os.environ.pop("SEATMATE_HOME", None)
            else:
                os.environ["SEATMATE_HOME"] = old


def make_wav(path, seconds, kind="tone"):
    """Write a 16 kHz mono wav: a 440 Hz tone or digital silence."""
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", _SOURCES[kind], "-t", str(seconds), "-ac", "1", "-ar", "16000", str(path)],
        check=True,
    )
    return Path(path)

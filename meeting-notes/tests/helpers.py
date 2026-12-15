"""Shared test utilities for meeting-notes."""
from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
REPO = PLUGIN.parent
CLI_BIN = str(PLUGIN / "bin" / "meeting-notes")
FIXTURES = Path(__file__).resolve().parent / "fixtures"

_SOURCES = {
    "tone": "sine=frequency=440:sample_rate=16000",
    "silence": "anullsrc=r=16000:cl=mono",
}


@contextlib.contextmanager
def temp_home():
    """Point MEETING_NOTES_HOME at a fresh temporary directory for the duration."""
    old = os.environ.get("MEETING_NOTES_HOME")
    with tempfile.TemporaryDirectory() as d:
        os.environ["MEETING_NOTES_HOME"] = d
        try:
            yield Path(d)
        finally:
            if old is None:
                os.environ.pop("MEETING_NOTES_HOME", None)
            else:
                os.environ["MEETING_NOTES_HOME"] = old


def make_wav(path, seconds, kind="tone"):
    """Write a 16 kHz mono wav: a 440 Hz tone or digital silence."""
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", _SOURCES[kind], "-t", str(seconds), "-ac", "1", "-ar", "16000", str(path)],
        check=True,
    )
    return Path(path)

"""Recording: which input device is the default, and the command that records it.

Real recordings use the bundled Swift helper (recorder/seatmate-rec.swift, compiled
locally with swiftc), which captures the system default input through
AVAudioEngine. ffmpeg's avfoundation input drops about one 10.7 ms packet in
nine on these Macs (about 11% of the audio), so ffmpeg is only used here with a
synthetic test input supplied through SEATMATE_FFMPEG_INPUT.
"""
from __future__ import annotations

import hashlib
import os
import shlex
import subprocess
from pathlib import Path
from typing import Optional

from seatmate.paths import app_home

SEGMENT_PATTERN = "seg_%Y%m%d_%H%M%S.wav"
SWIFT_SOURCE = Path(__file__).resolve().parent.parent / "recorder" / "seatmate-rec.swift"


def parse_default_input(profiler_text: str) -> Optional[str]:
    lines = profiler_text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() != "Default Input Device: Yes":
            continue
        indent = len(line) - len(line.lstrip())
        for prev in reversed(lines[:i]):
            stripped = prev.strip()
            if stripped.endswith(":") and len(prev) - len(prev.lstrip()) < indent:
                return stripped[:-1]
        return None
    return None


def default_input_device() -> Optional[str]:
    try:
        r = subprocess.run(["system_profiler", "SPAudioDataType"], capture_output=True,
                           text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_default_input(r.stdout)


def input_args_from_env() -> Optional[list]:
    value = os.environ.get("SEATMATE_FFMPEG_INPUT")
    return shlex.split(value) if value else None


def recorder_cmd(audio_dir: Path, segment_seconds: int, input_args: list) -> list:
    """ffmpeg segment recorder for a synthetic test input."""
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", *input_args,
            "-ac", "1", "-ar", "16000", "-f", "segment", "-segment_time", str(segment_seconds),
            "-reset_timestamps", "1", "-strftime", "1", str(audio_dir / SEGMENT_PATTERN)]


def swift_recorder_cmd(rec_bin: Path, audio_dir: Path, segment_seconds: int) -> list:
    return [str(rec_bin), str(audio_dir), str(segment_seconds)]


def recorder_bin_dir() -> Path:
    return app_home() / "bin"


def recorder_path(dest_dir: Path, source: Path = SWIFT_SOURCE) -> Path:
    """Where the compiled helper for this version of the source is, or will be."""
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:8]
    return dest_dir / f"seatmate-rec-{digest}"


def build_recorder(dest_dir: Path, source: Path = SWIFT_SOURCE) -> Path:
    """Compile the Swift helper once per source version; return the executable."""
    exe = recorder_path(dest_dir, source)
    if exe.exists():
        return exe
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest_dir / f".{exe.name}.building"
    r = subprocess.run(["swiftc", "-O", str(source), "-o", str(tmp)], capture_output=True, text=True)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Could not compile the recorder (needs the Xcode Command Line Tools): " + r.stderr[-800:])
    tmp.replace(exe)
    return exe


def recording_cmd(audio_dir: Path, segment_seconds: int) -> list:
    test_input = input_args_from_env()
    if test_input is not None:
        return recorder_cmd(audio_dir, segment_seconds, test_input)
    return swift_recorder_cmd(build_recorder(recorder_bin_dir()), audio_dir, segment_seconds)

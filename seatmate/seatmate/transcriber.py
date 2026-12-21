"""Background transcription of finished audio segments, with automatic stop."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from seatmate.event import append_text, block, divider, read_meta, state_dir, update_meta
from seatmate.lang import lang_args, strip_hallucinations, to_traditional
from seatmate.notify import notify
from seatmate.proc import is_alive, read_pid, stop_pid

NORM_FILTER = "highpass=f=80,lowpass=f=7600,dynaudnorm=f=200:g=15:p=0.9:m=20"
EMPTY_TEXT = "(nothing was recognized in this segment)"
FAILED_TEXT = "(transcription failed for this segment; the audio file is kept: {file})"

DIGITAL_SILENCE_DB = -90.0  # a real microphone in a quiet room still reads around -60 dB

_SEGMENT = re.compile(r"^seg_\d{8}_(\d\d)(\d\d)(\d\d)\.wav$")
_MEAN = re.compile(r"mean_volume:\s*(-?[\d.]+|-inf) dB")
_SPECIAL = re.compile(r"<\|[^|>]*\|>")


def segment_clock(path: Path) -> str:
    m = _SEGMENT.match(path.name)
    if not m:
        raise ValueError(f"Not a recording segment file name: {path.name}")
    return ":".join(m.groups())


def pending_segments(audio_dir: Path, done_dir: Path, recording: bool) -> list:
    segments = sorted(p for p in audio_dir.glob("seg_*.wav") if _SEGMENT.match(p.name))
    if recording and segments:
        segments = segments[:-1]
    return [p for p in segments if not (done_dir / f"{p.stem}.done").exists()]


def parse_mean_volume(ffmpeg_stderr: str) -> float:
    m = _MEAN.search(ffmpeg_stderr)
    return float(m.group(1)) if m else float("-inf")


def mean_volume_db(wav: Path) -> float:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav), "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True)
    return parse_mean_volume(r.stderr)


def whisper_cmd(audio: Path, model_path: str, tokenizer_path: str, lang: str,
                report_dir: Optional[Path] = None) -> list:
    """`report_dir`: also write whisperkit's report there; its text output is the same either way."""
    exe = os.environ.get("SEATMATE_WHISPER") or "whisperkit-cli"
    report = ["--report", "--report-path", str(report_dir)] if report_dir else []
    return [exe, "transcribe", "--model-path", model_path, "--download-tokenizer-path", tokenizer_path,
            "--audio-path", str(audio), "--skip-special-tokens", *lang_args(lang), *report]


def timings_file(event_dir: Path, stem: str) -> Path:
    """Where a segment's phrases and their times are kept: what `seatmate speakers` works from."""
    return state_dir(event_dir) / "timings" / f"{stem}.json"


def read_report(report_dir: Path, stem: str) -> Optional[list]:
    """The phrases in whisperkit's report for one audio file, as [start, end, text]; None when unusable."""
    try:
        data = json.loads((report_dir / f"{stem}.json").read_text(encoding="utf-8"))
        phrases = []
        for seg in data["segments"]:
            text = _SPECIAL.sub("", str(seg["text"])).strip()
            if text:
                phrases.append([round(float(seg["start"]), 2), round(float(seg["end"]), 2), text])
        return phrases
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _save_timings(event_dir: Path, seg: Path, report_dir: Path, stem: str) -> None:
    """Keep the phrase times of a transcribed segment. They are a by-product: failing here loses nothing else."""
    try:
        phrases = read_report(report_dir, stem)
        if phrases is not None:
            out = timings_file(event_dir, seg.stem)
            out.parent.mkdir(exist_ok=True)
            tmp = out.with_suffix(".tmp")
            tmp.write_text(json.dumps(phrases, ensure_ascii=False), encoding="utf-8")
            tmp.replace(out)
    except OSError:
        pass


def clean_text(raw: str) -> str:
    text = strip_hallucinations("\n".join(line.strip() for line in raw.splitlines() if line.strip()))
    if not text:
        return EMPTY_TEXT
    return to_traditional(text)


class SilenceTracker:
    def __init__(self, threshold_db: float, limit: int):
        self.threshold_db = threshold_db
        self.limit = limit
        self.quiet = 0

    def update(self, db: float) -> bool:
        self.quiet = self.quiet + 1 if db < self.threshold_db else 0
        return self.quiet >= self.limit


def silence_limit(silence_minutes: float, segment_seconds: int) -> int:
    return max(1, math.ceil(silence_minutes * 60 / segment_seconds))


def _log_error(event_dir: Path, message: str) -> None:
    with open(state_dir(event_dir) / "errors.log", "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now():%H:%M:%S}] {message.rstrip()}\n")


def transcribe_segment(event_dir: Path, seg: Path):
    """Transcribe one segment; return (text, volume in dB or None when unreadable).

    The times of its phrases are kept as well (see `timings_file`).
    """
    norm = state_dir(event_dir) / f"{seg.stem}.norm.wav"
    report_dir = state_dir(event_dir) / f"{seg.stem}.report"
    try:
        db = mean_volume_db(seg)
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(seg),
                            "-af", NORM_FILTER, "-ar", "16000", "-ac", "1", str(norm)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            _log_error(event_dir, f"{seg.name} volume normalization failed: {r.stderr}")
            return FAILED_TEXT.format(file=seg.name), None
        meta = read_meta(event_dir)
        report_dir.mkdir(exist_ok=True)
        r = subprocess.run(whisper_cmd(norm, meta.get("model_path", ""), meta.get("tokenizer_path", ""),
                                       meta.get("lang", "auto"), report_dir), capture_output=True, text=True)
        if r.returncode != 0:
            _log_error(event_dir, f"{seg.name} transcription failed ({r.returncode}): {r.stderr}")
            return FAILED_TEXT.format(file=seg.name), db
        _save_timings(event_dir, seg, report_dir, norm.stem)
        return clean_text(r.stdout), db
    finally:
        norm.unlink(missing_ok=True)
        shutil.rmtree(report_dir, ignore_errors=True)


def _stop_capture(sd: Path) -> None:
    stop_pid(sd / "captions.pid", signal.SIGTERM, timeout=8)
    stop_pid(sd / "recorder.pid")


def _event_name(event_dir: Path) -> str:
    try:
        return read_meta(event_dir).get("name", event_dir.name)
    except (OSError, ValueError):
        return event_dir.name


def run(event_dir: Path, cfg: dict) -> str:
    """Transcribe segments until recording has stopped and nothing is pending.

    Returns "done", "silence" or "max" (auto-stopped), or "crashed" (the recorder
    ended while the event still said it was recording).
    """
    sd = state_dir(event_dir)
    recorder_pid = sd / "recorder.pid"
    tracker = SilenceTracker(cfg["silence_db"], silence_limit(cfg["silence_minutes"], cfg["segment_seconds"]))
    reason, stopped_at = "done", None
    seen_recording = False
    warned_failure = warned_silence = False
    while True:
        recording = is_alive(read_pid(recorder_pid))
        seen_recording = seen_recording or recording
        pending = pending_segments(event_dir / "audio", sd / "done", recording)
        for seg in pending:
            try:
                text, db = transcribe_segment(event_dir, seg)
            except Exception as e:  # keep going: this process also enforces the auto-stops
                missing = getattr(e, "filename", None)
                detail = f"{missing} not found" if isinstance(e, FileNotFoundError) and missing else repr(e)
                _log_error(event_dir, f"{seg.name} error during transcription: {detail}")
                text, db = FAILED_TEXT.format(file=seg.name), None
            append_text(event_dir, block(segment_clock(seg), text))
            (sd / "done" / f"{seg.stem}.done").write_text("", encoding="utf-8")
            if text == FAILED_TEXT.format(file=seg.name) and not warned_failure:
                warned_failure = True
                notify("seatmate: transcription failed",
                       f'{_event_name(event_dir)}: {seg.name} could not be transcribed; recording continues. Tell Claude "check seatmate".')
            if db is not None and db <= DIGITAL_SILENCE_DB and not warned_silence:
                warned_silence = True
                _log_error(event_dir, f"{seg.name} is completely silent ({db:.1f} dB); microphone access may be missing")
                notify("seatmate: recording is silent",
                       'Microphone access may be off, or the wrong microphone is selected. Tell Claude "check seatmate".')
            if db is not None and tracker.update(db) and recording and reason == "done":
                _stop_capture(sd)
                reason, stopped_at, recording = "silence", datetime.now(), False
        if recording and reason == "done":
            try:
                started = read_meta(event_dir).get("run_started_at")
            except (OSError, ValueError):
                started = None
            if started is not None and time.time() - started >= cfg["max_hours"] * 3600:
                _stop_capture(sd)
                reason, stopped_at, recording = "max", datetime.now(), False
        if not recording and reason == "done" and seen_recording:
            try:
                status = read_meta(event_dir).get("status")
            except (OSError, ValueError):
                status = None
            if status == "recording":
                stop_pid(sd / "captions.pid", signal.SIGTERM, timeout=8)
                reason, stopped_at = "crashed", datetime.now()
        if not recording and not pending_segments(event_dir / "audio", sd / "done", False):
            break
        if pending and not recording:
            continue
        time.sleep(cfg["poll_seconds"])
    if reason != "done":
        if reason == "silence":
            why = f"stopped automatically: {cfg['silence_minutes']:g} minutes of silence"
            title = "seatmate: recording stopped automatically"
        elif reason == "max":
            why = f"stopped automatically: reached {cfg['max_hours']:g} hours"
            title = "seatmate: recording stopped automatically"
        else:
            why = "recording interrupted"
            title = "seatmate: recording interrupted"
        append_text(event_dir, divider(f"{stopped_at:%H:%M} {why}"))
        update_meta(event_dir, status="stopped", stop_reason=reason)
        notify(title, f'{_event_name(event_dir)}: {why}. Tell Claude "resume recording" to continue.')
    return reason

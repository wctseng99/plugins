"""One line for a new Claude Code session about the latest recording, or nothing."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from seatmate.event import read_meta, state_dir
from seatmate.proc import is_alive, read_pid
from seatmate.transcriber import pending_segments

RECENT_SECONDS = 12 * 3600
REASONS = {"silence": "stopped automatically after a long silence", "max": "stopped automatically at the time limit",
           "crashed": "was interrupted because the recorder exited unexpectedly"}


def _clock(seconds: float) -> str:
    s = int(max(0, seconds))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def hook_message(event_dir: Optional[Path], now: float) -> Optional[str]:
    if event_dir is None or not event_dir.is_dir():
        return None
    sd = state_dir(event_dir)
    meta = read_meta(event_dir)
    name = event_dir.name
    where = f" (folder {event_dir})"
    if is_alive(read_pid(sd / "recorder.pid")):
        elapsed = _clock(now - meta.get("run_started_at", now))
        return (f"seatmate: a recording is in progress, {name}, {elapsed} recorded this run{where}. "
                'When the user mentions the recording, follow the seatmate skill; to stop, they say "stop recording".')
    pending = pending_segments(event_dir / "audio", sd / "done", False)
    if pending and not is_alive(read_pid(sd / "transcriber.pid")):
        return (f"seatmate: {name} still has {len(pending)} segments not transcribed and the transcriber is not running{where}. "
                "Running seatmate stop restarts transcription.")
    changed = meta.get("status_changed_at")
    if changed is None or now - changed > RECENT_SECONDS:
        return None
    status = meta.get("status")
    if status == "recording":  # the recorder is gone but nothing has recorded why yet
        return (f"seatmate: the recorder for {name} exited unexpectedly{where}. "
                'The user can say "resume recording" to continue.')
    when = datetime.fromtimestamp(changed).strftime("%H:%M")
    if status == "paused":
        return f'seatmate: the recording {name} has been paused since {when}{where}. The user can say "resume recording" to continue.'
    reason = meta.get("stop_reason")
    if status == "stopped" and reason in REASONS:
        return f'seatmate: the recording {name} {REASONS[reason]} at {when}{where}. The user can say "resume recording" to continue.'
    return None

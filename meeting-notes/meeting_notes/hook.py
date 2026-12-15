"""One line for a new Claude Code session about the latest recording, or nothing."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from meeting_notes.event import read_meta, state_dir
from meeting_notes.proc import is_alive, read_pid
from meeting_notes.transcriber import pending_segments

RECENT_SECONDS = 12 * 3600
REASONS = {"silence": "因為連續無聲自動停止", "max": "因為錄滿時數自動停止", "crashed": "因為錄音程式意外結束而中斷"}


def _clock(seconds: float) -> str:
    s = int(max(0, seconds))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def hook_message(event_dir: Optional[Path], now: float) -> Optional[str]:
    if event_dir is None or not event_dir.is_dir():
        return None
    sd = state_dir(event_dir)
    meta = read_meta(event_dir)
    name = event_dir.name
    where = f"（資料夾 {event_dir}）"
    if is_alive(read_pid(sd / "recorder.pid")):
        elapsed = _clock(now - meta.get("run_started_at", now))
        return (f"meeting-notes：有一場錄音正在進行，{name}，這次已錄 {elapsed}{where}。"
                "使用者提到錄音時，依 meeting-notes 技能處理；要停止請說「結束錄音」。")
    pending = pending_segments(event_dir / "audio", sd / "done", False)
    if pending and not is_alive(read_pid(sd / "transcriber.pid")):
        return (f"meeting-notes：{name} 還有 {len(pending)} 段沒有轉錄，而且轉錄程式沒在跑{where}。"
                "執行 meeting-notes stop 可以重新開始轉錄。")
    changed = meta.get("status_changed_at")
    if changed is None or now - changed > RECENT_SECONDS:
        return None
    status = meta.get("status")
    if status == "recording":  # the recorder is gone but nothing has recorded why yet
        return (f"meeting-notes：{name} 的錄音程式已經意外結束{where}。"
                "使用者說「繼續錄音」可以接續。")
    when = datetime.fromtimestamp(changed).strftime("%H:%M")
    if status == "paused":
        return f"meeting-notes：{name} 的錄音從 {when} 起暫停中{where}。使用者說「繼續錄音」可以接續。"
    reason = meta.get("stop_reason")
    if status == "stopped" and reason in REASONS:
        return f"meeting-notes：{name} 的錄音在 {when} {REASONS[reason]}{where}。使用者說「繼續錄音」可以接續。"
    return None

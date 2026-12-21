"""Live captions: parse `whisperkit-cli transcribe --stream`, draw them, and keep live.md."""
from __future__ import annotations

import io
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import unicodedata
from collections import namedtuple
from datetime import datetime
from pathlib import Path
from typing import Optional

from seatmate.event import read_meta, state_dir
from seatmate.lang import LANG_LABELS, lang_args, strip_hallucinations, to_traditional
from seatmate.notify import applescript_quote
from seatmate.proc import is_alive, read_pid, write_pid_file

CLEAR = "\033[H\033[2J"
DIM = "\033[37m"
LIVE = "\033[1;33m"
RESET = "\033[0m"
WAITING = "Waiting for speech..."

Frame = namedtuple("Frame", "new_confirmed unconfirmed current")
_PREFIX = re.compile(r"(Confirmed segment|Unconfirmed segment|Current text):\s?(.*)$")


class StreamParser:
    """whisperkit reprints every confirmed sentence in each block; report only new ones."""

    def __init__(self):
        self.seen = set()
        self._new, self._unconfirmed, self._current = [], [], ""

    def feed(self, line: str) -> Optional[Frame]:
        line = line.replace("\r", "").rstrip("\n")
        if line.strip() == "---":
            frame = Frame(self._new, self._unconfirmed, self._current)
            self._new, self._unconfirmed, self._current = [], [], ""
            return frame
        m = _PREFIX.search(line)
        if not m:
            return None
        kind, text = m.group(1), m.group(2).strip()
        if kind == "Confirmed segment":
            if text and text not in self.seen:
                self.seen.add(text)
                self._new.append(text)
        elif kind == "Unconfirmed segment":
            if text:
                self._unconfirmed.append(text)
        else:
            self._current = "" if text == WAITING else text
        return None


def _char_width(c: str) -> int:
    return 2 if unicodedata.east_asian_width(c) in "WF" else 1


def _width(s: str) -> int:
    return sum(_char_width(c) for c in s)


def _wrap(text: str, width: int) -> list:
    """Wrap by display width: CJK characters take two columns and may break anywhere."""
    lines, line = [], ""
    for token in re.findall(r"\S+\s*", text):
        if _width(line + token.rstrip()) <= width:
            line += token
            continue
        if line.strip():
            lines.append(line.rstrip())
        line = ""
        while _width(token.rstrip()) > width:
            used, cut = 0, 0
            for i, c in enumerate(token):
                if used + _char_width(c) > width:
                    break
                used += _char_width(c)
                cut = i + 1
            lines.append(token[:cut])
            token = token[cut:]
        line = token
    if line.strip():
        lines.append(line.rstrip())
    return lines


def _clip(text: str, width: int) -> str:
    out, used = "", 0
    for c in text:
        if used + _char_width(c) > width:
            break
        out += c
        used += _char_width(c)
    return out


def render(history: list, unconfirmed: list, current: str, header: str, cols: int, rows: int) -> str:
    width = max(20, cols - 3)
    live_lines = []
    for t in unconfirmed:
        live_lines += _wrap(t, width)
    if current:
        live_lines += _wrap(current, width)
    room = max(3, rows - len(live_lines) - 3)
    old_lines = []
    for t in history:
        old_lines += _wrap(t, width) + [""]
    old_lines = old_lines[-room:]
    out = [CLEAR, _clip(header, max(10, cols - 1)), "\n\n", DIM]
    out += [" " + l + "\n" for l in old_lines]
    out += [RESET, LIVE]
    out += [" " + l + "\n" for l in live_lines]
    out.append(RESET)
    return "".join(out).replace("\n", "\033[K\r\n")


def header_text(stream_lang: str, model_label: str, recording_label: str) -> str:
    # Kept under 80 columns so the default Terminal window shows all of it.
    return f"  Captions | {LANG_LABELS[stream_lang]} | {model_label} | {recording_label} | Ctrl+C ends captions"


def stream_lang(mode: str) -> str:
    # Verified 2026-12-14: without --language the stream transcribed Chinese speech as Chinese.
    return mode


def stream_cmd(model_path: str, tokenizer_path: str, lang: str) -> list:
    exe = os.environ.get("SEATMATE_WHISPER") or "whisperkit-cli"
    return ["script", "-q", "/dev/null", exe, "transcribe", "--stream", "--model-path", model_path,
            "--download-tokenizer-path", tokenizer_path, "--skip-special-tokens", *lang_args(lang)]


def clean_caption(text: str) -> str:
    """Drop invented sentences, then convert Chinese to Traditional (Taiwan)."""
    text = strip_hallucinations(text)
    return to_traditional(text) if text else ""


def append_live(live_path: Path, text: str, now: datetime) -> None:
    with open(live_path, "a", encoding="utf-8") as f:
        f.write(f"[{now:%H:%M:%S}] {text}\n")


def _recording_label(event_dir: Path) -> str:
    meta = read_meta(event_dir)
    if is_alive(read_pid(state_dir(event_dir) / "recorder.pid")):
        s = int(time.time() - meta.get("run_started_at", time.time()))
        return f"REC {s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
    if meta.get("status") == "paused":
        return "Paused"
    return "Stopped"


def run_captions(event_dir: Path) -> int:
    sd = state_dir(event_dir)
    pid_file = sd / "captions.pid"
    write_pid_file(pid_file, os.getpid())
    meta = read_meta(event_dir)
    lang = stream_lang(meta.get("lang", "auto"))
    model_label = Path(meta.get("model_path", "")).name.replace("openai_whisper-", "")
    child = subprocess.Popen(stream_cmd(meta.get("model_path", ""), meta.get("tokenizer_path", ""), lang),
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             start_new_session=True)

    def on_term(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    parser = StreamParser()
    history = []
    live_path = event_dir / "live.md"
    try:
        for raw in io.TextIOWrapper(child.stdout, encoding="utf-8", errors="replace"):
            frame = parser.feed(raw)
            if frame is None:
                continue
            for text in frame.new_confirmed:
                text = clean_caption(text)
                if not text:
                    continue
                history.append(text)
                append_live(live_path, text, datetime.now())
            cols, rows = shutil.get_terminal_size((100, 30))
            header = header_text(lang, model_label, _recording_label(event_dir))
            unconfirmed = [c for c in (clean_caption(t) for t in frame.unconfirmed) if c]
            sys.stdout.write(render(history, unconfirmed, clean_caption(frame.current), header, cols, rows))
            sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        if child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
                child.wait(timeout=5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if read_pid(pid_file) == os.getpid():
            pid_file.unlink()
        sys.stdout.write(RESET + "\r\n")
        sys.stdout.flush()
    return 0


def open_captions_script(cli_path: str, home: Optional[str] = None) -> str:
    """AppleScript that opens live captions in a new Terminal window.

    The new window does not get this process's environment. `home`: a settings folder that was chosen
    with SEATMATE_HOME, so the captions follow the same recording.
    """
    command = f"{shlex.quote(cli_path)} captions"
    if home:
        command = f"SEATMATE_HOME={shlex.quote(home)} {command}"
    return ('tell application "Terminal"\n'
            '    activate\n'
            f'    do script {applescript_quote(command)}\n'
            'end tell')

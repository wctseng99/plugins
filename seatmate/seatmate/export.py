"""Export a finished recording as a tidy folder: one audio file and a transcript arranged for reading."""
from __future__ import annotations

import re
import shutil
import subprocess
import wave
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from seatmate.event import read_meta, state_dir

AUDIO_SUFFIX = ".m4a"
YEAR = "{year}"
# One pass: brings a quiet room recording up to about the level of ordinary speech audio.
LOUDNESS_FILTER = "loudnorm=I=-18:TP=-1.5:LRA=11"
# A longer tail is speech without punctuation: moving it would put it far from its place in the audio.
MAX_CARRY = 200

_BLOCK = re.compile(r"^## (\d\d:\d\d:\d\d)[ \t]*$")
_DIVIDER = re.compile(r"^\*\((.+)\)\*[ \t]*$")
_SEGMENT = re.compile(r"^seg_(\d{8}_\d{6})\.wav$")
_SENTENCE_END = re.compile(r"(?:[。！？!?…]|\.(?![0-9A-Za-z]))[\"'”’」』）)\]]*")
_NOTE = re.compile(r"^[（(].*[）)]$", re.S)  # "(nothing was recognized in this segment)" and the like
_CJK = re.compile("[\u3040-\u30ff\u3400-\u9fff\uff00-\uffef]")
_DATED = re.compile(r"^(\d{4})-\d\d-\d\d_")
_WORD = "0-9A-Za-z"


@dataclass
class Section:
    """One transcribed segment: the clock time it started at, and what was said."""
    clock: str
    text: str = ""


@dataclass
class Divider:
    """A note between sections, such as "14:05 recording resumed"."""
    message: str


@dataclass
class Segment:
    path: Path
    started: datetime
    offset: float  # seconds from the start of the merged audio
    seconds: float

    @property
    def clock(self) -> str:
        return f"{self.started:%H:%M:%S}"


@dataclass
class Exported:
    folder: Path
    audio: Path
    seconds: float
    transcript: Path
    sections: int
    fixes: list = field(default_factory=list)  # (wrong, right, times replaced)
    summary: Optional[Path] = None


def clock(seconds: float) -> str:
    s = int(max(0, seconds))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


# ---------- the transcript ----------

def parse_transcript(text: str) -> list:
    """The sections and dividers of a transcript.md, in order. Its heading line is left out."""
    items, current = [], None
    for line in text.splitlines():
        m = _BLOCK.match(line)
        if m:
            current = Section(m.group(1))
            items.append(current)
            continue
        m = _DIVIDER.match(line)
        if m:
            items.append(Divider(m.group(1)))
            current = None
            continue
        if current is not None and line.strip():
            current.text = f"{current.text}\n{line.strip()}" if current.text else line.strip()
    return items


def _is_note(text: str) -> bool:
    return bool(_NOTE.match(text.strip()))


def _join(tail: str, text: str) -> str:
    if not text:
        return tail
    if _CJK.match(tail[-1]) or _CJK.match(text[0]):
        return tail + text
    return f"{tail} {text}"


def rejoin_sentences(items: list) -> None:
    """Move the unfinished sentence at the end of each section to the start of the next one.

    Segments are cut every two minutes, in the middle of whatever is being said. Only whole runs of
    text move: nothing is reworded. Sections on either side of a divider are left as they are.
    """
    for prev, nxt in zip(items, items[1:]):
        if not (isinstance(prev, Section) and isinstance(nxt, Section)):
            continue
        if _is_note(prev.text) or _is_note(nxt.text):
            continue
        ends = list(_SENTENCE_END.finditer(prev.text))
        if not ends:
            continue
        cut = ends[-1].end()
        tail = prev.text[cut:].strip()
        if not tail or len(tail) > MAX_CARRY:
            continue
        prev.text = prev.text[:cut].rstrip()
        nxt.text = _join(tail, nxt.text)


def parse_fixes(text: str) -> list:
    """Corrections, one per line as `wrong => right`. Blank lines and lines starting with # are skipped."""
    fixes = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        wrong, arrow, right = line.partition("=>")
        wrong, right = wrong.strip(), right.strip()
        if not arrow or not wrong or not right:
            raise ValueError(f"line {number}: write each correction as `wrong => right`: {line.strip()}")
        if wrong != right:
            fixes.append((wrong, right))
    return fixes


def _fix_pattern(wrong: str):
    """Match `wrong` exactly; a term that starts or ends with a letter or digit is not matched inside a longer word."""
    left = f"(?<![{_WORD}])" if re.match(f"[{_WORD}]", wrong[0]) else ""
    right = f"(?![{_WORD}])" if re.match(f"[{_WORD}]", wrong[-1]) else ""
    return re.compile(left + re.escape(wrong) + right)


def apply_fixes(items: list, fixes: list) -> list:
    """Replace each `wrong` with its `right` in the sections, in the order given; return (wrong, right, count)."""
    applied = []
    for wrong, right in fixes:
        pattern, count = _fix_pattern(wrong), 0
        for item in items:
            if isinstance(item, Section) and not _is_note(item.text):
                item.text, n = pattern.subn(lambda m: right, item.text)
                count += n
        applied.append((wrong, right, count))
    return applied


# ---------- the audio ----------

def wav_seconds(path: Path) -> float:
    per_second = 32000.0  # 16 kHz, mono, 16-bit
    try:
        with wave.open(str(path), "rb") as w:
            frame = w.getnchannels() * w.getsampwidth()
            per_second = float(w.getframerate() * frame)
            if w.getnframes():
                return w.getnframes() * frame / per_second
    except (wave.Error, EOFError, OSError):
        pass
    # A recorder that was killed leaves no length in the header: go by the file size.
    return max(0, path.stat().st_size - 44) / per_second


def segments(audio_dir: Path) -> list:
    """The recorded segments in order, each with its position in the merged audio."""
    found, offset = [], 0.0
    for path in sorted(audio_dir.glob("seg_*.wav")):
        m = _SEGMENT.match(path.name)
        if not m:
            continue
        seconds = wav_seconds(path)
        found.append(Segment(path, datetime.strptime(m.group(1), "%Y%m%d_%H%M%S"), offset, seconds))
        offset += seconds
    return found


def aac_encoder() -> str:
    """Apple's encoder where ffmpeg has it (clearer speech at low bitrates), else ffmpeg's own."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    return "aac_at" if re.search(r"^\s*A\S*\s+aac_at\s", r.stdout, re.M) else "aac"


def merge_audio(paths: list, out: Path, kbps: int) -> None:
    """Join the segments into one AAC file at an even volume."""
    listing = out.with_name(out.name + ".list")
    quoted = (str(p).replace("'", "'\\''") for p in paths)
    listing.write_text("".join(f"file '{q}'\n" for q in quoted), encoding="utf-8")
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                            "-f", "concat", "-safe", "0", "-i", str(listing),
                            "-af", LOUDNESS_FILTER, "-ar", "16000", "-ac", "1",
                            "-c:a", aac_encoder(), "-b:a", f"{int(kbps)}k", "-movflags", "+faststart", str(out)],
                           capture_output=True, text=True)
    finally:
        listing.unlink(missing_ok=True)
    if r.returncode != 0:
        out.unlink(missing_ok=True)
        raise RuntimeError(r.stderr.strip()[-800:] or f"ffmpeg ended with code {r.returncode}")


# ---------- where it goes ----------

def event_year(event: Path, segs: list, today: date) -> str:
    """The year the event took place: from its folder name, else from its first segment."""
    m = _DATED.match(event.name)
    if m:
        return m.group(1)
    return f"{segs[0].started:%Y}" if segs else f"{today:%Y}"


def export_parent(export_dir: str, year: str) -> tuple:
    """(the folder that must already exist, the folder the event's folder goes into).

    `{year}` in the path stands for the event's year. The part of the path before it is never
    created here: a cloud drive that is not connected must not get a stray local copy of its tree.
    """
    target = Path(export_dir)
    root = target
    for i, part in enumerate(target.parts):
        if YEAR in part:
            root = Path(*target.parts[:i])
            break
    return root, Path(export_dir.replace(YEAR, year))


def choose_folder(parent: Path, base: str, transcript_name: str, previous: Optional[str]) -> Path:
    """The folder to export into.

    The folder this event was exported to before is used again. Otherwise the folder named after
    the event, unless it already holds a transcript or the audio (another event with the same
    name): then `_2`, `_3` and so on. An empty folder, or one that only has other files in it
    (photos put there ahead of time), is used as it is.
    """
    if previous and Path(previous).is_dir() and Path(previous).parent == parent:
        return Path(previous)
    n = 1
    while True:
        folder = parent / (base if n == 1 else f"{base}_{n}")
        if not ((folder / transcript_name).exists() or (folder / f"{folder.name}{AUDIO_SUFFIX}").exists()):
            return folder
        n += 1


# ---------- putting it together ----------

def render(name: str, items: list, segs: list, audio_name: str, applied: list) -> str:
    """The exported transcript: what the file is, then each section under its place in the audio."""
    lines = [name, ""]
    if segs:
        start, end = segs[0].started, segs[-1].started + timedelta(seconds=segs[-1].seconds)
        until = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%Y-%m-%d %H:%M}"
        lines.append(f"Recorded: {start:%Y-%m-%d %H:%M} to {until}")
        lines.append(f"Audio: {audio_name} ({clock(segs[-1].offset + segs[-1].seconds)})")
    lines.append("Automatic transcript by seatmate, not proofread: names and terms may be wrong.")
    lines.append("Each section starts with its position in the audio file, then the clock time.")
    done = [f"{wrong} → {right} ({count})" for wrong, right, count in applied if count]
    if done:
        lines.append("Corrected terms: " + "; ".join(done))
    positions = {}
    for seg in segs:
        positions.setdefault(seg.clock, []).append(seg.offset)
    for item in items:
        lines.append("")
        if isinstance(item, Divider):
            lines.append(f"({item.message})")
            continue
        waiting = positions.get(item.clock)
        lines.append(f"[{clock(waiting.pop(0))}] ({item.clock})" if waiting else f"({item.clock})")
        lines.append("")
        lines.append(item.text)
    return "\n".join(lines) + "\n"


def _put(source: Path, dest: Path) -> None:
    """Copy under another name first, so the file never sits half-written under its own name."""
    part = dest.with_name(dest.name + ".part")
    shutil.copyfile(source, part)
    part.replace(dest)


def export_event(event: Path, parent: Path, cfg: dict, fixes: list, with_summary: bool) -> Exported:
    """Write the event's audio and transcript into its folder under `parent` (which must exist)."""
    segs = segments(event / "audio")
    if not segs:
        raise RuntimeError(f"No audio segments in {event / 'audio'}.")
    meta = read_meta(event)
    transcript_name = cfg["export_transcript_name"]
    folder = choose_folder(parent, event.name, transcript_name, meta.get("exported_to"))
    audio_name = f"{folder.name}{AUDIO_SUFFIX}"

    items = parse_transcript((event / "transcript.md").read_text(encoding="utf-8", errors="replace"))
    rejoin_sentences(items)
    applied = apply_fixes(items, fixes)
    text = render(meta.get("name") or event.name, items, segs, audio_name, applied)

    work = state_dir(event) / f"export{AUDIO_SUFFIX}"
    merge_audio([s.path for s in segs], work, cfg["export_audio_kbps"])
    try:
        folder.mkdir(exist_ok=True)
        _put(work, folder / audio_name)
    finally:
        work.unlink(missing_ok=True)
    part = folder / f"{transcript_name}.part"
    part.write_text(text, encoding="utf-8")
    part.replace(folder / transcript_name)
    for extra in cfg["export_extra_folders"]:
        (folder / extra).mkdir(exist_ok=True)
    summary = None
    if with_summary:
        summary = folder / cfg["export_summary_name"]
        _put(event / "summary.md", summary)
    return Exported(folder, folder / audio_name, segs[-1].offset + segs[-1].seconds, folder / transcript_name,
                    sum(isinstance(i, Section) for i in items), applied, summary)

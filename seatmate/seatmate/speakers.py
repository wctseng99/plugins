"""Tell the speakers of a recording apart and put them on its transcript.

whisperkit-cli decides whose voice a stretch of audio is by comparing it with every other voice in
the same file. So the segments are joined and labelled in one run: labelled one by one, the same
letter would mean a different person in each segment. Speakers get letters, never names: a name
comes from the user. The transcript itself is not changed; the labels are kept beside it and put on
when the transcript is read or exported.
"""
from __future__ import annotations

import bisect
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Optional

from seatmate.event import block, divider, state_dir
from seatmate.export import Divider, Section, concat_audio, join_text, parse_transcript, segments
from seatmate.lang import strip_hallucinations, to_traditional
from seatmate.models import own_model_dir
from seatmate.transcriber import timings_file

MODEL_FOLDER = Path("models") / "argmaxinc" / "speakerkit-coreml"
MODEL_PARTS = ("speaker_segmenter", "speaker_embedder", "speaker_clusterer")
NOTE = "Speakers were told apart automatically: a line may be under the wrong speaker."
FRAME = 0.1  # seconds; fine enough to match the speakers of two runs
MAX_SPEAKERS = 20

_RTTM = re.compile(r"^SPEAKER\s+\S+\s+\S+\s+([\d.]+)\s+([\d.]+)\s+\S+\s+\S+\s+(\S+)")
_HEAD = re.compile(r"^(?:## \d\d:\d\d:\d\d|\*\(.+\)\*)[ \t]*$")


# ---------- the speaker model ----------

def speaker_model(base: Optional[Path] = None) -> Optional[Path]:
    """The folder of the downloaded speaker model, or None when it is not on this Mac yet."""
    folder = (base or own_model_dir()) / MODEL_FOLDER
    return folder if all((folder / part).is_dir() for part in MODEL_PARTS) else None


def diarize_cmd(audio: Path, rttm: Path, model: Path, count: Optional[int] = None) -> list:
    exe = os.environ.get("SEATMATE_WHISPER") or "whisperkit-cli"
    cmd = [exe, "diarize", "--audio-path", str(audio), "--rttm-path", str(rttm), "--model-path", str(model)]
    return cmd + (["--num-speakers", str(count)] if count else [])


def download_model(base: Optional[Path] = None) -> bool:
    """Download the speaker model (about 11 MB) by labelling a second of silence. True when it is there after."""
    base = base or own_model_dir()
    base.mkdir(parents=True, exist_ok=True)
    wav, rttm = base / "silence.wav", base / "silence.rttm"
    exe = os.environ.get("SEATMATE_WHISPER") or "whisperkit-cli"
    try:
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                        "-i", "anullsrc=r=16000:cl=mono", "-t", "1", str(wav)], check=True)
        subprocess.run([exe, "diarize", "--audio-path", str(wav), "--rttm-path", str(rttm),
                        "--download-model-path", str(base)], capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError):
        pass
    finally:
        wav.unlink(missing_ok=True)
        rttm.unlink(missing_ok=True)
    return speaker_model(base) is not None


def parse_rttm(text: str) -> list:
    """The turns in whisperkit-cli's result, as [start, end, speaker] in order of time."""
    turns = []
    for line in text.splitlines():
        m = _RTTM.match(line.strip())
        if m and float(m.group(2)) > 0:
            start = float(m.group(1))
            turns.append([round(start, 2), round(start + float(m.group(2)), 2), m.group(3)])
    return sorted(turns)


# ---------- letters that stay with the same person ----------

def letter(index: int) -> str:
    return chr(ord("A") + index) if index < 26 else f"S{index + 1}"


def _frames(turns: list) -> dict:
    """Who speaks in each short frame; where two overlap, the one who started later."""
    frames = {}
    for start, end, speaker in turns:
        for i in range(int(start / FRAME), int(end / FRAME)):
            frames[i] = speaker
    return frames


def relabel(turns: list, previous: Optional[list] = None) -> list:
    """Give the speakers letters: A for the first one heard, and so on.

    A new run over a longer recording may hand out its own labels in another order. With the turns
    of the `previous` run, each speaker keeps the letter of the earlier speaker they share the most
    time with, so a name given to a letter stays with the same person.
    """
    order = []
    for _, _, speaker in turns:
        if speaker not in order:
            order.append(speaker)
    mapping = {}
    if previous:
        old, new = _frames(previous), _frames(turns)
        shared = {}
        for i, speaker in new.items():
            if i in old:
                shared[(speaker, old[i])] = shared.get((speaker, old[i]), 0) + 1
        for (speaker, kept), _ in sorted(shared.items(), key=lambda kv: -kv[1]):
            if speaker not in mapping and kept not in mapping.values():
                mapping[speaker] = kept
    free = (letter(i) for i in range(len(order) + len(mapping) + 1))
    for speaker in order:
        if speaker not in mapping:
            mapping[speaker] = next(name for name in free if name not in mapping.values())
    return [[start, end, mapping[speaker]] for start, end, speaker in turns]


# ---------- which speaker said a phrase ----------

class Turns:
    """Look up who spoke during a stretch of time."""

    def __init__(self, turns: list):
        self.turns = sorted(turns)
        self.starts = [t[0] for t in self.turns]
        self.longest = max((t[1] - t[0] for t in self.turns), default=0.0)

    def speaker(self, start: float, end: float) -> Optional[str]:
        """The speaker heard longest between `start` and `end`; when nobody was, whoever spoke nearest."""
        if not self.turns:
            return None
        overlap = {}
        first = bisect.bisect_left(self.starts, start - self.longest)
        last = bisect.bisect_left(self.starts, end)
        for turn_start, turn_end, speaker in self.turns[first:last]:
            shared = min(end, turn_end) - max(start, turn_start)
            if shared > 0:
                overlap[speaker] = overlap.get(speaker, 0.0) + shared
        if overlap:
            return max(overlap.items(), key=lambda kv: kv[1])[0]
        near = self.turns[max(0, first - 1):last + 1] or self.turns[-1:]
        return min(near, key=lambda t: max(t[0] - end, start - t[1]))[2]


def segment_lines(phrases: list, offset: float, turns: Turns) -> list:
    """One segment's phrases as [speaker, text] lines; what one speaker says in a row is one line."""
    lines = []
    for start, end, text in phrases:
        text = strip_hallucinations(str(text))
        speaker = turns.speaker(offset + float(start), offset + float(end)) if text else None
        if speaker is None:
            continue
        if lines and lines[-1][0] == speaker:
            lines[-1][1] = join_text(lines[-1][1], text)
        else:
            lines.append([speaker, text])
    converted = to_traditional("\n".join(text for _, text in lines)).split("\n")
    if len(converted) == len(lines):
        for line, text in zip(lines, converted):
            line[1] = text
    return lines


# ---------- labelling a recording ----------

def speakers_file(event: Path) -> Path:
    return state_dir(event) / "speakers.json"


def load(event: Path) -> Optional[dict]:
    try:
        data = json.loads(speakers_file(event).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("segments"), dict) else None


def save(event: Path, data: dict) -> None:
    f = speakers_file(event)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def remove(event: Path) -> bool:
    """Take the labels off again. Returns False when there were none."""
    try:
        speakers_file(event).unlink()
        return True
    except FileNotFoundError:
        return False


def read_timings(event: Path, stem: str) -> Optional[list]:
    try:
        phrases = json.loads(timings_file(event, stem).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return phrases if isinstance(phrases, list) else None


def finished_segments(event: Path, recording: bool = False) -> list:
    """The segments that are complete: while recording, the last one is still being written."""
    segs = segments(event / "audio")
    return segs[:-1] if recording else segs


def untimed(event: Path, recording: bool = False) -> list:
    """The finished segments without phrase times: not transcribed yet, failed, or from before 0.6.0."""
    return [seg.path for seg in finished_segments(event, recording) if read_timings(event, seg.path.stem) is None]


def label(event: Path, count: Optional[int] = None, models: Optional[Path] = None, recording: bool = False) -> dict:
    """Label the recording so far and save the result. Raises RuntimeError when it cannot be done.

    `models`: where the speaker model is kept, when not in seatmate's own folder.
    """
    segs = finished_segments(event, recording)
    if not segs:
        raise RuntimeError(f"No audio segments in {event / 'audio'}.")
    model = speaker_model(models)
    if model is None:
        raise RuntimeError("the speaker model is not on this Mac yet")
    wav, rttm = state_dir(event) / "speakers.wav", state_dir(event) / "speakers.rttm"
    try:
        concat_audio([s.path for s in segs], wav, ["-c:a", "pcm_s16le"])
        r = subprocess.run(diarize_cmd(wav, rttm, model, count), capture_output=True, text=True)
        if r.returncode != 0 or not rttm.exists():
            detail = (r.stderr.strip() or r.stdout.strip())[-600:]
            raise RuntimeError(detail or f"whisperkit-cli ended with code {r.returncode}")
        found = parse_rttm(rttm.read_text(encoding="utf-8", errors="replace"))
    finally:
        wav.unlink(missing_ok=True)
        rttm.unlink(missing_ok=True)
    before = load(event) or {}
    turns = relabel(found, before.get("turns"))
    lookup = Turns(turns)
    lines = {}
    for seg in segs:
        phrases = read_timings(event, seg.path.stem)
        if phrases:
            lines[seg.path.stem] = segment_lines(phrases, seg.offset, lookup)
    present = {speaker for _, _, speaker in turns}
    data = {"version": 1, "made_at": time.time(), "seconds": round(segs[-1].offset + segs[-1].seconds, 2),
            "names": {k: v for k, v in before.get("names", {}).items() if k in present},
            "turns": turns, "segments": lines}
    save(event, data)
    return data


# ---------- names ----------

def letters(data: dict) -> list:
    """The speakers found, in order of first appearance."""
    found = []
    for _, _, speaker in data.get("turns", []):
        if speaker not in found:
            found.append(speaker)
    return found


def set_names(data: dict, pairs: list) -> None:
    """Apply `A=Name` pairs; `A=` takes a name off again. Raises ValueError on a pair that does not fit."""
    known = {speaker.upper(): speaker for speaker in letters(data)}
    names = dict(data.get("names", {}))
    for pair in pairs:
        key, eq, name = pair.partition("=")
        key, name = key.strip().upper(), " ".join(name.split())
        if not eq or not key:
            raise ValueError(f"write each name as LETTER=NAME, for example A=Ann: {pair}")
        if key not in known:
            raise ValueError(f"there is no speaker {key}; the speakers are {', '.join(known.values()) or 'none'}")
        if name:
            names[known[key]] = name
        else:
            names.pop(known[key], None)
    data["names"] = names


def display(speaker: str, names: dict) -> str:
    return names.get(speaker) or f"Speaker {speaker}"


def speaking_seconds(data: dict) -> dict:
    seconds = {}
    for start, end, speaker in data.get("turns", []):
        seconds[speaker] = seconds.get(speaker, 0.0) + end - start
    return seconds


def samples(data: dict, speaker: str, limit: int = 2, width: int = 40) -> list:
    """A few of the longest things a speaker said, to recognise them by."""
    said = [text for lines in data["segments"].values() for who, text in lines if who == speaker]
    said.sort(key=len, reverse=True)
    return [text if len(text) <= width else text[:width].rstrip() + "…" for text in said[:limit]]


# ---------- on the transcript ----------

def attach(items: list, segs: list, data: Optional[dict]) -> list:
    """Put each labelled section's words under its speakers. Returns the speakers that appear, in order.

    Sections are matched to segments by clock time, as the export does. A section with no labels
    (it failed, nothing was recognised, or it was recorded after the labelling) is left as it is.
    Two letters given the same name read as one speaker.
    """
    if not data:
        return []
    waiting = {}
    for seg in segs:
        waiting.setdefault(seg.clock, []).append(seg.path.stem)
    names, seen = data.get("names", {}), []
    for item in items:
        if not isinstance(item, Section):
            continue
        stems = waiting.get(item.clock)
        lines = data["segments"].get(stems.pop(0)) if stems else None
        if not lines:
            continue
        item.turns = []
        for speaker, text in lines:
            who = display(speaker, names)
            if item.turns and item.turns[-1][0] == who:
                item.turns[-1][1] = join_text(item.turns[-1][1], text)
            else:
                item.turns.append([who, text])
            if who not in seen:
                seen.append(who)
    return seen


def labelled_transcript(text: str, segs: list, data: Optional[dict]) -> str:
    """The text of a transcript.md with the speakers put on; unchanged when no section has labels."""
    items = parse_transcript(text)
    if not attach(items, segs, data):
        return text
    head = []
    for line in text.splitlines():
        if _HEAD.match(line):
            break
        head.append(line)
    out = ["\n".join(head).rstrip("\n"), "\n\n", NOTE, "\n"]
    for item in items:
        if isinstance(item, Divider):
            out.append(divider(item.message))
        elif item.turns is None:
            out.append(block(item.clock, item.text))
        else:
            out.append(block(item.clock, "\n".join(f"{who}: {said}" for who, said in item.turns)))
    return "".join(out)

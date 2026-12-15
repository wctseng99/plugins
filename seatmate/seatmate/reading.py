"""The parts of a transcript or of the live caption sentences that Claude reads back."""
from __future__ import annotations

import re

_BLOCK = re.compile(r"^## (\d\d):(\d\d):(\d\d)[ \t]*$", re.M)
_LIVE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\]")
_DAY = 24 * 3600


def _seconds(m) -> int:
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def _window_start(times: list, minutes: float) -> int:
    """Index of the earliest entry within `minutes` of the last one.

    Times are clock times without a date, so walk back from the end and stop at the first entry
    outside the window: a recording resumed the next day must not pull in yesterday's entries.
    """
    start = len(times) - 1
    for i in range(len(times) - 2, -1, -1):
        if (times[-1] - times[i]) % _DAY > minutes * 60:
            break
        start = i
    return start


def transcript_tail(text: str, minutes: float) -> str:
    """The header plus the segments that started in the last `minutes` of the transcript."""
    heads = list(_BLOCK.finditer(text))
    if not heads:
        return text
    start = _window_start([_seconds(m) for m in heads], minutes)
    return text[:heads[0].start()] + text[heads[start].start():]


def live_tail(text: str, minutes: float) -> str:
    """The caption sentences from the last `minutes` of live.md."""
    lines = text.splitlines()
    stamped = [(i, _seconds(m)) for i, m in ((i, _LIVE.match(line)) for i, line in enumerate(lines)) if m]
    if not stamped:
        return text
    start = _window_start([t for _, t in stamped], minutes)
    return "\n".join(lines[stamped[start][0]:]) + "\n"

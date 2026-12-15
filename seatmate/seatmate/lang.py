"""Language modes for whisperkit-cli, and Simplified→Traditional (Taiwan) conversion."""
from __future__ import annotations

import functools
import re
import shutil
import subprocess

LANG_MODES = ("auto", "en", "zh")
LANG_LABELS = {"auto": "auto", "en": "English", "zh": "Chinese"}
TRAD_PROMPT = "以下是繁體中文的逐字稿。"

_CJK = re.compile("[一-鿿]")

# Sentences Whisper invents on silence or noise (subtitle credits from its training data).
# Matched as exact phrases, tolerant of spaces and of Simplified/Traditional variants.
_VARIANTS = {"請": "请請", "點": "点點", "贊": "赞贊讚", "訂": "订訂", "閱": "阅閱", "轉": "转轉",
             "發": "发發", "賞": "赏賞", "鏡": "镜鏡", "與": "与與", "欄": "栏欄", "區": "区區"}


def _flex(phrase: str) -> str:
    return r"\s*".join(f"[{_VARIANTS[c]}]" if c in _VARIANTS else re.escape(c) for c in phrase)


_HALLUCINATIONS = re.compile("(?:" + "|".join([
    r"(?:ご|字幕)?\s*視聴\s*ありがとうございました",
    _flex("請不吝點贊訂閱轉發打賞支持明鏡與點點欄目"),
    _flex("字幕由Amara.org社區提供"),
    r"Subtitles\s+by\s+the\s+Amara\.org\s+community",
]) + r")\s*[。．.！!]?", re.IGNORECASE)


def lang_args(mode: str) -> list:
    """whisperkit-cli arguments for a language mode."""
    if mode == "auto":
        return []
    if mode == "en":
        return ["--language", "en"]
    if mode == "zh":
        return ["--language", "zh", "--prompt", TRAD_PROMPT]
    raise ValueError(f"Unknown language mode: {mode} (choose from: {', '.join(LANG_MODES)})")


def strip_hallucinations(text: str) -> str:
    """Remove known invented sentences; returns "" when nothing real is left."""
    cleaned = _HALLUCINATIONS.sub("", text)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in cleaned.splitlines()]
    return "\n".join(line for line in lines if line)


def to_traditional(text: str) -> str:
    """Convert Chinese to Traditional Chinese with Taiwan wording; other text is returned as is."""
    if not _CJK.search(text):
        return text
    if shutil.which("opencc") is None:
        return text
    return _convert(text)


@functools.lru_cache(maxsize=512)
def _convert(text: str) -> str:
    try:
        r = subprocess.run(["opencc", "-c", "s2twp.json"], input=text,
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return text
    if r.returncode != 0:
        return text
    out = r.stdout
    if out.endswith("\n") and not text.endswith("\n"):
        out = out[:-1]
    return out

"""One folder per event: audio segments, transcript, live captions, and state."""
from __future__ import annotations

import json
import re
import time
from datetime import date
from pathlib import Path

TRANSCRIPT_HEADER = "# {name} transcript (automatic, {date})\n"

_SEP = re.compile(r"[\s/:]+")

_WARN_ICLOUD = "This folder is in iCloud Drive, so the audio files (about 115 MB per hour) will be uploaded to iCloud."
_WARN_CLOUD = "This folder is in a cloud-synced folder (Dropbox, OneDrive, Google Drive and so on), so the audio files (about 115 MB per hour) will be uploaded."
_WARN_DESKTOP = "This folder is in Desktop or Documents. If iCloud sync is on, the audio files (about 115 MB per hour) may be uploaded."
_WARN_GIT = "This folder is in a git repository, so the audio files (about 115 MB per hour) may be committed."


def slugify_name(name: str) -> str:
    slug = _SEP.sub("_", name).strip("_")
    return slug or "untitled"


def state_dir(event_dir: Path) -> Path:
    return event_dir / ".state"


def create_event(parent: Path, name: str, today: date) -> Path:
    base = f"{today.isoformat()}_{slugify_name(name)}"
    event_dir = parent / base
    n = 2
    while event_dir.exists():
        event_dir = parent / f"{base}_{n}"
        n += 1
    (event_dir / "audio").mkdir(parents=True)
    (state_dir(event_dir) / "done").mkdir(parents=True)
    (event_dir / "transcript.md").write_text(
        TRANSCRIPT_HEADER.format(name=name, date=today.isoformat()), encoding="utf-8")
    (event_dir / "live.md").write_text("", encoding="utf-8")
    return event_dir


def block(clock: str, text: str) -> str:
    return f"\n## {clock}\n\n{text}\n"


def divider(message: str) -> str:
    return f"\n*({message})*\n"


def append_text(event_dir: Path, text: str) -> None:
    with open(event_dir / "transcript.md", "a", encoding="utf-8") as f:
        f.write(text)


def _meta_file(event_dir: Path) -> Path:
    return state_dir(event_dir) / "meta.json"


def read_meta(event_dir: Path) -> dict:
    f = _meta_file(event_dir)
    if not f.exists():
        return {}
    return json.loads(f.read_text(encoding="utf-8"))


def update_meta(event_dir: Path, **fields) -> dict:
    meta = read_meta(event_dir)
    if "status" in fields and fields["status"] != meta.get("status"):
        fields["status_changed_at"] = time.time()
    meta.update(fields)
    f = _meta_file(event_dir)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(f)
    return meta


def _under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def cloud_synced(path: Path, home: Path) -> bool:
    """True when `path` is in iCloud Drive or in another cloud-synced folder."""
    p = path.resolve()
    h = home.resolve()
    return _under(p, h / "Library" / "Mobile Documents") or _under(p, h / "Library" / "CloudStorage")


def sync_warnings(path: Path, home: Path) -> list:
    """Warnings when audio saved under `path` may be uploaded or committed."""
    p = path.resolve()
    h = home.resolve()
    warnings = []
    if _under(p, h / "Library" / "Mobile Documents"):
        warnings.append(_WARN_ICLOUD)
    elif _under(p, h / "Library" / "CloudStorage"):
        warnings.append(_WARN_CLOUD)
    elif _under(p, h / "Desktop") or _under(p, h / "Documents"):
        warnings.append(_WARN_DESKTOP)
    for d in (p, *p.parents):
        if (d / ".git").exists():
            warnings.append(_WARN_GIT)
            break
    return warnings

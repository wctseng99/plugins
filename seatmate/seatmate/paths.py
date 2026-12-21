"""Where seatmate keeps its own settings, and which event is the latest."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Optional

DEFAULTS = {
    "model_path": None,
    "tokenizer_path": None,
    "default_lang": "auto",
    "segment_seconds": 120,
    "silence_db": -50.0,
    "silence_minutes": 20,
    "max_hours": 4,
    "poll_seconds": 10,
    "recordings_dir": None,
    "export_dir": None,
    "export_transcript_name": "transcript.txt",
    "export_summary_name": "summary.md",
    "export_extra_folders": [],
    "export_audio_kbps": 32,
}

# In the home folder itself: outside Desktop and Documents, which iCloud may sync and macOS guards.
RECORDINGS_FOLDER = "Seatmate"


def recordings_dir(cfg: dict, home: Path) -> Path:
    """The folder new recordings go to: the one the user chose, or Seatmate in the home folder."""
    chosen = cfg.get("recordings_dir")
    return Path(chosen) if chosen else home / RECORDINGS_FOLDER


def recordings_chosen(cfg: dict) -> bool:
    """True once the user has chosen (or confirmed) the recordings folder; it was checked then."""
    return bool(cfg.get("recordings_dir"))


# Earlier names of the plugin, newest first: meeting-notes (0.2.x), meeting-scribe (0.1.x).
LEGACY_NAMES = ("meeting-notes", "meeting-scribe")
STALE_RECORDERS = ("meeting-notes-rec-*", "scribe-rec-*")  # rebuilt under the new name


def migrate_legacy_home(new: Path, old: Path) -> bool:
    """Move a settings folder from an earlier plugin name to the new one, once. Returns True if it moved."""
    if not old.is_dir():
        return False
    if new.exists():
        # An empty new folder (for example one created before the move) must not block it.
        if new.is_dir() and not [p for p in new.iterdir() if p.name != ".DS_Store"]:
            shutil.rmtree(new)
        else:
            return False
    old.rename(new)
    for pattern in STALE_RECORDERS:
        for stale in (new / "bin").glob(pattern):
            stale.unlink()
    config = new / "config.json"
    if config.exists():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except ValueError:
            data = None
        if isinstance(data, dict):
            for key in ("model_path", "tokenizer_path"):
                value = data.get(key)
                if isinstance(value, str) and (value == str(old) or value.startswith(str(old) + os.sep)):
                    data[key] = str(new) + value[len(str(old)):]
            config.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Moved settings from {old} to {new}", file=sys.stderr)
    return True


def migrate_any_legacy_home(new: Path, parent: Path) -> bool:
    """Move the newest earlier settings folder found in `parent`; older ones are left alone."""
    for name in LEGACY_NAMES:
        if (parent / name).is_dir():
            return migrate_legacy_home(new, parent / name)
    return False


def app_home() -> Path:
    env = os.environ.get("SEATMATE_HOME")
    if env:
        home = Path(env)
    else:
        home = Path.home() / "Library" / "Application Support" / "seatmate"
        migrate_any_legacy_home(home, home.parent)
    home.mkdir(parents=True, exist_ok=True)
    return home


def _config_file() -> Path:
    return app_home() / "config.json"


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    f = _config_file()
    if f.exists():
        cfg.update(json.loads(f.read_text(encoding="utf-8")))
    return cfg


def save_config(updates: dict) -> None:
    f = _config_file()
    stored = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    stored.update(updates)
    f.write_text(json.dumps(stored, ensure_ascii=False, indent=2), encoding="utf-8")


def _active_file() -> Path:
    return app_home() / "active"


def get_active() -> Optional[Path]:
    f = _active_file()
    if not f.exists():
        return None
    text = f.read_text(encoding="utf-8").strip()
    return Path(text) if text else None


def set_active(event_dir: Optional[Path]) -> None:
    f = _active_file()
    if event_dir is None:
        f.unlink(missing_ok=True)
    else:
        f.write_text(str(event_dir), encoding="utf-8")

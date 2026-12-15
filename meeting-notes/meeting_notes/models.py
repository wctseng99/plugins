"""Find the Whisper model: configured paths, MacWhisper's copy, or our own download."""
from __future__ import annotations

from pathlib import Path

from meeting_notes.paths import app_home

MODEL_DIR_NAME = "openai_whisper-large-v3-v20240930"
MACWHISPER_TOKENIZER = Path("Library/Application Support/MacWhisper/models/whisperkit")
MACWHISPER_MODEL = MACWHISPER_TOKENIZER / "models" / "argmaxinc" / "whisperkit-coreml" / MODEL_DIR_NAME


def own_model_dir() -> Path:
    return app_home() / "models"


def resolve_model(cfg: dict, home: Path) -> tuple:
    """(model_path, tokenizer_path), or (None, None) when no model is available."""
    m, t = cfg.get("model_path"), cfg.get("tokenizer_path")
    if m and t and Path(m).is_dir() and Path(t).is_dir():
        return Path(m), Path(t)
    if (home / MACWHISPER_MODEL).is_dir():
        return home / MACWHISPER_MODEL, home / MACWHISPER_TOKENIZER
    own = own_model_dir()
    own_model = own / "models" / "argmaxinc" / "whisperkit-coreml" / MODEL_DIR_NAME
    if own_model.is_dir():
        return own_model, own
    return None, None

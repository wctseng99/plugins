"""Environment checks for first use, model download, and the optional `meeting-notes` link."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections import namedtuple
from pathlib import Path
from typing import Callable, Optional

from meeting_notes.models import resolve_model
from meeting_notes.paths import save_config
from meeting_notes.recorder import build_recorder, recorder_bin_dir, swift_recorder_cmd
from meeting_notes.transcriber import mean_volume_db

Check = namedtuple("Check", "key ok required message fix")

BREW_INSTALL = '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
TOOLS = ("ffmpeg", "whisperkit-cli", "opencc")


def check_arch(machine: str) -> Check:
    if machine == "arm64":
        return Check("arch", True, True, "Apple 晶片（arm64）", "")
    return Check("arch", False, True, f"這台 Mac 不是 Apple 晶片（{machine}），無法使用 meeting-notes。", "")


def check_brew(which=shutil.which) -> Check:
    if which("brew"):
        return Check("brew", True, True, "Homebrew 已安裝", "")
    return Check("brew", False, True, "找不到 Homebrew",
                 f"請在終端機自己執行（需要輸入密碼）：{BREW_INSTALL}")


def check_tools(which=shutil.which) -> list:
    checks = []
    for name in TOOLS:
        if which(name):
            checks.append(Check(name, True, True, f"{name} 已安裝", ""))
        else:
            checks.append(Check(name, False, True, f"缺少 {name}", f"brew install {name}"))
    return checks


def check_recorder(build: Optional[Callable[[], Path]] = None) -> Check:
    build = build or (lambda: build_recorder(recorder_bin_dir()))
    try:
        build()
    except (RuntimeError, OSError) as e:
        return Check("recorder", False, True, f"無法準備錄音程式：{e}", "xcode-select --install")
    return Check("recorder", True, True, "錄音程式已就緒", "")


def check_model(cfg: dict, home: Path) -> Check:
    model, _ = resolve_model(cfg, home)
    if model is not None:
        return Check("model", True, True, f"語音模型：{model}", "")
    return Check("model", False, True, "找不到語音模型（Whisper large-v3 turbo，約 1.5 GB）",
                 "meeting-notes doctor --download-model（會下載約 1.5 GB）")


def check_device(name: Optional[str]) -> Check:
    if not name:
        return Check("device", False, True, "找不到系統預設輸入裝置",
                     "到「系統設定 → 聲音 → 輸入」選一個麥克風")
    message = f"輸入裝置：{name}"
    if "iPhone" in name:
        message += "（這是 iPhone 的麥克風；如果不是你要的，請到控制中心或「系統設定 → 聲音 → 輸入」切換）"
    return Check("device", True, True, message, "")


def _record_sample(seconds: int) -> Path:
    out = Path(tempfile.mkdtemp(prefix="meeting-notes-mic-"))
    p = subprocess.Popen(swift_recorder_cmd(build_recorder(recorder_bin_dir()), out, 3600),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(seconds)
    p.send_signal(signal.SIGINT)
    p.wait(timeout=10)
    files = sorted(out.glob("seg_*.wav"))
    return files[0] if files else out / "missing.wav"


def mic_level_check(device: str, seconds: int = 3,
                    record: Optional[Callable[[int], Path]] = None) -> Check:
    wav = (record or _record_sample)(seconds)
    db = mean_volume_db(wav)
    if wav.parent.name.startswith("meeting-notes-mic-"):
        shutil.rmtree(wav.parent, ignore_errors=True)
    if db > -60:
        return Check("mic", True, True, f"麥克風（{device}）有收到聲音（平均 {db:.1f} dB）", "")
    return Check("mic", False, True,
                 f"麥克風（{device}）幾乎沒有收到聲音（平均 {db:.1f} dB）。可能是麥克風權限沒開，或選錯了麥克風。",
                 "系統設定 → 隱私權與安全性 → 麥克風，允許你正在用的 App（Terminal、Claude 等）")


def check_memory(total_bytes: int) -> Check:
    gb = total_bytes / 2**30
    if gb <= 8:
        return Check("memory", True, False,
                     f"記憶體 {gb:.0f} GB：錄音轉錄和即時字幕會同時跑兩個大型模型，可能很吃力，"
                     "可以改用較小的模型（見 README）", "")
    return Check("memory", True, False, f"記憶體 {gb:.0f} GB", "")


def _find_model_folder(dest: Path, model: str) -> Optional[Path]:
    for p in dest.rglob(f"openai_whisper-{model}"):
        if p.is_dir():
            return p
    return None


def download_model(dest: Path, model: str = "large-v3-v20240930") -> int:
    dest.mkdir(parents=True, exist_ok=True)
    wav = dest / "silence.wav"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "anullsrc=r=16000:cl=mono", "-t", "1", str(wav)], check=True)
    exe = os.environ.get("MEETING_NOTES_WHISPER") or "whisperkit-cli"
    try:
        r = subprocess.run([exe, "transcribe", "--model", model, "--model-prefix", "openai",
                            "--download-model-path", str(dest), "--download-tokenizer-path", str(dest),
                            "--audio-path", str(wav)])
    finally:
        wav.unlink(missing_ok=True)
    if r.returncode != 0:
        return r.returncode
    folder = _find_model_folder(dest, model)
    if folder is None:
        print(f"下載完成，但在 {dest} 裡找不到 openai_whisper-{model} 資料夾。")
        return 1
    save_config({"model_path": str(folder), "tokenizer_path": str(dest)})
    return 0


def install_link(bin_path: Path, brew_bin: Path) -> Path:
    link = brew_bin / "meeting-notes"
    if link.is_symlink():
        current = os.readlink(link)
        if current == str(bin_path):
            return link
        # Our own link from an older plugin version (the plugin cache is versioned) or a dangling one.
        if "meeting-notes" in current or not link.exists():
            link.unlink()
        else:
            raise FileExistsError(f"{link} 已經存在，而且不是指向 meeting-notes")
    elif link.exists():
        raise FileExistsError(f"{link} 已經存在，而且不是指向 meeting-notes")
    os.symlink(bin_path, link)
    return link

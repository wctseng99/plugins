"""Environment checks for first use, model download, and the optional `seatmate` link."""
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

from seatmate.models import resolve_model
from seatmate.paths import recordings_chosen, recordings_dir, save_config
from seatmate.recorder import build_recorder, recorder_bin_dir, recording_cmd
from seatmate.transcriber import mean_volume_db

Check = namedtuple("Check", "key ok required message fix")

BREW_INSTALL = '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
TOOLS = ("ffmpeg", "whisperkit-cli", "opencc")
SOUND_DB = -60.0  # a sample whose mean volume is above this has sound in it
MIC_WAIT_SECONDS = 30  # how long the setup's microphone test waits for an answer to macOS's access dialog
NO_ACCESS = 3  # the recorder's exit code when microphone access is switched off for the app


def check_arch(machine: str) -> Check:
    if machine == "arm64":
        return Check("arch", True, True, "Apple silicon (arm64)", "")
    return Check("arch", False, True, f"This Mac is not Apple silicon ({machine}); seatmate cannot run on it.", "")


def check_brew(which=shutil.which) -> Check:
    if which("brew"):
        return Check("brew", True, True, "Homebrew is installed", "")
    return Check("brew", False, True, "Homebrew not found",
                 f"Run this yourself in a terminal (it asks for your password): {BREW_INSTALL}")


def check_tools(which=shutil.which) -> list:
    checks = []
    for name in TOOLS:
        if which(name):
            checks.append(Check(name, True, True, f"{name} is installed", ""))
        else:
            checks.append(Check(name, False, True, f"{name} is missing", f"brew install {name}"))
    return checks


def check_recorder(build: Optional[Callable[[], Path]] = None) -> Check:
    build = build or (lambda: build_recorder(recorder_bin_dir()))
    try:
        build()
    except (RuntimeError, OSError) as e:
        return Check("recorder", False, True, f"Could not prepare the recorder: {e}", "xcode-select --install")
    return Check("recorder", True, True, "Recorder is ready", "")


def check_model(cfg: dict, home: Path) -> Check:
    model, _ = resolve_model(cfg, home)
    if model is not None:
        return Check("model", True, True, f"Speech model: {model}", "")
    return Check("model", False, True, "No speech model found (Whisper large-v3 turbo, about 1.5 GB)",
                 "seatmate doctor --download-model (downloads about 1.5 GB)")


def check_device(name: Optional[str]) -> Check:
    if not name:
        return Check("device", False, True, "No default input device found",
                     "Choose a microphone in System Settings → Sound → Input")
    message = f"Input device: {name}"
    if "iPhone" in name:
        message += " (this is an iPhone microphone; if that is not what you want, switch in Control Center or System Settings → Sound → Input)"
    return Check("device", True, True, message, "")


def check_recordings(cfg: dict, home: Path) -> Check:
    message = f"Recordings folder: {recordings_dir(cfg, home)}"
    if not recordings_chosen(cfg):
        message += " (the default, not chosen yet: seatmate folder --default keeps it, seatmate folder <path> changes it)"
    return Check("recordings", True, False, message, "")


def _stop(p: subprocess.Popen) -> None:
    """End a recorder so that it closes its file; kill it when it does not end."""
    if p.poll() is not None:
        return
    p.send_signal(signal.SIGINT)
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()


def _record_sample(seconds: int) -> Optional[Path]:
    """Record the microphone for `seconds`. Returns the file, which is not there when nothing came in.

    None when microphone access is switched off for the app: macOS does not ask again, so trying again is no use.
    """
    out = Path(tempfile.mkdtemp(prefix="seatmate-mic-"))
    p = subprocess.Popen(recording_cmd(out, 3600),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + seconds  # the whole time also when the recorder has ended, so samples in a row do not spin
    while time.monotonic() < end and p.poll() != NO_ACCESS:
        time.sleep(0.1)
    if p.poll() == NO_ACCESS:
        shutil.rmtree(out, ignore_errors=True)
        return None
    _stop(p)
    files = sorted(out.glob("seg_*.wav"))
    return files[0] if files else out / "missing.wav"


def _volume(wav: Path) -> float:
    db = mean_volume_db(wav)
    if wav.parent.name.startswith("seatmate-mic-"):
        shutil.rmtree(wav.parent, ignore_errors=True)
    return db


def mic_level_check(device: str, seconds: int = 3, record: Optional[Callable[[int], Optional[Path]]] = None,
                    wait: float = 0, waiting: Optional[Callable[[], None]] = None) -> Check:
    """Does the microphone pick up sound?

    The first time an app records, macOS asks the user to allow it, and until they answer the recorder gets
    silence or nothing. One sample is over before they can click. So with `wait`, a sample without sound is
    followed by more, for up to that many seconds. Each comes from a recorder started anew, in case access
    given to a running one does not reach it. `waiting` is called once, before the second sample.

    `record` stands in for `_record_sample` in tests.
    """
    record = record or _record_sample
    db, wav = float("-inf"), record(seconds)
    deadline = time.monotonic() + wait
    while wav is not None:
        db = max(db, _volume(wav))
        if db > SOUND_DB or deadline - time.monotonic() < seconds:
            break
        if waiting:
            waiting()
            waiting = None
        wav = record(seconds)
    if db > SOUND_DB:
        return Check("mic", True, True, f"Microphone ({device}) is picking up sound (mean {db:.1f} dB)", "")
    return Check("mic", False, True,
                 f"Microphone ({device}) is picking up almost no sound (mean {db:.1f} dB). Microphone access may be off, or the wrong microphone is selected.",
                 "System Settings → Privacy & Security → Microphone: allow the app you are using (Terminal, Claude and so on)")


def check_memory(total_bytes: int) -> Check:
    gb = total_bytes / 2**30
    if gb <= 8:
        return Check("memory", True, False,
                     f"Memory {gb:.0f} GB: transcription and live captions run two large models at once, which may be slow; "
                     "you can switch to a smaller model (see the README)", "")
    return Check("memory", True, False, f"Memory {gb:.0f} GB", "")


def _find_model_folder(dest: Path, model: str) -> Optional[Path]:
    for p in dest.rglob(f"openai_whisper-{model}"):
        if p.is_dir():
            return p
    return None


def download_model(dest: Path, model: str = "large-v3-v20240930", out=None) -> int:
    """Download the speech model into `dest`. `out`: a file for the progress, instead of this terminal."""
    dest.mkdir(parents=True, exist_ok=True)
    wav = dest / "silence.wav"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "anullsrc=r=16000:cl=mono", "-t", "1", str(wav)], check=True)
    exe = os.environ.get("SEATMATE_WHISPER") or "whisperkit-cli"
    try:
        r = subprocess.run([exe, "transcribe", "--model", model, "--model-prefix", "openai",
                            "--download-model-path", str(dest), "--download-tokenizer-path", str(dest),
                            "--audio-path", str(wav)],
                           stdout=out, stderr=subprocess.STDOUT if out is not None else None)
    finally:
        wav.unlink(missing_ok=True)
    if r.returncode != 0:
        return r.returncode
    folder = _find_model_folder(dest, model)
    if folder is None:
        print(f"Download finished, but no openai_whisper-{model} folder was found in {dest}.")
        return 1
    save_config({"model_path": str(folder), "tokenizer_path": str(dest)})
    return 0


def install_link(bin_path: Path, brew_bin: Path) -> Path:
    link = brew_bin / "seatmate"
    if link.is_symlink():
        current = os.readlink(link)
        if current == str(bin_path):
            return link
        # Our own link from an older plugin version (the plugin cache is versioned) or a dangling one.
        if "seatmate" in current or not link.exists():
            link.unlink()
        else:
            raise FileExistsError(f"{link} already exists and does not point to seatmate")
    elif link.exists():
        raise FileExistsError(f"{link} already exists and does not point to seatmate")
    os.symlink(bin_path, link)
    return link


def link_folders() -> list:
    """Folders where the seatmate command may have been installed, found without running brew."""
    found = [shutil.which("seatmate"), shutil.which("brew")]
    return list(dict.fromkeys([Path(p).parent for p in found if p] + [Path("/opt/homebrew/bin")]))


def _version(name: str) -> Optional[tuple]:
    try:
        return tuple(int(part) for part in name.split("."))
    except ValueError:
        return None


def _same_install(a: Path, b: Path) -> bool:
    """Both are <folder>/<version>/bin/seatmate with the same <folder>: two versions of one installed plugin."""
    return (a.is_absolute() and b.is_absolute() and len(a.parts) > 3 and len(b.parts) > 3
            and a.name == b.name and a.parent.name == b.parent.name == "bin" and a.parents[2] == b.parents[2])


def refresh_link(bin_path: Path, folders) -> Optional[Path]:
    """Point an installed seatmate command at this version when it still runs an older one.

    The plugin lives in a folder named after its version, so a command installed by one version goes on
    running that version after an update. Only that case is changed. A command that is not there, that
    belongs to something else, that points at another copy (a development checkout) or that already runs
    a newer version is left as it is. Returns the link that was changed, or None.
    """
    for folder in folders:
        link = Path(folder) / "seatmate"
        tmp = link.with_name(f".seatmate.{os.getpid()}.tmp")
        try:
            if not link.is_symlink():
                continue
            current = Path(os.readlink(link))
            if current == bin_path or not _same_install(current, bin_path):
                continue
            old, new = _version(current.parents[1].name), _version(bin_path.parents[1].name)
            if current.exists() and not (old and new and old < new):
                continue
            os.symlink(bin_path, tmp)
            os.replace(tmp, link)  # in one step: the command is never missing
            return link
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
    return None

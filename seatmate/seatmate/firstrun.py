"""First setup: what a Mac still needs before its first recording, found in one look and done in one go.

`seatmate doctor` reports each part and leaves the fixing to the user, one command at a time. A person
using seatmate for the first time should be asked once: `plan` lists what is missing, and `run` does all
of it after that one yes.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections import namedtuple
from pathlib import Path
from typing import Optional

from seatmate import doctor
from seatmate.models import own_model_dir, resolve_model
from seatmate.paths import app_home, get_active, load_config
from seatmate.recorder import default_input_device, input_args_from_env, recorder_bin_dir, recorder_path

# needed: a recording cannot start without it, so `seatmate setup` reports the Mac as not set up.
Step = namedtuple("Step", "key text needed")

DURATION = "5 to 15 minutes, most of it downloading"
READY = 'Seatmate is ready to record. In Claude Code, say "start recording".'
LOG_NAME = "setup.log"
MIC_OK = "mic-ok"  # a file in the settings folder, there once the microphone test has passed


def mic_checked() -> bool:
    """The microphone has been tried on this Mac: its test passed once, or a recording was started.

    Until then macOS may still have to ask for microphone access, and `seatmate setup` goes on offering
    the test even on a Mac that already has everything a recording needs.
    """
    return (app_home() / MIC_OK).exists() or get_active() is not None


def missing_tools(which=shutil.which) -> list:
    """The Homebrew tools that are not installed yet."""
    whisper = os.environ.get("SEATMATE_WHISPER") or "whisperkit-cli"
    return [name for name in doctor.TOOLS if not which(whisper if name == "whisperkit-cli" else name)]


def needs_homebrew(which=shutil.which) -> bool:
    """Tools are missing and so is Homebrew. Installing Homebrew asks for a password, so the user does that."""
    return bool(missing_tools(which)) and not which("brew")


def plan(cfg: dict, home: Path, mic_test: bool = True, which=shutil.which) -> list:
    """The steps `run` would take on this Mac, in order. Empty when there is nothing to do."""
    from seatmate import speakers
    steps = []
    tools = missing_tools(which)
    if tools:
        steps.append(Step("tools", f"Install with Homebrew: {', '.join(tools)}", True))
    if not recorder_path(recorder_bin_dir()).exists():
        steps.append(Step("recorder", "Prepare the recorder (compiled on this Mac, under a minute)", False))
    if resolve_model(cfg, home)[0] is None:
        steps.append(Step("model", "Download the speech model (Whisper large-v3 turbo, about 1.5 GB)", True))
    if speakers.speaker_model() is None:
        steps.append(Step("speaker_model", "Download the model that tells speakers apart (about 11 MB)", False))
    if mic_test:
        steps.append(Step("mic", "Record 3 seconds to test the microphone "
                          "(macOS may ask you to allow microphone access; nothing is kept)", False))
    return steps


def _run(cmd: list, log: Path) -> int:
    """Run a long command. In a terminal its own progress is shown; anywhere else it goes to the log."""
    if sys.stdout.isatty():
        return subprocess.run(cmd).returncode
    with log.open("a", encoding="utf-8") as f:
        f.write(f"\n$ {' '.join(cmd)}\n")
        f.flush()
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT).returncode


def _tail(log: Path, n: int = 8) -> str:
    if sys.stdout.isatty() or not log.exists():
        return ""
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    return "".join(f"\n        {line}" for line in lines) + f"\n      The full output is in {log}"


def _do_tools(step: Step, log: Path) -> Optional[str]:
    tools = missing_tools()
    try:
        failed = bool(tools) and _run(["brew", "install", *tools], log) != 0
    except OSError as e:
        return f"Homebrew could not be run: {e}"
    still = missing_tools()
    if failed or still:
        return f"Homebrew could not install {', '.join(still or tools)}." + _tail(log)
    return None


def _do_recorder(step: Step, log: Path) -> Optional[str]:
    check = doctor.check_recorder()
    return None if check.ok else f"{check.message}\n      Run this yourself, then try again: {check.fix}"


def _do_model(step: Step, log: Path) -> Optional[str]:
    try:
        if sys.stdout.isatty():
            rc = doctor.download_model(own_model_dir())
        else:
            with log.open("a", encoding="utf-8") as f:
                f.write("\n$ download the speech model\n")
                f.flush()
                rc = doctor.download_model(own_model_dir(), out=f)
    except (OSError, subprocess.CalledProcessError) as e:
        return f"The speech model could not be downloaded: {e}"
    if rc != 0:
        return "The speech model could not be downloaded. Check the internet connection." + _tail(log)
    return None


def _do_speaker_model(step: Step, log: Path) -> Optional[str]:
    from seatmate import speakers
    if speakers.download_model():
        return None
    return "Not downloaded. This does not stop you from recording: it is offered again when you ask who said what."


def _still_listening() -> None:
    print("      No sound yet. If macOS is asking for microphone access, click Allow: "
          f"still listening for up to {doctor.MIC_WAIT_SECONDS} seconds.", flush=True)


def _do_mic(step: Step, log: Path) -> Optional[str]:
    device = "test input" if input_args_from_env() is not None else default_input_device()
    if not device:
        return "No default input device found. Choose a microphone in System Settings → Sound → Input."
    check = doctor.mic_level_check(device, wait=doctor.MIC_WAIT_SECONDS, waiting=_still_listening)
    print(f"      {check.message}", flush=True)
    if not check.ok:
        return check.fix
    (app_home() / MIC_OK).write_text("", encoding="utf-8")
    return None


ACTIONS = {"tools": _do_tools, "recorder": _do_recorder, "model": _do_model,
           "speaker_model": _do_speaker_model, "mic": _do_mic}
CARRY_ON = ("speaker_model", "mic")  # a problem here is reported, and the steps after it still run


def run(steps: list, log: Optional[Path] = None) -> int:
    """Do the steps in order and say where that leaves the Mac. 0 when it is ready to record."""
    log = log or app_home() / LOG_NAME
    if not sys.stdout.isatty():
        log.write_text("", encoding="utf-8")
    mic_problem = None
    for i, step in enumerate(steps, 1):
        print(f"[{i}/{len(steps)}] {step.text}", flush=True)
        problem = ACTIONS[step.key](step, log)
        if problem is None:
            continue
        print(f"      {problem}", flush=True)
        if step.key == "mic":
            mic_problem = problem
        if step.key not in CARRY_ON:
            print("Not ready yet. When that is done, run seatmate setup --yes again: it continues from here.")
            return 1
    left = [s for s in plan(load_config(), Path.home(), mic_test=False) if s.needed]
    if left:
        print("Not ready yet: " + "; ".join(s.text for s in left))
        return 1
    if mic_problem:
        print("Almost ready: everything is installed, but the microphone test heard nothing. "
              "After fixing that, run seatmate setup --yes again to test it once more.")
        return 1
    print(READY)
    return 0

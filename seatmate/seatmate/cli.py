"""Command-line entry point: `seatmate <subcommand>`."""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from seatmate import __version__
from seatmate.event import (append_text, cloud_synced, create_event, divider, read_meta, state_dir,
                          sync_warnings, update_meta)
from seatmate.lang import LANG_LABELS, LANG_MODES
from seatmate.models import resolve_model
from seatmate.notify import notify
from seatmate.paths import (RECORDINGS_FOLDER, get_active, load_config, recordings_chosen, recordings_dir,
                            save_config, set_active)
from seatmate.proc import is_alive, read_pid, spawn_detached, stop_pid
from seatmate.reading import live_tail, transcript_tail
from seatmate.recorder import default_input_device, input_args_from_env, recording_cmd

CLI_PATH = Path(__file__).resolve().parent.parent / "bin" / "seatmate"
STATUS_LABELS = {"recording": "recording", "paused": "paused", "stopped": "stopped", "failed": "failed to start"}
STOP_LABELS = {"silence": "stopped automatically (silence)", "max": "stopped automatically (time limit)",
               "crashed": "interrupted (the recorder exited)"}
NO_AUDIO_SECONDS = 5.0
NO_SPEAKER_MODEL, NO_TIMINGS = 4, 5  # exit codes of `seatmate speakers` that Claude asks the user about
NOT_SET_UP = 6  # this Mac still needs its first setup: `seatmate setup` says what, and does it after a yes


# ---------- helpers ----------

def _pid_file(event: Path, name: str) -> Path:
    return state_dir(event) / f"{name}.pid"


def _alive(event: Path, name: str) -> bool:
    return is_alive(read_pid(_pid_file(event, name)))


def _segment_counts(event: Path) -> tuple:
    total = len(list((event / "audio").glob("seg_*.wav")))
    done = len(list((state_dir(event) / "done").glob("*.done")))
    return total, done


def _clock(seconds: float) -> str:
    s = int(max(0, seconds))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _tail(path: Path, n: int) -> list:
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]


def _start_recorder(event: Path, cfg: dict) -> Optional[int]:
    """Start recorder + caffeinate. On failure mark the event failed and return None."""
    sd = state_dir(event)
    try:
        cmd = recording_cmd(event / "audio", cfg["segment_seconds"])
    except RuntimeError as e:
        update_meta(event, status="failed")
        print(f"Recording could not start: {e}")
        return None
    pid = spawn_detached(cmd, sd / "recorder.log", sd / "recorder.pid")
    time.sleep(1.5)
    if not is_alive(pid):
        update_meta(event, status="failed")
        print("Recording could not start:")
        for line in _tail(sd / "recorder.log", 5):
            print(f"  {line}")
        print("Check microphone access: System Settings → Privacy & Security → Microphone.")
        return None
    deadline = time.monotonic() + NO_AUDIO_SECONDS
    while not any((event / "audio").glob("seg_*.wav")) and is_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.25)
    if not any((event / "audio").glob("seg_*.wav")):
        stop_pid(sd / "recorder.pid")
        update_meta(event, status="failed")
        print("Recording could not start: the recorder is running but no audio is arriving.")
        for line in _tail(sd / "recorder.log", 5):
            print(f"  {line}")
        print("Check microphone access: System Settings → Privacy & Security → Microphone.")
        return None
    spawn_detached(["caffeinate", "-i", "-w", str(pid)], sd / "caffeinate.log", sd / "caffeinate.pid")
    return pid


def _start_transcriber(event: Path) -> None:
    sd = state_dir(event)
    if _alive(event, "transcriber"):
        return
    spawn_detached([sys.executable, "-I", str(CLI_PATH), "_transcribe", str(event)],
                   sd / "transcriber.log", sd / "transcriber.pid")


def _stop_capture(event: Path) -> None:
    stop_pid(_pid_file(event, "captions"), signal.SIGTERM, timeout=5)
    stop_pid(_pid_file(event, "recorder"), signal.SIGINT)


# ---------- subcommands ----------

def cmd_start(args) -> int:
    cfg = load_config()
    latest = get_active()
    if latest and _alive(latest, "recorder"):
        print(f"A recording is already running: {latest}. Stop or pause it first.")
        return 1
    whisper = os.environ.get("SEATMATE_WHISPER") or "whisperkit-cli"
    missing = [name for name in ("ffmpeg", whisper) if shutil.which(name) is None]
    model, tokenizer = resolve_model(cfg, Path.home())
    if missing or model is None:
        missing += ["the speech model"] if model is None else []
        print(f"Seatmate is not set up on this Mac yet (missing: {', '.join(missing)}).")
        print("Run seatmate setup first: it lists what is needed and installs it after one yes.")
        return NOT_SET_UP
    device = "test input" if input_args_from_env() is not None else default_input_device()
    if device is None:
        print("No default input device found.")
        return 1
    if args.here:
        parent, checked = Path.cwd(), False
    else:  # a folder the user chose was checked when they chose it
        parent, checked = recordings_dir(cfg, Path.home()), recordings_chosen(cfg)
    warnings = [] if checked else sync_warnings(parent, Path.home())
    if warnings and not args.accept_location:
        for w in warnings:
            print(w)
        print("To record here anyway, add --accept-location." if args.here else
              "To record there anyway, add --accept-location. To use another folder, run seatmate folder <path>.")
        return 3
    lang = args.lang or cfg["default_lang"]
    try:
        event = create_event(parent, args.name, date.today())
    except OSError as e:
        print(f"Could not create a folder for the recording in {parent}: {e}")
        print("Choose another folder with seatmate folder <path>, or add --here to record in the current folder.")
        return 1
    update_meta(event, name=args.name, lang=lang, status="recording", stop_reason=None,
                run_started_at=time.time(), device=device, model_path=str(model),
                tokenizer_path=str(tokenizer))
    set_active(event)
    if _start_recorder(event, cfg) is None:
        return 1
    _start_transcriber(event)
    notify("seatmate: recording started", f'{args.name} | To stop: tell Claude "stop recording" or run seatmate stop')
    print(f"Recording started: {args.name}")
    print(f"Folder: {event}")
    print(f"Input device: {device}")
    print(f"Language: {LANG_LABELS[lang]}")
    print("While recording, the menu bar shows an orange microphone icon.")
    print('To stop: tell Claude "stop recording", or run seatmate stop in a terminal.')
    if latest is None:
        minutes = max(1, round(cfg["segment_seconds"] / 60))
        print(f"First recording: live captions appear after about 30 seconds, and the transcript gets its "
              f"first lines after about {minutes} minute{'s' if minutes != 1 else ''}.")
        print('While it runs, ask Claude things like "what are they saying?", "key points so far" '
              'or "help me write a question".')
    return 0


def cmd_pause(args) -> int:
    event = get_active()
    if not event or not _alive(event, "recorder"):
        print("No recording is running.")
        return 1
    update_meta(event, status="paused")  # before stopping, so the transcriber does not report a crash
    _stop_capture(event)
    total, done = _segment_counts(event)
    print(f"Recording paused: {event}")
    print(f"Segments still being transcribed: {total - done}.")
    return 0


def cmd_resume(args) -> int:
    event = get_active()
    if not event:
        print("No recordings yet.")
        return 1
    if _alive(event, "recorder"):
        print(f"Already recording: {event}")
        return 1
    if args.lang:
        update_meta(event, lang=args.lang)
    append_text(event, divider(f"{datetime.now():%H:%M} recording resumed"))
    update_meta(event, stop_reason=None, run_started_at=time.time())
    if _start_recorder(event, load_config()) is None:
        return 1
    # Only now: a transcriber still draining the previous run must not see "recording" with no recorder.
    update_meta(event, status="recording")
    _start_transcriber(event)
    meta = read_meta(event)
    print(f"Recording resumed: {event}")
    print(f"Language: {LANG_LABELS[meta.get('lang', 'auto')]}")
    return 0


def cmd_stop(args) -> int:
    event = get_active()
    if not event:
        print("No recordings yet.")
        return 1
    meta = read_meta(event)
    if _alive(event, "recorder"):
        update_meta(event, status="stopped", stop_reason=None)  # before stopping: not a crash
        _stop_capture(event)
    elif meta.get("status") in ("recording", "paused"):
        update_meta(event, status="stopped")
    total, done = _segment_counts(event)
    if done < total and not _alive(event, "transcriber"):
        print(f"Transcription was not running; restarting it for the remaining {total - done} segments.")
        _start_transcriber(event)
    deadline = time.monotonic() + args.wait
    while _alive(event, "transcriber") and time.monotonic() < deadline:
        time.sleep(0.3)
    total, done = _segment_counts(event)
    if _alive(event, "transcriber") or done < total:
        print(f"Recording stopped. {total - done} segments are still being transcribed; transcript.md is updated when they finish.")
    else:
        print(f"Transcript finished: {event / 'transcript.md'}")
    return 0


def cmd_status(args) -> int:
    if args.hook:
        try:
            from seatmate.hook import hook_message
            message = hook_message(get_active(), time.time())
        except Exception:  # a session-start hook must never fail or print a traceback
            message = None
        try:  # after a plugin update, the terminal command follows this version
            from seatmate import doctor
            doctor.refresh_link(CLI_PATH, doctor.link_folders())
        except Exception:
            pass
        if message:
            print(message)
        return 0
    event = get_active()
    if not event:
        print("No recordings yet.")
        return 0
    meta = read_meta(event)
    recording = _alive(event, "recorder")
    status = meta.get("status", "")
    if recording:
        label = "recording"
    elif status == "recording":
        label = "interrupted (the recorder exited unexpectedly)"
    elif status == "stopped" and meta.get("stop_reason") in STOP_LABELS:
        label = STOP_LABELS[meta["stop_reason"]]
    else:
        label = STATUS_LABELS.get(status, status or "unknown")
    total, done = _segment_counts(event)
    print(f"Folder: {event}")
    print(f"Status: {label}")
    if recording and meta.get("run_started_at"):
        print(f"Recorded this run: {_clock(time.time() - meta['run_started_at'])}")
    print(f"Segments: {done} of {total} transcribed")
    print(f"Language: {LANG_LABELS.get(meta.get('lang', 'auto'), meta.get('lang'))}")
    print(f"Input device: {meta.get('device', 'unknown')}")
    print(f"Captions: {'open' if _alive(event, 'captions') else 'closed'}")
    if _alive(event, "transcriber"):
        print("Transcription: running")
    elif done < total:
        print(f"Transcription: not running ({total - done} segments left; seatmate stop restarts it)")
    else:
        print("Transcription: finished")
    from seatmate import speakers
    labelled = speakers.load(event)
    if labelled:
        print(f"Speakers: {len(speakers.letters(labelled))} told apart, "
              f"in {len(labelled['segments'])} of {total} segments")
    if meta.get("exported_to"):
        print(f"Exported to: {meta['exported_to']}")
    errors = _tail(state_dir(event) / "errors.log", 3)
    if errors:
        print("Recent errors:")
        for line in errors:
            print(f"  {line}")
    return 0


def cmd_lang(args) -> int:
    event = get_active()
    if not event:
        print("No recordings yet.")
        return 1
    update_meta(event, lang=args.mode)
    print(f"Later segments use {LANG_LABELS[args.mode]}. Reopen the captions to apply it there.")
    return 0


def _show_recordings_folder(cfg: dict, home: Path) -> None:
    print(f"Recordings folder: {recordings_dir(cfg, home)}")
    if not recordings_chosen(cfg):
        print("Not chosen yet: this is the default. Keep it with seatmate folder --default, "
              "or choose another with seatmate folder <path>.")


def cmd_folder(args) -> int:
    cfg = load_config()
    home = Path.home()
    if args.path is None and not args.default:
        _show_recordings_folder(cfg, home)
        return 0
    if args.default and args.path is not None:
        print("Give either a path or --default, not both.")
        return 1
    if args.default:
        target = home / RECORDINGS_FOLDER
    elif not args.path.strip():
        print("The path is empty.")
        return 1
    else:
        target = Path(os.path.abspath(Path(args.path).expanduser()))
    if target.exists() and not target.is_dir():
        print(f"{target} is a file, not a folder.")
        return 1
    warnings = sync_warnings(target, home)
    if warnings and not args.accept_location:
        for w in warnings:
            print(w)
        print("To use this folder anyway, add --accept-location.")
        return 3
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"Could not create {target}: {e}")
        return 1
    save_config({"recordings_dir": str(target)})
    print(f"Recordings folder: {target}")
    print("New recordings are saved here. Earlier recordings stay where they are.")
    return 0


def _read_event_file(name: str, missing: str) -> Optional[str]:
    """The text of a file in the latest event's folder; prints why and returns None when there is none."""
    event = get_active()
    if not event:
        print("No recordings yet.")
        return None
    f = event / name
    if not f.exists():
        print(missing.format(path=f))
        return None
    return f.read_text(encoding="utf-8", errors="replace")


def _write_out(text: str) -> None:
    sys.stdout.write(text if text.endswith("\n") or not text else text + "\n")


def cmd_transcript(args) -> int:
    text = _read_event_file("transcript.md", "No transcript found: {path}")
    if text is None:
        return 1
    if not args.plain:
        from seatmate import export, speakers
        event = get_active()
        data = speakers.load(event)
        if data:
            text = speakers.labelled_transcript(text, export.segments(event / "audio"), data)
    _write_out(transcript_tail(text, args.minutes) if args.minutes else text)
    return 0


def _print_speakers(data: dict) -> None:
    from seatmate import speakers
    found, names, seconds = speakers.letters(data), data.get("names", {}), speakers.speaking_seconds(data)
    print(f"Speakers: {len(found)} in {_clock(data.get('seconds', 0))} of audio")
    for speaker in found:
        who = f"{speaker} = {names[speaker]}" if names.get(speaker) else speaker
        said = " / ".join(speakers.samples(data, speaker)) or "(no words in the transcript)"
        print(f"  {who}: spoke for {_clock(seconds.get(speaker, 0))}; said: {said}")


def cmd_speakers(args) -> int:
    from seatmate import speakers
    event = get_active()
    if not event:
        print("No recordings yet.")
        return 1
    if not event.is_dir():
        print(f"The recording's folder is missing: {event}")
        return 1
    if args.remove:
        print("Speaker labels removed: the transcript reads as before." if speakers.remove(event)
              else "This recording has no speaker labels.")
        return 0
    if args.name:
        data = speakers.load(event)
        if data is None:
            print("The speakers are not labelled yet. Run seatmate speakers first, then name them.")
            return 1
        try:
            speakers.set_names(data, args.name)
        except ValueError as e:
            print(f"The names were not understood: {e}")
            return 1
        speakers.save(event, data)
        _print_speakers(data)
        return 0
    whisper = os.environ.get("SEATMATE_WHISPER") or "whisperkit-cli"
    missing = [name for name in ("ffmpeg", whisper) if shutil.which(name) is None]
    if missing:
        print(f"Missing {', '.join(missing)}. Run seatmate doctor first.")
        return 1
    if speakers.speaker_model() is None:
        if not args.download_model:
            print("The speaker model is not on this Mac yet (about 11 MB). "
                  "To download it and go on, run seatmate speakers --download-model.")
            return NO_SPEAKER_MODEL
        print("Downloading the speaker model (about 11 MB)...", flush=True)
        if not speakers.download_model():
            print("The speaker model could not be downloaded. Check the network connection and try again.")
            return 1
    recording = _alive(event, "recorder")
    busy = recording or _alive(event, "transcriber")
    untimed = speakers.untimed(event, recording)
    if args.retime and untimed:
        if busy:
            print("--retime works on a finished recording: stop it first with seatmate stop.")
            return 1
        from seatmate.transcriber import transcribe_segment
        print(f"Transcribing {len(untimed)} segments again for the times of their phrases...", flush=True)
        for seg in untimed:
            transcribe_segment(event, seg)
        untimed = speakers.untimed(event, recording)
    total = len(speakers.finished_segments(event, recording))
    if len(untimed) == total:
        if busy:
            print("Nothing is transcribed yet. Try again in a couple of minutes.")
            return 1
        if not total:
            print(f"No audio segments in {event / 'audio'}.")
            return 1
        print("This recording has no phrase times: it was transcribed by seatmate before 0.6.0. To transcribe "
              "it again for them, run seatmate speakers --retime (transcript.md is not changed).")
        return NO_TIMINGS
    try:
        data = speakers.label(event, args.count, recording=recording)
    except (OSError, RuntimeError) as e:
        print(f"The speakers could not be told apart: {e}")
        return 1
    _print_speakers(data)
    if recording:
        print("Recording goes on: this covers what is transcribed so far, and a later run may move some lines "
              "to another speaker.")
    elif untimed:
        print(f"{len(untimed)} of {total} segments have no phrase times, so they stay without speakers"
              + ("." if busy else " (seatmate speakers --retime transcribes them again)."))
    print("Read it with seatmate transcript. Name a speaker with seatmate speakers --name A=<name>.")
    return 0


def cmd_live(args) -> int:
    text = _read_event_file("live.md", "No live caption sentences found: {path}")
    if text is None:
        return 1
    _write_out(live_tail(text, args.minutes) if args.minutes else text)
    return 0


def cmd_summary(args) -> int:
    if not args.write:
        text = _read_event_file("summary.md", "No summary yet.")
        if text is None:
            return 1
        _write_out(text)
        return 0
    event = get_active()
    if not event:
        print("No recordings yet.")
        return 1
    if not event.is_dir():
        print(f"The recording's folder is missing: {event}")
        return 1
    text = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    if not text.strip():
        print("Nothing to save: pipe the summary text to this command.")
        return 1
    f = event / "summary.md"
    tmp = f.with_suffix(".md.tmp")
    tmp.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    tmp.replace(f)
    print(f"Summary saved: {f}")
    return 0


def cmd_export_folder(args) -> int:
    from seatmate.export import YEAR, export_parent
    if args.path is None:
        chosen = load_config().get("export_dir")
        print(f"Export folder: {chosen}" if chosen else
              "Export folder: not set. Choose one with seatmate export-folder <path>.")
        return 0
    if not args.path.strip():
        print("The path is empty.")
        return 1
    target = os.path.abspath(Path(args.path).expanduser())
    root, _ = export_parent(target, "")
    if not root.is_dir():
        print(f"{root} is not an existing folder. Create it first; if it is on a cloud or network drive, "
              "check that the drive is connected.")
        return 1
    save_config({"export_dir": target})
    print(f"Export folder: {target}")
    if YEAR in target:
        print(f"{YEAR} stands for the year of each event; that folder is created when it is needed.")
    if cloud_synced(root, Path.home()):
        print("This folder is cloud-synced: the audio and the transcript you export will be uploaded.")
    return 0


def cmd_export(args) -> int:
    from seatmate import export
    event = get_active()
    if not event:
        print("No recordings yet.")
        return 1
    if not event.is_dir():
        print(f"The recording's folder is missing: {event}")
        return 1
    if _alive(event, "recorder"):
        print("Recording is still running. Stop it first with seatmate stop.")
        return 1
    total, done = _segment_counts(event)
    if _alive(event, "transcriber") or done < total:
        print(f"The transcript is not finished yet ({done} of {total} segments). "
              "Run seatmate stop, and export when it says the transcript is finished.")
        return 1
    cfg = load_config()
    target = args.to or cfg.get("export_dir")
    if not target:
        print("No export folder is set. Choose one with seatmate export-folder <path>, or add --to <path>.")
        return 1
    target = os.path.abspath(Path(target).expanduser())
    year = export.event_year(event, export.segments(event / "audio"), date.today())
    root, parent = export.export_parent(target, year)
    if not root.is_dir():
        print(f"The export folder is missing: {root}. If it is on a cloud or network drive, "
              "check that the drive is connected.")
        return 1
    if shutil.which("ffmpeg") is None:
        print("Missing ffmpeg. Run seatmate doctor first.")
        return 1
    if args.summary and not (event / "summary.md").exists():
        print("No summary yet: save one first, or export without --summary.")
        return 1
    fixes = []
    if args.fixes:
        try:
            fixes = export.parse_fixes(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
        except ValueError as e:
            print(f"The corrections were not understood: {e}")
            return 1
    try:
        parent.mkdir(parents=True, exist_ok=True)
        result = export.export_event(event, parent, cfg, fixes, args.summary)
    except (OSError, RuntimeError) as e:
        print(f"Export failed: {e}")
        return 1
    update_meta(event, exported_to=str(result.folder), exported_at=time.time())
    megabytes = result.audio.stat().st_size / 1e6
    print(f"Exported: {result.folder}")
    print(f"  {result.audio.name} ({_clock(result.seconds)}, {megabytes:.1f} MB)")
    with_speakers = f", {result.speakers} speakers" if result.speakers else ""
    print(f"  {result.transcript.name} ({result.sections} sections{with_speakers})")
    if result.summary:
        print(f"  {result.summary.name}")
    for wrong, right, count in result.fixes:
        print(f"Corrected: {wrong} → {right} ({count})" if count else f"Not found, so not corrected: {wrong}")
    return 0


def reveal_target(event: Optional[Path], folder: Path) -> Optional[tuple]:
    """What to show in Finder: the latest event selected in its folder, else the recordings folder."""
    if event is not None and event.is_dir():
        return event, ["open", "-R", str(event)]
    if folder.is_dir():
        return folder, ["open", str(folder)]
    return None


def cmd_reveal(args) -> int:
    import subprocess
    found = reveal_target(get_active(), recordings_dir(load_config(), Path.home()))
    if found is None:
        print("No recordings yet.")
        return 1
    target, cmd = found
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"Could not show {target} in Finder: {r.stderr.strip()}")
        return 1
    print(f"Shown in Finder: {target}")
    return 0


def cmd_captions(args) -> int:
    from seatmate.captions import run_captions
    event = get_active()
    if not event:
        print("No recordings yet. Start a recording first.")
        return 1
    return run_captions(event)


def cmd_open_captions(args) -> int:
    import subprocess
    from seatmate.captions import open_captions_script
    r = subprocess.run(["osascript", "-e", open_captions_script(str(CLI_PATH), os.environ.get("SEATMATE_HOME"))],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(f"Could not open a Terminal window: {r.stderr.strip()}")
        return 1
    print("Live captions opened in a new Terminal window.")
    return 0


def cmd_doctor(args) -> int:
    import platform
    import subprocess
    from seatmate import doctor
    from seatmate.models import own_model_dir
    cfg = load_config()
    if args.download_model:
        rc = doctor.download_model(own_model_dir())
        if rc != 0:
            print("Model download failed.")
            return 1
        cfg = load_config()
    device = default_input_device()
    try:
        memsize = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
    except (ValueError, OSError):
        memsize = 0
    checks = [doctor.check_arch(platform.machine()), doctor.check_brew(), *doctor.check_tools(),
              doctor.check_recorder(), doctor.check_model(cfg, Path.home()), doctor.check_device(device),
              doctor.check_recordings(cfg, Path.home())]
    if memsize:
        checks.append(doctor.check_memory(memsize))
    if args.mic_test and device:
        checks.append(doctor.mic_level_check(device))
    if args.install_link:
        prefix = subprocess.run(["brew", "--prefix"], capture_output=True, text=True).stdout.strip()
        try:
            link = doctor.install_link(CLI_PATH, Path(prefix) / "bin")
            checks.append(doctor.Check("link", True, False, f"seatmate command installed: {link}", ""))
        except (FileExistsError, OSError) as e:
            checks.append(doctor.Check("link", False, False, f"Could not install the seatmate command: {e}", ""))
    for c in checks:
        print(f"{'✓' if c.ok else '✗'} {c.message}")
        if not c.ok and c.fix:
            print(f"  → {c.fix}")
    failed = sum(1 for c in checks if c.required and not c.ok)
    if failed:
        print(f"Not ready yet: {failed} to fix. seatmate setup does what it can of this in one go.")
        return 1
    print("Ready to record.")
    return 0


def cmd_setup(args) -> int:
    import platform
    from seatmate import doctor, firstrun
    arch = doctor.check_arch(platform.machine())
    if not arch.ok:
        print(arch.message)
        return 1
    cfg, home = load_config(), Path.home()
    steps = firstrun.plan(cfg, home, mic_test=not args.no_mic_test)
    no_brew = firstrun.needs_homebrew()
    needed = any(step.needed for step in steps)
    # This Mac can record, but the setup never ran to its end here: the microphone has not been tried,
    # so macOS would ask for access in the first seconds of a real recording.
    unfinished = not needed and not args.no_mic_test and not firstrun.mic_checked()
    go = args.yes and not no_brew
    if not go:
        if not needed and not unfinished:
            print("Seatmate is ready to record.")
            _show_recordings_folder(cfg, home)
            return 0
        if needed:
            print("Seatmate is not set up on this Mac yet.")
            if no_brew:
                print("First install Homebrew yourself, in a terminal (it asks for your password):")
                print(f"  {doctor.BREW_INSTALL}")
            print("After that, setting it up will:" if no_brew else "Setting it up will:")
        else:
            print("Seatmate is ready to record.")
            print("The first setup has not been finished on this Mac. Finishing it will:")
        for i, step in enumerate(steps, 1):
            print(f"  {i}. {step.text}")
        if needed:
            print(f"It usually takes {firstrun.DURATION}. Everything stays on this Mac.")
        if no_brew:
            print("When Homebrew is installed, run seatmate setup again.")
        elif sys.stdin.isatty() and sys.stdout.isatty():
            try:
                go = input("Go ahead? [y/N] ").strip().lower() in ("y", "yes")
            except (EOFError, KeyboardInterrupt):
                print()
        if not go:
            if not no_brew:
                print("To go ahead: seatmate setup --yes")
            _show_recordings_folder(cfg, home)
            return NOT_SET_UP if needed else 0
    if not steps:
        print(firstrun.READY)
        return 0
    return firstrun.run(steps)


def cmd_transcribe(args) -> int:
    from seatmate.transcriber import run
    run(Path(args.event), load_config())
    return 0


# ---------- parser ----------

def _minutes(value: str) -> float:
    minutes = float(value)
    if not minutes > 0:
        raise argparse.ArgumentTypeError("must be more than 0")
    return minutes


def _speaker_count(value: str) -> int:
    count = int(value)
    if not 1 <= count <= 20:
        raise argparse.ArgumentTypeError("must be between 1 and 20")
    return count


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="seatmate", description="Record a meeting, lecture or talk, show live captions and write a transcript to discuss with Claude",
                                     epilog="First time? Run: seatmate setup")
    parser.add_argument("--version", action="version", version=f"seatmate {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p = sub.add_parser("start", help="start recording")
    p.add_argument("name", help="event name")
    p.add_argument("--lang", choices=LANG_MODES, help="language: auto (detect), en or zh")
    p.add_argument("--here", action="store_true", help="save in the current folder instead of the recordings folder")
    p.add_argument("--accept-location", action="store_true", help="record even inside a cloud-synced or git folder")
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("folder", help="show or choose where recordings are saved")
    p.add_argument("path", nargs="?", help="the folder to save new recordings in")
    p.add_argument("--default", action="store_true", help=f"use the {RECORDINGS_FOLDER} folder in your home folder")
    p.add_argument("--accept-location", action="store_true", help="choose a cloud-synced or git folder anyway")
    p.set_defaults(func=cmd_folder)

    sub.add_parser("pause", help="pause recording").set_defaults(func=cmd_pause)

    p = sub.add_parser("resume", help="resume recording (continues the latest event)")
    p.add_argument("--lang", choices=LANG_MODES)
    p.set_defaults(func=cmd_resume)

    p = sub.add_parser("stop", help="stop recording")
    p.add_argument("--wait", type=float, default=90, help="seconds to wait for transcription to finish (default 90)")
    p.set_defaults(func=cmd_stop)

    p = sub.add_parser("status", help="show the current state")
    p.add_argument("--hook", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("lang", help="switch the language mode")
    p.add_argument("mode", choices=LANG_MODES)
    p.set_defaults(func=cmd_lang)

    p = sub.add_parser("setup", help="get this Mac ready for its first recording (run this first)")
    p.add_argument("--yes", action="store_true", help="do it without asking: install what is missing and download the models")
    p.add_argument("--no-mic-test", action="store_true", help="skip the 3-second microphone test")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("doctor", help="check each part of your setup")
    p.add_argument("--mic-test", action="store_true", help="record 3 seconds to test the microphone")
    p.add_argument("--download-model", action="store_true", help="download the speech model (about 1.5 GB)")
    p.add_argument("--install-link", action="store_true", help="install the seatmate command in Homebrew's bin")
    p.set_defaults(func=cmd_doctor)

    sub.add_parser("captions", help="show live captions in this terminal").set_defaults(func=cmd_captions)
    sub.add_parser("open-captions", help="open a new Terminal window with live captions").set_defaults(func=cmd_open_captions)

    p = sub.add_parser("transcript", help="print the latest recording's transcript")
    p.add_argument("--minutes", type=_minutes, help="only the last N minutes, counted back from the latest segment")
    p.add_argument("--plain", action="store_true", help="without the speakers, even when they are labelled")
    p.set_defaults(func=cmd_transcript)

    p = sub.add_parser("speakers", help="tell the speakers apart and put them on the transcript")
    p.add_argument("--name", action="append", metavar="LETTER=NAME",
                   help="name a speaker, for example --name A=Ann (repeat for more; A= takes a name off)")
    p.add_argument("--count", type=_speaker_count, help="how many people speak, when you know")
    p.add_argument("--download-model", action="store_true", help="download the speaker model first (about 11 MB)")
    p.add_argument("--retime", action="store_true",
                   help="transcribe again the segments that have no phrase times (recordings from before 0.6.0)")
    p.add_argument("--remove", action="store_true", help="take the speaker labels off again")
    p.set_defaults(func=cmd_speakers)

    p = sub.add_parser("live", help="print the latest recording's live caption sentences")
    p.add_argument("--minutes", type=_minutes, help="only the last N minutes, counted back from the latest sentence")
    p.set_defaults(func=cmd_live)

    p = sub.add_parser("summary", help="print the latest recording's summary, or save one")
    p.add_argument("--write", action="store_true", help="save the text on standard input as summary.md")
    p.set_defaults(func=cmd_summary)

    sub.add_parser("reveal", help="show the latest recording in Finder").set_defaults(func=cmd_reveal)

    p = sub.add_parser("export", help="save the latest recording as one audio file and a tidy transcript")
    p.add_argument("--to", metavar="PATH", help="export into this folder instead of the export folder")
    p.add_argument("--fixes", action="store_true",
                   help="correct misheard terms: read `wrong => right` lines from standard input")
    p.add_argument("--summary", action="store_true", help="also copy summary.md")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("export-folder", help="show or choose where recordings are exported to")
    p.add_argument("path", nargs="?", help="the folder; {year} in it stands for the year of each event")
    p.set_defaults(func=cmd_export_folder)

    p = sub.add_parser("_transcribe")
    p.add_argument("event")
    p.set_defaults(func=cmd_transcribe)
    return parser


def use_homebrew() -> None:
    """Let this process and the ones it starts find Homebrew's tools.

    On Apple silicon Homebrew lives in /opt/homebrew. A session that was open while Homebrew was being
    installed, and an app that does not read the shell's settings, do not have it on PATH: the tools
    would be reported missing right after the user installed them.
    """
    folder = os.environ.get("SEATMATE_BREW_BIN") or "/opt/homebrew/bin"
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    if folder not in parts and os.path.isdir(folder):
        os.environ["PATH"] = os.pathsep.join(parts + [folder])


def main(argv: Optional[list] = None) -> int:
    use_homebrew()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args)

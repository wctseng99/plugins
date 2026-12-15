"""Command-line entry point: `meeting-notes <subcommand>`."""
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

from meeting_notes import __version__
from meeting_notes.event import (append_text, create_event, divider, read_meta, state_dir,
                          sync_warnings, update_meta)
from meeting_notes.lang import LANG_LABELS, LANG_MODES
from meeting_notes.models import resolve_model
from meeting_notes.notify import notify
from meeting_notes.paths import get_active, load_config, set_active
from meeting_notes.proc import is_alive, read_pid, spawn_detached, stop_pid
from meeting_notes.recorder import default_input_device, input_args_from_env, recording_cmd

CLI_PATH = Path(__file__).resolve().parent.parent / "bin" / "meeting-notes"
STATUS_LABELS = {"recording": "錄音中", "paused": "已暫停", "stopped": "已結束", "failed": "開始失敗"}
STOP_LABELS = {"silence": "已自動停止（連續無聲）", "max": "已自動停止（錄滿時數）",
               "crashed": "錄音意外中斷（錄音程式結束了）"}
NO_AUDIO_SECONDS = 5.0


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
        print(f"錄音無法開始：{e}")
        return None
    pid = spawn_detached(cmd, sd / "recorder.log", sd / "recorder.pid")
    time.sleep(1.5)
    if not is_alive(pid):
        update_meta(event, status="failed")
        print("錄音無法開始：")
        for line in _tail(sd / "recorder.log", 5):
            print(f"  {line}")
        print("請確認麥克風權限：系統設定 → 隱私權與安全性 → 麥克風。")
        return None
    deadline = time.monotonic() + NO_AUDIO_SECONDS
    while not any((event / "audio").glob("seg_*.wav")) and is_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.25)
    if not any((event / "audio").glob("seg_*.wav")):
        stop_pid(sd / "recorder.pid")
        update_meta(event, status="failed")
        print("錄音無法開始：錄音程式在跑，但沒有收到任何聲音資料。")
        for line in _tail(sd / "recorder.log", 5):
            print(f"  {line}")
        print("請確認麥克風權限：系統設定 → 隱私權與安全性 → 麥克風。")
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
        print(f"已經有一場在錄音：{latest}。請先結束或暫停。")
        return 1
    whisper = os.environ.get("MEETING_NOTES_WHISPER") or "whisperkit-cli"
    missing = [name for name in ("ffmpeg", whisper) if shutil.which(name) is None]
    if missing:
        print(f"缺少 {'、'.join(missing)}，請先執行 meeting-notes doctor。")
        return 1
    model, tokenizer = resolve_model(cfg, Path.home())
    if model is None:
        print("找不到語音模型，請先執行 meeting-notes doctor。")
        return 1
    device = "測試輸入" if input_args_from_env() is not None else default_input_device()
    if device is None:
        print("找不到系統預設輸入裝置。")
        return 1
    cwd = Path.cwd()
    warnings = sync_warnings(cwd, Path.home())
    if warnings and not args.accept_location:
        for w in warnings:
            print(w)
        print("確定要在這裡錄音，請加上 --accept-location。")
        return 3
    lang = args.lang or cfg["default_lang"]
    event = create_event(cwd, args.name, date.today())
    update_meta(event, name=args.name, lang=lang, status="recording", stop_reason=None,
                run_started_at=time.time(), device=device, model_path=str(model),
                tokenizer_path=str(tokenizer))
    set_active(event)
    if _start_recorder(event, cfg) is None:
        return 1
    _start_transcriber(event)
    notify("meeting-notes 開始錄音", f"{args.name}｜結束：對 Claude 說「結束錄音」或執行 meeting-notes stop")
    print(f"開始錄音：{args.name}")
    print(f"資料夾：{event}")
    print(f"輸入裝置：{device}")
    print(f"語言：{LANG_LABELS[lang]}")
    print("錄音期間，選單列會亮橘色麥克風圖示。")
    print("結束：對 Claude 說「結束錄音」，或在終端機執行 meeting-notes stop。")
    return 0


def cmd_pause(args) -> int:
    event = get_active()
    if not event or not _alive(event, "recorder"):
        print("目前沒有在錄音。")
        return 1
    update_meta(event, status="paused")  # before stopping, so the transcriber does not report a crash
    _stop_capture(event)
    total, done = _segment_counts(event)
    print(f"已暫停錄音：{event}")
    print(f"還有 {total - done} 段在轉錄中。")
    return 0


def cmd_resume(args) -> int:
    event = get_active()
    if not event:
        print("還沒有任何錄音紀錄。")
        return 1
    if _alive(event, "recorder"):
        print(f"已經在錄音了：{event}")
        return 1
    if args.lang:
        update_meta(event, lang=args.lang)
    append_text(event, divider(f"{datetime.now():%H:%M} 繼續錄音"))
    update_meta(event, stop_reason=None, run_started_at=time.time())
    if _start_recorder(event, load_config()) is None:
        return 1
    # Only now: a transcriber still draining the previous run must not see "recording" with no recorder.
    update_meta(event, status="recording")
    _start_transcriber(event)
    meta = read_meta(event)
    print(f"繼續錄音：{event}")
    print(f"語言：{LANG_LABELS[meta.get('lang', 'auto')]}")
    return 0


def cmd_stop(args) -> int:
    event = get_active()
    if not event:
        print("還沒有任何錄音紀錄。")
        return 1
    meta = read_meta(event)
    if _alive(event, "recorder"):
        update_meta(event, status="stopped", stop_reason=None)  # before stopping: not a crash
        _stop_capture(event)
    elif meta.get("status") in ("recording", "paused"):
        update_meta(event, status="stopped")
    total, done = _segment_counts(event)
    if done < total and not _alive(event, "transcriber"):
        print(f"轉錄程式沒有在跑，重新開始轉錄剩下的 {total - done} 段。")
        _start_transcriber(event)
    deadline = time.monotonic() + args.wait
    while _alive(event, "transcriber") and time.monotonic() < deadline:
        time.sleep(0.3)
    total, done = _segment_counts(event)
    if _alive(event, "transcriber") or done < total:
        print(f"已結束錄音。還有 {total - done} 段在轉錄中，完成後會自動寫入 transcript.md。")
    else:
        print(f"逐字稿已完成：{event / 'transcript.md'}")
    return 0


def cmd_status(args) -> int:
    if args.hook:
        try:
            from meeting_notes.hook import hook_message
            message = hook_message(get_active(), time.time())
        except Exception:  # a session-start hook must never fail or print a traceback
            message = None
        if message:
            print(message)
        return 0
    event = get_active()
    if not event:
        print("還沒有任何錄音紀錄。")
        return 0
    meta = read_meta(event)
    recording = _alive(event, "recorder")
    status = meta.get("status", "")
    if recording:
        label = "錄音中"
    elif status == "recording":
        label = "錄音已中斷（錄音程式意外結束）"
    elif status == "stopped" and meta.get("stop_reason") in STOP_LABELS:
        label = STOP_LABELS[meta["stop_reason"]]
    else:
        label = STATUS_LABELS.get(status, status or "未知")
    total, done = _segment_counts(event)
    print(f"資料夾：{event}")
    print(f"狀態：{label}")
    if recording and meta.get("run_started_at"):
        print(f"這次已錄：{_clock(time.time() - meta['run_started_at'])}")
    print(f"段落：已轉錄 {done} / 共 {total}")
    print(f"語言：{LANG_LABELS.get(meta.get('lang', 'auto'), meta.get('lang'))}")
    print(f"輸入裝置：{meta.get('device', '未知')}")
    print(f"字幕：{'開著' if _alive(event, 'captions') else '沒開'}")
    if _alive(event, "transcriber"):
        print("轉錄：進行中")
    elif done < total:
        print(f"轉錄：沒有在跑（還有 {total - done} 段沒轉錄；執行 meeting-notes stop 會重新開始轉錄）")
    else:
        print("轉錄：已完成")
    errors = _tail(state_dir(event) / "errors.log", 3)
    if errors:
        print("最近的錯誤：")
        for line in errors:
            print(f"  {line}")
    return 0


def cmd_lang(args) -> int:
    event = get_active()
    if not event:
        print("還沒有任何錄音紀錄。")
        return 1
    update_meta(event, lang=args.mode)
    print(f"之後的段落改用{LANG_LABELS[args.mode]}；字幕要重開才會套用。")
    return 0


def cmd_captions(args) -> int:
    from meeting_notes.captions import run_captions
    event = get_active()
    if not event:
        print("還沒有任何錄音紀錄。請先開始錄音。")
        return 1
    return run_captions(event)


def cmd_open_captions(args) -> int:
    import subprocess
    from meeting_notes.captions import open_captions_script
    r = subprocess.run(["osascript", "-e", open_captions_script(str(CLI_PATH))],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(f"無法打開 Terminal 視窗：{r.stderr.strip()}")
        return 1
    print("已在新的 Terminal 視窗打開即時字幕。")
    return 0


def cmd_doctor(args) -> int:
    import platform
    import subprocess
    from meeting_notes import doctor
    from meeting_notes.models import own_model_dir
    cfg = load_config()
    if args.download_model:
        rc = doctor.download_model(own_model_dir())
        if rc != 0:
            print("模型下載失敗。")
            return 1
        cfg = load_config()
    device = default_input_device()
    try:
        memsize = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
    except ValueError:
        memsize = 0
    checks = [doctor.check_arch(platform.machine()), doctor.check_brew(), *doctor.check_tools(),
              doctor.check_recorder(), doctor.check_model(cfg, Path.home()), doctor.check_device(device)]
    if memsize:
        checks.append(doctor.check_memory(memsize))
    if args.mic_test and device:
        checks.append(doctor.mic_level_check(device))
    if args.install_link:
        prefix = subprocess.run(["brew", "--prefix"], capture_output=True, text=True).stdout.strip()
        try:
            link = doctor.install_link(CLI_PATH, Path(prefix) / "bin")
            checks.append(doctor.Check("link", True, False, f"已建立 meeting-notes 指令：{link}", ""))
        except (FileExistsError, OSError) as e:
            checks.append(doctor.Check("link", False, False, f"無法建立 meeting-notes 指令：{e}", ""))
    for c in checks:
        print(f"{'✓' if c.ok else '✗'} {c.message}")
        if not c.ok and c.fix:
            print(f"  → {c.fix}")
    return 1 if any(c.required and not c.ok for c in checks) else 0


def cmd_transcribe(args) -> int:
    from meeting_notes.transcriber import run
    run(Path(args.event), load_config())
    return 0


# ---------- parser ----------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="meeting-notes", description="研討會錄音、即時字幕與逐字稿")
    parser.add_argument("--version", action="version", version=f"meeting-notes {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<指令>")

    p = sub.add_parser("start", help="開始錄音")
    p.add_argument("name", help="活動名稱")
    p.add_argument("--lang", choices=LANG_MODES, help="語言：auto（自動）、en、zh")
    p.add_argument("--accept-location", action="store_true", help="確認要在雲端同步或 git 資料夾裡錄音")
    p.set_defaults(func=cmd_start)

    sub.add_parser("pause", help="暫停錄音").set_defaults(func=cmd_pause)

    p = sub.add_parser("resume", help="繼續錄音（接在最近一場）")
    p.add_argument("--lang", choices=LANG_MODES)
    p.set_defaults(func=cmd_resume)

    p = sub.add_parser("stop", help="結束錄音")
    p.add_argument("--wait", type=float, default=90, help="最多等轉錄完成幾秒（預設 90）")
    p.set_defaults(func=cmd_stop)

    p = sub.add_parser("status", help="目前狀態")
    p.add_argument("--hook", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("lang", help="切換語言模式")
    p.add_argument("mode", choices=LANG_MODES)
    p.set_defaults(func=cmd_lang)

    p = sub.add_parser("doctor", help="檢查環境（第一次使用請先執行）")
    p.add_argument("--mic-test", action="store_true", help="錄 3 秒測試麥克風")
    p.add_argument("--download-model", action="store_true", help="下載語音模型（約 1.5 GB）")
    p.add_argument("--install-link", action="store_true", help="在 Homebrew 的 bin 建立 meeting-notes 指令")
    p.set_defaults(func=cmd_doctor)

    sub.add_parser("captions", help="在目前的終端機顯示即時字幕").set_defaults(func=cmd_captions)
    sub.add_parser("open-captions", help="開一個新的 Terminal 視窗顯示即時字幕").set_defaults(func=cmd_open_captions)

    p = sub.add_parser("_transcribe")
    p.add_argument("event")
    p.set_defaults(func=cmd_transcribe)
    return parser


def main(argv: Optional[list] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args)

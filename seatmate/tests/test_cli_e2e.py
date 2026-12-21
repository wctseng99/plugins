from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from seatmate.event import read_meta
from seatmate.paths import get_active, save_config
from seatmate.proc import is_alive, read_pid
from tests.helpers import FIXTURES, CLI_BIN, temp_home

BLOCK = re.compile(r"^## (\d\d:\d\d:\d\d)$", re.M)
TONE = "-re -f lavfi -i sine=frequency=440:sample_rate=48000"


class CliEndToEndTest(unittest.TestCase):
    def setUp(self):
        self._home = temp_home()
        self.home = self._home.__enter__()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.cwd = self.tmp / "研討 資料夾"
        self.cwd.mkdir()
        self.user_home = self.tmp / "home"  # so the default recordings folder is never the real ~/Seatmate
        self.user_home.mkdir()
        save_config({"segment_seconds": 2, "poll_seconds": 0.3,
                     "model_path": str(self.tmp), "tokenizer_path": str(self.tmp)})
        self.env = dict(os.environ, SEATMATE_FFMPEG_INPUT=TONE, SEATMATE_WHISPER=str(FIXTURES / "fake_whisper.py"),
                        SEATMATE_NO_NOTIFY="1", HOME=str(self.user_home))

    def tearDown(self):
        self.cli("stop", "--wait", "30")
        self._tmp.cleanup()
        self._home.__exit__(None, None, None)

    def cli(self, *args, cwd=None, env=None, stdin=None):
        return subprocess.run([CLI_BIN, *args], cwd=cwd or self.cwd, env=env or self.env, input=stdin,
                              capture_output=True, text=True, timeout=120)

    def event(self):
        return get_active()

    def pid(self, name):
        return read_pid(self.event() / ".state" / f"{name}.pid")

    def blocks(self):
        return BLOCK.findall((self.event() / "transcript.md").read_text(encoding="utf-8"))

    def segments(self):
        return sorted((self.event() / "audio").glob("seg_*.wav"))

    def test_start_stop_roundtrip(self):
        r = self.cli("start", "測試")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(str(self.event()), r.stdout)
        self.assertIn("First recording: live captions appear after about 30 seconds", r.stdout)
        self.assertIn('"what are they saying?"', r.stdout)
        self.assertEqual(self.event().parent, self.user_home / "Seatmate")
        self.assertEqual(list(self.cwd.iterdir()), [])
        pids = [self.pid(n) for n in ("recorder", "transcriber", "caffeinate")]
        time.sleep(5)
        r = self.cli("stop", "--wait", "30")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Transcript finished", r.stdout)
        blocks = self.blocks()
        self.assertGreaterEqual(len(self.segments()), 2)
        self.assertEqual(len(blocks), len(self.segments()))
        self.assertEqual(len(blocks), len(set(blocks)))
        self.assertIn("Status: stopped", self.cli("status").stdout)
        for pid in pids:
            self.assertFalse(is_alive(pid), pid)
        again = self.cli("start", "第二場")  # only the very first recording gets the introduction
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertNotIn("First recording", again.stdout)

    def test_export_after_stop(self):
        shared = self.tmp / "shared"
        shared.mkdir()
        self.assertEqual(self.cli("start", "週會").returncode, 0)
        time.sleep(5)
        r = self.cli("export", "--to", str(shared))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Recording is still running", r.stdout)
        self.assertEqual(self.cli("stop", "--wait", "30").returncode, 0)
        r = self.cli("export", "--to", str(shared), "--fixes", stdin="FAKE => REAL\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        folder = shared / self.event().name
        self.assertIn(f"Exported: {folder}", r.stdout)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), [f"{folder.name}.m4a", "transcript.txt"])
        text = (folder / "transcript.txt").read_text(encoding="utf-8")
        blocks = self.blocks()
        self.assertEqual(re.findall(r"(?m)^\[\d\d:\d\d:\d\d\] \((\d\d:\d\d:\d\d)\)$", text), blocks)
        self.assertIn(f"Corrected terms: FAKE → REAL ({len(blocks)})", text)
        self.assertNotIn("FAKE lang", text)
        self.assertEqual(text.count("REAL lang=auto"), len(blocks))
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "default=nw=1:nk=1", str(folder / f"{folder.name}.m4a")],
                               capture_output=True, text=True, check=True)
        self.assertGreater(float(probe.stdout), 2 * (len(blocks) - 1))
        self.assertIn("FAKE", (self.event() / "transcript.md").read_text(encoding="utf-8"))

    def test_second_start_refused(self):
        self.assertEqual(self.cli("start", "一").returncode, 0)
        r = self.cli("start", "二")
        self.assertEqual(r.returncode, 1)
        self.assertIn("A recording is already running", r.stdout)

    def test_pause_resume_divider(self):
        self.assertEqual(self.cli("start", "測試").returncode, 0)
        time.sleep(3)
        r = self.cli("pause")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(read_meta(self.event())["status"], "paused")
        r = self.cli("resume")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        time.sleep(3)
        self.assertEqual(self.cli("stop", "--wait", "30").returncode, 0)
        text = (self.event() / "transcript.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"\n\*\(\d\d:\d\d recording resumed\)\*\n")
        self.assertEqual(len(self.blocks()), len(self.segments()))

    def test_start_fails_cleanly(self):
        env = dict(self.env, SEATMATE_FFMPEG_INPUT="-f lavfi -i nosuchfilter")
        r = self.cli("start", "壞掉", env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Recording could not start", r.stdout)
        self.assertEqual(read_meta(self.event())["status"], "failed")
        self.assertFalse((self.event() / ".state" / "transcriber.pid").exists())

    def test_caffeinate_follows_recorder(self):
        self.assertEqual(self.cli("start", "測試").returncode, 0)
        caf, rec = self.pid("caffeinate"), self.pid("recorder")
        self.assertTrue(is_alive(caf))
        args = subprocess.run(["ps", "-o", "args=", "-p", str(caf)], capture_output=True, text=True).stdout
        self.assertIn(str(rec), args)
        self.cli("stop", "--wait", "30")
        time.sleep(0.5)
        self.assertFalse(is_alive(caf))

    def test_here_location_warning(self):
        repo = self.tmp / "repo"
        (repo / ".git").mkdir(parents=True)
        r = self.cli("start", "測試", "--here", cwd=repo)
        self.assertEqual(r.returncode, 3)
        self.assertIn("git", r.stdout)
        self.assertIn("To record here anyway", r.stdout)
        self.assertEqual([p.name for p in repo.iterdir()], [".git"])
        r = self.cli("start", "測試", "--here", "--accept-location", cwd=repo)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.event().parent.resolve(), repo.resolve())
        self.assertFalse((self.user_home / "Seatmate").exists())

    def test_default_folder_is_checked_until_chosen(self):
        (self.user_home / ".git").mkdir()  # a home folder kept in git, as some people keep their dotfiles
        r = self.cli("start", "測試")
        self.assertEqual(r.returncode, 3)
        self.assertIn("git", r.stdout)
        self.assertIn("seatmate folder <path>", r.stdout)
        self.assertFalse((self.user_home / "Seatmate").exists())
        self.assertIsNone(self.event())
        chosen = self.tmp / "錄音 資料夾"
        self.assertEqual(self.cli("folder", str(chosen)).returncode, 0)
        r = self.cli("start", "測試")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.event().parent, chosen)

    def test_start_when_the_folder_cannot_be_created(self):
        blocker = self.tmp / "a-file"
        blocker.write_text("", encoding="utf-8")
        save_config({"recordings_dir": str(blocker / "recordings")})
        r = self.cli("start", "測試")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Could not create a folder", r.stdout)
        self.assertIn("--here", r.stdout)
        self.assertIsNone(self.event())

    def test_lang_switch(self):
        self.assertEqual(self.cli("start", "測試", "--lang", "en").returncode, 0)
        r = self.cli("lang", "zh")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(read_meta(self.event())["lang"], "zh")
        time.sleep(5)
        self.cli("stop", "--wait", "30")
        self.assertIn("lang=zh", (self.event() / "transcript.md").read_text(encoding="utf-8"))

    def test_stop_restarts_dead_transcriber(self):
        self.assertEqual(self.cli("start", "測試").returncode, 0)
        time.sleep(1)
        os.kill(self.pid("transcriber"), 9)
        time.sleep(4)
        self.assertIn("Transcription: not running", self.cli("status").stdout)
        r = self.cli("stop", "--wait", "30")
        self.assertIn("Transcript finished", r.stdout)
        self.assertEqual(len(self.blocks()), len(self.segments()))

    def test_start_requires_tools(self):
        env = dict(self.env, SEATMATE_WHISPER=str(self.tmp / "no-such-whisper"))
        r = self.cli("start", "測試", env=env)
        self.assertEqual(r.returncode, 6)
        self.assertIn("not set up on this Mac yet", r.stdout)
        self.assertIn("no-such-whisper", r.stdout)
        self.assertIn("seatmate setup", r.stdout)

    def test_start_fails_when_no_audio_arrives(self):
        fifo = self.tmp / "silent.fifo"
        os.mkfifo(fifo)
        env = dict(self.env, SEATMATE_FFMPEG_INPUT=f"-f s16le -ar 16000 -ac 1 -i {fifo}")
        r = self.cli("start", "測試", env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no audio is arriving", r.stdout)
        self.assertIn("microphone access", r.stdout)
        self.assertEqual(read_meta(self.event())["status"], "failed")
        self.assertFalse(is_alive(self.pid("recorder")))
        self.assertFalse((self.event() / ".state" / "transcriber.pid").exists())

    def test_status_without_events(self):
        r = self.cli("status")
        self.assertIn("No recordings yet", r.stdout)


if __name__ == "__main__":
    unittest.main()

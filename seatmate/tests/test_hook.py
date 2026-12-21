from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

from seatmate.event import create_event, state_dir, update_meta
from seatmate.hook import hook_message
from seatmate.paths import set_active
from seatmate.proc import spawn_detached, stop_pid
from tests.helpers import CLI_BIN, PLUGIN, temp_home

HOUR = 3600


class HookMessageTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.event = create_event(Path(self._tmp.name), "會議", date(2026, 12, 14))
        self.recorder_pid = state_dir(self.event) / "recorder.pid"

    def tearDown(self):
        stop_pid(self.recorder_pid, signal.SIGTERM, timeout=2)
        self._tmp.cleanup()

    def set_state(self, status, stop_reason=None, ago=0.0):
        update_meta(self.event, status=status, stop_reason=stop_reason, run_started_at=time.time() - ago)
        update_meta(self.event, status_changed_at=time.time() - ago)

    def segment(self, name):
        (self.event / "audio" / name).write_bytes(b"")

    def test_no_event(self):
        self.assertIsNone(hook_message(None, time.time()))

    def test_recording(self):
        self.set_state("recording", ago=75)
        spawn_detached(["sleep", "30"], state_dir(self.event) / "recorder.log", self.recorder_pid)
        msg = hook_message(self.event, time.time())
        self.assertIn("in progress", msg)
        self.assertIn("2026-12-14_會議", msg)
        self.assertIn("00:01:15", msg)

    def test_pending_without_transcriber(self):
        self.set_state("stopped", ago=30 * HOUR)
        self.segment("seg_20261214_104400.wav")
        self.segment("seg_20261214_104600.wav")
        msg = hook_message(self.event, time.time())
        self.assertIn("still has 2 segments not transcribed", msg)
        self.assertIn("seatmate stop", msg)

    def test_paused_recently(self):
        self.set_state("paused", ago=HOUR)
        self.assertIn("paused since", hook_message(self.event, time.time()))

    def test_paused_long_ago_is_quiet(self):
        self.set_state("paused", ago=13 * HOUR)
        self.assertIsNone(hook_message(self.event, time.time()))

    def test_auto_stops_and_crash(self):
        for reason, words in (("silence", "long silence"), ("max", "time limit"), ("crashed", "exited unexpectedly")):
            self.set_state("stopped", stop_reason=reason, ago=HOUR)
            self.assertIn(words, hook_message(self.event, time.time()), reason)

    def test_user_stop_is_quiet(self):
        self.set_state("stopped", ago=HOUR)
        self.assertIsNone(hook_message(self.event, time.time()))

    def test_recording_without_recorder_counts_as_crash(self):
        self.set_state("recording", ago=HOUR)
        self.assertIn("exited unexpectedly", hook_message(self.event, time.time()))

    def test_legacy_meta_without_timestamp_is_quiet(self):
        update_meta(self.event, status="paused")
        meta_file = state_dir(self.event) / "meta.json"
        import json
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        meta.pop("status_changed_at")
        meta_file.write_text(json.dumps(meta), encoding="utf-8")
        self.assertIsNone(hook_message(self.event, time.time()))


class StatusHookCliTest(unittest.TestCase):
    def run_hook(self):
        return subprocess.run([CLI_BIN, "status", "--hook"], capture_output=True, text=True, timeout=10)

    def test_quiet_without_events(self):
        with temp_home():
            r = self.run_hook()
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_paused_event_prints_one_line(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            event = create_event(Path(d), "會議", date(2026, 12, 14))
            update_meta(event, status="paused")
            set_active(event)
            r = self.run_hook()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(r.stdout.strip().splitlines()), 1)
        self.assertIn("paused since", r.stdout)

    def test_corrupt_meta_is_quiet(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            event = create_event(Path(d), "會議", date(2026, 12, 14))
            (state_dir(event) / "meta.json").write_text("{not json", encoding="utf-8")
            set_active(event)
            r = self.run_hook()
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertNotIn("Traceback", r.stderr)


class TerminalCommandTest(unittest.TestCase):
    """The plugin installed twice, as an update leaves it: one folder per version."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.new = self.install("2.0.0")
        self.old = self.install("1.9.0")
        self.brew_bin = self.tmp / "brew" / "bin"
        self.brew_bin.mkdir(parents=True)
        self.link = self.brew_bin / "seatmate"
        self.env = dict(os.environ, PATH=f"{self.brew_bin}:{os.environ['PATH']}")

    def tearDown(self):
        self._tmp.cleanup()

    def install(self, version):
        root = self.tmp / "store" / "seatmate" / version
        for part in ("bin", "seatmate"):
            shutil.copytree(PLUGIN / part, root / part, ignore=shutil.ignore_patterns("__pycache__"))
        return root / "bin" / "seatmate"

    def start_session(self, cli):
        with temp_home() as home:
            env = dict(self.env, SEATMATE_HOME=str(home))
            return subprocess.run([str(cli), "status", "--hook"], env=env, capture_output=True, text=True, timeout=10)

    def test_the_command_follows_the_plugin_to_its_new_version(self):
        os.symlink(self.old, self.link)
        r = self.start_session(self.new)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(os.readlink(self.link), str(self.new))

    def test_a_session_on_the_older_version_does_not_move_it_back(self):
        os.symlink(self.new, self.link)
        r = self.start_session(self.old)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(os.readlink(self.link), str(self.new))

    def test_nothing_is_installed_for_someone_who_has_no_command(self):
        r = self.start_session(self.new)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(list(self.brew_bin.iterdir()), [])


if __name__ == "__main__":
    unittest.main()

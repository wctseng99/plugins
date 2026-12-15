from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from meeting_notes.recorder import (build_recorder, parse_default_input, recorder_cmd,
                             recording_cmd, swift_recorder_cmd)
from tests.helpers import FIXTURES

HAS_SWIFTC = shutil.which("swiftc") is not None


class DefaultInputTest(unittest.TestCase):
    def setUp(self):
        self.text = (FIXTURES / "system_profiler_audio.txt").read_text(encoding="utf-8")

    def test_parse_default_input(self):
        self.assertEqual(parse_default_input(self.text), "MacBook Pro的麥克風")

    def test_parse_no_default(self):
        text = self.text.replace("          Default Input Device: Yes\n", "")
        self.assertIsNone(parse_default_input(text))


class FfmpegRecorderCmdTest(unittest.TestCase):
    """ffmpeg is only used with a test input (lavfi); its avfoundation capture drops ~11% of audio."""

    def test_recorder_cmd(self):
        self.assertEqual(recorder_cmd(Path("/x y/audio"), 120, ["-f", "lavfi", "-i", "sine=frequency=440"]), [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "lavfi", "-i", "sine=frequency=440",
            "-ac", "1", "-ar", "16000", "-f", "segment", "-segment_time", "120",
            "-reset_timestamps", "1", "-strftime", "1", "/x y/audio/seg_%Y%m%d_%H%M%S.wav"])

    def test_recorder_makes_segments(self):
        with tempfile.TemporaryDirectory() as d:
            cmd = recorder_cmd(Path(d), 2, ["-re", "-f", "lavfi", "-i", "sine=frequency=440"])
            p = subprocess.Popen(cmd)
            time.sleep(5.5)
            p.send_signal(signal.SIGINT)
            rc = p.wait(timeout=10)
            names = sorted(os.listdir(d))
            self.assertIn(rc, (0, 255))
            self.assertGreaterEqual(len(names), 2)
            for n in names:
                self.assertRegex(n, r"^seg_\d{8}_\d{6}\.wav$")


class SwiftRecorderTest(unittest.TestCase):
    def test_swift_recorder_cmd(self):
        self.assertEqual(swift_recorder_cmd(Path("/b/meeting-notes-rec"), Path("/x y/audio"), 120),
                         ["/b/meeting-notes-rec", "/x y/audio", "120"])

    def test_recording_cmd_uses_swift_recorder(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MEETING_NOTES_FFMPEG_INPUT", None)
            with mock.patch("meeting_notes.recorder.build_recorder", return_value=Path("/b/meeting-notes-rec-x")):
                self.assertEqual(recording_cmd(Path("/a"), 120), ["/b/meeting-notes-rec-x", "/a", "120"])

    def test_recording_cmd_uses_ffmpeg_for_test_input(self):
        with mock.patch.dict(os.environ, {"MEETING_NOTES_FFMPEG_INPUT": "-f lavfi -i sine=frequency=440"}):
            cmd = recording_cmd(Path("/a"), 2)
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertIn("lavfi", cmd)

    @unittest.skipUnless(HAS_SWIFTC, "swiftc not available")
    def test_build_recorder_once(self):
        with tempfile.TemporaryDirectory() as d:
            exe = build_recorder(Path(d))
            self.assertTrue(exe.name.startswith("meeting-notes-rec-"))
            self.assertTrue(os.access(exe, os.X_OK))
            mtime = exe.stat().st_mtime
            self.assertEqual(build_recorder(Path(d)), exe)
            self.assertEqual(exe.stat().st_mtime, mtime)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)
            self.assertIn("用法", r.stderr)


if __name__ == "__main__":
    unittest.main()

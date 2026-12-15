from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from meeting_notes.proc import is_alive, read_pid, spawn_detached, stop_pid, write_pid_file


class ProcTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.log = self.tmp / "x.log"
        self.pidf = self.tmp / "x.pid"

    def tearDown(self):
        stop_pid(self.pidf, signal.SIGKILL, timeout=2)
        self._tmp.cleanup()

    def test_spawn_and_stop(self):
        pid = spawn_detached(["sleep", "30"], self.log, self.pidf)
        self.assertTrue(is_alive(pid))
        self.assertEqual(self.pidf.read_text().splitlines()[0], str(pid))
        self.assertEqual(read_pid(self.pidf), pid)
        self.assertTrue(stop_pid(self.pidf, signal.SIGTERM))
        self.assertFalse(is_alive(pid))
        self.assertFalse(self.pidf.exists())

    def test_new_session(self):
        pid = spawn_detached(["sleep", "30"], self.log, self.pidf)
        self.assertNotEqual(os.getpgid(pid), os.getpgid(0))

    def test_output_goes_to_log(self):
        spawn_detached(["sh", "-c", "echo out; echo err >&2"], self.log, self.pidf)
        time.sleep(0.5)
        text = self.log.read_text()
        self.assertIn("out", text)
        self.assertIn("err", text)

    def test_exited_child_not_alive(self):
        pid = spawn_detached(["true"], self.log, self.pidf)
        time.sleep(0.3)
        self.assertFalse(is_alive(pid))

    def test_stale_pid_not_trusted(self):
        foreign = subprocess.Popen(["sleep", "30"])
        try:
            self.pidf.write_text(f"{foreign.pid}\nMon Jan  1 00:00:00 2001\n")
            self.assertIsNone(read_pid(self.pidf))
            self.assertFalse(stop_pid(self.pidf))
            self.assertIsNone(foreign.poll())
        finally:
            foreign.kill()
            foreign.wait()

    def test_write_pid_file_roundtrip(self):
        own = self.tmp / "own.pid"  # not self.pidf: tearDown SIGKILLs whatever that names
        write_pid_file(own, os.getpid())
        self.assertEqual(read_pid(own), os.getpid())

    def test_none_and_missing(self):
        self.assertFalse(is_alive(None))
        self.assertIsNone(read_pid(self.tmp / "nope.pid"))
        self.assertFalse(stop_pid(self.tmp / "nope.pid"))


if __name__ == "__main__":
    unittest.main()

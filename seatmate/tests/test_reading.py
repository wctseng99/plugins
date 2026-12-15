from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from seatmate.cli import reveal_target
from seatmate.event import append_text, block, create_event, divider
from seatmate.paths import set_active
from seatmate.reading import live_tail, transcript_tail
from tests.helpers import CLI_BIN, temp_home

HEADER = "# 週會 transcript (automatic, 2026-12-15)\n"


def transcript(*blocks):
    return HEADER + "".join(blocks)


class TranscriptTailTest(unittest.TestCase):
    def test_keeps_the_header_and_the_last_minutes(self):
        text = transcript(block("15:25:54", "first"), block("15:27:54", "second"),
                          block("15:29:54", "third"), block("15:31:54", "fourth"))
        self.assertEqual(transcript_tail(text, 3), transcript(block("15:29:54", "third"), block("15:31:54", "fourth")))
        self.assertEqual(transcript_tail(text, 1), transcript(block("15:31:54", "fourth")))
        self.assertEqual(transcript_tail(text, 60), text)

    def test_no_segments_yet(self):
        self.assertEqual(transcript_tail(HEADER, 5), HEADER)

    def test_resumed_the_next_day(self):
        text = transcript(block("09:00:00", "yesterday morning"), block("23:58:00", "last night"),
                          divider("09:00 recording resumed"), block("09:00:10", "today"), block("09:02:10", "now"))
        tail = transcript_tail(text, 10)
        self.assertEqual(tail, transcript(block("09:00:10", "today"), block("09:02:10", "now")))

    def test_across_midnight(self):
        text = transcript(block("23:50:00", "a"), block("23:58:00", "b"), block("00:00:00", "c"), block("00:02:00", "d"))
        self.assertEqual(transcript_tail(text, 5), transcript(block("23:58:00", "b"), block("00:00:00", "c"),
                                                              block("00:02:00", "d")))

    def test_a_divider_stays_with_the_segments_around_it(self):
        text = transcript(block("10:00:00", "a"), block("10:02:00", "b"), divider("10:05 recording resumed"),
                          block("10:05:00", "c"))
        self.assertIn("recording resumed", transcript_tail(text, 4))
        self.assertNotIn("\na\n", transcript_tail(text, 4))


class LiveTailTest(unittest.TestCase):
    TEXT = "[15:26:15] one\n[15:27:40] two\n[15:29:01] three\n[15:30:58] four\n"

    def test_last_minutes(self):
        self.assertEqual(live_tail(self.TEXT, 2), "[15:29:01] three\n[15:30:58] four\n")
        self.assertEqual(live_tail(self.TEXT, 30), self.TEXT)

    def test_empty_and_unstamped(self):
        self.assertEqual(live_tail("", 5), "")
        self.assertEqual(live_tail("no time here\n", 5), "no time here\n")

    def test_a_line_without_a_time_stays_with_its_neighbours(self):
        text = "[10:00:00] old\n[10:09:00] new\ncontinued\n[10:10:00] newest\n"
        self.assertEqual(live_tail(text, 2), "[10:09:00] new\ncontinued\n[10:10:00] newest\n")


class ReadingCommandsTest(unittest.TestCase):
    def setUp(self):
        self._home = temp_home()
        self._home.__enter__()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.env = dict(os.environ, HOME=str(self.tmp / "home"))
        self.elsewhere = self.tmp / "elsewhere"  # the commands must not depend on the current folder
        self.elsewhere.mkdir()

    def tearDown(self):
        self._tmp.cleanup()
        self._home.__exit__(None, None, None)

    def cli(self, *args, stdin=None):
        return subprocess.run([CLI_BIN, *args], cwd=self.elsewhere, env=self.env, input=stdin,
                              capture_output=True, timeout=30)

    def make_event(self):
        event = create_event(self.tmp / "錄音 資料夾", "週會", date(2026, 12, 15))
        for clock, text in (("15:25:54", "先講預算。"), ("15:27:54", "再講 forecasting 的方法。"), ("15:29:54", "最後是問答。")):
            append_text(event, block(clock, text))
        (event / "live.md").write_text("[15:26:15] 先講預算\n[15:30:40] 最後是問答\n", encoding="utf-8")
        set_active(event)
        return event

    def test_nothing_recorded_yet(self):
        for command in (("transcript",), ("live",), ("summary",), ("summary", "--write"), ("reveal",)):
            r = self.cli(*command, stdin=b"text")
            self.assertEqual(r.returncode, 1, command)
            self.assertIn(b"No recordings yet", r.stdout)

    def test_transcript(self):
        event = self.make_event()
        whole = (event / "transcript.md").read_text(encoding="utf-8")
        r = self.cli("transcript")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.decode("utf-8"), whole)
        r = self.cli("transcript", "--minutes", "2")
        tail = r.stdout.decode("utf-8")
        self.assertTrue(tail.startswith("# 週會 transcript"))
        self.assertNotIn("先講預算", tail)
        self.assertIn("forecasting", tail)
        self.assertIn("最後是問答", tail)

    def test_live(self):
        self.make_event()
        self.assertEqual(self.cli("live").stdout.decode("utf-8"), "[15:26:15] 先講預算\n[15:30:40] 最後是問答\n")
        self.assertEqual(self.cli("live", "--minutes", "3").stdout.decode("utf-8"), "[15:30:40] 最後是問答\n")

    def test_minutes_must_be_positive(self):
        self.make_event()
        for value in ("0", "-5", "soon"):
            self.assertEqual(self.cli("transcript", "--minutes", value).returncode, 2, value)

    def test_summary_roundtrip(self):
        event = self.make_event()
        r = self.cli("summary")
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"No summary yet", r.stdout)
        text = "# 週會：摘要\n\n- 預算：`$1,200`，\"quoted\" & 'single'\n- 問答"
        r = self.cli("summary", "--write", stdin=text.encode("utf-8"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"Summary saved: {event / 'summary.md'}", r.stdout.decode("utf-8"))
        self.assertEqual((event / "summary.md").read_text(encoding="utf-8"), text + "\n")
        self.assertEqual(self.cli("summary").stdout.decode("utf-8"), text + "\n")
        self.assertEqual(list(self.elsewhere.iterdir()), [])
        self.assertEqual(sorted(p.name for p in event.iterdir()),
                         [".state", "audio", "live.md", "summary.md", "transcript.md"])

    def test_summary_write_needs_text(self):
        event = self.make_event()
        r = self.cli("summary", "--write", stdin=b"  \n")
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"Nothing to save", r.stdout)
        self.assertFalse((event / "summary.md").exists())

    def test_event_folder_gone(self):
        event = self.make_event()
        gone = event.with_name("moved")
        event.rename(gone)
        self.assertEqual(self.cli("transcript").returncode, 1)
        self.assertEqual(self.cli("summary", "--write", stdin=b"text").returncode, 1)
        self.assertFalse(event.exists())


class RevealTargetTest(unittest.TestCase):
    def test_latest_event_then_folder_then_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "Seatmate"
            self.assertIsNone(reveal_target(None, folder))
            folder.mkdir()
            self.assertEqual(reveal_target(None, folder), (folder, ["open", str(folder)]))
            self.assertEqual(reveal_target(folder / "deleted-event", folder), (folder, ["open", str(folder)]))
            event = folder / "2026-12-15_週會"
            event.mkdir()
            self.assertEqual(reveal_target(event, folder), (event, ["open", "-R", str(event)]))


if __name__ == "__main__":
    unittest.main()

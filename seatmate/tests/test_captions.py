from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unicodedata
import unittest
import unittest.mock
from datetime import date, datetime
from pathlib import Path

from seatmate.captions import (StreamParser, _recording_label, append_live, header_text, open_captions_script, render,
                             stream_cmd, stream_lang)
from seatmate.event import create_event, state_dir, update_meta
from seatmate.paths import set_active
from seatmate.proc import is_alive, spawn_detached, stop_pid
from tests.helpers import FIXTURES, CLI_BIN, temp_home

HAS_OPENCC = shutil.which("opencc") is not None
SAMPLE = (FIXTURES / "stream_sample.txt").read_text(encoding="utf-8")


def display_width(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def visible_lines(out):
    text = re.sub(r"\033\[[0-9;]*[A-Za-z]", "", out)
    return [l for l in text.split("\r\n")]


class ParserTest(unittest.TestCase):
    def test_parser_dedupes(self):
        p = StreamParser()
        confirmed = []
        for line in SAMPLE.splitlines(keepends=True):
            f = p.feed(line)
            if f:
                confirmed += f.new_confirmed
        self.assertEqual(confirmed, [
            "Thank you very much.",
            "In this talk, we will look at three examples from recent projects.",
            "我们用这个方法来做测试。"])

    def test_parser_waiting(self):
        p = StreamParser()
        p.feed("Current text: Waiting for speech...\r\n")
        self.assertEqual(p.feed("---\r\n").current, "")


class RenderTest(unittest.TestCase):
    def test_render_newlines(self):
        out = render(["a" * 150], ["b"], "c", "H", cols=80, rows=10)
        self.assertTrue(out.startswith("\033[H\033[2J"))
        self.assertIn("H", out)
        self.assertEqual(out.count("\n"), out.count("\033[K\r\n"))
        for line in visible_lines(out):
            self.assertLessEqual(len(line), 78)

    def test_render_wraps_chinese_by_display_width(self):
        out = render(["中" * 100], [], "", "H", cols=80, rows=20)
        for line in visible_lines(out):
            self.assertLessEqual(display_width(line), 78)

    def test_render_trims_history(self):
        history = [f"sentence {i}" for i in range(50)]
        out = render(history, [], "now", "H", cols=80, rows=10)
        lines = [l for l in visible_lines(out) if l != ""]
        self.assertLessEqual(len(visible_lines(out)) - 1, 10)
        self.assertIn(" sentence 49", lines)
        self.assertNotIn(" sentence 0", lines)

    def test_header_text(self):
        self.assertEqual(header_text("auto", "large-v3-v20240930", "REC 00:12:31"),
                         "  Captions | auto | large-v3-v20240930 | REC 00:12:31 | Ctrl+C ends captions")

    def test_header_names_the_language_in_english(self):
        self.assertIn(" | English | ", header_text("en", "m", "REC 00:00:01"))
        self.assertIn(" | Chinese | ", header_text("zh", "m", "REC 00:00:01"))

    def test_header_fits_an_80_column_terminal(self):
        for mode in ("auto", "en", "zh"):
            self.assertLessEqual(len(header_text(mode, "large-v3-v20240930", "REC 00:12:31")), 79)


class RecordingLabelTest(unittest.TestCase):
    def test_paused_and_stopped_labels_are_english(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            event = create_event(Path(d), "t", date(2026, 1, 15))
            update_meta(event, status="paused")
            self.assertEqual(_recording_label(event), "Paused")
            update_meta(event, status="stopped")
            self.assertEqual(_recording_label(event), "Stopped")


class SmallPiecesTest(unittest.TestCase):
    def test_clean_caption_drops_hallucination(self):
        from seatmate.captions import clean_caption
        self.assertEqual(clean_caption("ご視聴ありがとうございました。"), "")
        self.assertEqual(clean_caption("Thank you very much."), "Thank you very much.")

    def test_append_live(self):
        with tempfile.TemporaryDirectory() as d:
            live = Path(d) / "live.md"
            live.write_text("")
            append_live(live, "a", datetime(2026, 12, 14, 10, 44, 25))
            append_live(live, "b", datetime(2026, 12, 14, 10, 44, 30))
            self.assertEqual(live.read_text(encoding="utf-8"), "[10:44:25] a\n[10:44:30] b\n")

    def test_stream_lang(self):
        self.assertEqual(stream_lang("auto"), "auto")
        self.assertEqual(stream_lang("en"), "en")
        self.assertEqual(stream_lang("zh"), "zh")

    def test_stream_cmd(self):
        env = dict(os.environ)
        env.pop("SEATMATE_WHISPER", None)
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(stream_cmd("M", "T", "en"), [
                "script", "-q", "/dev/null", "whisperkit-cli", "transcribe", "--stream",
                "--model-path", "M", "--download-tokenizer-path", "T", "--skip-special-tokens",
                "--language", "en"])

    def test_open_captions_script_quotes_path(self):
        script = open_captions_script("/a b/it's \"q\"/seatmate")
        self.assertIn('tell application "Terminal"', script)
        self.assertNotIn("SEATMATE_HOME", script)
        with_home = open_captions_script("/x/seatmate", "/tmp/a b/settings")
        self.assertIn("SEATMATE_HOME='/tmp/a b/settings' /x/seatmate captions", with_home)
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run(["osacompile", "-e", script, "-o", str(Path(d) / "x.scpt")],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


class RunCaptionsTest(unittest.TestCase):
    """`seatmate captions` against a fake stream: live.md fills in; SIGTERM leaves the recorder alone."""

    def test_captions_end_to_end(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            event = create_event(Path(d), "測試", date(2026, 12, 14))
            update_meta(event, name="測試", lang="auto", status="recording", run_started_at=time.time(),
                        model_path=str(Path(d) / "openai_whisper-large-v3-v20240930"), tokenizer_path=d)
            set_active(event)
            rec = spawn_detached(["sleep", "60"], state_dir(event) / "recorder.log", state_dir(event) / "recorder.pid")
            env = dict(os.environ, SEATMATE_WHISPER=str(FIXTURES / "fake_stream.py"))
            p = subprocess.Popen([CLI_BIN, "captions"], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
            try:
                time.sleep(4)
                self.assertTrue((state_dir(event) / "captions.pid").exists())
                p.send_signal(signal.SIGTERM)
                out, err = p.communicate(timeout=10)
                self.assertEqual(p.returncode, 0, err)
                self.assertIn("Captions | auto | large-v3-v20240930 | REC ", out)
                live = (event / "live.md").read_text(encoding="utf-8")
                self.assertRegex(live, r"^\[\d\d:\d\d:\d\d\] Thank you very much\.\n")
                self.assertEqual(live.count("Thank you very much."), 1)
                if HAS_OPENCC:
                    self.assertIn("我們用這個方法來做測試。", live)
                self.assertFalse((state_dir(event) / "captions.pid").exists())
                self.assertTrue(is_alive(rec))
                self.assertEqual(subprocess.run(["pgrep", "-f", "fake_stream.py"], capture_output=True).returncode, 1)
            finally:
                if p.poll() is None:
                    p.kill()
                stop_pid(state_dir(event) / "recorder.pid", signal.SIGTERM, timeout=2)


if __name__ == "__main__":
    unittest.main()

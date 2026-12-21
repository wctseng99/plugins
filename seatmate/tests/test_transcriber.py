from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from seatmate.event import create_event, read_meta, state_dir, update_meta
from seatmate.proc import is_alive, spawn_detached, stop_pid
from seatmate.transcriber import (EMPTY_TEXT, FAILED_TEXT, SilenceTracker, clean_text,
                                parse_mean_volume, pending_segments, read_report, run, segment_clock,
                                silence_limit, timings_file, whisper_cmd)
from tests.helpers import FIXTURES, make_wav

HAS_OPENCC = shutil.which("opencc") is not None
FAKE_WHISPER = str(FIXTURES / "fake_whisper.py")
BLOCK = re.compile(r"^## (\d\d:\d\d:\d\d)$", re.M)


class PureFunctionsTest(unittest.TestCase):
    def test_segment_clock(self):
        self.assertEqual(segment_clock(Path("seg_20261214_104425.wav")), "10:44:25")
        with self.assertRaises(ValueError):
            segment_clock(Path("foo.wav"))

    def test_pending(self):
        with tempfile.TemporaryDirectory() as d:
            audio, done = Path(d) / "audio", Path(d) / "done"
            audio.mkdir(); done.mkdir()
            names = ["seg_20261214_104400.wav", "seg_20261214_104402.wav", "seg_20261214_104404.wav"]
            for n in names:
                (audio / n).write_bytes(b"")
            self.assertEqual([p.name for p in pending_segments(audio, done, True)], names[:2])
            self.assertEqual([p.name for p in pending_segments(audio, done, False)], names)
            (done / "seg_20261214_104400.done").write_text("")
            self.assertEqual([p.name for p in pending_segments(audio, done, False)], names[1:])

    def test_parse_mean_volume(self):
        self.assertEqual(parse_mean_volume("[Parsed_volumedetect_0 @ 0x1] mean_volume: -36.9 dB\n"), -36.9)
        self.assertEqual(parse_mean_volume(""), float("-inf"))

    def test_clean_text(self):
        self.assertEqual(clean_text("\n  \nhello\n\n"), "hello")
        self.assertEqual(clean_text(""), EMPTY_TEXT)
        self.assertEqual(EMPTY_TEXT, "(nothing was recognized in this segment)")

    def test_clean_text_drops_hallucination(self):
        self.assertEqual(clean_text("字幕視聴ありがとうございました。"), EMPTY_TEXT)
        self.assertEqual(clean_text("東西。\n字幕視聴ありがとうございました。"), "東西。")

    @unittest.skipUnless(HAS_OPENCC, "opencc not installed")
    def test_clean_text_traditional(self):
        self.assertEqual(clean_text("这个软件"), "這個軟體")

    def test_a_report_is_asked_for_only_with_a_folder_for_it(self):
        plain = whisper_cmd(Path("a.wav"), "m", "t", "auto")
        self.assertNotIn("--report", plain)
        self.assertEqual(whisper_cmd(Path("a.wav"), "m", "t", "auto", Path("/r")), plain + ["--report", "--report-path", "/r"])

    def test_read_report_gives_phrases_with_their_times(self):
        with tempfile.TemporaryDirectory() as d:
            report = {"segments": [{"start": 0, "end": 2.004, "text": "<|0.00|> Hello there.<|2.00|>"},
                                   {"start": 2.004, "end": 2.5, "text": "<|2.00|><|2.50|>"},
                                   {"start": 2.5, "end": 4, "text": "謝謝"}]}
            (Path(d) / "seg.norm.json").write_text(json.dumps(report), encoding="utf-8")
            self.assertEqual(read_report(Path(d), "seg.norm"), [[0.0, 2.0, "Hello there."], [2.5, 4.0, "謝謝"]])
            self.assertIsNone(read_report(Path(d), "missing"))
            (Path(d) / "bad.json").write_text("{not json", encoding="utf-8")
            self.assertIsNone(read_report(Path(d), "bad"))
            (Path(d) / "odd.json").write_text(json.dumps({"segments": [{"text": "no times"}]}), encoding="utf-8")
            self.assertIsNone(read_report(Path(d), "odd"))

    def test_silence_tracker(self):
        t = SilenceTracker(-50, 3)
        results = [t.update(db) for db in (-60, -60, -40, -60, -60, -60)]
        self.assertEqual(results, [False, False, False, False, False, True])

    def test_silence_limit(self):
        self.assertEqual(silence_limit(20, 120), 10)
        self.assertEqual(silence_limit(0.1, 2), 3)


class RunTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.env = mock.patch.dict(os.environ, {"SEATMATE_WHISPER": FAKE_WHISPER, "SEATMATE_NO_NOTIFY": "1"})
        self.env.start()
        self.event = create_event(self.tmp, "測試", date(2026, 12, 14))
        update_meta(self.event, name="測試", lang="auto", status="recording", stop_reason=None,
                    run_started_at=time.time(), model_path=str(self.tmp), tokenizer_path=str(self.tmp))
        self.cfg = {"poll_seconds": 0.2, "segment_seconds": 2, "silence_db": -50.0,
                    "silence_minutes": 20, "max_hours": 4}
        self.recorder_pid = state_dir(self.event) / "recorder.pid"

    def tearDown(self):
        stop_pid(self.recorder_pid, timeout=2)
        self.env.stop()
        self._tmp.cleanup()

    def seg(self, i, kind="tone"):
        return make_wav(self.event / "audio" / f"seg_20261214_1044{i:02d}.wav", 1, kind)

    def transcript(self):
        return (self.event / "transcript.md").read_text(encoding="utf-8")

    def fake_recorder(self):
        return spawn_detached(["sleep", "60"], state_dir(self.event) / "recorder.log", self.recorder_pid)

    def test_run_transcribes_each_segment_once(self):
        first, second, third = self.seg(0), self.seg(2), self.seg(4)
        (state_dir(self.event) / "done" / f"{first.stem}.done").write_text("")
        self.assertEqual(run(self.event, self.cfg), "done")
        self.assertEqual(BLOCK.findall(self.transcript()), ["10:44:02", "10:44:04"])
        self.assertEqual(run(self.event, self.cfg), "done")
        self.assertEqual(BLOCK.findall(self.transcript()), ["10:44:02", "10:44:04"])
        self.assertEqual(list(state_dir(self.event).glob("*.norm.wav")), [])

    def test_run_keeps_the_times_of_each_phrase(self):
        seg, bad = self.seg(0), self.seg(2)
        with mock.patch.dict(os.environ, {"SEATMATE_FAKE_FAIL": bad.stem}):
            run(self.event, self.cfg)
        phrases = json.loads(timings_file(self.event, seg.stem).read_text(encoding="utf-8"))
        self.assertEqual(phrases, [[0.0, 0.5, "FAKE lang=auto"], [0.5, 1.0, f"file={seg.stem}.norm.wav"]])
        self.assertFalse(timings_file(self.event, bad.stem).exists())
        self.assertEqual(list(state_dir(self.event).glob("*.report")), [])
        self.assertIn("FAKE lang=auto file=", self.transcript())

    def test_run_uses_current_lang(self):
        self.seg(0)
        update_meta(self.event, lang="zh")
        run(self.event, self.cfg)
        self.assertIn("lang=zh", self.transcript())

    def test_run_failed_segment_continues(self):
        self.seg(0)
        bad = self.seg(2)
        self.seg(4)
        with mock.patch.dict(os.environ, {"SEATMATE_FAKE_FAIL": bad.stem}):
            self.assertEqual(run(self.event, self.cfg), "done")
        text = self.transcript()
        self.assertIn("\n## 10:44:02\n\n" + FAILED_TEXT.format(file=bad.name) + "\n", text)
        self.assertIn("file=seg_20261214_104404", text)
        self.assertIn("boom", (state_dir(self.event) / "errors.log").read_text(encoding="utf-8"))
        self.assertEqual(len(list((state_dir(self.event) / "done").glob("*.done"))), 3)

    def test_run_autostops_on_silence(self):
        pid = self.fake_recorder()
        for i in (0, 2, 4, 6):
            self.seg(i, "silence")
        cfg = dict(self.cfg, silence_minutes=0.1)
        self.assertEqual(run(self.event, cfg), "silence")
        self.assertFalse(is_alive(pid))
        self.assertEqual(len(BLOCK.findall(self.transcript())), 4)
        last = self.transcript().rstrip("\n").splitlines()[-1]
        self.assertRegex(last, r"^\*\(\d\d:\d\d stopped automatically: 0\.1 minutes of silence\)\*$")
        meta = read_meta(self.event)
        self.assertEqual((meta["status"], meta["stop_reason"]), ("stopped", "silence"))

    def test_run_survives_missing_whisper(self):
        self.seg(0)
        notes = []
        with mock.patch.dict(os.environ, {"SEATMATE_WHISPER": str(self.tmp / "no-such-whisper")}), \
                mock.patch("seatmate.transcriber.notify", side_effect=lambda t, m: notes.append(t)):
            self.assertEqual(run(self.event, self.cfg), "done")
        self.assertIn(FAILED_TEXT.format(file="seg_20261214_104400.wav"), self.transcript())
        self.assertIn("no-such-whisper", (state_dir(self.event) / "errors.log").read_text(encoding="utf-8"))
        self.assertEqual(notes, ["seatmate: transcription failed"])

    def test_autostop_also_stops_captions(self):
        self.fake_recorder()
        captions = spawn_detached(["sleep", "60"], state_dir(self.event) / "captions.log",
                                  state_dir(self.event) / "captions.pid")
        for i in (0, 2, 4, 6):
            self.seg(i, "silence")
        self.assertEqual(run(self.event, dict(self.cfg, silence_minutes=0.1)), "silence")
        self.assertFalse(is_alive(captions))

    def test_digital_silence_warns_once(self):
        self.seg(0, "silence")
        self.seg(2, "silence")
        notes = []
        with mock.patch("seatmate.transcriber.notify", side_effect=lambda t, m: notes.append(t)):
            run(self.event, self.cfg)
        self.assertEqual(notes, ["seatmate: recording is silent"])

    def test_recorder_crash_is_reported(self):
        pid = self.fake_recorder()
        self.seg(0)
        notes = []

        def kill_soon():
            time.sleep(0.6)
            os.kill(pid, 9)

        import threading
        threading.Thread(target=kill_soon).start()
        with mock.patch("seatmate.transcriber.notify", side_effect=lambda t, m: notes.append(t)):
            self.assertEqual(run(self.event, self.cfg), "crashed")
        self.assertRegex(self.transcript(), r"\n\*\(\d\d:\d\d recording interrupted\)\*\n$")
        meta = read_meta(self.event)
        self.assertEqual((meta["status"], meta["stop_reason"]), ("stopped", "crashed"))
        self.assertEqual(notes, ["seatmate: recording interrupted"])

    def test_user_stop_is_not_a_crash(self):
        self.fake_recorder()
        self.seg(0)

        def user_stop():
            time.sleep(0.6)
            update_meta(self.event, status="stopped")
            stop_pid(self.recorder_pid)

        import threading
        threading.Thread(target=user_stop).start()
        self.assertEqual(run(self.event, self.cfg), "done")
        self.assertNotIn("interrupted", self.transcript())

    def test_run_autostops_at_max(self):
        pid = self.fake_recorder()
        self.seg(0)
        update_meta(self.event, run_started_at=time.time() - 10)
        cfg = dict(self.cfg, max_hours=0.0001)
        self.assertEqual(run(self.event, cfg), "max")
        self.assertFalse(is_alive(pid))
        self.assertIn("reached 0.0001 hours", self.transcript())
        self.assertEqual(read_meta(self.event)["stop_reason"], "max")


if __name__ == "__main__":
    unittest.main()

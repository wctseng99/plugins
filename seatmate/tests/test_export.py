from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from seatmate import export
from seatmate.export import Divider, Section, Segment
from seatmate.paths import DEFAULTS
from tests.helpers import make_wav

TRANSCRIPT = """# Weekly seminar transcript (automatic, 2026-01-15)

## 10:44:00

The first point is clear. And the second

## 10:44:02

point needs more data. That is all.

*(10:50 recording resumed)*

## 10:50:00

Welcome back
"""


def seconds_of(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, check=True)
    return float(r.stdout)


def texts(items: list) -> list:
    return [i.text if isinstance(i, Section) else f"<{i.message}>" for i in items]


class TranscriptTest(unittest.TestCase):
    def test_parse_keeps_sections_and_dividers_in_order(self):
        items = export.parse_transcript(TRANSCRIPT)
        self.assertEqual([type(i) for i in items], [Section, Section, Divider, Section])
        self.assertEqual([i.clock for i in items if isinstance(i, Section)], ["10:44:00", "10:44:02", "10:50:00"])
        self.assertEqual(items[0].text, "The first point is clear. And the second")
        self.assertEqual(items[2].message, "10:50 recording resumed")

    def test_parse_joins_the_lines_of_a_section(self):
        items = export.parse_transcript("## 09:00:00\n\nline one\nline two\n")
        self.assertEqual(items[0].text, "line one\nline two")

    def test_unfinished_sentence_moves_to_the_next_section(self):
        items = export.parse_transcript(TRANSCRIPT)
        export.rejoin_sentences(items)
        self.assertEqual(texts(items), ["The first point is clear.", "And the second point needs more data. That is all.",
                                        "<10:50 recording resumed>", "Welcome back"])

    def test_chinese_is_joined_without_a_space(self):
        items = [Section("10:00:00", "第一點很清楚。第二點還需"), Section("10:02:00", "要更多資料。")]
        export.rejoin_sentences(items)
        self.assertEqual(texts(items), ["第一點很清楚。", "第二點還需要更多資料。"])

    def test_a_tail_carries_on_through_several_sections(self):
        items = [Section("1", "One. two"), Section("2", "three"), Section("3", "four. Five.")]
        export.rejoin_sentences(items)
        # The middle section has no sentence end of its own, so it stays whole.
        self.assertEqual(texts(items), ["One.", "two three", "four. Five."])

    def test_sections_that_are_left_alone(self):
        cases = {
            "ends on a sentence": [Section("1", "All done."), Section("2", "Next.")],
            "no punctuation at all": [Section("1", "no punctuation here"), Section("2", "Next.")],
            "across a divider": [Section("1", "Done. And then"), Divider("paused"), Section("2", "more.")],
            "before a note": [Section("1", "Done. And then"), Section("2", "(nothing was recognized in this segment)")],
            "after a note": [Section("1", "（這段沒有辨識到內容）"), Section("2", "Next.")],
            "a decimal is not a sentence end": [Section("1", "it rose by 3.5"), Section("2", "percent.")],
            "a very long tail": [Section("1", "Done. " + "word " * 60), Section("2", "more.")],
        }
        for name, items in cases.items():
            with self.subTest(name):
                before = texts(items)
                export.rejoin_sentences(items)
                self.assertEqual(texts(items), before)

    def test_a_closing_quote_stays_with_its_sentence(self):
        items = [Section("1", 'She said "stop." and then'), Section("2", "left.")]
        export.rejoin_sentences(items)
        self.assertEqual(texts(items), ['She said "stop."', "and then left."])


class FixesTest(unittest.TestCase):
    def test_parse(self):
        text = "# names\nEdeka => Etica\n\n  cooper netties =>  Kubernetes \nsame => same\n"
        self.assertEqual(export.parse_fixes(text), [("Edeka", "Etica"), ("cooper netties", "Kubernetes")])

    def test_parse_rejects_a_line_without_both_sides(self):
        for bad in ("Edeka", "Edeka =>", "=> Etica", "Edeka -> Etica"):
            with self.subTest(bad), self.assertRaises(ValueError) as ctx:
                export.parse_fixes(f"ok => fine\n{bad}\n")
            self.assertIn("line 2", str(ctx.exception))

    def test_replaces_whole_words_and_counts(self):
        items = [Section("1", "Edeka and Edeka's team, not Edekas."), Divider("Edeka"), Section("2", "edeka Edeka")]
        applied = export.apply_fixes(items, [("Edeka", "Etica"), ("Missing", "Found")])
        self.assertEqual(texts(items), ["Etica and Etica's team, not Edekas.", "<Edeka>", "edeka Etica"])
        self.assertEqual(applied, [("Edeka", "Etica", 3), ("Missing", "Found", 0)])

    def test_chinese_terms_are_replaced_anywhere(self):
        items = [Section("1", "我們用庫伯內提斯部署，庫伯內提斯很穩。")]
        applied = export.apply_fixes(items, [("庫伯內提斯", "Kubernetes")])
        self.assertEqual(texts(items), ["我們用Kubernetes部署，Kubernetes很穩。"])
        self.assertEqual(applied[0][2], 2)

    def test_fixes_run_in_order_and_take_the_replacement_literally(self):
        items = [Section("1", "a b")]
        export.apply_fixes(items, [("a", "b"), ("b", r"\1 (to confirm)")])
        self.assertEqual(texts(items), [r"\1 (to confirm) \1 (to confirm)"])

    def test_notes_are_not_touched(self):
        items = [Section("1", "(nothing was recognized in this segment)")]
        applied = export.apply_fixes(items, [("nothing", "something")])
        self.assertEqual(texts(items), ["(nothing was recognized in this segment)"])
        self.assertEqual(applied[0][2], 0)


class AudioTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_segments_give_each_position_in_the_merged_audio(self):
        make_wav(self.tmp / "seg_20260115_104400.wav", 2)
        make_wav(self.tmp / "seg_20260115_104402.wav", 1)
        make_wav(self.tmp / "seg_20260115_104403.wav", 2, "silence")
        make_wav(self.tmp / "other.wav", 1)
        segs = export.segments(self.tmp)
        self.assertEqual([s.path.name for s in segs],
                         ["seg_20260115_104400.wav", "seg_20260115_104402.wav", "seg_20260115_104403.wav"])
        self.assertEqual([s.clock for s in segs], ["10:44:00", "10:44:02", "10:44:03"])
        self.assertEqual(segs[0].started, datetime(2026, 1, 15, 10, 44, 0))
        for seg, offset, seconds in zip(segs, (0, 2, 3), (2, 1, 2)):
            self.assertAlmostEqual(seg.offset, offset, places=2)
            self.assertAlmostEqual(seg.seconds, seconds, places=2)

    def test_a_segment_without_a_length_in_its_header_goes_by_size(self):
        wav = make_wav(self.tmp / "seg_20260115_104400.wav", 2)
        data = bytearray(wav.read_bytes())
        at = data.index(b"data") + 4
        data[at:at + 4] = b"\0\0\0\0"
        wav.write_bytes(bytes(data))
        self.assertAlmostEqual(export.wav_seconds(wav), 2, delta=0.05)

    def test_merge_makes_one_file_as_long_as_the_segments(self):
        folder = self.tmp / "it's 會議 audio"
        folder.mkdir()
        paths = [make_wav(folder / "seg_20260115_104400.wav", 2), make_wav(folder / "seg_20260115_104402.wav", 3)]
        out = self.tmp / "merged.m4a"
        export.merge_audio(paths, out, 32)
        self.assertAlmostEqual(seconds_of(out), 5, delta=0.3)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.is_file()], ["merged.m4a"])

    def test_merge_reports_why_it_failed(self):
        out = self.tmp / "merged.m4a"
        with self.assertRaises(RuntimeError):
            export.merge_audio([self.tmp / "seg_missing.wav"], out, 32)
        self.assertEqual(list(self.tmp.iterdir()), [])


class DestinationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_year_comes_from_the_folder_name_then_the_first_segment(self):
        seg = Segment(Path("seg.wav"), datetime(2025, 12, 31, 23, 59), 0, 120)
        today = date(2027, 1, 1)
        self.assertEqual(export.event_year(Path("/r/2026-01-15_weekly-seminar"), [seg], today), "2026")
        self.assertEqual(export.event_year(Path("/r/weekly-seminar"), [seg], today), "2025")
        self.assertEqual(export.event_year(Path("/r/weekly-seminar"), [], today), "2027")

    def test_parent_with_and_without_a_year(self):
        self.assertEqual(export.export_parent("/drive/meetings", "2026"), (Path("/drive/meetings"), Path("/drive/meetings")))
        self.assertEqual(export.export_parent("/drive/meetings/{year}", "2026"),
                         (Path("/drive/meetings"), Path("/drive/meetings/2026")))
        self.assertEqual(export.export_parent("/drive/notes-{year}/talks", "2027"),
                         (Path("/drive"), Path("/drive/notes-2027/talks")))

    def choose(self, previous=None):
        return export.choose_folder(self.tmp, "2026-01-15_seminar", "transcript.txt", previous)

    def test_a_new_or_prepared_folder_is_used(self):
        self.assertEqual(self.choose(), self.tmp / "2026-01-15_seminar")
        (self.tmp / "2026-01-15_seminar" / "photos").mkdir(parents=True)
        self.assertEqual(self.choose(), self.tmp / "2026-01-15_seminar")

    def test_a_folder_that_holds_another_event_is_not_reused(self):
        first = self.tmp / "2026-01-15_seminar"
        first.mkdir()
        (first / "transcript.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.choose(), self.tmp / "2026-01-15_seminar_2")
        second = self.tmp / "2026-01-15_seminar_2"
        second.mkdir()
        (second / "2026-01-15_seminar_2.m4a").write_text("x", encoding="utf-8")
        self.assertEqual(self.choose(), self.tmp / "2026-01-15_seminar_3")

    def test_the_folder_exported_to_before_is_used_again(self):
        first = self.tmp / "2026-01-15_seminar"
        first.mkdir()
        (first / "transcript.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.choose(str(first)), first)
        self.assertEqual(self.choose(str(self.tmp / "gone")), self.tmp / "2026-01-15_seminar_2")
        elsewhere = self.tmp / "elsewhere" / "2026-01-15_seminar"
        elsewhere.mkdir(parents=True)
        self.assertEqual(self.choose(str(elsewhere)), self.tmp / "2026-01-15_seminar_2")


class RenderTest(unittest.TestCase):
    def segs(self):
        return [Segment(Path("a.wav"), datetime(2026, 1, 15, 10, 44, 0), 0.0, 120.0),
                Segment(Path("b.wav"), datetime(2026, 1, 15, 10, 46, 0), 120.0, 120.0),
                Segment(Path("c.wav"), datetime(2026, 1, 15, 11, 30, 0), 240.0, 61.0)]

    def test_header_and_positions(self):
        items = [Section("10:44:00", "One."), Section("10:46:00", "Two."), Divider("11:30 recording resumed"),
                 Section("11:30:00", "Three."), Section("12:00:00", "No audio for this one.")]
        text = export.render("Weekly seminar", items, self.segs(), "2026-01-15_weekly-seminar.m4a",
                             [("Edeka", "Etica", 3), ("Missing", "Found", 0)])
        self.assertEqual(text, """Weekly seminar

Recorded: 2026-01-15 10:44 to 11:31
Audio: 2026-01-15_weekly-seminar.m4a (00:05:01)
Automatic transcript by seatmate, not proofread: names and terms may be wrong.
Each section starts with its position in the audio file, then the clock time.
Corrected terms: Edeka → Etica (3)

[00:00:00] (10:44:00)

One.

[00:02:00] (10:46:00)

Two.

(11:30 recording resumed)

[00:04:00] (11:30:00)

Three.

(12:00:00)

No audio for this one.
""")

    def test_a_recording_that_ends_on_another_day_shows_the_date(self):
        segs = [Segment(Path("a.wav"), datetime(2026, 1, 15, 23, 59, 0), 0.0, 120.0)]
        text = export.render("Late", [Section("23:59:00", "x")], segs, "late.m4a", [])
        self.assertIn("Recorded: 2026-01-15 23:59 to 2026-01-16 00:01", text)
        self.assertNotIn("Corrected terms", text)

    def test_two_segments_with_the_same_clock_time_keep_their_own_positions(self):
        segs = [Segment(Path("a.wav"), datetime(2026, 1, 15, 9, 0, 0), 0.0, 60.0),
                Segment(Path("b.wav"), datetime(2026, 1, 16, 9, 0, 0), 60.0, 60.0)]
        text = export.render("Two days", [Section("09:00:00", "x"), Section("09:00:00", "y")], segs, "a.m4a", [])
        self.assertIn("[00:00:00] (09:00:00)\n\nx", text)
        self.assertIn("[00:01:00] (09:00:00)\n\ny", text)


class ExportEventTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.event = self.tmp / "recordings" / "2026-01-15_weekly-seminar"
        (self.event / "audio").mkdir(parents=True)
        (self.event / ".state" / "done").mkdir(parents=True)
        make_wav(self.event / "audio" / "seg_20260115_104400.wav", 2)
        make_wav(self.event / "audio" / "seg_20260115_104402.wav", 2)
        (self.event / "transcript.md").write_text(TRANSCRIPT, encoding="utf-8")
        (self.event / "live.md").write_text("[10:44:01] live\n", encoding="utf-8")
        (self.event / ".state" / "meta.json").write_text(json.dumps({"name": "Weekly seminar"}), encoding="utf-8")
        self.parent = self.tmp / "shared" / "2026"
        self.parent.mkdir(parents=True)
        self.cfg = dict(DEFAULTS, export_transcript_name="逐字稿.txt", export_extra_folders=["照片"])

    def tearDown(self):
        self._tmp.cleanup()

    def names(self, folder: Path) -> list:
        return sorted(p.name for p in folder.iterdir())

    def test_writes_the_audio_the_transcript_and_the_extra_folders(self):
        done = export.export_event(self.event, self.parent, self.cfg, [("second", "2nd")], False)
        folder = self.parent / "2026-01-15_weekly-seminar"
        self.assertEqual(done.folder, folder)
        self.assertEqual(self.names(folder), ["2026-01-15_weekly-seminar.m4a", "照片", "逐字稿.txt"])
        self.assertTrue((folder / "照片").is_dir())
        self.assertAlmostEqual(seconds_of(done.audio), 4, delta=0.3)
        self.assertAlmostEqual(done.seconds, 4, places=1)
        text = done.transcript.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Weekly seminar\n\nRecorded: 2026-01-15 10:44 to 10:44\n"))
        self.assertIn("Audio: 2026-01-15_weekly-seminar.m4a (00:00:04)", text)
        self.assertIn("[00:00:02] (10:44:02)\n\nAnd the 2nd point needs more data. That is all.", text)
        self.assertIn("(10:50 recording resumed)", text)
        self.assertIn("Corrected terms: second → 2nd (1)", text)
        self.assertEqual((done.sections, done.fixes, done.summary), (3, [("second", "2nd", 1)], None))
        # Nothing is left behind in the recording's own folder, and the recording is untouched.
        self.assertEqual(self.names(self.event / ".state"), ["done", "meta.json"])
        self.assertEqual((self.event / "transcript.md").read_text(encoding="utf-8"), TRANSCRIPT)

    def test_summary_only_when_asked(self):
        (self.event / "summary.md").write_text("# Summary\n", encoding="utf-8")
        done = export.export_event(self.event, self.parent, self.cfg, [], True)
        self.assertEqual(done.summary, done.folder / "summary.md")
        self.assertEqual(done.summary.read_text(encoding="utf-8"), "# Summary\n")

    def test_exporting_again_updates_the_same_folder_and_keeps_other_files(self):
        first = export.export_event(self.event, self.parent, self.cfg, [], False)
        (first.folder / "照片" / "whiteboard.jpg").write_text("photo", encoding="utf-8")
        meta = self.event / ".state" / "meta.json"
        meta.write_text(json.dumps({"name": "Weekly seminar", "exported_to": str(first.folder)}), encoding="utf-8")
        again = export.export_event(self.event, self.parent, self.cfg, [("first", "1st")], False)
        self.assertEqual(again.folder, first.folder)
        self.assertEqual(self.names(self.parent), ["2026-01-15_weekly-seminar"])
        self.assertIn("The 1st point is clear.", again.transcript.read_text(encoding="utf-8"))
        self.assertEqual((first.folder / "照片" / "whiteboard.jpg").read_text(encoding="utf-8"), "photo")

    def test_another_event_with_the_same_name_gets_its_own_folder(self):
        first = export.export_event(self.event, self.parent, self.cfg, [], False)
        second = export.export_event(self.event, self.parent, self.cfg, [], False)  # no record of the first export
        self.assertEqual(second.folder, self.parent / "2026-01-15_weekly-seminar_2")
        self.assertEqual(second.audio.name, "2026-01-15_weekly-seminar_2.m4a")
        self.assertTrue(first.audio.exists())

    def test_no_audio_is_an_error_and_writes_nothing(self):
        for wav in (self.event / "audio").glob("*.wav"):
            wav.unlink()
        with self.assertRaises(RuntimeError):
            export.export_event(self.event, self.parent, self.cfg, [], False)
        self.assertEqual(self.names(self.parent), [])


if __name__ == "__main__":
    unittest.main()

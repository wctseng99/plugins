from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from seatmate import export, speakers
from seatmate.event import create_event, state_dir, update_meta
from seatmate.export import Divider, Section, Segment
from seatmate.transcriber import timings_file
from tests.helpers import FIXTURES, make_wav
from tests.test_export_cli import ExportCliCase

FAKE_WHISPER = str(FIXTURES / "fake_whisper.py")
RTTM = """SPEAKER audio 1 4.448 5.857 <NA> <NA> B <NA> <NA>
SPEAKER audio 1 0.000 1.545 <NA> <NA> C <NA> <NA>
not a turn
SPEAKER audio 1 2.801 0.000 <NA> <NA> C <NA> <NA>
SPEAKER audio 1 2.801 1.290 <NA> <NA> C <NA> <NA>
"""


def data_for(lines: dict, turns: list, names=None) -> dict:
    return {"version": 1, "seconds": 4.0, "names": names or {}, "turns": turns, "segments": lines}


def fake_model(base: Path) -> Path:
    for part in speakers.MODEL_PARTS:
        (base / speakers.MODEL_FOLDER / part).mkdir(parents=True)
    return base


class TurnsTest(unittest.TestCase):
    def test_rttm_turns_come_out_in_order_of_time(self):
        self.assertEqual(speakers.parse_rttm(RTTM), [[0.0, 1.54, "C"], [2.8, 4.09, "C"], [4.45, 10.3, "B"]])
        self.assertEqual(speakers.parse_rttm("nothing here\n"), [])

    def test_letters_go_by_who_is_heard_first(self):
        turns = speakers.relabel([[0.0, 1.0, "C"], [1.0, 2.0, "A"], [2.0, 3.0, "C"]])
        self.assertEqual([t[2] for t in turns], ["A", "B", "A"])
        self.assertEqual(speakers.letter(25), "Z")
        self.assertEqual(speakers.letter(26), "S27")

    def test_a_later_run_keeps_each_persons_letter(self):
        first = speakers.relabel([[0.0, 2.0, "X"], [2.0, 4.0, "Y"]])
        # The longer run names the same two voices the other way round, and hears a third.
        again = speakers.relabel([[0.0, 0.5, "Q"], [0.5, 2.0, "Y"], [2.0, 4.0, "X"], [4.0, 6.0, "Z"]], first)
        self.assertEqual([t[2] for t in again], ["C", "A", "B", "D"])
        self.assertEqual(speakers.relabel([[0.0, 4.0, "Y"]], first)[0][2], "A")

    def test_a_phrase_goes_to_whoever_is_heard_longest_in_it(self):
        turns = speakers.Turns([[0.0, 2.0, "A"], [1.5, 4.0, "B"], [10.0, 11.0, "C"]])
        self.assertEqual(turns.speaker(0.5, 1.8), "A")
        self.assertEqual(turns.speaker(1.6, 3.0), "B")
        self.assertEqual(turns.speaker(3.9, 10.5), "C")

    def test_a_phrase_in_a_gap_goes_to_whoever_spoke_nearest(self):
        turns = speakers.Turns([[0.0, 2.0, "A"], [10.0, 11.0, "B"]])
        self.assertEqual(turns.speaker(2.5, 3.0), "A")
        self.assertEqual(turns.speaker(9.0, 9.5), "B")
        self.assertEqual(turns.speaker(20.0, 21.0), "B")
        self.assertIsNone(speakers.Turns([]).speaker(0.0, 1.0))

    def test_what_one_speaker_says_in_a_row_is_one_line(self):
        turns = speakers.Turns([[100.0, 102.0, "A"], [102.0, 104.0, "B"]])
        phrases = [[0.0, 1.0, "Hello there."], [1.0, 2.0, "Welcome"], [2.0, 3.0, "謝謝"], [3.0, 4.0, "大家"],
                   [3.5, 4.0, "字幕視聴ありがとうございました"]]
        self.assertEqual(speakers.segment_lines(phrases, 100.0, turns),
                         [["A", "Hello there. Welcome"], ["B", "謝謝大家"]])
        self.assertEqual(speakers.segment_lines(phrases, 100.0, speakers.Turns([])), [])


class NamesTest(unittest.TestCase):
    def setUp(self):
        self.data = data_for({"seg_1": [["A", "a short line"], ["B", "x" * 60], ["A", "the longest line of A"]]},
                             [[0.0, 2.0, "A"], [2.0, 3.0, "B"], [3.0, 3.5, "A"]])

    def test_names_are_set_changed_and_taken_off(self):
        speakers.set_names(self.data, ["a=Ann", " B = Ben   Lee "])
        self.assertEqual(self.data["names"], {"A": "Ann", "B": "Ben Lee"})
        speakers.set_names(self.data, ["A="])
        self.assertEqual(self.data["names"], {"B": "Ben Lee"})
        self.assertEqual(speakers.display("A", self.data["names"]), "Speaker A")
        self.assertEqual(speakers.display("B", self.data["names"]), "Ben Lee")

    def test_a_name_that_does_not_fit_changes_nothing(self):
        for bad, why in (("Z=Ann", "there is no speaker Z; the speakers are A, B"), ("Ann", "LETTER=NAME"),
                         ("=Ann", "LETTER=NAME")):
            with self.assertRaises(ValueError) as cm:
                speakers.set_names(self.data, ["A=Ann", bad])
            self.assertIn(why, str(cm.exception))
            self.assertEqual(self.data["names"], {})

    def test_what_is_shown_to_recognise_a_speaker(self):
        self.assertEqual(speakers.letters(self.data), ["A", "B"])
        self.assertEqual(speakers.speaking_seconds(self.data), {"A": 2.5, "B": 1.0})
        self.assertEqual(speakers.samples(self.data, "A"), ["the longest line of A", "a short line"])
        self.assertEqual(speakers.samples(self.data, "B"), ["x" * 40 + "…"])
        self.assertEqual(speakers.samples(self.data, "C"), [])


class TranscriptTest(unittest.TestCase):
    TEXT = ("# Weekly seminar transcript (automatic, 2026-01-15)\n\n## 10:44:00\n\nwords as recognized\n"
            "\n*(10:50 recording resumed)*\n\n## 10:50:00\n\nmore words\n\n## 10:52:00\n\nlast words\n")

    def setUp(self):
        self.segs = [Segment(Path(f"seg_20260115_{clock}.wav"), datetime(2026, 1, 15, 10, int(clock[2:4])), i * 120.0, 120.0)
                     for i, clock in enumerate(("104400", "105000", "105200"))]
        self.data = data_for({"seg_20260115_104400": [["A", "Hello."], ["B", "Hi."], ["C", "And I"]],
                              "seg_20260115_105000": [["C", "agree."], ["A", "Good."]]},
                             [[0.0, 1.0, "A"], [1.0, 2.0, "B"], [2.0, 3.0, "C"]], {"A": "Ann"})

    def test_sections_get_their_speakers_by_clock_time(self):
        items = export.parse_transcript(self.TEXT)
        self.assertEqual(speakers.attach(items, self.segs, self.data), ["Ann", "Speaker B", "Speaker C"])
        first, _, second, third = items
        self.assertEqual(first.turns, [["Ann", "Hello."], ["Speaker B", "Hi."], ["Speaker C", "And I"]])
        self.assertEqual(second.turns, [["Speaker C", "agree."], ["Ann", "Good."]])
        self.assertIsNone(third.turns)
        self.assertEqual(third.text, "last words")

    def test_two_letters_with_one_name_read_as_one_speaker(self):
        self.data["names"] = {"A": "Ann", "B": "Ann"}
        items = export.parse_transcript(self.TEXT)
        self.assertEqual(speakers.attach(items, self.segs, self.data), ["Ann", "Speaker C"])
        self.assertEqual(items[0].turns, [["Ann", "Hello. Hi."], ["Speaker C", "And I"]])

    def test_nothing_is_attached_without_labels(self):
        items = export.parse_transcript(self.TEXT)
        self.assertEqual(speakers.attach(items, self.segs, None), [])
        self.assertTrue(all(i.turns is None for i in items if isinstance(i, Section)))
        self.assertEqual(speakers.labelled_transcript(self.TEXT, self.segs, None), self.TEXT)
        self.assertEqual(speakers.labelled_transcript(self.TEXT, self.segs, data_for({}, [])), self.TEXT)

    def test_the_transcript_reads_with_speakers_and_says_they_may_be_wrong(self):
        self.assertEqual(speakers.labelled_transcript(self.TEXT, self.segs, self.data), (
            "# Weekly seminar transcript (automatic, 2026-01-15)\n\n" + speakers.NOTE + "\n"
            "\n## 10:44:00\n\nAnn: Hello.\nSpeaker B: Hi.\nSpeaker C: And I\n"
            "\n*(10:50 recording resumed)*\n"
            "\n## 10:50:00\n\nSpeaker C: agree.\nAnn: Good.\n"
            "\n## 10:52:00\n\nlast words\n"))


class ExportWithSpeakersTest(unittest.TestCase):
    def test_a_sentence_cut_in_half_is_joined_only_for_the_same_speaker(self):
        same = [Section("10:00:00", turns=[["A", "Done. And the"]]), Section("10:02:00", turns=[["A", "rest."], ["B", "Yes."]])]
        export.rejoin_sentences(same)
        self.assertEqual(same[0].turns, [["A", "Done."]])
        self.assertEqual(same[1].turns, [["A", "And the rest."], ["B", "Yes."]])
        other = [Section("10:00:00", turns=[["A", "Done. And the"]]), Section("10:02:00", turns=[["B", "rest."]])]
        export.rejoin_sentences(other)
        self.assertEqual(other[0].turns, [["A", "Done. And the"]])
        mixed = [Section("10:00:00", "Done. And the"), Section("10:02:00", turns=[["A", "rest."]])]
        export.rejoin_sentences(mixed)
        self.assertEqual((mixed[0].text, mixed[1].turns), ("Done. And the", [["A", "rest."]]))

    def test_corrections_reach_what_each_speaker_said(self):
        items = [Section("10:00:00", turns=[["A", "Edeka said"], ["B", "Edeka agreed"]]), Divider("note"), Section("10:02:00", "Edeka")]
        self.assertEqual(export.apply_fixes(items, [("Edeka", "Etica")]), [("Edeka", "Etica", 3)])
        self.assertEqual(items[0].turns, [["A", "Etica said"], ["B", "Etica agreed"]])

    def test_the_exported_transcript_shows_who_said_what(self):
        seg = Segment(Path("seg_20260115_104400.wav"), datetime(2026, 1, 15, 10, 44), 0.0, 120.0)
        text = export.render("Weekly seminar", [Section("10:44:00", turns=[["Ann", "Hello."], ["Speaker B", "Hi."]])],
                             [seg], "weekly.m4a", [])
        self.assertIn(speakers.NOTE + "\n", text)
        self.assertTrue(text.endswith("[00:00:00] (10:44:00)\n\nAnn: Hello.\nSpeaker B: Hi.\n"))
        plain = export.render("Weekly seminar", [Section("10:44:00", "Hello.")], [seg], "weekly.m4a", [])
        self.assertNotIn("Speakers", plain)


class LabelTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.env = mock.patch.dict(os.environ, {"SEATMATE_WHISPER": FAKE_WHISPER})
        self.env.start()
        self.event = create_event(self.tmp, "weekly", date(2026, 1, 15))
        self.models = fake_model(self.tmp / "models")
        for i in (0, 2, 4):
            make_wav(self.event / "audio" / f"seg_20260115_1044{i:02d}.wav", 2)
        for i in (0, 2):
            self.time(i, [[0.0, 0.5, f"first {i}"], [0.5, 1.0, f"second {i}"], [1.0, 1.5, f"third {i}"]])

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def time(self, i, phrases):
        f = timings_file(self.event, f"seg_20260115_1044{i:02d}")
        f.parent.mkdir(exist_ok=True)
        f.write_text(json.dumps(phrases), encoding="utf-8")

    def test_the_model_is_there_only_when_all_its_parts_are(self):
        self.assertEqual(speakers.speaker_model(self.models), self.models / speakers.MODEL_FOLDER)
        (self.models / speakers.MODEL_FOLDER / "speaker_embedder").rmdir()
        self.assertIsNone(speakers.speaker_model(self.models))
        with self.assertRaises(RuntimeError) as cm:
            speakers.label(self.event, models=self.models)
        self.assertIn("speaker model", str(cm.exception))

    def test_downloading_puts_the_model_where_it_is_looked_for(self):
        fresh = self.tmp / "fresh"
        self.assertIsNone(speakers.speaker_model(fresh))
        self.assertTrue(speakers.download_model(fresh))
        self.assertIsNotNone(speakers.speaker_model(fresh))
        self.assertEqual([p.name for p in fresh.iterdir()], ["models"])

    def test_labels_every_timed_segment_and_cleans_up(self):
        data = speakers.label(self.event, models=self.models)
        self.assertEqual(data, speakers.load(self.event))
        self.assertEqual(speakers.letters(data), ["A", "B"])
        self.assertEqual(data["seconds"], 6.0)
        self.assertEqual(data["segments"], {
            "seg_20260115_104400": [["A", "first 0"], ["B", "second 0"], ["A", "third 0"]],
            "seg_20260115_104402": [["A", "first 2"], ["B", "second 2"], ["A", "third 2"]]})
        self.assertEqual([p.name for p in speakers.untimed(self.event)], ["seg_20260115_104404.wav"])
        self.assertEqual(sorted(p.name for p in state_dir(self.event).iterdir()), ["done", "speakers.json", "timings"])

    def test_while_recording_the_segment_being_written_is_left_out(self):
        self.time(4, [[0.0, 0.5, "half written"]])
        data = speakers.label(self.event, models=self.models, recording=True)
        self.assertEqual(sorted(data["segments"]), ["seg_20260115_104400", "seg_20260115_104402"])
        self.assertEqual(data["seconds"], 4.0)
        self.assertEqual(speakers.untimed(self.event, recording=True), [])

    def test_names_stay_with_the_same_person_when_labelled_again(self):
        data = speakers.label(self.event, models=self.models)
        speakers.set_names(data, ["A=Ann"])
        speakers.save(self.event, data)
        swapped = "".join(f"SPEAKER audio 1 {i * 0.5:.3f} 0.500 <NA> <NA> {'PQ'[(i + 1) % 2]} <NA> <NA>\n" for i in range(12))
        with mock.patch.dict(os.environ, {"SEATMATE_FAKE_RTTM": swapped}):
            again = speakers.label(self.event, models=self.models, count=2)
        self.assertEqual(again["names"], {"A": "Ann"})
        self.assertEqual(again["segments"]["seg_20260115_104400"][0], ["A", "first 0"])

    def test_a_failed_run_says_why_and_keeps_the_earlier_labels(self):
        first = speakers.label(self.event, models=self.models)
        with mock.patch.dict(os.environ, {"SEATMATE_FAKE_FAIL": "speakers.wav"}):
            with self.assertRaises(RuntimeError) as cm:
                speakers.label(self.event, models=self.models)
        self.assertIn("boom", str(cm.exception))
        self.assertEqual(speakers.load(self.event), first)
        self.assertFalse((state_dir(self.event) / "speakers.wav").exists())

    def test_labels_can_be_taken_off(self):
        speakers.label(self.event, models=self.models)
        self.assertTrue(speakers.remove(self.event))
        self.assertIsNone(speakers.load(self.event))
        self.assertFalse(speakers.remove(self.event))


class SpeakersCommandTest(ExportCliCase):
    def setUp(self):
        super().setUp()
        self.env.update(SEATMATE_WHISPER=FAKE_WHISPER, SEATMATE_NO_NOTIFY="1")
        self.event = self.make_event()
        update_meta(self.event, model_path=str(self.tmp), tokenizer_path=str(self.tmp), lang="auto")

    def labelled(self):
        r = self.cli("speakers", "--download-model", "--retime")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_asks_before_downloading_the_model(self):
        r = self.cli("speakers")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("about 11 MB", r.stdout)
        self.assertIn("seatmate speakers --download-model", r.stdout)
        self.assertIsNone(speakers.load(self.event))

    def test_an_older_recording_needs_its_phrase_times_first(self):
        r = self.cli("speakers", "--download-model")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("Downloading the speaker model", r.stdout)
        self.assertIn("seatmate speakers --retime", r.stdout)
        self.assertIn("transcript.md is not changed", r.stdout)
        self.assertEqual(self.cli("speakers").returncode, 5)

    def test_labels_show_in_the_transcript_the_status_and_the_export(self):
        before = (self.event / "transcript.md").read_text(encoding="utf-8")
        r = self.labelled()
        self.assertIn("Speakers: 2 in 00:00:04 of audio", r.stdout)
        self.assertIn("  A: spoke for 00:00:", r.stdout)
        self.assertIn("said: FAKE lang=auto", r.stdout)
        self.assertIn("seatmate speakers --name A=<name>", r.stdout)
        self.assertEqual((self.event / "transcript.md").read_text(encoding="utf-8"), before)
        shown = self.cli("transcript").stdout
        self.assertIn(speakers.NOTE, shown)
        self.assertIn("## 10:44:00\n\nSpeaker A: FAKE lang=auto\nSpeaker B: file=seg_20260115_104400.norm.wav\n", shown)
        self.assertEqual(self.cli("transcript", "--plain").stdout, before)
        self.assertIn("Speakers: 2 told apart, in 2 of 2 segments", self.cli("status").stdout)
        r = self.cli("export", "--to", str(self.shared))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("(2 sections, 2 speakers)", r.stdout)
        exported = (self.shared / self.event.name / "transcript.txt").read_text(encoding="utf-8")
        self.assertIn("Speaker A: FAKE lang=auto\nSpeaker B: file=", exported)

    def test_names_replace_the_letters(self):
        self.assertEqual(self.cli("speakers", "--name", "A=Ann").returncode, 1)
        self.labelled()
        r = self.cli("speakers", "--name", "a=Ann", "--name", "B=Ben Lee")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  A = Ann: spoke for", r.stdout)
        self.assertIn("Ann: FAKE lang=auto\nBen Lee: file=", self.cli("transcript").stdout)
        r = self.cli("speakers", "--name", "Z=Nobody")
        self.assertEqual(r.returncode, 1)
        self.assertIn("there is no speaker Z", r.stdout)

    def test_labels_can_be_removed(self):
        self.labelled()
        r = self.cli("speakers", "--remove")
        self.assertEqual(r.returncode, 0)
        self.assertIn("removed", r.stdout)
        self.assertNotIn("Speaker A", self.cli("transcript").stdout)
        self.assertIn("no speaker labels", self.cli("speakers", "--remove").stdout)

    def test_some_segments_without_phrase_times_stay_as_they_are(self):
        self.labelled()
        timings_file(self.event, "seg_20260115_104402").unlink()
        r = self.cli("speakers")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 of 2 segments have no phrase times", r.stdout)
        shown = self.cli("transcript").stdout
        self.assertIn("Speaker A: FAKE lang=auto", shown)
        self.assertIn("## 10:44:02\n\npoint needs more data.\n", shown)


if __name__ == "__main__":
    unittest.main()

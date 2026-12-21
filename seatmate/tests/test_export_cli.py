from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from seatmate.event import read_meta
from seatmate.paths import load_config, save_config, set_active
from tests.helpers import CLI_BIN, make_wav, temp_home

TRANSCRIPT = """# Weekly seminar transcript (automatic, 2026-01-15)

## 10:44:00

Edeka opened the talk. And the second

## 10:44:02

point needs more data.
"""


class ExportCliCase(unittest.TestCase):
    """A finished recording made by hand, a private HOME and a private settings folder."""

    def setUp(self):
        self._home = temp_home()
        self._home.__enter__()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home))
        self.shared = self.tmp / "shared drive" / "會議記錄"
        self.shared.mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()
        self._home.__exit__(None, None, None)

    def cli(self, *args, stdin=None):
        return subprocess.run([CLI_BIN, *args], cwd=self.tmp, env=self.env, input=stdin,
                              capture_output=True, text=True, timeout=120)

    def make_event(self, name="2026-01-15_weekly-seminar"):
        event = self.tmp / "recordings" / name
        (event / "audio").mkdir(parents=True)
        (event / ".state" / "done").mkdir(parents=True)
        for stamp in ("20260115_104400", "20260115_104402"):
            make_wav(event / "audio" / f"seg_{stamp}.wav", 2)
            (event / ".state" / "done" / f"seg_{stamp}.done").write_text("", encoding="utf-8")
        (event / "transcript.md").write_text(TRANSCRIPT, encoding="utf-8")
        (event / ".state" / "meta.json").write_text(
            json.dumps({"name": "Weekly seminar", "status": "stopped"}), encoding="utf-8")
        set_active(event)
        return event


class ExportFolderCommandTest(ExportCliCase):
    def test_not_set_until_chosen(self):
        r = self.cli("export-folder")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Export folder: not set", r.stdout)
        self.assertIn("seatmate export-folder <path>", r.stdout)
        self.assertIsNone(load_config()["export_dir"])

    def test_an_existing_folder_is_saved(self):
        r = self.cli("export-folder", str(self.shared))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(load_config()["export_dir"], str(self.shared))
        self.assertNotIn("cloud-synced", r.stdout)
        self.assertIn(f"Export folder: {self.shared}", self.cli("export-folder").stdout)

    def test_a_year_in_the_path_is_kept_and_not_created(self):
        r = self.cli("export-folder", str(self.shared / "{year}"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(load_config()["export_dir"], str(self.shared / "{year}"))
        self.assertIn("{year} stands for the year of each event", r.stdout)
        self.assertEqual(list(self.shared.iterdir()), [])

    def test_a_missing_folder_is_refused_and_not_created(self):
        for path in (self.tmp / "not here", self.tmp / "not here" / "{year}"):
            with self.subTest(path):
                r = self.cli("export-folder", str(path))
                self.assertEqual(r.returncode, 1)
                self.assertIn("is not an existing folder", r.stdout)
                self.assertFalse((self.tmp / "not here").exists())
                self.assertIsNone(load_config()["export_dir"])
        self.assertEqual(self.cli("export-folder", " ").returncode, 1)

    def test_a_cloud_synced_folder_says_it_will_upload(self):
        drive = self.home / "Library" / "CloudStorage" / "Drive" / "meetings"
        drive.mkdir(parents=True)
        r = self.cli("export-folder", str(drive / "{year}"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("cloud-synced: the audio and the transcript you export will be uploaded", r.stdout)


class ExportCommandTest(ExportCliCase):
    def test_export_into_the_year_folder(self):
        event = self.make_event()
        save_config({"export_dir": str(self.shared / "{year}"), "export_transcript_name": "逐字稿.txt",
                     "export_extra_folders": ["照片"]})
        r = self.cli("export")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        folder = self.shared / "2026" / "2026-01-15_weekly-seminar"
        self.assertIn(f"Exported: {folder}", r.stdout)
        self.assertRegex(r.stdout, r"2026-01-15_weekly-seminar\.m4a \(00:00:04, \d+\.\d MB\)")
        self.assertIn("逐字稿.txt (2 sections)", r.stdout)
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["2026-01-15_weekly-seminar.m4a", "照片", "逐字稿.txt"])
        self.assertEqual(read_meta(event)["exported_to"], str(folder))
        self.assertIn(f"Exported to: {folder}", self.cli("status").stdout)
        # Again: the same folder, not a second one.
        r = self.cli("export")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([p.name for p in (self.shared / "2026").iterdir()], ["2026-01-15_weekly-seminar"])

    def test_corrections_come_from_standard_input(self):
        self.make_event()
        r = self.cli("export", "--to", str(self.shared), "--fixes", stdin="Edeka => Etica\nNobody => Somebody\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Corrected: Edeka → Etica (1)", r.stdout)
        self.assertIn("Not found, so not corrected: Nobody", r.stdout)
        text = (self.shared / "2026-01-15_weekly-seminar" / "transcript.txt").read_text(encoding="utf-8")
        self.assertIn("Etica opened the talk.", text)
        self.assertIn("And the second point needs more data.", text)
        self.assertIn("Corrected terms: Edeka → Etica (1)", text)

    def test_corrections_that_cannot_be_read_stop_the_export(self):
        self.make_event()
        r = self.cli("export", "--to", str(self.shared), "--fixes", stdin="Edeka -> Etica\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("The corrections were not understood: line 1", r.stdout)
        self.assertEqual(list(self.shared.iterdir()), [])

    def test_summary_is_copied_only_with_the_flag(self):
        event = self.make_event()
        r = self.cli("export", "--to", str(self.shared), "--summary")
        self.assertEqual(r.returncode, 1)
        self.assertIn("No summary yet", r.stdout)
        self.assertEqual(list(self.shared.iterdir()), [])
        (event / "summary.md").write_text("# Summary\n", encoding="utf-8")
        folder = self.shared / "2026-01-15_weekly-seminar"
        self.assertEqual(self.cli("export", "--to", str(self.shared)).returncode, 0)
        self.assertFalse((folder / "summary.md").exists())
        r = self.cli("export", "--to", str(self.shared), "--summary")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((folder / "summary.md").read_text(encoding="utf-8"), "# Summary\n")

    def test_refused_without_a_recording_or_a_folder(self):
        r = self.cli("export")
        self.assertEqual(r.returncode, 1)
        self.assertIn("No recordings yet", r.stdout)
        self.make_event()
        r = self.cli("export")
        self.assertEqual(r.returncode, 1)
        self.assertIn("No export folder is set", r.stdout)

    def test_a_missing_export_folder_is_not_created(self):
        self.make_event()
        gone = self.tmp / "unplugged drive" / "meetings"
        save_config({"export_dir": str(gone / "{year}")})
        r = self.cli("export")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"The export folder is missing: {gone}", r.stdout)
        self.assertFalse((self.tmp / "unplugged drive").exists())

    def test_refused_until_the_transcript_is_finished(self):
        event = self.make_event()
        (event / ".state" / "done" / "seg_20260115_104402.done").unlink()
        r = self.cli("export", "--to", str(self.shared))
        self.assertEqual(r.returncode, 1)
        self.assertIn("The transcript is not finished yet (1 of 2 segments)", r.stdout)
        self.assertEqual(list(self.shared.iterdir()), [])


if __name__ == "__main__":
    unittest.main()

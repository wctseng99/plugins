from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from seatmate.paths import load_config
from tests.helpers import CLI_BIN, temp_home


class FolderCommandTest(unittest.TestCase):
    """`seatmate folder` with a private HOME, so the real ~/Seatmate is never touched."""

    def setUp(self):
        self._home = temp_home()
        self._home.__enter__()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home))

    def tearDown(self):
        self._tmp.cleanup()
        self._home.__exit__(None, None, None)

    def cli(self, *args, cwd=None):
        return subprocess.run([CLI_BIN, "folder", *args], cwd=cwd or self.tmp, env=self.env,
                              capture_output=True, text=True, timeout=30)

    def chosen(self):
        return load_config()["recordings_dir"]

    def test_shows_the_default_until_one_is_chosen(self):
        r = self.cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"Recordings folder: {self.home / 'Seatmate'}", r.stdout)
        self.assertIn("Not chosen yet", r.stdout)
        self.assertIn("seatmate folder --default", r.stdout)
        self.assertIsNone(self.chosen())
        self.assertFalse((self.home / "Seatmate").exists())

    def test_default_is_kept(self):
        r = self.cli("--default")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.chosen(), str(self.home / "Seatmate"))
        self.assertTrue((self.home / "Seatmate").is_dir())
        r = self.cli()
        self.assertIn(f"Recordings folder: {self.home / 'Seatmate'}", r.stdout)
        self.assertNotIn("Not chosen yet", r.stdout)

    def test_chosen_folder_is_created_and_saved(self):
        target = self.tmp / "會議 錄音" / "2026"
        r = self.cli(str(target))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"Recordings folder: {target}", r.stdout)
        self.assertIn("Earlier recordings stay where they are", r.stdout)
        self.assertTrue(target.is_dir())
        self.assertEqual(self.chosen(), str(target))

    def test_tilde_and_relative_paths(self):
        self.assertEqual(self.cli("~/My Recordings").returncode, 0)
        self.assertEqual(self.chosen(), str(self.home / "My Recordings"))
        work = self.tmp / "work"
        work.mkdir()
        self.assertEqual(self.cli("talks", cwd=work).returncode, 0)
        self.assertEqual(Path(self.chosen()).resolve(), (work / "talks").resolve())
        self.assertTrue(Path(self.chosen()).is_absolute())

    def test_git_folder_needs_accept_location(self):
        repo = self.tmp / "repo"
        (repo / ".git").mkdir(parents=True)
        r = self.cli(str(repo / "recordings"))
        self.assertEqual(r.returncode, 3)
        self.assertIn("git repository", r.stdout)
        self.assertIn("--accept-location", r.stdout)
        self.assertIsNone(self.chosen())
        self.assertEqual([p.name for p in repo.iterdir()], [".git"])
        r = self.cli(str(repo / "recordings"), "--accept-location")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.chosen(), str(repo / "recordings"))

    def test_cloud_and_documents_folders_warn(self):
        for parts, needle in ((("Library", "Mobile Documents", "talks"), "iCloud"),
                              (("Library", "CloudStorage", "Dropbox", "talks"), "cloud-synced"),
                              (("Documents", "talks"), "may be uploaded")):
            r = self.cli(str(self.home.joinpath(*parts)))
            self.assertEqual(r.returncode, 3, parts)
            self.assertIn(needle, r.stdout)
        self.assertIsNone(self.chosen())

    def test_default_in_a_home_kept_in_git_warns(self):
        (self.home / ".git").mkdir()
        self.assertEqual(self.cli("--default").returncode, 3)
        self.assertIsNone(self.chosen())
        self.assertEqual(self.cli("--default", "--accept-location").returncode, 0)
        self.assertEqual(self.chosen(), str(self.home / "Seatmate"))

    def test_rejects_a_file_an_empty_path_and_both(self):
        a_file = self.tmp / "notes.txt"
        a_file.write_text("x", encoding="utf-8")
        for args, needle in (((str(a_file),), "is a file"), (("",), "empty"), (("x", "--default"), "not both")):
            r = self.cli(*args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn(needle, r.stdout)
        self.assertIsNone(self.chosen())

    def test_other_settings_are_kept(self):
        from seatmate.paths import save_config
        save_config({"default_lang": "zh"})
        self.assertEqual(self.cli("--default").returncode, 0)
        cfg = load_config()
        self.assertEqual(cfg["default_lang"], "zh")
        stored = json.loads((Path(os.environ["SEATMATE_HOME"]) / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(set(stored), {"default_lang", "recordings_dir"})


if __name__ == "__main__":
    unittest.main()

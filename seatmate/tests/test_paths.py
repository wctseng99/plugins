from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.helpers import CLI_BIN, temp_home


class PathsTest(unittest.TestCase):
    def test_home_env_override(self):
        from seatmate.paths import app_home
        with temp_home() as h:
            self.assertEqual(app_home(), h)

    def test_defaults_when_no_config(self):
        from seatmate.paths import DEFAULTS, load_config
        with temp_home():
            self.assertEqual(load_config(), DEFAULTS)
        self.assertEqual(DEFAULTS, {
            "model_path": None, "tokenizer_path": None, "default_lang": "auto",
            "segment_seconds": 120, "silence_db": -50.0, "silence_minutes": 20,
            "max_hours": 4, "poll_seconds": 10, "recordings_dir": None,
            "export_dir": None, "export_transcript_name": "transcript.txt", "export_summary_name": "summary.md",
            "export_extra_folders": [], "export_audio_kbps": 32,
        })

    def test_recordings_folder_defaults_to_seatmate_in_home(self):
        from seatmate.paths import DEFAULTS, recordings_chosen, recordings_dir
        home = Path("/Users/someone")
        self.assertEqual(recordings_dir(DEFAULTS, home), home / "Seatmate")
        self.assertFalse(recordings_chosen(DEFAULTS))

    def test_recordings_folder_chosen(self):
        from seatmate.paths import load_config, recordings_chosen, recordings_dir, save_config
        with temp_home() as h:
            save_config({"recordings_dir": str(h / "會議 錄音")})
            cfg = load_config()
            self.assertEqual(recordings_dir(cfg, Path("/Users/someone")), h / "會議 錄音")
            self.assertTrue(recordings_chosen(cfg))

    def test_save_merges(self):
        from seatmate.paths import load_config, save_config
        with temp_home():
            save_config({"default_lang": "en"})
            cfg = load_config()
            self.assertEqual(cfg["default_lang"], "en")
            self.assertEqual(cfg["segment_seconds"], 120)

    def test_active_roundtrip(self):
        from seatmate.paths import get_active, set_active
        with temp_home() as h:
            p = h / "2026-12-14_專題 研討會"
            set_active(p)
            self.assertEqual(get_active(), p)
            set_active(None)
            self.assertIsNone(get_active())


class CliVersionTest(unittest.TestCase):
    def test_cli_version(self):
        r = subprocess.run([CLI_BIN, "--version"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "seatmate 0.6.0")

    def test_cli_version_via_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            link = Path(d) / "seatmate"
            os.symlink(CLI_BIN, link)
            r = subprocess.run([str(link), "--version"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), "seatmate 0.6.0")


if __name__ == "__main__":
    unittest.main()


class MigrateLegacyHomeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.old = self.tmp / "meeting-scribe"
        self.new = self.tmp / "seatmate"

    def tearDown(self):
        self._tmp.cleanup()

    def test_moves_old_home_and_rewrites_paths(self):
        import json
        from seatmate.paths import migrate_legacy_home
        (self.old / "bin").mkdir(parents=True)
        (self.old / "bin" / "scribe-rec-abc12345").write_text("old binary")
        (self.old / "active").write_text("/Users/x/Desktop/meeting-recordings/2026-12-14_會議")
        (self.old / "config.json").write_text(json.dumps({
            "model_path": str(self.old / "models" / "m"), "tokenizer_path": str(self.old / "models"),
            "default_lang": "en"}))
        self.assertTrue(migrate_legacy_home(self.new, self.old))
        self.assertFalse(self.old.exists())
        cfg = json.loads((self.new / "config.json").read_text())
        self.assertEqual(cfg["model_path"], str(self.new / "models" / "m"))
        self.assertEqual(cfg["tokenizer_path"], str(self.new / "models"))
        self.assertEqual(cfg["default_lang"], "en")
        self.assertEqual((self.new / "active").read_text(), "/Users/x/Desktop/meeting-recordings/2026-12-14_會議")
        self.assertEqual(list((self.new / "bin").glob("scribe-rec-*")), [])

    def test_keeps_config_paths_outside_old_home(self):
        import json
        from seatmate.paths import migrate_legacy_home
        self.old.mkdir()
        mac = "/Users/x/Library/Application Support/MacWhisper/models/whisperkit"
        (self.old / "config.json").write_text(json.dumps({"tokenizer_path": mac}))
        self.assertTrue(migrate_legacy_home(self.new, self.old))
        self.assertEqual(json.loads((self.new / "config.json").read_text())["tokenizer_path"], mac)

    def test_skips_when_new_home_has_settings(self):
        from seatmate.paths import migrate_legacy_home
        self.old.mkdir()
        self.new.mkdir()
        (self.new / "config.json").write_text("{}")
        self.assertFalse(migrate_legacy_home(self.new, self.old))
        self.assertTrue(self.old.exists())

    def test_skips_without_old_home(self):
        from seatmate.paths import migrate_legacy_home
        self.assertFalse(migrate_legacy_home(self.new, self.old))
        self.assertFalse(self.new.exists())


class MigrateIntoEmptyFolderTest(unittest.TestCase):
    def test_empty_new_folder_does_not_block_migration(self):
        from seatmate.paths import migrate_legacy_home
        with tempfile.TemporaryDirectory() as d:
            old, new = Path(d) / "meeting-scribe", Path(d) / "seatmate"
            old.mkdir()
            (old / "active").write_text("/somewhere/event")
            new.mkdir()
            self.assertTrue(migrate_legacy_home(new, old))
            self.assertEqual((new / "active").read_text(), "/somewhere/event")
            self.assertFalse(old.exists())


class MigrateFromEitherOldNameTest(unittest.TestCase):
    """The plugin was meeting-scribe (0.1.x), then meeting-notes (0.2.x), and is seatmate from 0.3.0."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.parent = Path(self._tmp.name)
        self.new = self.parent / "seatmate"

    def tearDown(self):
        self._tmp.cleanup()

    def test_moves_a_meeting_notes_home_and_drops_its_recorder(self):
        from seatmate.paths import migrate_any_legacy_home
        old = self.parent / "meeting-notes"
        (old / "bin").mkdir(parents=True)
        (old / "bin" / "meeting-notes-rec-abc12345").write_text("old binary")
        (old / "active").write_text("/somewhere/event")
        self.assertTrue(migrate_any_legacy_home(self.new, self.parent))
        self.assertFalse(old.exists())
        self.assertEqual((self.new / "active").read_text(), "/somewhere/event")
        self.assertEqual(list((self.new / "bin").iterdir()), [])

    def test_prefers_the_most_recent_old_name(self):
        from seatmate.paths import migrate_any_legacy_home
        for name in ("meeting-notes", "meeting-scribe"):
            (self.parent / name).mkdir()
            (self.parent / name / "active").write_text(name)
        self.assertTrue(migrate_any_legacy_home(self.new, self.parent))
        self.assertEqual((self.new / "active").read_text(), "meeting-notes")
        self.assertTrue((self.parent / "meeting-scribe").exists())

    def test_falls_back_to_the_oldest_name(self):
        from seatmate.paths import migrate_any_legacy_home
        (self.parent / "meeting-scribe").mkdir()
        (self.parent / "meeting-scribe" / "active").write_text("scribe")
        self.assertTrue(migrate_any_legacy_home(self.new, self.parent))
        self.assertEqual((self.new / "active").read_text(), "scribe")

    def test_nothing_to_move(self):
        from seatmate.paths import migrate_any_legacy_home
        self.assertFalse(migrate_any_legacy_home(self.new, self.parent))
        self.assertFalse(self.new.exists())


class TestsNeverTouchRealHomeTest(unittest.TestCase):
    def test_suite_runs_with_a_private_home(self):
        from seatmate.paths import app_home
        real = Path.home() / "Library" / "Application Support" / "seatmate"
        self.assertNotEqual(app_home().resolve(), real.resolve())

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from seatmate import doctor
from seatmate.doctor import (check_arch, check_device, check_memory, check_model, check_recorder,
                           check_recordings, check_tools, download_model, install_link, mic_level_check,
                           refresh_link)
from seatmate.models import MACWHISPER_MODEL, MACWHISPER_TOKENIZER, resolve_model
from seatmate.paths import load_config
from tests.helpers import temp_home


class ChecksTest(unittest.TestCase):
    def test_arch(self):
        self.assertTrue(check_arch("arm64").ok)
        c = check_arch("x86_64")
        self.assertFalse(c.ok)
        self.assertTrue(c.required)
        self.assertIn("Apple silicon", c.message)

    def test_tools_missing(self):
        checks = check_tools(which=lambda name: "/opt/homebrew/bin/ffmpeg" if name == "ffmpeg" else None)
        failed = [c for c in checks if not c.ok]
        self.assertEqual(len(failed), 2)
        fixes = " ".join(c.fix for c in failed)
        self.assertIn("brew install whisperkit-cli", fixes)
        self.assertIn("brew install opencc", fixes)

    def test_recordings_folder(self):
        home = Path("/Users/someone")
        c = check_recordings({"recordings_dir": None}, home)
        self.assertTrue(c.ok)
        self.assertFalse(c.required)
        self.assertIn("/Users/someone/Seatmate", c.message)
        self.assertIn("not chosen yet", c.message)
        self.assertIn("seatmate folder --default", c.message)
        c = check_recordings({"recordings_dir": "/Volumes/Talks"}, home)
        self.assertTrue(c.ok)
        self.assertEqual(c.message, "Recordings folder: /Volumes/Talks")

    def test_model_from_config(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            cfg = {"model_path": d, "tokenizer_path": d}
            self.assertTrue(check_model(cfg, Path(d) / "home").ok)

    def test_model_macwhisper(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / MACWHISPER_MODEL).mkdir(parents=True)
            cfg = {"model_path": None, "tokenizer_path": None}
            self.assertTrue(check_model(cfg, home).ok)
            self.assertEqual(resolve_model(cfg, home), (home / MACWHISPER_MODEL, home / MACWHISPER_TOKENIZER))

    def test_model_missing(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            c = check_model({"model_path": None, "tokenizer_path": None}, Path(d))
            self.assertFalse(c.ok)
            self.assertIn("1.5 GB", c.message)
            self.assertIn("seatmate doctor --download-model", c.fix)

    def test_device(self):
        self.assertFalse(check_device(None).ok)
        c = check_device("Someone’s iPhone麥克風")
        self.assertTrue(c.ok)
        self.assertIn("iPhone", c.message)

    def test_mic_level(self):
        with mock.patch("seatmate.doctor.mean_volume_db", return_value=-70.0):
            c = mic_level_check("Mac", record=lambda seconds: Path("/x.wav"))
        self.assertFalse(c.ok)
        self.assertIn("Microphone access", c.message)
        with mock.patch("seatmate.doctor.mean_volume_db", return_value=-35.0):
            self.assertTrue(mic_level_check("Mac", record=lambda seconds: Path("/x.wav")).ok)

    def listen(self, volumes, wait, record=None):
        """Run the check on a clock that only the samples move: (the check, samples taken, times told to wait)."""
        clock, taken, told = [0.0], [], []

        def sample(seconds):
            clock[0] += seconds
            taken.append(seconds)
            return Path("/x.wav")

        with mock.patch("seatmate.doctor.time.monotonic", side_effect=lambda: clock[0]), \
                mock.patch("seatmate.doctor.mean_volume_db", side_effect=volumes):
            c = mic_level_check("Mac", record=record or sample, wait=wait, waiting=lambda: told.append(clock[0]))
        return c, len(taken), told

    def test_mic_level_waits_for_the_answer_to_the_access_dialog(self):
        """macOS asks for microphone access during the first sample, and the user allows it a few seconds later."""
        c, samples, told = self.listen([float("-inf"), -91.0, -30.0, -30.0], wait=30)
        self.assertTrue(c.ok)
        self.assertIn("mean -30.0 dB", c.message)
        self.assertEqual(samples, 3)  # it stops at the first sample with sound
        self.assertEqual(told, [3.0])  # said once, after the first sample

    def test_mic_level_gives_up_after_the_wait(self):
        c, samples, told = self.listen(lambda wav: -91.0, wait=30)
        self.assertFalse(c.ok)
        self.assertIn("mean -91.0 dB", c.message)
        self.assertEqual(samples, 11)  # the first, and those that fit in the 30 seconds after it
        self.assertEqual(len(told), 1)

    def test_mic_level_takes_one_sample_without_a_wait(self):
        c, samples, told = self.listen(lambda wav: -91.0, wait=0)
        self.assertFalse(c.ok)
        self.assertEqual((samples, told), (1, []))

    def test_mic_level_stops_when_access_is_switched_off(self):
        calls = []
        c, _, told = self.listen([], wait=30, record=lambda seconds: calls.append(seconds))
        self.assertFalse(c.ok)
        self.assertIn("Microphone access may be off", c.message)
        self.assertEqual((len(calls), told), (1, []))

    def test_memory(self):
        small = check_memory(8 * 2**30)
        self.assertTrue(small.ok)
        self.assertFalse(small.required)
        self.assertIn("smaller model", small.message)
        self.assertNotIn("smaller model", check_memory(16 * 2**30).message)

    def test_recorder(self):
        self.assertTrue(check_recorder(build=lambda: Path("/b/seatmate-rec-x")).ok)

        def broken():
            raise RuntimeError("no swiftc")

        c = check_recorder(build=broken)
        self.assertFalse(c.ok)
        self.assertIn("xcode-select --install", c.fix)


class RecordSampleTest(unittest.TestCase):
    """One sample of the microphone test, with a small program in place of the recorder."""

    # Like the recorder: it writes a file and goes on until it is interrupted.
    RECORDS = ("import os, signal, sys, time\n"
               "signal.signal(signal.SIGINT, lambda *a: sys.exit(0))\n"
               "open(os.path.join(sys.argv[1], 'pid'), 'w').write(str(os.getpid()))\n"
               "open(os.path.join(sys.argv[1], 'seg_1.wav'), 'w').close()\n"
               "time.sleep(60)\n")

    def sample(self, program, seconds=1):
        """(the file `_record_sample` returned, the seconds it took, the folder the recorder wrote to)."""
        folders = []

        def cmd(out, segment_seconds):
            folders.append(out)
            self.addCleanup(shutil.rmtree, out, True)
            return [sys.executable, "-c", program, str(out)]

        started = time.monotonic()
        with mock.patch("seatmate.doctor.recording_cmd", side_effect=cmd):
            wav = doctor._record_sample(seconds)
        return wav, time.monotonic() - started, folders[0]

    def test_the_recorder_is_stopped_after_the_sample(self):
        wav, took, folder = self.sample(self.RECORDS)
        self.assertEqual(wav, folder / "seg_1.wav")
        self.assertTrue(wav.exists())
        self.assertLess(took, 8)
        with self.assertRaises(ProcessLookupError):
            os.kill(int((folder / "pid").read_text()), 0)

    def test_no_access_ends_the_sample_at_once(self):
        wav, took, folder = self.sample(f"raise SystemExit({doctor.NO_ACCESS})", seconds=20)
        self.assertIsNone(wav)
        self.assertLess(took, 10)
        self.assertFalse(folder.exists())

    def test_a_recorder_that_ends_for_another_reason_is_a_sample_without_sound(self):
        wav, took, folder = self.sample("raise SystemExit(1)")
        self.assertEqual(wav.parent, folder)
        self.assertFalse(wav.exists())
        self.assertGreaterEqual(took, 1)  # the whole time, so that samples in a row do not spin


class InstallLinkTest(unittest.TestCase):
    def test_install_link(self):
        with tempfile.TemporaryDirectory() as d:
            brew_bin, target = Path(d) / "bin", Path(d) / "plugin" / "seatmate"
            brew_bin.mkdir(); target.parent.mkdir(); target.write_text("x")
            link = install_link(target, brew_bin)
            self.assertEqual(link, brew_bin / "seatmate")
            self.assertEqual(os.readlink(link), str(target))
            self.assertEqual(install_link(target, brew_bin), link)  # already correct: fine
            (brew_bin / "seatmate").unlink()
            (brew_bin / "seatmate").write_text("someone else's")
            with self.assertRaises(FileExistsError):
                install_link(target, brew_bin)


class InstallLinkUpdateTest(unittest.TestCase):
    def test_replaces_own_old_or_dangling_link(self):
        with tempfile.TemporaryDirectory() as d:
            brew_bin, target = Path(d) / "bin", Path(d) / "new" / "seatmate" / "bin" / "seatmate"
            brew_bin.mkdir(); target.parent.mkdir(parents=True); target.write_text("x")
            os.symlink("/gone/seatmate/0.0.9/plugins/seatmate/bin/seatmate", brew_bin / "seatmate")
            link = install_link(target, brew_bin)
            self.assertEqual(os.readlink(link), str(target))

    def test_keeps_foreign_link(self):
        with tempfile.TemporaryDirectory() as d:
            brew_bin, target, other = Path(d) / "bin", Path(d) / "t" / "seatmate", Path(d) / "other-tool"
            brew_bin.mkdir(); target.parent.mkdir(); target.write_text("x"); other.write_text("y")
            os.symlink(other, brew_bin / "seatmate")
            with self.assertRaises(FileExistsError):
                install_link(target, brew_bin)


class RefreshLinkTest(unittest.TestCase):
    """The installed command after a plugin update: <store>/<version>/bin/seatmate, one folder per version."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.brew_bin = self.tmp / "brew" / "bin"
        self.brew_bin.mkdir(parents=True)
        self.link = self.brew_bin / "seatmate"
        self.old, self.new, self.newer = (self.copy(v) for v in ("1.9.0", "1.10.0", "2.0.0"))

    def tearDown(self):
        self._tmp.cleanup()

    def copy(self, version, store="store"):
        target = self.tmp / store / version / "bin" / "seatmate"
        target.parent.mkdir(parents=True)
        target.write_text("x")
        return target

    def refresh(self):
        return refresh_link(self.new, [self.tmp / "no such folder", self.brew_bin])

    def test_a_link_to_an_older_version_moves_to_this_one(self):
        os.symlink(self.old, self.link)
        self.assertEqual(self.refresh(), self.link)
        self.assertEqual(os.readlink(self.link), str(self.new))
        self.assertEqual([p.name for p in self.brew_bin.iterdir()], ["seatmate"])
        self.assertIsNone(self.refresh())  # already this version: nothing to do

    def test_a_link_to_a_newer_version_is_not_moved_back(self):
        os.symlink(self.newer, self.link)
        self.assertIsNone(self.refresh())
        self.assertEqual(os.readlink(self.link), str(self.newer))

    def test_a_link_to_a_version_that_is_gone_is_repaired(self):
        self.newer.unlink()
        os.symlink(self.newer, self.link)
        self.assertEqual(self.refresh(), self.link)
        self.assertEqual(os.readlink(self.link), str(self.new))

    def test_no_command_is_created_when_none_was_installed(self):
        self.assertIsNone(self.refresh())
        self.assertFalse(self.link.exists())

    def test_what_is_not_this_plugins_older_version_is_left_alone(self):
        checkout = self.copy("seatmate", store="projects")  # a development copy, linked on purpose
        other = self.tmp / "other-tool"
        other.write_text("y")
        for target in (checkout, other, Path("../store/1.9.0/bin/seatmate"), self.copy("nightly")):
            os.symlink(target, self.link)
            self.assertIsNone(self.refresh(), target)
            self.assertEqual(os.readlink(self.link), str(target))
            self.link.unlink()
        self.link.write_text("someone else's")
        self.assertIsNone(self.refresh())
        self.assertEqual(self.link.read_text(), "someone else's")

    def test_a_folder_that_cannot_be_written_changes_nothing(self):
        os.symlink(self.old, self.link)
        os.chmod(self.brew_bin, stat.S_IRUSR | stat.S_IXUSR)
        try:
            self.assertIsNone(self.refresh())
            self.assertEqual(os.readlink(self.link), str(self.old))
        finally:
            os.chmod(self.brew_bin, stat.S_IRWXU)

    def test_the_folders_to_look_in_need_no_brew_call(self):
        with mock.patch.dict(os.environ, {"PATH": f"{self.brew_bin}:/usr/bin"}):
            self.link.write_text("#!/bin/sh\n")
            os.chmod(self.link, stat.S_IRWXU)
            self.assertEqual(doctor.link_folders(), [self.brew_bin, Path("/opt/homebrew/bin")])
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin"}):
            self.assertEqual(doctor.link_folders(), [Path("/opt/homebrew/bin")])


class DownloadModelTest(unittest.TestCase):
    def test_download_model_saves_config(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "fake-whisperkit"
            fake.write_text(
                "#!/bin/sh\n"
                "while [ $# -gt 0 ]; do case $1 in --download-model-path) dest=$2;; --model) model=$2;; esac; shift; done\n"
                "mkdir -p \"$dest/models/argmaxinc/whisperkit-coreml/openai_whisper-$model\"\n")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            dest = Path(d) / "models"
            with mock.patch.dict(os.environ, {"SEATMATE_WHISPER": str(fake)}):
                self.assertEqual(download_model(dest, model="tiny"), 0)
            cfg = load_config()
            self.assertEqual(cfg["model_path"], str(dest / "models/argmaxinc/whisperkit-coreml/openai_whisper-tiny"))
            self.assertEqual(cfg["tokenizer_path"], str(dest))
            self.assertFalse((dest / "silence.wav").exists())


if __name__ == "__main__":
    unittest.main()

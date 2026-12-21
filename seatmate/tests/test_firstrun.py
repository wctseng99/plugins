from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from seatmate import doctor, firstrun
from seatmate.models import MODEL_DIR_NAME
from seatmate.paths import save_config
from seatmate.recorder import recorder_bin_dir, recorder_path
from seatmate.speakers import MODEL_FOLDER, MODEL_PARTS
from tests.helpers import CLI_BIN, make_wav, temp_home

SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"  # a Mac with nothing from Homebrew

# Stands in for Homebrew: "installs" a tool by writing a small script of that name next to itself.
FAKE_BREW = r"""#!/bin/sh
here=$(dirname "$0")
echo "$@" >> "$here/brew.calls"
[ -n "$FAKE_BREW_FAIL" ] && { echo "Error: no bottle available" >&2; exit 1; }
[ "$1" = install ] || exit 0
shift
for tool; do
  case $tool in
    ffmpeg) printf '#!/bin/sh\nfor a; do last=$a; done\n: > "$last"\n' > "$here/$tool" ;;
    whisperkit-cli) cat > "$here/$tool" <<'EOS'
#!/bin/sh
cmd=$1
while [ $# -gt 0 ]; do case $1 in --download-model-path) dest=$2;; --model) model=$2;; esac; shift; done
if [ "$cmd" = diarize ]; then
  [ -n "$FAKE_SPEAKER_FAIL" ] && exit 1
  for part in speaker_segmenter speaker_embedder speaker_clusterer; do
    mkdir -p "$dest/models/argmaxinc/speakerkit-coreml/$part"
  done
else
  [ -n "$FAKE_MODEL_FAIL" ] && { echo "network is down" >&2; exit 1; }
  echo "downloading the model"
  mkdir -p "$dest/models/argmaxinc/whisperkit-coreml/openai_whisper-$model"
fi
EOS
    ;;
    *) printf '#!/bin/sh\nexit 0\n' > "$here/$tool" ;;
  esac
  chmod +x "$here/$tool"
done
"""


def make_ready(home: Path, user_home: Path) -> dict:
    """Settings and files of a Mac where everything but the Homebrew tools is in place."""
    model = home / "models" / "models" / "argmaxinc" / "whisperkit-coreml" / MODEL_DIR_NAME
    model.mkdir(parents=True)
    for part in MODEL_PARTS:
        (home / "models" / MODEL_FOLDER / part).mkdir(parents=True)
    exe = recorder_path(recorder_bin_dir())
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text("#!/bin/sh\n")
    return {"model_path": None, "tokenizer_path": None}


class PlanTest(unittest.TestCase):
    def test_a_new_mac_needs_everything(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            steps = firstrun.plan({"model_path": None, "tokenizer_path": None}, Path(d), which=lambda name: None)
            self.assertEqual([s.key for s in steps], ["tools", "recorder", "model", "speaker_model", "mic"])
            self.assertEqual([s.key for s in steps if s.needed], ["tools", "model"])
            text = " ".join(s.text for s in steps)
            for must in ("ffmpeg, whisperkit-cli, opencc", "about 1.5 GB", "about 11 MB", "3 seconds",
                         "allow microphone access", "nothing is kept"):
                self.assertIn(must, text)
            self.assertTrue(firstrun.needs_homebrew(which=lambda name: None))
            self.assertFalse(firstrun.needs_homebrew(which=lambda name: "/opt/homebrew/bin/brew" if name == "brew" else None))

    def test_only_what_is_missing(self):
        with temp_home() as home, tempfile.TemporaryDirectory() as d:
            cfg = make_ready(home, Path(d))
            have = lambda name: None if name == "opencc" else f"/opt/homebrew/bin/{name}"  # noqa: E731
            with mock.patch.dict(os.environ):
                os.environ.pop("SEATMATE_WHISPER", None)
                steps = firstrun.plan(cfg, Path(d), which=have)
                self.assertEqual([s.key for s in steps], ["tools", "mic"])
                self.assertIn("Install with Homebrew: opencc", steps[0].text)
                self.assertEqual(firstrun.plan(cfg, Path(d), mic_test=False, which=lambda name: f"/x/{name}"), [])
                self.assertFalse(firstrun.needs_homebrew(which=lambda name: f"/x/{name}"))

    def test_a_stand_in_for_whisperkit_counts(self):
        with mock.patch.dict(os.environ, {"SEATMATE_WHISPER": "/tmp/fake-whisper"}):
            self.assertEqual(firstrun.missing_tools(which=lambda name: name if name.startswith("/tmp/") else None),
                             ["ffmpeg", "opencc"])


class MicStepTest(unittest.TestCase):
    """The microphone test is the last step: everything else is in place when it runs."""

    def run_mic(self, check):
        with temp_home() as home, tempfile.TemporaryDirectory() as d, \
                mock.patch.object(firstrun, "missing_tools", return_value=[]), \
                mock.patch.object(firstrun, "default_input_device", return_value="Built-in Microphone"), \
                mock.patch.object(doctor, "mic_level_check", return_value=check) as level, \
                mock.patch.object(Path, "home", return_value=Path(d)), \
                mock.patch("builtins.print") as out:
            make_ready(home, Path(d))
            code = firstrun.run([firstrun.Step("mic", "Record 3 seconds", False)])
            self.checked = firstrun.mic_checked()
        self.assertEqual(level.call_args.kwargs["wait"], 30)  # time to answer macOS's access dialog
        return code, "\n".join(" ".join(str(a) for a in call.args) for call in out.call_args_list)

    def test_sound(self):
        code, text = self.run_mic(doctor.Check("mic", True, True, "Microphone is picking up sound (mean -30.0 dB)", ""))
        self.assertEqual(code, 0)
        self.assertIn("picking up sound", text)
        self.assertIn(firstrun.READY, text)
        self.assertTrue(self.checked)

    def test_no_sound(self):
        code, text = self.run_mic(doctor.Check("mic", False, True, "Microphone is picking up almost no sound",
                                               "System Settings → Privacy & Security → Microphone"))
        self.assertEqual(code, 1)
        self.assertIn("Privacy & Security", text)
        self.assertIn("Almost ready", text)
        self.assertIn("seatmate setup --yes again", text)
        self.assertNotIn(firstrun.READY, text)
        self.assertFalse(self.checked)

    def test_while_it_waits_it_says_what_to_do(self):
        with mock.patch("builtins.print") as out:
            firstrun._still_listening()
        said = out.call_args.args[0]
        self.assertIn("click Allow", said)
        self.assertIn("up to 30 seconds", said)


class SetupCommandTest(unittest.TestCase):
    """`seatmate setup` on a Mac that has nothing yet, with a stand-in for Homebrew."""

    def setUp(self):
        self._home = temp_home()
        self.home = self._home.__enter__()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.user_home = self.tmp / "home"
        self.user_home.mkdir()
        exe = recorder_path(recorder_bin_dir())  # compiling the real one is the recorder tests' job
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\n")
        self.env = {"SEATMATE_HOME": str(self.home), "HOME": str(self.user_home), "PATH": SYSTEM_PATH,
                    "SEATMATE_NO_NOTIFY": "1", "SEATMATE_BREW_BIN": str(self.tmp / "no-homebrew")}

    def tearDown(self):
        self._tmp.cleanup()
        self._home.__exit__(None, None, None)

    def with_brew(self, **extra):
        brew = self.bin / "brew"
        brew.write_text(FAKE_BREW)
        brew.chmod(brew.stat().st_mode | stat.S_IEXEC)
        return dict(self.env, PATH=f"{self.bin}:{SYSTEM_PATH}", **extra)

    def cli(self, *args, env=None):
        return subprocess.run([CLI_BIN, *args], env=env or self.env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=120)

    def brew_calls(self):
        calls = self.bin / "brew.calls"
        return calls.read_text().splitlines() if calls.exists() else []

    def test_without_homebrew_the_user_installs_it(self):
        for args in (("setup",), ("setup", "--yes")):
            r = self.cli(*args)
            self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
            self.assertIn("not set up on this Mac yet", r.stdout)
            self.assertIn("First install Homebrew yourself", r.stdout)
            self.assertIn(doctor.BREW_INSTALL, r.stdout)
            self.assertIn("run seatmate setup again", r.stdout)
            self.assertNotIn("To go ahead", r.stdout)
            self.assertEqual(r.stderr, "")

    def test_the_plan_changes_nothing(self):
        env = self.with_brew()
        r = self.cli("setup", env=env)
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        for must in ("Setting it up will:", "1. Install with Homebrew: ffmpeg, whisperkit-cli, opencc",
                     "2. Download the speech model", "about 1.5 GB", "microphone", "5 to 15 minutes",
                     "Everything stays on this Mac", "To go ahead: seatmate setup --yes",
                     f"Recordings folder: {self.user_home / 'Seatmate'}", "Not chosen yet"):
            self.assertIn(must, r.stdout)
        self.assertNotIn("Homebrew yourself", r.stdout)
        self.assertEqual(self.brew_calls(), [])
        self.assertFalse((self.home / "config.json").exists())
        self.assertFalse((self.user_home / "Seatmate").exists())

    def test_one_yes_does_everything(self):
        env = self.with_brew()
        r = self.cli("setup", "--yes", "--no-mic-test", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.brew_calls(), ["install ffmpeg whisperkit-cli opencc"])
        self.assertIn("[1/3] Install with Homebrew", r.stdout)
        self.assertIn("[3/3] Download the model that tells speakers apart", r.stdout)
        self.assertEqual(r.stdout.strip().splitlines()[-1], firstrun.READY)
        self.assertNotIn("downloading the model", r.stdout)  # long output goes to the log, not to Claude
        self.assertIn("downloading the model", (self.home / "setup.log").read_text())
        cfg = json.loads((self.home / "config.json").read_text())
        self.assertTrue(Path(cfg["model_path"]).is_dir())
        self.assertTrue((self.home / "models" / MODEL_FOLDER / "speaker_segmenter").is_dir())
        # afterwards there is nothing left to do, and the tools are not installed twice
        r = self.cli("setup", "--no-mic-test", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], "Seatmate is ready to record.")
        self.assertIn("Recordings folder:", r.stdout)
        self.assertNotIn("has not been finished", r.stdout)
        r = self.cli("setup", "--yes", "--no-mic-test", env=env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, firstrun.READY))
        self.assertEqual(len(self.brew_calls()), 1)

    def test_a_mac_that_can_record_is_still_offered_the_microphone_test(self):
        """Tools and a speech model are there, but the setup never tried the microphone on this Mac."""
        env = self.with_brew()
        self.assertEqual(self.cli("setup", "--yes", "--no-mic-test", env=env).returncode, 0)
        shutil.rmtree(self.home / "models" / MODEL_FOLDER)
        r = self.cli("setup", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)  # it can record: nothing holds a recording up
        lines = r.stdout.splitlines()
        self.assertEqual(lines[:2], ["Seatmate is ready to record.",
                                     "The first setup has not been finished on this Mac. Finishing it will:"])
        self.assertIn("  1. Download the model that tells speakers apart (about 11 MB)", lines)
        self.assertIn("  2. Record 3 seconds to test the microphone", r.stdout)
        self.assertIn("To go ahead: seatmate setup --yes", lines)
        self.assertIn("Recordings folder:", r.stdout)
        for must_not in ("not set up", "5 to 15 minutes", "Homebrew"):
            self.assertNotIn(must_not, r.stdout)
        self.assertFalse((self.home / "models" / MODEL_FOLDER).exists())  # the plan changes nothing
        # once a recording has been started here, macOS has asked: nothing is offered at each start
        (self.home / "active").write_text(str(self.tmp / "2026-01-05_demo"))
        r = self.cli("setup", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], "Seatmate is ready to record.")
        self.assertNotIn("has not been finished", r.stdout)
        self.assertNotIn("To go ahead", r.stdout)

    def test_homebrew_that_is_not_on_the_path_yet(self):
        """Right after Homebrew is installed, the session that is already open does not have it on PATH."""
        env = dict(self.with_brew(), PATH=SYSTEM_PATH, SEATMATE_BREW_BIN=str(self.bin))
        r = self.cli("setup", env=env)
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertNotIn("Homebrew yourself", r.stdout)
        r = self.cli("setup", "--yes", "--no-mic-test", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.brew_calls(), ["install ffmpeg whisperkit-cli opencc"])
        self.assertEqual(self.cli("setup", env=env).returncode, 0)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg for the test tone")
    def test_the_microphone_step_with_a_test_input(self):
        """The whole setup, microphone test included, with a tone in place of the microphone."""
        env = self.with_brew(SEATMATE_FFMPEG_INPUT="-re -f lavfi -i sine=frequency=440:sample_rate=48000")
        os.symlink(shutil.which("ffmpeg"), self.bin / "ffmpeg")
        r = self.cli("setup", env=env)
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("1. Install with Homebrew: whisperkit-cli, opencc", r.stdout)
        self.assertIn("4. Record 3 seconds to test the microphone", r.stdout)
        r = self.cli("setup", "--yes", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Microphone (test input) is picking up sound", r.stdout)
        self.assertNotIn("No sound yet", r.stdout)
        self.assertEqual(r.stdout.strip().splitlines()[-1], firstrun.READY)
        self.assertEqual(self.brew_calls(), ["install whisperkit-cli opencc"])
        # the microphone has been tried, so the setup is finished
        r = self.cli("setup", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("has not been finished", r.stdout)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg for the test input")
    def test_the_microphone_step_waits_for_microphone_access(self):
        """No sound at first, as while macOS asks for microphone access; sound once the user has allowed it."""
        heard = self.tmp / "heard.wav"
        make_wav(heard, 2, "silence")
        tone = make_wav(self.tmp / "tone.wav", 2)
        env = self.with_brew(SEATMATE_FFMPEG_INPUT=f"-re -stream_loop -1 -i {heard}")
        os.symlink(shutil.which("ffmpeg"), self.bin / "ffmpeg")
        self.assertEqual(self.cli("setup", "--yes", "--no-mic-test", env=env).returncode, 0)
        p = subprocess.Popen([CLI_BIN, "setup", "--yes"], env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(p.kill)
        said = ""
        for line in p.stdout:
            said += line
            if "No sound yet" in line:
                os.replace(tone, heard)  # the user clicks Allow
                break
        said += p.communicate(timeout=120)[0]
        self.assertEqual(p.returncode, 0, said)
        self.assertIn("click Allow", said)
        self.assertIn("Microphone (test input) is picking up sound", said)
        self.assertEqual(said.strip().splitlines()[-1], firstrun.READY)
        self.assertTrue((self.home / "mic-ok").exists())

    def test_homebrew_fails(self):
        r = self.cli("setup", "--yes", "--no-mic-test", env=self.with_brew(FAKE_BREW_FAIL="1"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Homebrew could not install ffmpeg, whisperkit-cli, opencc", r.stdout)
        self.assertIn("no bottle available", r.stdout)
        self.assertIn(str(self.home / "setup.log"), r.stdout)
        self.assertIn("run seatmate setup --yes again", r.stdout)
        self.assertNotIn("Download the speech model", r.stdout.split("Not ready yet")[1])

    def test_a_failed_download_continues_where_it_stopped(self):
        env = self.with_brew()
        r = self.cli("setup", "--yes", "--no-mic-test", env=dict(env, FAKE_MODEL_FAIL="1"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("The speech model could not be downloaded", r.stdout)
        self.assertIn("network is down", r.stdout)
        r = self.cli("setup", "--yes", "--no-mic-test", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[1/2] Download the speech model", r.stdout)
        self.assertEqual(self.brew_calls(), ["install ffmpeg whisperkit-cli opencc"])

    def test_the_speaker_model_is_not_needed_to_record(self):
        r = self.cli("setup", "--yes", "--no-mic-test", env=self.with_brew(FAKE_SPEAKER_FAIL="1"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("This does not stop you from recording", r.stdout)
        self.assertEqual(r.stdout.strip().splitlines()[-1], firstrun.READY)

    def test_start_and_doctor_point_to_setup(self):
        r = self.cli("start", "demo")
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("not set up on this Mac yet (missing: ffmpeg, whisperkit-cli, the speech model)", r.stdout)
        self.assertIn("Run seatmate setup first", r.stdout)
        self.assertFalse((self.user_home / "Seatmate").exists())
        r = self.cli("doctor")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout.strip().splitlines()[-1], r"^Not ready yet: \d to fix\. seatmate setup ")
        self.assertIn("First time? Run: seatmate setup", self.cli().stdout)

    def test_not_apple_silicon(self):
        with mock.patch("platform.machine", return_value="x86_64"), mock.patch("builtins.print") as out, \
                mock.patch.dict(os.environ, self.env):
            from seatmate.cli import main
            self.assertEqual(main(["setup", "--yes"]), 1)
        self.assertIn("not Apple silicon", out.call_args_list[0].args[0])
        save_config({})  # the settings folder is still usable afterwards


if __name__ == "__main__":
    unittest.main()

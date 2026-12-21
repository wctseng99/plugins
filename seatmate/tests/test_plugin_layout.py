from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path

from tests.helpers import PLUGIN, REPO

COMMANDS = ("setup", "start", "pause", "resume", "stop", "status", "captions", "summary", "export", "speakers")


def frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, f"{path} has no frontmatter"
    fields = {}
    for line in m.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


class PluginLayoutTest(unittest.TestCase):
    def test_skill(self):
        skill = PLUGIN / "skills" / "seatmate" / "SKILL.md"
        fm = frontmatter(skill)
        self.assertEqual(fm["name"], "seatmate")
        for trigger in ("開始錄音", "結束錄音", "即時字幕", "現在在講什麼", "record", "live captions",
                        "export the recording", "匯出錄音", "label the speakers", "who said", "標示講者",
                        "set up seatmate", "check seatmate", "設定 seatmate"):
            self.assertIn(trigger, fm["description"])
        text = skill.read_text(encoding="utf-8")
        self.assertIn('"${CLAUDE_SKILL_DIR}/../../bin/seatmate"', text)
        self.assertTrue(os.access(skill.parent / ".." / ".." / "bin" / "seatmate", os.X_OK))
        for must in ("--accept-location", "open-captions", "seatmate status", "orange", "consent", "memory",
                     "references/answering.md", "references/setup.md", "seatmate folder", "Not chosen yet",
                     "--here", "seatmate reveal", "references/exporting.md", "seatmate export-folder",
                     "references/speakers.md", "the speakers labelled", "seatmate setup", "Exit code 6",
                     '"First setup" in setup.md', "First recording"):
            self.assertIn(must, text)
        self.assertLessEqual(len(text.splitlines()), 45, "SKILL.md should keep only the main flow")
        answering = (skill.parent / "references" / "answering.md").read_text(encoding="utf-8")
        for must in ("live.md", "transcript.md", "summary.md", "misheard", "What is the speaker saying",
                     "seatmate live --minutes", "seatmate transcript --minutes", "seatmate summary --write"):
            self.assertIn(must, answering)
        exporting = (skill.parent / "references" / "exporting.md").read_text(encoding="utf-8")
        for must in ("seatmate status", "Transcription: finished", "seatmate export-folder", "not set", "{year}",
                     "cloud-synced", "seatmate transcript", "never reword a sentence", "let them change it",
                     "seatmate export --fixes <<'SEATMATE_FIXES'", "wrong => right", "--summary", "only on a yes",
                     "Not found, so not corrected", "case-sensitive", "Do not guess", "`<name>_2`", "--to"):
            self.assertIn(must, exporting)
        who = (skill.parent / "references" / "speakers.md").read_text(encoding="utf-8")
        for must in ("seatmate speakers", "--count N", "Exit code 4", "about 11 MB", "--download-model",
                     "Exit code 5", "--retime", "only after the user agrees", "ask who is who", "--name A=Ann",
                     "only after the user confirms", "keeps no voice profile", "memory", "provisional",
                     "After `seatmate stop`, run it once more", "never turn a letter into a name yourself",
                     "--plain", "--remove"):
            self.assertIn(must, who)
        self.assertIn("speakers.md", answering)
        self.assertIn("speakers.md", exporting)
        setup = (skill.parent / "references" / "setup.md").read_text(encoding="utf-8")
        for must in ("seatmate doctor", "--download-model", "xcode-select --install", "microphone access",
                     "--install-link", "moves to the new version by itself", "brew install",
                     "Where should recordings and transcripts be saved?",
                     "`/Users/<name>/Seatmate` (default): Stored on this Mac and outside iCloud sync.",
                     "Custom folder: Save to a folder you specify.", "full path", "seatmate folder --default", 'seatmate folder "<path>"',
                     "--accept-location", "do not hold the recording up",
                     "a picker only offers folders that exist", "`<picked>/Seatmate` (recommended)",
                     "A path the user typed is used as it is.", "## First setup", "seatmate setup --yes",
                     "exits with code 6", "Ask once", "One yes covers every step", "click Allow",
                     "continues from where it stopped", "Do not install it for them",
                     "No developer tools were found", "the first minutes will be missed"):
            self.assertIn(must, setup)

    def test_instructions_are_in_english(self):
        """Only the skill's trigger phrases and the old transcript markers stay in Chinese."""
        cjk = re.compile("[\u4e00-\u9fff]")
        skill = PLUGIN / "skills" / "seatmate"
        allowed = {skill / "SKILL.md": ("description:",), skill / "references" / "answering.md": ("Before 0.3.0",)}
        files = [skill / "SKILL.md", *sorted((skill / "references").glob("*.md")), *sorted((PLUGIN / "commands").glob("*.md"))]
        for path in files:
            for line in path.read_text(encoding="utf-8").splitlines():
                if cjk.search(line):
                    self.assertTrue(any(mark in line for mark in allowed.get(path, ())), f"{path.name}: {line[:60]}")

    def test_commands(self):
        for name in COMMANDS:
            path = PLUGIN / "commands" / f"{name}.md"
            fm = frontmatter(path)
            self.assertTrue(fm.get("description"), name)
            self.assertEqual(fm.get("allowed-tools"), "Bash", name)
            text = path.read_text(encoding="utf-8")
            if name != "summary":
                self.assertIn(f'"${{CLAUDE_PLUGIN_ROOT}}/bin/seatmate" {name}', text)
            self.assertIn("seatmate", text)
        self.assertIn("argument-hint", frontmatter(PLUGIN / "commands" / "start.md"))
        self.assertIn("argument-hint", frontmatter(PLUGIN / "commands" / "resume.md"))
        export = (PLUGIN / "commands" / "export.md").read_text(encoding="utf-8")
        for must in ("references/exporting.md", "--fixes", "$ARGUMENTS"):
            self.assertIn(must, export)
        who = (PLUGIN / "commands" / "speakers.md").read_text(encoding="utf-8")
        for must in ("references/speakers.md", "exit codes 4 and 5", "$ARGUMENTS"):
            self.assertIn(must, who)
        setup = (PLUGIN / "commands" / "setup.md").read_text(encoding="utf-8")
        for must in ("First setup", "ask the user once", "`--yes` only after they agree", "$ARGUMENTS"):
            self.assertIn(must, setup)
        self.assertIn("seatmate setup", (PLUGIN / "commands" / "start.md").read_text(encoding="utf-8"))

    def test_session_start_hook(self):
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        command = hooks["SessionStart"][0]["hooks"][0]["command"]
        self.assertEqual(command, '"${CLAUDE_PLUGIN_ROOT}/bin/seatmate" status --hook')
        self.assertLessEqual(hooks["SessionStart"][0]["hooks"][0]["timeout"], 5)

    def test_readme_sections(self):
        text = (PLUGIN / "README.md").read_text(encoding="utf-8")
        for heading in ("Install", "Get started", "Usage", "How it works", "Languages", "Speakers", "Files", "Export",
                        "Privacy and safety", "Troubleshooting", "Uninstall", "License"):
            self.assertRegex(text, rf"(?m)^## .*{heading}")
        self.assertIn("/plugin install seatmate@plugins", text)
        self.assertIn("~/Seatmate", text)
        for must in ("/seatmate:export", "seatmate export-folder", "export_transcript_name", "export_extra_folders",
                     "export_summary_name", "export_audio_kbps", "{year}", "/seatmate:speakers",
                     "seatmate speakers --remove", "no voice profiles", "about 11 MB", "/seatmate:setup",
                     "you say yes once", "5 to 15 minutes", "command line developer tools"):
            self.assertIn(must, text)

    def test_versions_match(self):
        from seatmate import __version__
        manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], __version__)
        self.assertIn(f"## {__version__} ", (PLUGIN / "CHANGELOG.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

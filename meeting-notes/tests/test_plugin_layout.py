from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path

from tests.helpers import PLUGIN, REPO

COMMANDS = ("start", "pause", "resume", "stop", "status", "captions", "summary")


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
        skill = PLUGIN / "skills" / "meeting-notes" / "SKILL.md"
        fm = frontmatter(skill)
        self.assertEqual(fm["name"], "meeting-notes")
        for trigger in ("開始錄音", "結束錄音", "即時字幕", "現在在講什麼", "record", "live captions"):
            self.assertIn(trigger, fm["description"])
        text = skill.read_text(encoding="utf-8")
        self.assertIn('"${CLAUDE_SKILL_DIR}/../../bin/meeting-notes"', text)
        self.assertTrue(os.access(skill.parent / ".." / ".." / "bin" / "meeting-notes", os.X_OK))
        for must in ("--accept-location", "open-captions", "meeting-notes status", "橘色", "同意", "記憶",
                     "references/answering.md", "references/setup.md"):
            self.assertIn(must, text)
        self.assertLessEqual(len(text.splitlines()), 45, "SKILL.md should keep only the main flow")
        answering = (skill.parent / "references" / "answering.md").read_text(encoding="utf-8")
        for must in ("live.md", "transcript.md", "summary.md", "專有名詞", "現在在講什麼"):
            self.assertIn(must, answering)
        setup = (skill.parent / "references" / "setup.md").read_text(encoding="utf-8")
        for must in ("meeting-notes doctor", "--download-model", "xcode-select --install", "麥克風權限",
                     "--install-link", "brew install"):
            self.assertIn(must, setup)

    def test_commands(self):
        for name in COMMANDS:
            path = PLUGIN / "commands" / f"{name}.md"
            fm = frontmatter(path)
            self.assertTrue(fm.get("description"), name)
            self.assertEqual(fm.get("allowed-tools"), "Bash", name)
            text = path.read_text(encoding="utf-8")
            if name != "summary":
                self.assertIn(f'"${{CLAUDE_PLUGIN_ROOT}}/bin/meeting-notes" {name}', text)
            self.assertIn("meeting-notes", text)
        self.assertIn("argument-hint", frontmatter(PLUGIN / "commands" / "start.md"))
        self.assertIn("argument-hint", frontmatter(PLUGIN / "commands" / "resume.md"))

    def test_session_start_hook(self):
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        command = hooks["SessionStart"][0]["hooks"][0]["command"]
        self.assertEqual(command, '"${CLAUDE_PLUGIN_ROOT}/bin/meeting-notes" status --hook')
        self.assertLessEqual(hooks["SessionStart"][0]["hooks"][0]["timeout"], 5)

    def test_readme_sections(self):
        text = (PLUGIN / "README.md").read_text(encoding="utf-8")
        for heading in ("Install", "Get started", "Usage", "How it works", "Languages", "Files",
                        "Privacy and safety", "Troubleshooting", "Uninstall", "License"):
            self.assertRegex(text, rf"(?m)^## .*{heading}")
        self.assertIn("/plugin install meeting-notes@plugins", text)


if __name__ == "__main__":
    unittest.main()

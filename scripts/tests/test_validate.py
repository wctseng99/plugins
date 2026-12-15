"""Tests for scripts/validate.py: a valid repo passes, and each rule catches its mistake."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import validate  # noqa: E402


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_repo(root: Path) -> None:
    """The least a repo needs: a marketplace manifest and one plugin with a plugin.json."""
    write(root / ".claude-plugin" / "marketplace.json", json.dumps({
        "name": "plugins", "owner": {"name": "someone"},
        "plugins": [{"name": "demo-tool", "source": "./demo-tool", "description": "Demo"}]}))
    write(root / "demo-tool" / ".claude-plugin" / "plugin.json",
          json.dumps({"name": "demo-tool", "version": "1.2.0"}))


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        make_repo(self.root)
        self.market = self.root / ".claude-plugin" / "marketplace.json"
        self.manifest = self.root / "demo-tool" / ".claude-plugin" / "plugin.json"

    def tearDown(self):
        self._tmp.cleanup()

    def errors(self):
        return validate.validate(self.root)

    def assertError(self, needle):
        errors = self.errors()
        self.assertTrue(any(needle in e for e in errors), f"no error containing {needle!r} in {errors}")

    def edit_json(self, path, change):
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_minimal_repo_passes(self):
        self.assertEqual(self.errors(), [])

    def test_marketplace_must_exist(self):
        self.market.unlink()
        self.assertError("marketplace.json")

    def test_marketplace_must_parse(self):
        write(self.market, "{broken")
        self.assertError("marketplace.json")

    def test_source_folder_must_exist(self):
        self.edit_json(self.market, lambda d: d["plugins"][0].update(source="./nope"))
        self.assertError("source folder ./nope does not exist")

    def test_plugin_json_must_exist(self):
        self.manifest.unlink()
        self.assertError("plugin.json")

    def test_plugin_json_must_parse(self):
        write(self.manifest, "{broken")
        self.assertError("plugin.json")

    def test_names_must_match(self):
        self.edit_json(self.manifest, lambda d: d.update(name="demo-other"))
        self.assertError("does not match")

    def test_plugin_json_needs_a_version(self):
        self.edit_json(self.manifest, lambda d: d.pop("version"))
        self.assertError("plugin.json has no `version`")

    def test_marketplace_entry_must_not_repeat_the_version(self):
        self.edit_json(self.market, lambda d: d["plugins"][0].update(version="1.2.0"))
        self.assertError("only in plugin.json")

    def test_every_plugin_is_checked(self):
        self.edit_json(self.market, lambda d: d["plugins"].append(
            {"name": "second", "source": "./second", "description": "Second"}))
        self.assertError("second: source folder ./second does not exist")

    def test_cli_exit_codes(self):
        script = str(SCRIPTS / "validate.py")
        ok = subprocess.run([sys.executable, script, str(self.root)], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.manifest.unlink()
        bad = subprocess.run([sys.executable, script, str(self.root)], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("plugin.json", bad.stdout + bad.stderr)


if __name__ == "__main__":
    unittest.main()

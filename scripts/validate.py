#!/usr/bin/python3
"""Check that the marketplace manifest and each plugin's plugin.json fit together.

Usage: python3 scripts/validate.py [repo-root]

Exits 0 when everything is valid, 1 and a list of problems otherwise.
The format of the manifests themselves is checked by `claude plugin validate`.
Python 3.9 standard library only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def _load_json(path: Path, errors: list):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"{path}: file is missing")
    except ValueError as e:
        errors.append(f"{path}: not valid JSON ({e})")
    return None


def _check_plugin(root: Path, entry: dict, errors: list) -> None:
    name = entry.get("name", "?")
    source = str(entry.get("source", ""))
    plugin = root / source
    if not source or not plugin.is_dir():
        errors.append(f"{name}: source folder {source} does not exist")
        return
    manifest = _load_json(plugin / ".claude-plugin" / "plugin.json", errors)
    if not isinstance(manifest, dict):
        return
    if manifest.get("name") != name:
        errors.append(f"{name}: plugin.json name {manifest.get('name')!r} does not match the marketplace entry")
    if not manifest.get("version"):
        errors.append(f"{name}: plugin.json has no `version`")
    if "version" in entry:
        errors.append(f"{name}: remove `version` from the marketplace entry; set it only in plugin.json")


def validate(root: Path) -> list:
    errors: list = []
    market = _load_json(root / ".claude-plugin" / "marketplace.json", errors)
    if isinstance(market, dict):
        for entry in market.get("plugins") or []:
            _check_plugin(root, entry, errors)
    return errors


def main(argv: list) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent
    errors = validate(root.resolve())
    if errors:
        print(f"{len(errors)} problem(s):")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("All plugins are valid.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

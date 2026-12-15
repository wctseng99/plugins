from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from seatmate.event import (append_text, block, create_event, divider, read_meta,
                          slugify_name, state_dir, sync_warnings, update_meta)


class EventFolderTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_slugify(self):
        self.assertEqual(slugify_name("專題 研討會/第二天"), "專題_研討會_第二天")
        self.assertEqual(slugify_name("a:b"), "a_b")
        self.assertEqual(slugify_name("  "), "untitled")

    def test_create_event(self):
        d = create_event(self.tmp, "專題研討會", date(2026, 12, 14))
        self.assertEqual(d.name, "2026-12-14_專題研討會")
        self.assertTrue((d / "audio").is_dir())
        self.assertTrue((d / ".state" / "done").is_dir())
        self.assertEqual(state_dir(d), d / ".state")
        self.assertEqual((d / "live.md").read_text(encoding="utf-8"), "")
        self.assertEqual((d / "transcript.md").read_text(encoding="utf-8"),
                         "# 專題研討會 transcript (automatic, 2026-12-14)\n")
        d2 = create_event(self.tmp, "專題研討會", date(2026, 12, 14))
        self.assertEqual(d2.name, "2026-12-14_專題研討會_2")

    def test_create_event_odd_parent(self):
        parent = self.tmp / "my 資料夾 'x'"
        parent.mkdir()
        d = create_event(parent, "A \"talk\"", date(2026, 12, 14))
        append_text(d, block("10:44:25", "hello"))
        self.assertTrue((d / "transcript.md").read_text(encoding="utf-8").endswith("\n## 10:44:25\n\nhello\n"))

    def test_block_and_divider(self):
        self.assertEqual(block("10:44:25", "hi"), "\n## 10:44:25\n\nhi\n")
        self.assertEqual(divider("12:16 recording resumed"), "\n*(12:16 recording resumed)*\n")

    def test_meta_merge(self):
        d = create_event(self.tmp, "m", date(2026, 12, 14))
        update_meta(d, lang="en")
        merged = update_meta(d, status="paused")
        self.assertEqual((merged["lang"], merged["status"]), ("en", "paused"))
        self.assertEqual(read_meta(d), merged)

    def test_status_change_records_time(self):
        import time
        d = create_event(self.tmp, "m", date(2026, 12, 14))
        before = time.time()
        first = update_meta(d, status="recording")["status_changed_at"]
        self.assertGreaterEqual(first, before)
        self.assertEqual(update_meta(d, status="recording")["status_changed_at"], first)
        self.assertEqual(update_meta(d, lang="en")["status_changed_at"], first)
        time.sleep(0.01)
        self.assertGreater(update_meta(d, status="paused")["status_changed_at"], first)


class SyncWarningsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"

    def tearDown(self):
        self._tmp.cleanup()

    def _dir(self, *parts):
        p = self.tmp.joinpath(*parts)
        p.mkdir(parents=True)
        return p

    def _one(self, path, needle):
        w = sync_warnings(path, self.home)
        self.assertEqual(len(w), 1, w)
        self.assertIn(needle, w[0])
        self.assertIn("115 MB", w[0])

    def test_icloud(self):
        self._one(self._dir("home", "Library", "Mobile Documents", "x"), "iCloud")

    def test_cloudstorage(self):
        self._one(self._dir("home", "Library", "CloudStorage", "Dropbox-x"), "cloud-synced")

    def test_documents(self):
        self._one(self._dir("home", "Documents", "x"), "may be uploaded")

    def test_desktop(self):
        self._one(self._dir("home", "Desktop", "x"), "may be uploaded")

    def test_git(self):
        repo = self._dir("repo")
        (repo / ".git").mkdir()
        sub = self._dir("repo", "notes")
        w = sync_warnings(sub, self.home)
        self.assertEqual(len(w), 1, w)
        self.assertIn("git", w[0])
        self.assertIn("115 MB", w[0])

    def test_plain(self):
        self.assertEqual(sync_warnings(self._dir("plain"), self.home), [])


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import os
import unittest
from unittest import mock

from meeting_notes.notify import applescript_quote, notify


class NotifyTest(unittest.TestCase):
    def test_applescript_quote(self):
        self.assertEqual(applescript_quote('say "hi" \\ ok'), '"say \\"hi\\" \\\\ ok"')

    def test_notify_disabled(self):
        with mock.patch.dict(os.environ, {"MEETING_NOTES_NO_NOTIFY": "1"}), \
                mock.patch("meeting_notes.notify.subprocess.run") as run:
            notify("t", "m")
        run.assert_not_called()

    def test_notify_ignores_osascript_failure(self):
        with mock.patch.dict(os.environ, {"MEETING_NOTES_NO_NOTIFY": ""}), \
                mock.patch("meeting_notes.notify.subprocess.run", side_effect=OSError("no osascript")):
            notify("t", "m")  # must not raise


if __name__ == "__main__":
    unittest.main()

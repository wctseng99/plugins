from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from meeting_notes.models import MACWHISPER_MODEL, MACWHISPER_TOKENIZER, resolve_model
from tests.helpers import temp_home


class ResolveModelTest(unittest.TestCase):
    def test_config_paths_win(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            m, t = Path(d) / "m", Path(d) / "t"
            m.mkdir(); t.mkdir()
            self.assertEqual(resolve_model({"model_path": str(m), "tokenizer_path": str(t)}, Path(d) / "home"), (m, t))

    def test_macwhisper(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / MACWHISPER_MODEL).mkdir(parents=True)
            self.assertEqual(resolve_model({"model_path": None, "tokenizer_path": None}, home),
                             (home / MACWHISPER_MODEL, home / MACWHISPER_TOKENIZER))
            self.assertTrue(str(MACWHISPER_MODEL).endswith("whisperkit-coreml/openai_whisper-large-v3-v20240930"))

    def test_missing(self):
        with temp_home(), tempfile.TemporaryDirectory() as d:
            self.assertEqual(resolve_model({"model_path": "/nope", "tokenizer_path": "/nope"}, Path(d)), (None, None))


if __name__ == "__main__":
    unittest.main()

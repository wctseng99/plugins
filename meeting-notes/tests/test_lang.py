from __future__ import annotations

import shutil
import unittest
from unittest import mock

from meeting_notes import lang
from meeting_notes.lang import lang_args, to_traditional

HAS_OPENCC = shutil.which("opencc") is not None


class LangArgsTest(unittest.TestCase):
    def test_lang_args(self):
        self.assertEqual(lang_args("auto"), [])
        self.assertEqual(lang_args("en"), ["--language", "en"])
        self.assertEqual(lang_args("zh"), ["--language", "zh", "--prompt", "以下是繁體中文的逐字稿。"])
        with self.assertRaises(ValueError):
            lang_args("fr")

    def test_constants(self):
        self.assertEqual(lang.LANG_MODES, ("auto", "en", "zh"))
        self.assertEqual(lang.LANG_LABELS, {"auto": "自動", "en": "英文", "zh": "中文"})


class ToTraditionalTest(unittest.TestCase):
    def setUp(self):
        lang._convert.cache_clear()

    def test_english_skips_opencc(self):
        with mock.patch("meeting_notes.lang.subprocess.run", side_effect=AssertionError("opencc called")):
            self.assertEqual(to_traditional("Thank you very much."), "Thank you very much.")

    @unittest.skipUnless(HAS_OPENCC, "opencc not installed")
    def test_converts_to_taiwan(self):
        self.assertEqual(to_traditional("这个软件的信息"), "這個軟體的資訊")

    @unittest.skipUnless(HAS_OPENCC, "opencc not installed")
    def test_traditional_unchanged(self):
        self.assertEqual(to_traditional("我們提出一個新的方法"), "我們提出一個新的方法")

    def test_missing_opencc_passthrough(self):
        with mock.patch("meeting_notes.lang.shutil.which", return_value=None):
            self.assertEqual(to_traditional("这个"), "这个")


if __name__ == "__main__":
    unittest.main()


class StripHallucinationsTest(unittest.TestCase):
    def test_strips_japanese_thanks_at_end(self):
        from meeting_notes.lang import strip_hallucinations
        self.assertEqual(strip_hallucinations("不要寫那麼死。 字幕視聴ありがとうございました。"), "不要寫那麼死。")

    def test_strips_go_shichou(self):
        from meeting_notes.lang import strip_hallucinations
        self.assertEqual(strip_hallucinations("ご視聴ありがとうございました"), "")

    def test_strips_mingjing_simplified_with_spaces(self):
        from meeting_notes.lang import strip_hallucinations
        self.assertEqual(strip_hallucinations("请不吝点赞 订阅 转发 打赏支持明镜与点点栏目"), "")
        self.assertEqual(strip_hallucinations("請不吝點讚訂閱轉發打賞支持明鏡與點點欄目"), "")

    def test_strips_amara(self):
        from meeting_notes.lang import strip_hallucinations
        self.assertEqual(strip_hallucinations("今天的議程。字幕由Amara.org社区提供"), "今天的議程。")
        self.assertEqual(strip_hallucinations("Subtitles by the Amara.org community"), "")

    def test_keeps_normal_text(self):
        from meeting_notes.lang import strip_hallucinations
        for text in ("Thank you very much.", "謝謝大家。", "感謝收看這次的簡報", "我們用這個方法來做測試。"):
            self.assertEqual(strip_hallucinations(text), text)

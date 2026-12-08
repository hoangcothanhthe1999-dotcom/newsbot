import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault(
    "STATE_FILE",
    os.path.join(tempfile.gettempdir(), "newsbot-title-contract-tests-state.json"),
)

import bot


def make_item(item_id, title, title_vi=None):
    item = {
        "id": item_id,
        "title": title,
        "link": f"https://example.com/{item_id}",
        "real_link": f"https://example.com/{item_id}",
        "source": "Bộ Thông tin Campuchia",
        "domain": "example.com",
        "ts": 1796641080,
        "desc": "",
        "vn": False,
        "gnews": False,
    }
    if title_vi:
        item["title_vi"] = title_vi
    return item


class TelegramTitleContractTests(unittest.TestCase):
    def setUp(self):
        bot._summary_cache.clear()
        bot.STATE.setdefault("items", {}).clear()

    def test_foreign_title_is_translated_and_cached(self):
        item = make_item("foreign-1", "Cambodia launches a digital health platform")
        answer = '[{"i":1,"title_vi":"Campuchia ra mắt nền tảng y tế số"}]'
        with patch.object(bot, "gemini", return_value=answer):
            translated = bot.translate_titles([item])
        self.assertIn("foreign-1", translated)
        self.assertEqual(item["title_vi"], "Campuchia ra mắt nền tảng y tế số")
        self.assertEqual(bot._summary_cache["foreign-1"]["title_vi"], item["title_vi"])

    def test_failed_translation_is_not_accepted(self):
        item = make_item("foreign-2", "Cambodia launches a digital health platform")
        with patch.object(bot, "gemini", return_value=None):
            translated = bot.translate_titles([item])
        self.assertNotIn("foreign-2", translated)
        with self.assertRaises(ValueError):
            bot.fmt_item(item, set(), False)

    def test_already_vietnamese_title_is_kept(self):
        item = make_item("vietnamese-1", "Bộ Y tế ra mắt nền tảng dịch vụ y tế tư nhân")
        answer = '[{"i":1,"title_vi":"Bộ Y tế ra mắt nền tảng dịch vụ y tế tư nhân"}]'
        with patch.object(bot, "gemini", return_value=answer):
            translated = bot.translate_titles([item])
        self.assertIn("vietnamese-1", translated)
        self.assertEqual(item["title_vi"], item["title"])

    def test_morning_batch_has_moon_on_every_item(self):
        first = make_item("night-1", "Original title one", "Campuchia ra mắt nền tảng y tế số")
        second = make_item("night-2", "Original title two", "Quan chức thương mại Campuchia dự lễ ra mắt sản phẩm")
        with patch.object(bot, "item_tier", return_value=1):
            groups = bot.format_item_batch_groups([(first, set()), (second, set())])
        message = groups[0][0]
        self.assertEqual(message.count("🌙"), 2)
        self.assertIn("🌙 17h", message)
        self.assertIn("https://example.com/night-1", message)
        self.assertIn("https://example.com/night-2", message)

    def test_daytime_batch_has_no_moon(self):
        item = make_item("day-1", "Original title", "Campuchia ra mắt nền tảng y tế số")
        with patch.object(bot, "item_tier", return_value=1):
            message = bot.format_item_batch([(item, set())], night=False)[0]
        self.assertNotIn("🌙", message)
        self.assertIn("Campuchia ra mắt nền tảng y tế số", message)

    def test_queued_item_persists_vietnamese_title(self):
        item = make_item("night-3", "Cambodia launches a digital health platform", "Campuchia ra mắt nền tảng y tế số")
        chat_state = {"pending": {}, "sent": {}}
        bot.queue_deferred_entries(chat_state, [(item, {"Biên giới"})], 1796641080)
        self.assertEqual(
            chat_state["pending"]["night-3"]["item"]["title_vi"],
            "Campuchia ra mắt nền tảng y tế số",
        )


if __name__ == "__main__":
    unittest.main()

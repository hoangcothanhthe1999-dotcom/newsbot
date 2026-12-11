import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("STATE_FILE", os.path.join(tempfile.gettempdir(), "newsbot-title-guard-test-state.json"))
import bot


def make_item(item_id="foreign-1", title="Cambodia launches a digital health platform"):
    return {
        "id": item_id, "title": title, "link": f"https://example.com/{item_id}",
        "real_link": f"https://example.com/{item_id}", "source": "AKP",
        "domain": "akp.gov.kh", "ts": 1796641080, "desc": "", "vn": False,
    }


class TelegramTitleGuardTests(unittest.TestCase):
    def setUp(self):
        bot._summary_cache.clear()

    def test_foreign_headline_is_translated_and_cached(self):
        item = make_item()
        answer = '[{"i":1,"title_vi":"Campuchia ra mắt nền tảng y tế số"}]'
        with patch.object(bot, "gemini", return_value=answer):
            translated = bot.translate_titles([item])
        self.assertEqual(translated, {"foreign-1"})
        self.assertEqual(item["title_vi"], "Campuchia ra mắt nền tảng y tế số")

    def test_partial_ai_response_retries_only_omitted_titles(self):
        items = [
            make_item("partial-1", "Cambodia announces new trade policy"),
            make_item("partial-2", "Thailand reopens border crossing"),
            make_item("partial-3", "Cambodian government approves new investment"),
        ]
        first = (
            '[{"i":1,"title_vi":"Campuchia công bố chính sách thương mại mới"},'
            '{"i":3,"title_vi":"Chính phủ Campuchia thông qua khoản đầu tư mới"}]'
        )
        retry = '[{"i":1,"title_vi":"Thái Lan mở lại cửa khẩu biên giới"}]'
        with patch.object(bot, "gemini", side_effect=[first, retry]) as call:
            translated = bot.translate_titles(items)
        self.assertEqual(translated, {"partial-1", "partial-2", "partial-3"})
        self.assertEqual(call.call_count, 2)
        self.assertEqual(items[1]["title_vi"], "Thái Lan mở lại cửa khẩu biên giới")

    def test_duplicate_ai_index_is_not_accepted_and_is_retried(self):
        item = make_item("duplicate-index", "Cambodia signs a new loan agreement")
        first = (
            '[{"i":1,"title_vi":"Campuchia ký thỏa thuận vay mới"},'
            '{"i":1,"title_vi":"Campuchia ký một thỏa thuận khác"}]'
        )
        retry = '[{"i":1,"title_vi":"Campuchia ký thỏa thuận vay vốn mới"}]'
        with patch.object(bot, "gemini", side_effect=[first, retry]) as call:
            translated = bot.translate_titles([item])
        self.assertEqual(translated, {"duplicate-index"})
        self.assertEqual(call.call_count, 2)
        self.assertEqual(item["title_vi"], "Campuchia ký thỏa thuận vay vốn mới")

    def test_summary_cache_entry_without_title_is_not_treated_as_translated(self):
        item = make_item("summary-only-cache")
        bot._summary_cache[item["id"]] = {"summary": "Đã có tóm tắt", "hot": 4, "title_vi": ""}
        answer = '[{"i":1,"title_vi":"Campuchia triển khai nền tảng y tế số mới"}]'
        with patch.object(bot, "gemini", return_value=answer):
            translated = bot.translate_titles([item])
        self.assertEqual(translated, {"summary-only-cache"})
        self.assertEqual(item["title_vi"], "Campuchia triển khai nền tảng y tế số mới")

    def test_failed_translation_falls_back_with_explicit_untranslated_label(self):
        item = make_item()
        with patch.object(bot, "gemini", return_value=None):
            translated = bot.translate_titles([item])
        self.assertIn("foreign-1", translated)
        self.assertTrue(item["_title_translation_fallback"])
        rendered = bot.fmt_item(item, set(), False)
        self.assertIn("⚠️ [Chưa dịch] Cambodia launches a digital health platform", rendered)
        self.assertIn("https://example.com/foreign-1", rendered)
        self.assertNotIn("title_vi", bot._summary_cache.get("foreign-1", {}))

    def test_successful_retry_clears_previous_untranslated_marker(self):
        item = make_item()
        item["_title_translation_fallback"] = True
        answer = '[{"i":1,"title_vi":"Campuchia ra mắt nền tảng y tế số"}]'
        with patch.object(bot, "gemini", return_value=answer):
            translated = bot.translate_titles([item])
        self.assertEqual(translated, {"foreign-1"})
        self.assertNotIn("_title_translation_fallback", item)
        self.assertIn("Campuchia ra mắt nền tảng y tế số", bot.fmt_item(item, set(), False))

    def test_fallback_marker_does_not_allow_an_empty_source_title(self):
        item = make_item("empty-source", "")
        item["_title_translation_fallback"] = True
        with self.assertRaises(ValueError):
            bot.fmt_item(item, set(), False)

    def test_empty_source_title_is_not_added_to_fallback_allowlist(self):
        valid = make_item("valid-fallback")
        empty = make_item("empty-fallback", "")
        with patch.object(bot, "gemini", return_value=None):
            translated = bot.translate_titles([valid, empty])
        self.assertIn("valid-fallback", translated)
        self.assertTrue(valid["_title_translation_fallback"])
        self.assertNotIn("empty-fallback", translated)
        self.assertNotIn("_title_translation_fallback", empty)

    def test_empty_source_title_invalidates_object_cache_and_state_translations(self):
        item = make_item("empty-with-stale-translation", "")
        stale = "Campuchia công bố chính sách kinh tế mới"
        item["title_vi"] = stale
        item["_title_translation_fallback"] = True
        bot._summary_cache[item["id"]] = {
            "title_vi": stale, "summary": "Tóm tắt được giữ", "hot": 4,
        }
        bot.STATE.setdefault("items", {})[item["id"]] = {
            "id": item["id"], "title": "", "title_vi": stale,
            "link": item["link"], "source": item["source"], "ts": item["ts"],
            "desc": "", "to": {}, "tags": {},
        }

        with patch.object(bot, "gemini", side_effect=AssertionError("Không được gọi AI khi thiếu tiêu đề nguồn")):
            translated = bot.translate_titles([item])

        self.assertNotIn(item["id"], translated)
        self.assertNotIn("title_vi", item)
        self.assertNotIn("_title_translation_fallback", item)
        self.assertNotIn("title_vi", bot._summary_cache[item["id"]])
        self.assertEqual(bot._summary_cache[item["id"]]["summary"], "Tóm tắt được giữ")
        self.assertEqual(bot._summary_cache[item["id"]]["hot"], 4)
        self.assertNotIn("title_vi", bot.STATE["items"][item["id"]])

        bot.store_item(item)
        self.assertEqual(bot.STATE["items"][item["id"]]["title_vi"], "")

    def test_invalid_cached_translation_is_removed_and_not_persisted(self):
        item = make_item("stale-cache")
        invalid_title = "Cambodia launches a digital health platform"
        item["title_vi"] = invalid_title
        bot._summary_cache[item["id"]] = {
            "summary": "Tóm tắt vẫn được giữ",
            "hot": 4,
            "title_vi": invalid_title,
        }
        bot.STATE.setdefault("items", {})[item["id"]] = {
            "title_vi": invalid_title, "to": {}, "tags": {},
        }
        with patch.object(bot, "gemini", return_value=None):
            translated = bot.translate_titles([item])
        self.assertIn(item["id"], translated)
        self.assertTrue(item["_title_translation_fallback"])
        self.assertNotIn("title_vi", bot._summary_cache[item["id"]])
        self.assertNotIn("title_vi", item)
        bot.store_item(item)
        self.assertEqual(bot.STATE["items"][item["id"]]["title_vi"], "")
        self.assertEqual(bot._summary_cache[item["id"]]["summary"], "Tóm tắt vẫn được giữ")
        self.assertEqual(bot._summary_cache[item["id"]]["hot"], 4)

    def test_vietnamese_proper_name_in_english_title_is_not_enough(self):
        self.assertFalse(bot._is_vietnamese_title("Hun Manet met Đà Nẵng officials"))
        self.assertFalse(bot._is_vietnamese_title("Hun Manet visits Việt Nam"))

    def test_short_vietnamese_headline_is_not_rejected_by_language_gate(self):
        self.assertTrue(bot._is_vietnamese_title("Hun Manet ký kết thỏa thuận mới"))
        self.assertTrue(bot._is_vietnamese_title("Thủ tướng Hun Manet gặp đại sứ Nga"))

    def test_native_vietnamese_title_does_not_require_ai(self):
        item = make_item("native-vi", "Campuchia công bố kế hoạch mới")
        with patch.object(bot, "gemini", side_effect=AssertionError("AI must not be called")):
            translated = bot.translate_titles([item])
        self.assertEqual(translated, {"native-vi"})
        self.assertEqual(item["title_vi"], item["title"])

    def test_identical_english_title_uses_marked_fallback_not_false_translation(self):
        item = make_item("english-with-vietnamese-name", "Hun Manet visits Việt Nam")
        with patch.object(bot, "gemini", return_value='[{"i":1,"title_vi":"Hun Manet visits Việt Nam"}]'):
            translated = bot.translate_titles([item])
        self.assertIn(item["id"], translated)
        self.assertTrue(item["_title_translation_fallback"])
        self.assertNotIn("title_vi", bot._summary_cache.get(item["id"], {}))
        self.assertIn("⚠️ [Chưa dịch] Hun Manet visits Việt Nam", bot.fmt_item(item, set(), False))

    def test_day_delivery_holds_untranslated_item(self):
        item = make_item("hold-1")
        chat = {"sent": {}, "titles": [], "translation_pending": {}}
        with patch.object(bot, "translate_titles", return_value=set()), patch.object(bot, "save_state"):
            bot.deliver("123", chat, {"summary": False}, [(item, {"campuchia"})], 1796641080)
        self.assertIn("hold-1", chat["translation_pending"])
        self.assertEqual(chat["sent"], {})

    def test_day_delivery_sends_marked_original_when_all_translation_attempts_fail(self):
        item = make_item("fallback-delivery")
        chat = {"sent": {}, "titles": [], "translation_pending": {}}
        messages = []
        with (
            patch.object(bot, "gemini", return_value=None),
            patch.object(bot, "news_target", return_value="123"),
            patch.object(bot, "claim_send", return_value=True),
            patch.object(bot, "send", side_effect=lambda _to, text, *_a, **_kw: messages.append(text) or {"message_id": 77}),
            patch.object(bot, "save_state"),
            patch.object(bot, "store_item"),
            patch.object(bot, "should_ring", return_value=False),
        ):
            bot.deliver("123", chat, {"summary": False}, [(item, {"campuchia"})], 1796641080)
        self.assertEqual(len(messages), 1)
        self.assertIn("⚠️ [Chưa dịch] Cambodia launches a digital health platform", messages[0])
        self.assertIn("https://example.com/fallback-delivery", messages[0])
        self.assertNotIn("fallback-delivery", chat["translation_pending"])

    def test_repeated_translation_failures_never_mark_morning_items_sent(self):
        item = make_item("retry-translation")
        chat = {
            "_id": "123", "sent": {}, "titles": [],
            "pending": {item["id"]: {"item": item, "tags": [], "queued_at": 1796641080}},
            "ai_review": {},
        }
        key = ("123", item["id"])
        bot._send_fail.pop(key, None)
        with (
            patch.object(bot, "drop_irrelevant", return_value=([(item, set())], [])),
            patch.object(bot, "translate_titles", return_value=set()),
            patch.object(bot, "save_state"),
        ):
            for _ in range(4):
                bot.deliver_deferred("123", chat, [(item, set())], 1796641080)
                self.assertNotIn(item["id"], chat["sent"])
        self.assertIn(item["id"], chat["pending"])
        self.assertNotIn(key, bot._send_fail)

    def test_morning_delivery_does_not_send_partial_untranslated_batch(self):
        first, second = make_item("ready"), make_item("untranslated")
        chat = {"sent": {}, "pending": {"ready": {"item": first}, "untranslated": {"item": second}}}
        with patch.object(bot, "drop_irrelevant", return_value=([(first, set()), (second, set())], [])), \
             patch.object(bot, "claim_send", return_value=True), \
             patch.object(bot, "unclaim_send", return_value=True), \
             patch.object(bot, "translate_titles", return_value={"ready"}), \
             patch.object(bot, "save_state"):
            sent = []
            with patch.object(bot, "send", side_effect=lambda *a, **k: sent.append(a) or {"message_id": 1}):
                bot.deliver_deferred("123", chat, [(first, set()), (second, set())], 1796641080)
        self.assertEqual(sent, [])
        self.assertEqual(chat["sent"], {})


if __name__ == "__main__":
    unittest.main()

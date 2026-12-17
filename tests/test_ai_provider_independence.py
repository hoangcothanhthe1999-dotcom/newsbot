"""Regression tests: Newsbot AI features must not require a Gemini key."""
import importlib
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    mod.__dict__["_test_save_state"] = mod.save_state
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(mod, "GEMINI_KEY", "")
    monkeypatch.setattr(mod, "GROQ_KEY", "")
    monkeypatch.setattr(mod, "OPENROUTER_KEY", "")
    monkeypatch.setattr(mod, "CF_KEY", "")
    mod._summary_cache.clear()
    mod._pending_sum.clear()
    mod._kx_tried.clear()
    mod._kt_tried.clear()
    yield mod
    mod._summary_cache.clear()
    mod._pending_sum.clear()
    sys.path.remove(ROOT)


def test_any_configured_provider_is_sufficient_without_gemini(bot, monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fallback-key")
    assert bot.configured_ai_providers() == ("groq",)
    assert bot.ai_available() is True


def test_keyword_expansion_uses_fallback_provider_without_gemini(bot, monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fallback-key")
    monkeypatch.setattr(bot, "needs_smart", lambda _keyword: False)
    monkeypatch.setattr(
        bot, "gemini",
        lambda _prompt: '{"vi": ["Campuchia"], "en": ["Cambodia"]}',
    )
    bot.STATE["kx"] = {}

    bot.ensure_expansions(["Cambodia"])

    assert bot.STATE["kx"]["Cambodia"] == {
        "vi": ["Campuchia"],
        "en": ["Cambodia"],
    }


def test_keyword_translation_uses_fallback_provider_without_gemini(bot, monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fallback-key")
    monkeypatch.setattr(
        bot, "kw_expansion",
        lambda _keyword: {"desc": "Hun Manet", "lang": "en"},
    )
    monkeypatch.setattr(
        bot, "gemini",
        lambda _prompt: '[{"i": 1, "km": ["ហ៊ុន ម៉ាណែត"]}]',
    )
    monkeypatch.setattr(
        bot, "ai_json",
        lambda _raw: [{"i": 1, "km": ["ហ៊ុន ម៉ាណែត"]}],
    )
    bot.STATE["kt"] = {}

    bot.ensure_lang_translations(["Hun Manet"], ["km"])

    assert bot.STATE["kt"]["Hun Manet"]["km"] == ["ហ៊ុន ម៉ាណែត"]


def test_summarize_uses_fallback_provider_without_gemini(bot, monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fallback-key")
    monkeypatch.setattr(bot, "fetch_text", lambda _item: "Nội dung bài báo về tình hình Campuchia. " * 5)
    monkeypatch.setattr(
        bot, "gemini",
        lambda _prompt: '[{"i":1,"summary":"Tóm tắt thử nghiệm","hot":4,"title_vi":"Tiêu đề Việt"}]',
    )
    item = {
        "id": "story-1",
        "source": "Nguồn thử nghiệm",
        "title": "Test headline",
        "desc": "Mô tả",
    }

    bot.summarize([item])

    assert bot._summary_cache["story-1"] == {
        "summary": "Tóm tắt thử nghiệm",
        "hot": 4,
        "title_vi": "Tiêu đề Việt",
    }


def test_pending_summary_queue_retries_with_fallback_provider(bot, monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fallback-key")
    item = {"id": "story-2", "title": "Headline"}
    bot._pending_sum.append({
        "cid": "chat-1",
        "mid": 42,
        "it": item,
        "tags": [],
        "tries": 0,
        "at": time.time(),
    })
    calls = []

    def fake_summarize(items):
        calls.append(items)
        bot._summary_cache["story-2"] = {"summary": "Đã tóm tắt", "hot": 3}

    monkeypatch.setattr(bot, "summarize", fake_summarize)
    monkeypatch.setattr(bot, "store_item", lambda *_args: None)
    monkeypatch.setattr(bot, "news_target", lambda cid: cid)
    monkeypatch.setattr(bot, "fmt_item", lambda *_args: "formatted")
    monkeypatch.setattr(bot, "item_kb", lambda *_args: None)
    monkeypatch.setattr(bot, "edit", lambda *_args: {"message_id": 42})

    bot.process_pending_summaries()

    assert calls == [[item]]
    assert bot._pending_sum == []


def test_hot_only_filter_uses_fallback_summary_without_gemini(bot, monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fallback-key")
    monkeypatch.setitem(bot.AI, "ok", True)
    item = {"id": "story-3"}
    bot._summary_cache["story-3"] = {"summary": "Tin ít nóng", "hot": 2}
    chat_state = {"sent": {}}

    kept = bot.apply_hot_filter(
        chat_state,
        {"hot_only": True},
        [(item, ["topic"])],
        time.time(),
    )

    assert kept == []
    assert "story-3" in chat_state["sent"]


def test_ai_unavailable_relevance_is_persistently_queued_and_retried(bot, monkeypatch):
    item = {
        "id": "story-review-1",
        "title": "Border policy update",
        "desc": "Details unavailable during the provider outage",
        "source": "Test source",
        "link": "https://example.com/story",
        "ts": time.time(),
    }
    cs = {"_id": "chat-1", "titles": [], "sent": {}, "dropped": []}

    monkeypatch.setattr(bot, "title_tokens", lambda _text: set())
    monkeypatch.setattr(bot, "desc_tokens", lambda _item: set())
    monkeypatch.setattr(bot, "similar", lambda _a, _b: False)
    monkeypatch.setattr(bot, "same_event_rule", lambda _a, _b: False)
    monkeypatch.setattr(bot, "prio_key", lambda _item, _config: 0)
    monkeypatch.setattr(bot, "ai_dedupe", lambda entries, _titles, history=(): (entries, []))
    monkeypatch.setattr(bot, "trace", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot, "log_dropped", lambda *_args, **_kwargs: None)

    def unavailable(entries, review_candidates=None):
        if review_candidates is not None:
            review_candidates.extend(entries)
        return [], [entry[0] for entry in entries]

    monkeypatch.setattr(bot, "drop_irrelevant", unavailable)

    first = bot.filter_new(cs, {}, [(item, {"campuchia"})], time.time())

    assert first == []
    assert "story-review-1" in cs["ai_review"]
    assert cs["sent"]["story-review-1"]

    # Mô phỏng vòng quét sau: bot lấy lại bản ghi từ state và thử đánh giá lại.
    record = cs["ai_review"]["story-review-1"]
    cs["sent"].pop("story-review-1", None)

    def now_available(entries, review_candidates=None):
        return entries, []

    monkeypatch.setattr(bot, "drop_irrelevant", now_available)
    retried = bot.filter_new(
        cs,
        {},
        [(record["item"], set(record["tags"]))],
        time.time(),
    )

    assert [entry[0]["id"] for entry in retried] == ["story-review-1"]
    assert "story-review-1" not in cs["ai_review"]
    assert "story-review-1" not in cs["sent"]


def test_ai_review_queue_survives_state_save_and_reload(bot):
    item = {
        "item": {
            "id": "story-persist-1",
            "title": "Persisted review story",
            "link": "https://example.com/story",
        },
        "tags": ["campuchia"],
        "queued_at": time.time(),
        "last_attempt": time.time(),
        "attempts": 1,
    }
    chat = bot.chat_state("chat-persist")
    chat["ai_review"]["story-persist-1"] = item

    bot.__dict__["_test_save_state"]()
    bot.STATE = bot.load_state()

    restored = bot.chat_state("chat-persist")
    assert restored["ai_review"]["story-persist-1"] == item


def test_drop_irrelevant_exposes_only_ai_unavailable_strict_drops_for_review(bot, monkeypatch):
    item = {
        "id": "story-review-2",
        "title": "Unclassified policy story",
        "desc": "Test description",
        "source": "Test source",
    }
    monkeypatch.setattr(bot, "tag_criterion", lambda _tag: "campuchia")
    monkeypatch.setattr(bot, "is_calendar_only_title", lambda _item: False)
    monkeypatch.setattr(bot, "strong_match", lambda _tag, _item: False)
    monkeypatch.setattr(bot, "hard_official", lambda _item: False)
    monkeypatch.setattr(bot, "pre_decide", lambda _tag, _item: None)
    monkeypatch.setattr(
        bot, "ai_relevant",
        lambda pairs: (set(), {(candidate["id"], criterion) for candidate, criterion in pairs}),
    )
    monkeypatch.setattr(bot, "strict_ok", lambda _tag, _item: False)
    monkeypatch.setattr(bot, "fallback_decision", lambda _item: "DROP")

    review = []
    kept, dropped = bot.drop_irrelevant([(item, {bot.CAMBO_TAG})], review)

    assert kept == []
    assert dropped == [item]
    assert review == [(item, {bot.CAMBO_TAG}, False)]


def test_cloudflare_http_200_invalid_json_is_diagnosed_without_logging_body(bot, monkeypatch, caplog):
    class FakeResponse:
        status_code = 200

        def __init__(self):
            self.headers = {"Content-Type": "text/html"}
            self.content = b"SECRET-RESPONSE-BODY"

        def json(self):
            raise ValueError("not JSON")

    monkeypatch.setattr(bot, "CF_KEY", "fallback-key")
    monkeypatch.setattr(bot, "requests", type("Requests", (), {
        "post": staticmethod(lambda *_args, **_kwargs: FakeResponse()),
        "exceptions": bot.requests.exceptions,
    }))
    bot._cf.update(off_until=0, last=time.time())

    assert bot._cf_call("test prompt") is None
    assert "không phải JSON" in caplog.text
    assert "SECRET-RESPONSE-BODY" not in caplog.text


def test_cloudflare_http_200_missing_result_is_diagnosed(bot, monkeypatch, caplog):
    class FakeResponse:
        status_code = 200

        def __init__(self):
            self.headers = {"Content-Type": "application/json"}
            self.content = b'{"success":true}'

        def json(self):
            return {"success": True}

    monkeypatch.setattr(bot, "CF_KEY", "fallback-key")
    monkeypatch.setattr(bot, "requests", type("Requests", (), {
        "post": staticmethod(lambda *_args, **_kwargs: FakeResponse()),
        "exceptions": bot.requests.exceptions,
    }))
    bot._cf.update(off_until=0, last=time.time())

    assert bot._cf_call("test prompt") is None
    assert "không đúng cấu trúc chat-completions" in caplog.text



def test_summarize_does_not_create_summary_from_title_only(bot, monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fallback-key")
    monkeypatch.setattr(bot, "fetch_text", lambda _item: "")
    monkeypatch.setattr(bot, "ai_json", lambda _raw: pytest.fail("AI must not be called without source content"))
    item = {"id": "title-only", "source": "Nguồn thử nghiệm", "title": "Headline only", "desc": ""}

    bot.summarize([item])

    assert "title-only" not in bot._summary_cache

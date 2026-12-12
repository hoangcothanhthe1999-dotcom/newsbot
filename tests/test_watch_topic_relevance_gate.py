"""Regression tests: watch-topic matches must pass relevance review."""
import bot


def test_watch_topic_is_sent_to_ai_even_for_official_sources(monkeypatch):
    item = {
        "id": "weather-1",
        "title": "Cambodia weather forecast for Saturday",
        "desc": "The Ministry of Information publishes the daily weather forecast.",
        "domain": "information.gov.kh",
        "source": "Ministry of Information",
    }
    seen = {}

    def fake_ai(pairs):
        seen["pairs"] = pairs
        return set(), set()

    monkeypatch.setattr(bot, "ai_relevant", fake_ai)
    monkeypatch.setattr(bot, "_relevance_pending", set())
    monkeypatch.setattr(bot, "_relevance_audit", {})
    kept, dropped = bot.drop_irrelevant([(item, {"👁 triển lãm quân sự Việt Nam"})])

    assert seen["pairs"] == [(item, "chủ đề theo dõi triển lãm quân sự Việt Nam")]
    assert kept == []
    assert dropped == [item]


def test_watch_topic_strict_fallback_requires_explicit_phrase():
    tag = "👁 triển lãm quân sự Việt Nam"
    unrelated = {"title": "Cambodia weather forecast", "desc": "Daily forecast"}
    matching = {"title": "Triển lãm quân sự Việt Nam khai mạc", "desc": ""}
    missing_text = {}
    none_text = {"title": None, "desc": None}
    numeric_text = {"title": 123, "desc": ["unexpected"]}

    assert bot.strict_ok(tag, unrelated) is False
    assert bot.strict_ok(tag, matching) is True
    assert bot.strict_ok(tag, missing_text) is False
    assert bot.strict_ok(tag, none_text) is False
    assert bot.strict_ok(tag, numeric_text) is False


def test_relevant_cambodia_economic_watch_topic_is_kept(monkeypatch):
    item = {
        "id": "adb-loan-1",
        "title": "ADB approves new financing for Cambodia development projects",
        "desc": "The financing will support Cambodia's economic development.",
        "domain": "mef.gov.kh",
        "source": "Ministry of Economy and Finance of Cambodia",
    }
    criterion = "chủ đề theo dõi ADB cho Campuchia vay vốn"
    seen = {}

    def fake_ai(pairs):
        seen["pairs"] = pairs
        return {(item["id"], criterion)}, set()

    monkeypatch.setattr(bot, "ai_relevant", fake_ai)
    monkeypatch.setattr(bot, "_relevance_pending", set())
    monkeypatch.setattr(bot, "_relevance_audit", {})
    kept, dropped = bot.drop_irrelevant([(item, {"👁 ADB cho Campuchia vay vốn"})])

    assert seen["pairs"] == [(item, criterion)]
    assert kept == [(item, {"👁 ADB cho Campuchia vay vốn"})]
    assert dropped == []


def test_ai_watch_topic_review_handles_missing_or_none_text(monkeypatch):
    item = {"id": "missing-text-1", "title": None, "desc": None}
    criterion = "chủ đề theo dõi triển lãm quân sự Việt Nam"
    captured = {}

    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_pending", set())
    monkeypatch.setattr(bot, "_relevance_lowconf", set())
    monkeypatch.setattr(bot, "_relevance_audit", {})
    monkeypatch.setattr(bot, "ai_available", lambda: True)

    def fake_gemini(prompt):
        captured["prompt"] = prompt
        return '[{"i": 1, "ok": false, "c": "hi", "s": 5, "r": "Không có nội dung"}]'

    monkeypatch.setattr(bot, "gemini", fake_gemini)

    ok, unknown = bot.ai_relevant([(item, criterion)])

    assert ok == set()
    assert unknown == set()
    assert "Tiêu đề:" in captured["prompt"]
    assert "Mô tả:" in captured["prompt"]

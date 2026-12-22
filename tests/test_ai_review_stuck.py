"""Tin chờ soát lại được hỏi lại AI và không kẹt đến hết hạn; Flash quá giờ nghỉ lâu dần; không cắt lô lọc tin."""
import bot


def _tag():
    return bot.CAMBO_TAG


def test_restore_forces_ai_to_be_asked_again(monkeypatch):
    key = ("x1", bot.tag_criterion(_tag()))
    monkeypatch.setattr(bot, "_relevance_cache", {key: False})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {key: "gemini"})
    monkeypatch.setattr(bot, "_relevance_pending", set())
    bot.restore_ai_review_hold("x1", {"positive_low_confidence": True}, {_tag()})
    assert key not in bot._relevance_cache
    assert key in bot._relevance_pending


def test_review_answered_no(monkeypatch):
    key = ("x1", bot.tag_criterion(_tag()))
    monkeypatch.setattr(bot, "_relevance_audit", {key: {"decision": "drop"}})
    assert bot.review_answered_no("x1", {_tag()})
    bot._relevance_audit[key] = {"decision": "review"}
    assert not bot.review_answered_no("x1", {_tag()})
    bot._relevance_audit.clear()
    assert not bot.review_answered_no("x1", {_tag()})


def test_slow_model_rests_longer_each_time(monkeypatch):
    monkeypatch.setattr(bot, "_pref_slow_streak", {})
    assert [bot._slow_cool_sec("m") for _ in range(5)] == [1800, 3600, 7200, 14400, 14400]


def test_long_relevance_batch_skips_truncating_fallback(monkeypatch):
    called = []
    monkeypatch.setattr(bot, "GROQ_KEY", "k")
    monkeypatch.setattr(bot, "CEREBRAS_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "k")
    monkeypatch.setattr(bot, "ai_track", lambda name, fn, prompt: called.append(name) or "[]")
    bot._try_fallback_providers(bot.RELEVANCE_PROMPT_HEAD + "x" * bot.GROQ_MAX_PROMPT_CHARS)
    assert called == ["openrouter"]
    called.clear()
    bot._try_fallback_providers("ngắn")
    assert called == ["groq"]

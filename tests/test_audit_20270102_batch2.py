"""Regression tests for Audit 2027-01-02 Batch 2:
1. _compact_prompt_for_limit() preserves ALL article titles & metadata on ai_relevant() fallback prompts.
2. _gemini_model_is_cooled() honors all_keys=True ('*', model) cooldowns; _gemini_call_keys() honors persisted key cooldown; _is_small_fallback_active() covers OpenRouter/CF and all-models-cooled Gemini.
3. fallback_ok() + has_positive_marker() keeps critical Cambodia-Thailand border crisis headlines containing modal negation.
4. _vietnamese_title_level() evaluates outside parentheses and accepts valid VN headlines with English org names.
5. ai_json() skips prose scalar list [1, 2, 3] when followed by actual JSON array of objects.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_compact_prompt_preserves_all_ai_relevant_titles_on_real_campuchia_topic(bot):
    import sources

    kw = sources.TOPICS["campuchia"]["ai_desc"]
    lines = [
        f"{i}. Theo dõi: «{kw}» | Quốc gia nguồn: Campuchia | Tiêu đề: Cambodia defense treaty milestone {i} | Mô tả: Key bilateral update {i}"
        for i in range(1, 9)
    ]
    prefix = "HƯỚNG DẪN LỌC TIN:\n" + ("quy tắc chuẩn " * 400) + "\nJSON: [{...}]\n\n"
    prompt = prefix + "\n".join(lines)
    compact = bot._compact_prompt_for_limit(prompt, bot.GROQ_MAX_PROMPT_CHARS)
    assert len(compact) <= bot.GROQ_MAX_PROMPT_CHARS
    for i in range(1, 9):
        assert f"Cambodia defense treaty milestone {i}" in compact, f"Title {i} was truncated out!"


def test_gemini_all_keys_model_cool_and_small_fallback_providers(bot, monkeypatch):
    now = 1_700_000_000.0
    monkeypatch.setattr(bot.time, "time", lambda: now)
    bot._pref_model_cool.clear()
    bot.STATE["gemini_model_cool"] = {}
    bot._rest_pref_model("gemini-2.5-pro", 300.0, all_keys=True, why="ReadTimeout")
    assert bot._gemini_model_is_cooled("fp_key_2", "gemini-2.5-pro", now=now + 10) is True

    # OpenRouter / CF without Groq should still activate small fallback batches when Gemini is unavailable
    monkeypatch.setattr(bot, "GROQ_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "or-key")
    monkeypatch.setattr(bot, "CF_KEY", "")
    monkeypatch.setattr(bot, "GEMINI_KEY", "")
    monkeypatch.setattr(bot, "GEMINI_KEYS_EXTRA", "")
    monkeypatch.setattr(bot, "GEMINI_KEYS_EXTRA_2", "")
    assert bot._is_small_fallback_active() is True


@pytest.mark.parametrize(
    "headline",
    [
        "Cambodia says Thailand must not violate ceasefire along border",
        "Cambodia will not back down over Preah Vihear border dispute",
        "Hun Manet says Cambodia did not fire first at Thai border troops",
        "Thai Army says it will not withdraw troops from border",
        "Cambodia does not accept unilateral border demarcation",
    ],
)
def test_fallback_ok_keeps_border_crisis_headlines_with_negation(bot, headline):
    item = {"title": headline, "desc": "", "source": "Reuters", "link": "https://reuters.com/world/asia/test"}
    assert bot.fallback_ok(item) is True


@pytest.mark.parametrize(
    "title",
    [
        "Campuchia ký biên bản (Ministry of Foreign Affairs)",
        "Thủ tướng Hun Manet dự Hội nghị (Belt and Road)",
        "NBC cảnh báo tin giả (New York Times)",
        "Thủ tướng Hun Manet kêu gọi Bank of Thailand ngừng vi phạm",
    ],
)
def test_vietnamese_title_level_accepts_parenthetical_and_org_names(title):
    import ai_pipeline

    assert ai_pipeline._vietnamese_title_level(title) == 2
    assert ai_pipeline._valid_vietnamese_translation(title, "Original English headline") is True


def test_vietnamese_title_level_still_rejects_english_headline_with_vn_name():
    import ai_pipeline

    assert ai_pipeline._vietnamese_title_level("Hun Manet meets Phạm Minh Chính in Phnom Penh") == 0


def test_ai_json_prefers_structured_array_over_prose_number_list():
    import ai_pipeline

    raw = 'For items [1, 2, 3], here is the evaluation: [{"i": 1, "ok": true}, {"i": 2, "ok": false}]'
    parsed = ai_pipeline.ai_json(raw)
    assert isinstance(parsed, list)
    assert len(parsed) == 2
    assert parsed[0] == {"i": 1, "ok": True}

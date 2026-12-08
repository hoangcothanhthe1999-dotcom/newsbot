"""Regression tests: leader/entity mentions must not bypass relevance review."""
import pytest

import bot


def _official(title, desc=""):
    return {
        "id": title[:32],
        "title": title,
        "desc": desc,
        "domain": "akp.gov.kh",
        "source": "AKP",
        "official": True,
        "link": "https://akp.gov.kh/story",
    }


@pytest.mark.parametrize("title", [
    "Hun Manet attends a cultural ceremony in Cambodia",
    "Samdech Hun Many presides over a meditation event",
    "Cambodia Senate opens a routine session",
    "CPP leaders attend a provincial celebration",
    "ក្រសួងវប្បធម៌រៀបចំពិធីអាពាហ៍ពិពាហ៍ខ្មែរ",
])
def test_leader_country_or_institution_names_do_not_hard_bypass_ai(title):
    assert bot.hard_official(_official(title)) is False


@pytest.mark.parametrize("title", [
    "Cambodia-Thailand border tension escalates",
    "Cambodia announces ceasefire violation at border",
    "កងទ័ពបញ្ជូនកម្លាំងទៅព្រំដែន",
    "柬泰边境局势出现新变化",
])
def test_concrete_border_or_ceasefire_signals_still_hard_bypass_ai(title):
    assert bot.hard_official(_official(title)) is True


def test_generic_border_location_mention_routes_to_ai_and_can_be_rejected(monkeypatch, tmp_path):
    story = _official(
        "Hun Manet visits border province",
        "The Prime Minister met local residents and attended a community event.",
    )
    assert bot.hard_official(story) is False
    assert bot.pre_decide(bot.CAMBO_TAG, story) is None

    key = (story["id"], bot.CAMBO_TAG)
    bot._relevance_cache.pop(key, None)
    bot._relevance_audit.pop(key, None)
    bot._trace_seen.clear()
    monkeypatch.setattr(bot, "DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "")
    called = {}

    def fake_gemini(prompt):
        called["prompt"] = prompt
        return '[{"i": 1, "ok": false, "c": "hi", "s": 1, "r": "Chỉ là chuyến thăm địa phương."}]'

    monkeypatch.setattr(bot, "gemini", fake_gemini)
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})])

    assert "prompt" in called
    assert not kept
    assert dropped == [story]


@pytest.mark.parametrize("title", [
    "Cambodia-Thailand border clash reported near checkpoint",
    "Cambodia-Thailand border dispute escalates",
    "Cambodia announces ceasefire violation at border",
])
def test_concrete_border_events_still_qualify_for_official_bypass(title):
    assert bot.hard_official(_official(title)) is True


def test_leader_and_country_keywords_route_to_ai_not_automatic_keep():
    story = _official(
        "Hun Manet announces new investment policy for Cambodia",
        "The government outlined a new national investment policy.",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is None


def test_border_story_remains_automatic_keep():
    story = _official(
        "Cambodia-Thailand border talks focus on ceasefire implementation",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is True

def test_country_or_source_context_alone_does_not_hard_bypass():
    thai_official = _official("Thailand announces a routine government meeting")
    thai_official["domain"] = "thaigov.go.th"
    assert bot.hard_official(thai_official) is False

    cambodian_official = _official("ថៃរៀបចំកិច្ចប្រជុំរដ្ឋាភិបាលជាប្រចាំ")
    assert bot.hard_official(cambodian_official) is False

    non_official_border_mention = _official("Cambodia border mentioned in a general opinion column")
    non_official_border_mention["domain"] = "freshnews.com.kh"
    assert bot.hard_official(non_official_border_mention) is False


def test_leader_and_ceremony_title_never_auto_kept_without_core_signal():
    story = _official("Hun Manet attends a festival in Cambodia")
    assert bot.pre_decide(bot.CAMBO_TAG, story) is None


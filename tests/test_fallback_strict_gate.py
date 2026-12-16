"""Regression tests for fail-closed fallback and official-source bypass."""
import json

import bot


def _fresh_relevance_caches(monkeypatch):
    """Bộ đệm relevance là biến module dùng chung: thay bằng bản rỗng (monkeypatch tự khôi phục) để assert
    `key in bot._relevance_pending` chỉ đúng khi CHÍNH test này đưa tin vào hàng chờ."""
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    monkeypatch.setattr(bot, "_relevance_pending", set())


def item(title, desc="", domain="khmertimeskh.com", source="Khmer Times", item_id="fallback-gate-regression"):
    return {
        "id": item_id,
        "title": title,
        "desc": desc,
        "domain": domain,
        "source": source,
        "official": False,
        "link": "https://example.org/story",
    }


def test_foreign_shooting_with_cambodia_publisher_boilerplate_is_not_sent_on_ai_outage():
    story = item(
        "Two dead in suspected shooting at Japan dental clinic",
        "Khmer Times Cambodia coverage. Cambodian economic and security updates.",
    )
    assert bot.fallback_strict_ok(story) is False
    assert bot.strict_ok(bot.CAMBO_TAG, story) is False


def test_foreign_political_headlines_with_cambodia_snippets_are_not_sent_on_ai_outage():
    cases = [
        item(
            "South Korea ruling party moves to impeach chief justice",
            "Cambodia security and border news from Khmer Times.",
        ),
        item(
            "Bangladesh alleges Indian border drone incursions",
            "Cambodia military and foreign affairs updates.",
        ),
    ]
    for story in cases:
        assert bot.fallback_strict_ok(story) is False


def test_cambodia_development_finance_headline_survives_strict_fallback():
    story = item("ADB approves $30M loan for Siem Reap ring road", "")
    assert bot.fallback_strict_ok(story) is True


def test_thai_military_rocket_procurement_survives_strict_fallback():
    story = item(
        "Thailand plans to buy US-made rocket systems",
        "",
    )
    assert bot.fallback_strict_ok(story) is True


def test_official_description_only_border_phrase_cannot_bypass_ai():
    story = item(
        "Ministry holds routine provincial staff workshop",
        "Cambodia-Thailand border talks and ceasefire updates.",
        domain="pressocm.gov.kh",
        source="Press OCM",
    )
    assert bot.hard_official(story) is False


def test_official_border_headline_still_uses_hard_bypass():
    story = item(
        "MFAIC issues statement on Cambodia-Thailand border ceasefire",
        "",
        domain="mfaic.gov.kh",
        source="MFAIC",
    )
    assert bot.hard_official(story) is True


def test_high_confidence_positive_with_low_score_is_held_for_review(monkeypatch):
    _fresh_relevance_caches(monkeypatch)
    story = item("Cambodia announces new investment policy", "", item_id="fallback-gate-low-score")
    criterion = bot.tag_criterion(bot.CAMBO_TAG)
    key = (story["id"], criterion)
    response = json.dumps([{"i": 1, "ok": True, "c": "hi", "s": 3, "r": "Low evidence."}])
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-gemini-key")
    monkeypatch.setattr(bot, "gemini", lambda _prompt: response)
    review_candidates = []

    kept, dropped = bot.drop_irrelevant(
        [(story, {bot.CAMBO_TAG})],
        review_candidates=review_candidates,
    )

    assert kept == []
    assert dropped == [story]
    assert key in bot._relevance_pending
    assert review_candidates[0][2] is True


def test_high_confidence_positive_without_score_is_held_for_review(monkeypatch):
    _fresh_relevance_caches(monkeypatch)
    story = item("Cambodia announces new investment policy", "", item_id="fallback-gate-no-score")
    criterion = bot.tag_criterion(bot.CAMBO_TAG)
    key = (story["id"], criterion)
    response = json.dumps([{"i": 1, "ok": True, "c": "hi", "r": "Score missing."}])
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-gemini-key")
    monkeypatch.setattr(bot, "gemini", lambda _prompt: response)
    review_candidates = []

    kept, dropped = bot.drop_irrelevant(
        [(story, {bot.CAMBO_TAG})],
        review_candidates=review_candidates,
    )

    assert kept == []
    assert dropped == [story]
    assert key in bot._relevance_pending
    assert review_candidates[0][2] is True


def test_thai_navy_submarine_delivery_survives_strict_fallback():
    story = item("Thai Navy receives new submarine", "")
    assert bot.fallback_strict_ok(story) is True


def test_thai_army_drills_survive_strict_fallback():
    story = item("Thai Army holds annual Cobra Gold drills", "")
    assert bot.fallback_strict_ok(story) is True

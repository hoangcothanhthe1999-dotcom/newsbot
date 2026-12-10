"""Production regressions for irrelevant Telegram sends and fail-open fallback."""
import bot


def item(title, desc="", domain="khmertimeskh.com", source="Khmer Times"):
    return {
        "id": "noise-regression",
        "title": title,
        "desc": desc,
        "domain": domain,
        "source": source,
        "official": False,
        "link": "https://example.org/story",
    }


def test_ai_outage_does_not_use_publisher_snippet_as_cambodia_evidence():
    story = item(
        "Two dead in suspected shooting at Japan dental clinic",
        "Khmer Times Cambodia coverage. Cambodian economic and security updates.",
    )
    assert bot.fallback_ok(story) is True  # reproduces the old snippet-contamination path
    assert bot.fallback_strict_ok(story) is False
    assert bot.strict_ok(bot.CAMBO_TAG, story) is False


def test_ai_outage_holds_unrelated_foreign_border_and_political_stories():
    cases = [
        item("South Korea ruling party moves to impeach chief justice",
             "Cambodia security and border news from Khmer Times."),
        item("Bangladesh alleges Indian border drone incursions",
             "Cambodia military and foreign affairs updates."),
    ]
    for story in cases:
        assert bot.fallback_strict_ok(story) is False


def test_ai_outage_keeps_cambodia_development_finance_with_direct_headline_evidence():
    story = item("ADB approves $30M loan for Siem Reap ring road", "")
    assert bot.fallback_strict_ok(story) is True


def test_ai_outage_keeps_thai_military_procurement_far_from_cambodia():
    story = item(
        "Thailand plans to buy US-made rocket systems",
        "Thai army seeks long-range rocket launchers amid border tension.",
    )
    assert bot.fallback_strict_ok(story) is True


def test_one_off_social_media_car_sale_fraud_is_hard_dropped():
    story = item(
        "សមត្ថកិច្ចរកឃើញការវេរប្រាក់ជាង ១ពាន់ដុល្លារ ពាក់ព័ន្ធករណីប្រកាសលក់រថយន្ត ១ដុល្លារ លើបណ្តាញសង្គម"
    )
    assert bot.is_one_off_social_media_sale_fraud(story)
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False
    assert bot.fallback_decision(story) == "DROP"


def test_isolated_migrant_broker_case_is_hard_dropped():
    story = item(
        "យោធានិងអាវុធហត្ថឃាត់ខ្លួនមេខ្យល់ម្នាក់ បម្រុងនាំពលករខ្មែរ៤នាក់ឆ្លងដែនទៅថៃ"
    )
    assert bot.is_routine_migrant_smuggling_case(story)
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False
    assert bot.fallback_decision(story) == "DROP"


def test_provincial_flood_food_distribution_is_hard_dropped():
    story = item("Battambang Governor distributes emergency food aid to thousands of flood victims")
    assert bot.is_routine_local_flood_relief(story)
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_historical_book_promotion_is_not_a_current_political_development():
    story = item("Book on Khmer Rouge tribunal highlights justice and historical memory")
    assert bot.is_historical_book_promotion(story)
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_ai_positive_without_high_confidence_and_score_is_held_for_review(monkeypatch):
    story = item("Cambodia announces new investment policy", "")
    criterion = bot.tag_criterion(bot.CAMBO_TAG)
    key = (story["id"], criterion)
    bot._relevance_lowconf.add(key)
    monkeypatch.setattr(bot, "ai_relevant", lambda _pairs: ({key}, set()))
    review = []
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})], review)
    assert kept == []
    assert dropped == [story]
    assert review == [(story, {bot.CAMBO_TAG})]
    bot._relevance_lowconf.discard(key)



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


def test_country_name_without_a_topic_is_not_enough_for_outage_fallback():
    story = item("Cambodia", "Cambodia")
    assert bot.fallback_strict_ok(story) is False


def test_official_source_without_a_hard_headline_signal_does_not_bypass_ai():
    story = item(
        "Ministry reviews routine administrative procedures",
        "",
        domain="pressocm.gov.kh",
        source="Press OCM",
    )
    assert bot.hard_official(story) is False


def test_ai_parser_marks_low_confidence_positive_as_hold(monkeypatch):
    story = item("Cambodia announces new investment policy", "")
    criterion = bot.tag_criterion(bot.CAMBO_TAG)
    key = (story["id"], criterion)
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "gemini", lambda _prompt: '[{"i":1,"ok":true,"c":"lo","s":3,"r":"Chưa đủ căn cứ."}]')
    monkeypatch.setattr(bot, "ai_json", lambda _raw: [{"i": 1, "ok": True, "c": "lo", "s": 3, "r": "Chưa đủ căn cứ."}])
    bot._relevance_cache.clear()
    bot._relevance_lowconf.clear()
    bot._relevance_audit.clear()
    ok, unknown = bot.ai_relevant([(story, criterion)])
    assert key in ok
    assert unknown == set()
    assert key in bot._relevance_lowconf
    review = []
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})], review)
    assert kept == []
    assert dropped == [story]
    assert review == [(story, {bot.CAMBO_TAG})]
    bot._relevance_cache.clear()
    bot._relevance_lowconf.clear()
    bot._relevance_audit.clear()

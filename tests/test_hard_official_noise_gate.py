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
    "Cambodia-Thailand border situation remains tense",
    "Cambodia announces ceasefire violation at border",
    "កងទ័ពបញ្ជូនកម្លាំងទៅព្រំដែន",
    "柬泰边境局势出现新变化",
])
def test_concrete_border_or_ceasefire_signals_still_hard_bypass_ai(title):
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

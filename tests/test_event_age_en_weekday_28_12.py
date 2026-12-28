"""Regression tests: detect English relative weekday ('on Friday'/'on Saturday') paired with an
explicit leading publication date in snippet descriptions (28/12/2026 audit)."""
import importlib
import os
import sys
from datetime import date, datetime, timedelta, timezone

import pytest

import event_age as ea

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VN = timezone(timedelta(hours=7))
TODAY = date(2026, 12, 28)


@pytest.mark.parametrize("title, desc, expected", [
    (
        "Cambodia reviews penalties, laundering rules in virtual asset law",
        "December 27, 2026 #National The Ministry of Justice on Friday reviewed anti-money laundering provisions and penalties under Cambodia’s draft law on virtual asset management, advancing the legislation after its in-principle approval earlier in the week. READ HERE: https://www.khmertimeskh.com/?p=2080344",
        date(2026, 12, 25),
    ),
    (
        "Cambodia drafts pricing rules for ride-hailing apps",
        "December 28, 2026 #Business Cambodia is developing fair market pricing mechanisms and operating procedures for ride-hailing companies, according to a Ministry of Commerce statement on Saturday. READ HERE: https://www.khmertimeskh.com/502080824/cambodia-drafts-pricing-rules-for-ride-hailing-apps/",
        date(2026, 12, 26),
    ),
    (
        "Cambodia and Turkey discuss stronger ties and border issue",
        "December 28, 2026 #National Cambodia and Turkey are seeking to strengthen diplomatic ties and expand cooperation across new sectors following talks on Friday. READ HERE: https://www.khmertimeskh.com/502080633/cambodia-and-turkey-discuss-stronger-ties-and-border-issue/",
        date(2026, 12, 25),
    ),
])
def test_past_english_weekday_in_dated_desc_flagged_old(title, desc, expected):
    ev = ea.desc_event_date(desc, title, TODAY)
    assert ev == expected
    assert ea.is_old(ev, TODAY)


@pytest.mark.parametrize("title, desc", [
    (
        "Cambodia and Thailand plan border talks",
        "December 28, 2026 #National Officials will meet on Friday to discuss border trade.",
    ),
    (
        "Court schedules hearing on election petition",
        "December 28, 2026 #National The court is set to rule on Friday on the petition.",
    ),
    (
        "New directive takes effect across provinces",
        "December 28, 2026 #National The ministry today enacted rules discussed on Friday.",
    ),
    (
        "Draft law moves forward",
        "The Ministry of Justice on Friday reviewed the draft law.",
    ),
    (
        "Cambodia rejects claims over border incident",
        "December 28, 2026 #National Spokesperson rejects allegations following talks on Friday.",
    ),
    (
        "Cambodia marks anniversary of peace accord",
        "December 28, 2026 #National Ceremonies held following events on Friday.",
    ),
])
def test_future_mixed_undated_or_followup_desc_stays_unblocked(title, desc):
    assert ea.desc_event_date(desc, title, TODAY) is None


@pytest.mark.parametrize("title, lead", [
    # tin thật 21/12: phản đối mới về việc hôm thứ Năm
    ("Cambodia demands halt to Thai activities at Khnar Temple",
     "The Ministry of Culture and Fine Arts has issued its strongest renewed protest against unilateral actions by the Thai military, which organised student visits to plant bamboo trees within the grounds of Khnar Temple on Thursday, describing the act as an unacceptable violation."),
    ("Cambodia speaks out on shelling", "Cambodia on Monday protested Thailand's shelling of Banteay Meanchey on Friday."),
    ("Hun Manet arrives in Beijing", "Prime Minister Hun Manet arrived in Beijing on Monday, following talks on Friday."),
    ("Hun Manet to visit China", "Prime Minister Hun Manet is to visit China on Thursday."),
    ("PM trip to Hanoi", "The Prime Minister is due to arrive in Hanoi on Wednesday for talks."),
    ("ASEAN ministers convene", "ASEAN foreign ministers convene in Manila on Friday for a special meeting on the border."),
    ("New customs rule", "The customs rule takes effect on Friday, the ministry announced."),
    ("Troops remain in village", "Thai troops have continued to occupy the village they entered on Friday, the Defence Ministry said."),
])
def test_ongoing_reaction_or_untensed_future_stays_unblocked(title, lead):
    assert ea.desc_event_date("December 28, 2026 #National " + lead, title, TODAY) is None


def test_sunday_event_on_monday_is_not_old():
    ev = ea.desc_event_date(
        "December 28, 2026 #National The Prime Minister on Sunday met business leaders in Guilin.",
        "Prime Minister meets business leaders",
        TODAY,
    )
    assert ev == date(2026, 12, 27)
    assert not ea.is_old(ev, TODAY)


def test_bot_event_date_verdict_uses_desc_weekday(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    try:
        mod = importlib.import_module("bot")
        monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
        now = datetime(2026, 12, 28, 12, 15, tzinfo=VN).timestamp()
        it = {
            "id": "w14",
            "title": "Cambodia drafts pricing rules for ride-hailing apps",
            "desc": "December 28, 2026 #Business Cambodia is developing fair market pricing mechanisms, according to a Ministry of Commerce statement on Saturday.",
            "ts": now,
        }
        assert mod._event_date_verdict(it, now) == (date(2026, 12, 26), "desc")
        fresh = {
            "id": "f1",
            "title": "Leaders to meet in Bangkok",
            "desc": "December 28, 2026 #National Leaders will meet on Friday to discuss cooperation.",
            "ts": now,
        }
        assert mod._event_date_verdict(fresh, now) is None
    finally:
        sys.path.remove(ROOT)

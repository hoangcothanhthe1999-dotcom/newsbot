"""Regression tests for 2026-12-28 audit high-severity bugs."""
from __future__ import annotations

import time

import bot
import filter_rules


def test_claim_send_allows_material_update_and_stage_transition(monkeypatch):
    """High #1: claim_send must not block an update with new amount/stage that filter_new allows."""
    now = time.time()
    prev_title = "ADB proposes $120 million loan for Cambodia road project"
    upd_title = "ADB approves $150 million loan for Cambodia road project"

    cs = {
        "_id": "12345",
        "sent": {},
        "titles": [[sorted(bot.title_tokens(prev_title)), now - 3600, prev_title]],
    }
    it = {
        "id": "upd-1",
        "title": upd_title,
        "link": "https://example.org/adb-approves-150m",
        "source": "ADB",
        "domain": "adb.org",
        "ts": now,
    }
    with bot._in_flight_lock:
        bot._in_flight.clear()
        bot._in_flight_titles.clear()
    try:
        assert bot.claim_send(cs, it) is True, f"claim_send blocked update: {bot._claim_reject_reason.reason}"
        # After the updated item is sent, a duplicate of the updated item must be blocked.
        bot.complete_send_claim(cs, it, ts=now)
        dup_it = dict(it, id="upd-2", link="https://example.org/adb-approves-150m-copy")
        assert bot.claim_send(cs, dup_it) is False
        assert bot._claim_reject_reason.reason == "similar_title_48h"
    finally:
        with bot._in_flight_lock:
            bot._in_flight.clear()
            bot._in_flight_titles.clear()


def test_has_positive_marker_respects_ascii_word_boundaries():
    """High #2: plain ASCII marker 'aid' must not match inside 'said' or 'paid'."""
    assert filter_rules.has_positive_marker("Couple said they recovered from flu", ("aid",)) is False
    assert filter_rules.has_positive_marker("Hospital paid for new beds", ("aid",)) is False
    assert filter_rules.has_positive_marker("Japan provides aid to Cambodia clinics", ("aid",)) is True
    assert filter_rules.has_positive_marker("No aid was approved for the program", ("aid",)) is False
    assert filter_rules.has_positive_marker("Foreign aid supports health sector", ("foreign aid",)) is True
    assert filter_rules.has_positive_marker("ជំនួយបរទេសជួយវិស័យសុខាភិបាល", ("ជំនួយបរទេស",)) is True

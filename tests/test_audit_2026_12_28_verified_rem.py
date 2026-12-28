"""Regression tests for remaining verified [C] bugs from 2026-12-28 audit."""
from __future__ import annotations

import time

import bot
import item_time
from scripts import groq_review, openrouter_review


def test_m1_bootstrap_backdated_economic_item_is_not_fresh():
    """M1: first-seen web links backdated 3 days must not become fresh via 7-day economic limit."""
    now = time.time()
    it = {
        "id": "boot-econ-1",
        "title": "Cambodia ADB approves $120 million water project",
        "desc": "Asian Development Bank approves loan for Cambodia.",
        "link": "https://www.adb.org/projects/cambodia-water",
        "source": "ADB",
        "domain": "adb.org",
        "official": True,
    }
    item_time.stamp_state_first_seen(it, now - 3 * 86400, now, bootstrap=True)
    assert "bootstrap_backdated" in it.get("time_flags", ())
    assert bot.fresh(it, now) is False


def test_m2_collect_keyword_via_chat_subs_isolates_other_chat_private_sources(monkeypatch):
    """M2: chat A's keywords must not scan chat B's private source URLs."""
    now = time.time()
    chat_a = {
        "scope": {"vn": True, "intl": True},
        "langs": [],
        "topics": [],
        "keywords": ["cambodia"],
        "watch_topics": [],
        "sources": [],
    }
    private_url = "https://private-b.example/rss"
    private_item = {
        "id": "priv-1",
        "title": "Cambodia secret internal report",
        "desc": "Only for chat B.",
        "link": "https://private-b.example/item/1",
        "source": "PrivateB",
        "domain": "private-b.example",
        "vn": False,
        "ts": now,
    }
    fetched = {f"src:{private_url}": [private_item]}
    subs = bot.chat_subs(chat_a, fetched, now)
    all_items = [it for _k, _tag, items in subs for it in items]
    assert all_items == [], "chat A keyword leaked item from chat B private source"


def test_m3_pre_decide_sanctioned_does_not_auto_keep():
    """M3: 'sanctioned' (approved) must not match 'sanction' in pre_decide."""
    it = {
        "id": "sanct-1",
        "title": "Cambodia ministry sanctioned a cultural parade",
        "desc": "Officials approved the annual celebration.",
        "link": "https://www.phnompenhpost.com/national/parade",
        "source": "Phnom Penh Post",
        "domain": "phnompenhpost.com",
        "vn": False,
    }
    assert bot.pre_decide(bot.CAMBO_TAG, it) is None


def test_m6_bare_telethon_session_on_diff_plus_minus_line_is_detected():
    """M6: bare Telethon StringSession starting with '+' or '-' on a git diff line must be caught."""
    fake_session = "1" + ("BVtsOK" * 40) + "="
    for prefix in ("+", "-", ""):
        diff = f"@@ -1,1 +1,1 @@\n{prefix}{fake_session}\n"
        assert openrouter_review.contains_secret(diff) is True, f"missed prefix {prefix!r}"
        assert groq_review.contains_secret(diff) is True, f"groq missed prefix {prefix!r}"

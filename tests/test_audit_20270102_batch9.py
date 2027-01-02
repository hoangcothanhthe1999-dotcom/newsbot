"""Regression tests for Audit 2027-01-02 Batch 9 (Remaining P2 Technical Polish):
1. event_age.is_prior_year_annual_tally + bot._event_date_verdict allow fresh early-January annual tallies of prior year.
2. _fetch_article_text does NOT ban an entire domain for 24h when robots.txt only disallows a single path (root '/' allowed).
3. prune_memory_caches() clears HTTP.cookies and evicts expired _article_block / _robots entries.
4. health_report() escapes HTML special characters (<, >, &) before calling send().
5. /sukien matches Vietnamese diacritic uppercase/lowercase titles via Python casefold().
"""
from __future__ import annotations

import importlib
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import event_age

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_prior_year_annual_tally_allowed_in_early_january_when_fresh(bot):
    today = date(2027, 1, 2)
    title = "柬埔寨2026年驱逐近6万名外籍人士"
    assert event_age.is_prior_year_annual_tally(title, today) is True
    # Specific old date in title must NOT be exempted
    assert event_age.is_prior_year_annual_tally("2026年12月20日 柬埔寨驱逐6万名外籍人士", today) is False
    # Mid-year must NOT be exempted
    assert event_age.is_prior_year_annual_tally(title, date(2027, 3, 2)) is False

    now_ts = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc).timestamp()
    it = {
        "id": "ann2026",
        "title": title,
        "desc": "",
        "ts": now_ts - 3600,
        "effective_published_at": now_ts - 3600,
        "event_date": "2026-12-31",
    }
    assert bot._event_date_verdict(it, now_ts) is None


def test_fetch_article_text_path_disallow_does_not_ban_entire_domain(bot, monkeypatch):
    class PathOnlyRP:
        def can_fetch(self, _ua, url):
            return "/blocked/" not in url

    bot._article_block.clear()
    bot._robots["news.example"] = (PathOnlyRP(), time.time() + 3600)
    monkeypatch.setattr(bot, "robots_allows", lambda u: "/blocked/" not in u)

    assert bot._fetch_article_text(
        {"real_link": "https://news.example/blocked/story-1"},
        require_fulltext_setting=False,
    ) == ""
    assert "news.example" not in bot._article_block


def test_prune_memory_caches_clears_http_cookies_and_expired_blocks(bot):
    bot.HTTP.cookies.set("tracking", "abc", domain="example.com")
    bot._article_block["expired.example"] = time.time() - 10
    bot._article_block["active.example"] = time.time() + 3600
    bot._robots["expired.example"] = (None, time.time() - 10)
    bot._robots_reason["expired.example"] = "disallow"

    bot.prune_memory_caches()
    assert len(bot.HTTP.cookies) == 0
    assert "expired.example" not in bot._article_block
    assert "active.example" in bot._article_block
    assert "expired.example" not in bot._robots


def test_health_report_escapes_html_characters(bot, monkeypatch):
    sent_payloads = []
    monkeypatch.setattr(bot, "_owner_target", lambda: "999")
    monkeypatch.setattr(bot, "NIGHT_START_HOUR", 0)
    monkeypatch.setattr(bot, "send", lambda cid, txt, **kw: sent_payloads.append(txt) or {"ok": True})
    monkeypatch.setattr(bot, "source_health_snapshot", lambda: [
        {"status": "failed", "label": "Source <A&B>", "err": "HTTP 500 <bad>", "last_attempt": time.time(), "fail": 3}
    ])
    monkeypatch.setattr(bot, "source_intelligence_report", lambda: {
        "total_sources": 1,
        "counts": {"HEALTHY": 0, "DEGRADED": 0, "FAILED": 1, "STALE": 0, "BLOCKED": 0, "NOT_VERIFIED": 0},
    })
    monkeypatch.setattr(bot, "economic_intelligence_report", lambda: {"tracked_buckets": 0, "alerts": []})
    monkeypatch.setattr(bot, "discovery_publishers_summary", lambda: "Discovery: 0")
    monkeypatch.setattr(bot, "autonomous_quality_audit", lambda: {"enabled": False})
    bot.STATE["hr_day"] = ""
    bot.AI["status"] = "OK <test>"

    bot.health_report()
    assert sent_payloads
    assert "<A&B>" not in sent_payloads[0]
    assert "&lt;A&amp;B&gt;" in sent_payloads[0]


def test_sukien_command_handles_vietnamese_diacritic_casefolding(bot, monkeypatch, tmp_path):
    from intelligence_db import IntelligenceDB

    db_path = tmp_path / "intel.db"
    now = time.time()
    with IntelligenceDB(db_path) as idb:
        idb.conn.execute(
            "INSERT INTO event(event_id, thread_key, canonical_title, topic, status, first_seen_at, last_updated_at) "
            "VALUES ('ev1', 'k1', 'Điện lực Campuchia ký thỏa thuận biên giới', 'economy', 'active', ?, ?)",
            (now, now),
        )
        idb.conn.commit()

    sent = []
    monkeypatch.setenv("NEWSBOT_INTELLIGENCE_DB", str(db_path))
    monkeypatch.setattr(bot, "STATE", {**bot.STATE, "owner": "111", "chats": {"111": bot.chat_state("111")}})
    monkeypatch.setattr(bot, "send", lambda cid, txt, **kw: sent.append(txt) or {"ok": True})

    bot.handle_message({"chat": {"id": 111, "type": "private"}, "from": {"id": 111}, "text": "/sukien điện lực"})
    assert sent
    assert "Điện lực Campuchia" in sent[0]

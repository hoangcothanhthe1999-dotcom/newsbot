"""Regression tests (FAIL -> FIX -> PASS) for 2026-12-14 EOD audit remediations."""
import importlib
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import filter_rules
import item_time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VN_TZ = timezone(timedelta(hours=7))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_eodfix")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    mod._trace_seen.clear()
    mod._feed_cache.clear()
    mod._robots.clear()
    mod._robots_reason.clear()
    mod.STATE["health"].clear()
    mod.SESSION_STATS["src"].clear()
    yield mod
    sys.path.remove(ROOT)


def test_page_links_skips_date_archive_index_pages_but_keeps_dated_articles(bot):
    html = (
        '<a href="https://www.jianhuadaily.com/2019/10/01" title="Posts published on October 1, 2019">1</a>'
        '<a href="https://www.jianhuadaily.com/2026/12/14/" title="Posts published on December 14, 2026">14</a>'
        '<a href="https://www.jianhuadaily.com/20261214/382514">ADB lowers Cambodia 2027 growth forecast</a>'
    )
    links = bot._page_links(html, "https://www.jianhuadaily.com/")
    assert "https://www.jianhuadaily.com/2019/10/01" not in links
    assert "https://www.jianhuadaily.com/2026/12/14/" not in links
    assert "https://www.jianhuadaily.com/20261214/382514" in links


def test_posts_published_on_archive_title_is_dropped_as_calendar_noise(bot, monkeypatch):
    archive_item = {
        "id": "d16f54ac",
        "title": "Posts published on October 1, 2019",
        "desc": "",
        "domain": "www.jianhuadaily.com",
        "source": "柬华日报",
        "official": False,
        "ts": 1_797_200_000,
        "link": "https://www.jianhuadaily.com/2019/10/01",
        "lang": "en",
    }
    assert bot.is_calendar_only_title(archive_item) is True
    monkeypatch.setattr(
        bot,
        "ai_relevant",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("AI should not be called")),
    )
    kept, dropped = bot.drop_irrelevant([(archive_item, {bot.CAMBO_TAG})])
    assert kept == []
    assert dropped == [archive_item]


def test_old_url_date_caps_discovered_page_timestamp_and_fails_fresh(bot):
    now = datetime(2026, 12, 14, 15, 0, tzinfo=VN_TZ).timestamp()
    old_article = {
        "id": "old-url-article",
        "title": "Historical trade article from 2019",
        "link": "https://www.jianhuadaily.com/2019/10/01/old-article",
        "source": "柬华日报",
        "domain": "jianhuadaily.com",
    }
    stamped = item_time.stamp_state_first_seen(old_article, int(now), now, bootstrap=False)
    assert stamped["time_basis"] == "date_noon"
    assert "url_date_past_day" in stamped["time_flags"]
    assert bot.fresh(stamped, now) is False


def test_collect_topic_keeps_amk_loans_from_cambodia_english_channel(bot, monkeypatch):
    now = 1_797_200_000.0
    item = {
        "id": "526815d1",
        "title": "UN Agencies, AMK Offer New Loans for Private Water Operators",
        "desc": "",
        "ts": now - 120,
        "effective_published_at": now - 120,
        "link": "https://kiripo.st/NRWhGN",
        "source": "Kiripost",
        "domain": "kiripo.st",
        "official": False,
        "vn": False,
        "gnews": False,
        "lang": "en",
    }
    assert filter_rules.has_protected_news_signal(item) is True
    monkeypatch.setattr(bot, "topic_feeds", lambda _k: [])
    monkeypatch.setattr(bot, "topic_gnews", lambda _k, intl=True: [])
    monkeypatch.setattr(bot, "global_discovery_urls", lambda _k: [])
    monkeypatch.setattr(bot, "cambodia_channel_urls", lambda: ["tgch:kiripostmedia"])

    kept = bot.collect_topic("campuchia", {"tgch:kiripostmedia": [item]}, now)
    assert [it["id"] for it in kept] == ["526815d1"]


def test_fetch_source_cooldown_fallback_records_item_count_and_caches(bot, monkeypatch):
    primary = "https://mef.gov.kh/"
    key = "src:" + primary
    bot.mark_fail(key, "robots.txt HTTP 403")
    fb_item = {
        "id": "mef-fb-1",
        "title": "MEF fiscal update",
        "link": "https://t.me/mefcambodia/200",
        "ts": 1_797_200_000.0,
    }
    fb_calls = []
    monkeypatch.setattr(
        bot,
        "_fetch_fallback_items",
        lambda *_a, **_k: fb_calls.append(True) or [dict(fb_item)],
    )

    items = bot.fetch_source(primary, "MEF")
    assert len(items) == 1
    assert bot.SESSION_STATS["src"][key]["cooldown_skip"] == 1
    assert bot.SESSION_STATS["src"][key]["n"] == 1
    # Second call within RSS_EVERY hits cache instead of re-calling fallback.
    items_2 = bot.fetch_source(primary, "MEF")
    assert len(items_2) == 1
    assert fb_calls == [True]


def test_robots_allows_sends_text_plain_accept_header(bot, monkeypatch):
    seen_headers = {}

    def fake_safe_get(_url, **kwargs):
        seen_headers.update(kwargs.get("headers") or {})
        return SimpleNamespace(status_code=200, text="User-agent: *\nAllow: /\n")

    monkeypatch.setattr(bot, "safe_get", fake_safe_get)
    assert bot.robots_allows("https://akp.gov.kh/rss.xml") is True
    assert "text/plain" in seen_headers.get("Accept", "")

"""Regression tests for Audit 2027-01-02 Batch 6:
1. tg_reader.Reader._connect() swaps client atomically without setting self.client=None during disconnect.
2. web_reader.fetch() bounds concurrency via semaphore and raises WebReaderRateLimitError carrying retry_after on 429.
3. bot.fetch_channel() does not disable Telethon globally on single-channel errors.
4. bot.fetch_source() uses _url_locks, stamps feed time on wb_news/bangkokbiznews_sitemap, uses resolve_source(force=True) result, aligns RSS cooldown.
5. bot.collect_topic('campuchia') does not duplicate or leak off-topic default press Telegram channel items.
6. global_discovery raises on HTTP 200 non-JSON body and detects vnexpress.net/baomoi.com as vn=True.
7. youtube_reader raises when majority of channels fail with quota errors.
8. source_intelligence avoids duplicate api:* NOT_VERIFIED entries and looks up real src:<url> health in fallback planning.
"""
from __future__ import annotations

import asyncio
import importlib
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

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
    monkeypatch.setattr(mod, "robots_allows", lambda *_a, **_k: True)
    monkeypatch.setattr(mod, "public_url_ok", lambda *_a, **_k: True)
    yield mod
    sys.path.remove(str(ROOT))


def test_tg_reader_connect_keeps_client_live_during_old_disconnect(monkeypatch):
    import tg_reader

    reader = object.__new__(tg_reader.Reader)
    reader.api_id = 1
    reader.api_hash = "hash"
    reader.session = "sess"
    reader._ents = {}

    observed_during_disconnect = []

    class OldClient:
        async def disconnect(self):
            observed_during_disconnect.append(reader.client)

    class NewClient:
        def __init__(self, *_a, **_k):
            pass

        async def connect(self):
            return None

        async def is_user_authorized(self):
            return True

        async def disconnect(self):
            return None

    old = OldClient()
    reader.client = old
    monkeypatch.setattr(tg_reader, "TelegramClient", NewClient)

    ok = asyncio.run(reader._connect())
    assert ok is True
    assert isinstance(reader.client, NewClient)
    assert observed_during_disconnect and isinstance(observed_during_disconnect[0], NewClient)


def test_web_reader_429_preserves_retry_after(monkeypatch):
    import web_reader

    monkeypatch.setattr(
        web_reader.requests,
        "get",
        lambda *_a, **_k: SimpleNamespace(status_code=429, headers={"Retry-After": "120"}, text=""),
    )
    with pytest.raises(web_reader.WebReaderRateLimitError) as ei:
        web_reader.fetch("freshnewsasia")
    assert ei.value.retry_after == pytest.approx(120.0)


def test_fetch_channel_single_channel_error_keeps_telethon_ok(bot, monkeypatch):
    class UsernameInvalidError(Exception):
        pass

    class FakeTG:
        ok = True
        error = ""

        def fetch(self, username, limit):
            raise UsernameInvalidError("No user has 'bad_chan' as username")

    tg = FakeTG()
    monkeypatch.setattr(bot, "tg_reader", SimpleNamespace(get_reader=lambda: tg))
    monkeypatch.setattr(bot, "web_reader", None)
    bot._feed_cache.clear()
    bot.STATE["health"].pop("tgch:bad_chan", None)

    assert bot.fetch_channel("bad_chan") == []
    assert tg.ok is True


def test_global_discovery_non_json_200_marks_fail_and_flags_vn_domains(bot, monkeypatch):
    import global_discovery as gd

    class BadResp:
        def raise_for_status(self):
            return None

        def json(self):
            raise ValueError("not json")

    class FakeSession:
        def get(self, *_a, **_k):
            return BadResp()

    assert gd.fetch_gdelt_articles(session=FakeSession()) == []
    assert gd.LAST_FETCH_ERROR == "non_json_http_200"

    # fetch_global_discovery must NOT overwrite cache / mark_ok(0) when LAST_FETCH_ERROR is set
    bot._feed_cache["gdelt:cambodia"] = {"items": [{"id": "cached"}], "at": 0}
    bot.STATE["health"].pop("gdelt:cambodia", None)
    monkeypatch.setattr(bot, "fetch_gdelt_articles", lambda: gd.fetch_gdelt_articles(session=FakeSession()))
    out = bot.fetch_global_discovery("gdelt:cambodia")
    assert out == [{"id": "cached"}]
    assert bot.health("gdelt:cambodia")["fail"] >= 1

    items = gd.normalize_gdelt_articles({
        "articles": [
            {"title": "VNExpress story", "url": "https://vnexpress.net/story-1", "seendate": "20261206T101500Z"},
            {"title": "BaoMoi story", "url": "https://baomoi.com/story-2", "seendate": "20261206T101500Z"},
        ]
    })
    assert len(items) == 2
    assert all(it["vn"] is True for it in items)


def test_youtube_reader_raises_on_majority_quota_failure():
    import youtube_reader

    channels = (
        {"handle": "@ok", "name": "OK", "uploads_playlist_id": "UU1"},
        {"handle": "@q1", "name": "Q1", "uploads_playlist_id": "UU2"},
        {"handle": "@q2", "name": "Q2", "uploads_playlist_id": "UU3"},
    )

    def fake_get(url, params=None, timeout=15):
        if params and params.get("playlistId") == "UU1":
            return SimpleNamespace(status_code=200, json=lambda: {"items": []})
        return SimpleNamespace(status_code=403, json=dict)

    with pytest.raises(RuntimeError, match="YouTube channels failed"):
        youtube_reader.fetch_all_youtube_news("key", channels=channels, http_get=fake_get)


def test_source_intelligence_no_duplicate_api_entries_and_resolves_src_health():
    import source_intelligence as si

    reg = si.build_source_registry()
    ids = {r["source_id"] for r in reg}
    # World Bank & BOT & Comtrade are in OFFICIAL_SITES -> must not duplicate as api:* NOT_VERIFIED
    assert "api:worldbank_cambodia" not in ids
    assert "api:bot_th_en" not in ids

    now = time.time()
    health_state = {
        "src:https://webapi.worldbank.org/aemsite/everything/search": {
            "ok": 3,
            "fail": 0,
            "last_attempt": now - 60,
            "last_ok": now - 60,
        }
    }
    plan = si.resolve_fallback_plan("src:https://www.worldbank.org/en/country/cambodia", health_state)
    wb_cand = next(c for c in plan if c["source_id"] == "api:worldbank_cambodia")
    assert wb_cand["current_status"] == "HEALTHY"


def test_collect_topic_campuchia_filters_and_does_not_duplicate_press_channels(bot, monkeypatch):
    monkeypatch.setattr(bot, "topic_gnews", lambda *_a, **_k: [])
    monkeypatch.setattr(bot, "global_discovery_urls", lambda *_a, **_k: [])
    monkeypatch.setattr(bot, "fresh", lambda *_a, **_k: True)
    monkeypatch.setattr(bot, "has_protected_news_signal", lambda _it: False)
    monkeypatch.setattr(bot, "is_keyword_gate_priority", lambda _it: False)
    bot._topic_gnews_fetched.clear()

    ch_url = "tgch:RFI_Km"
    assert ch_url in bot.cambodia_channel_urls()
    off_topic = {
        "id": "off1",
        "title": "European football transfer rumor",
        "desc": "Sports news only",
        "link": "https://t.me/RFI_Km/1",
        "official": False,
        "source": "RFI Khmer",
        "domain": "t.me",
    }
    on_topic = {
        "id": "on1",
        "title": "Cambodia parliament passes budget bill",
        "desc": "Phnom Penh legislation",
        "link": "https://t.me/RFI_Km/2",
        "official": False,
        "source": "RFI Khmer",
        "domain": "t.me",
    }
    got = bot.collect_topic("campuchia", {ch_url: [off_topic, on_topic]}, time.time())
    ids = [it["id"] for it in got]
    assert "off1" not in ids
    assert ids.count("on1") == 1


def test_fetch_source_uses_force_resolved_page_and_prewarm_skips_apis(bot, monkeypatch):
    home = "https://switch.example/"
    rss_url = "https://switch.example/feed/"
    bot._feed_cache.clear()
    bot.STATE["health"].clear()
    bot.STATE["resolved"][home] = {"type": "rss", "url": rss_url, "at": time.time()}

    def fake_resolve(u, force=False):
        if force:
            return {"type": "page", "url": home, "name": "Switch"}
        return {"type": "rss", "url": rss_url, "name": "Switch"}

    def fake_fetch_feed(u):
        bot.mark_fail(u, "HTTP 404")
        bot.mark_fail(u, "HTTP 404")
        bot.mark_fail(u, "HTTP 404")
        return []

    monkeypatch.setattr(bot, "resolve_source", fake_resolve)
    monkeypatch.setattr(bot, "fetch_feed", fake_fetch_feed)
    monkeypatch.setattr(bot, "is_unhealthy", lambda _u: True)
    monkeypatch.setattr(bot, "fetch_page", lambda u, n: [{"id": "p1", "title": "Page Story", "link": u + "p1"}])

    items = bot.fetch_source(home, name="Switch", allow_fallback=False)
    assert [it["id"] for it in items] == ["p1"]

    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    prewarm_body = src.split("def prewarm():", 1)[1].split("prewarm_thread =", 1)[0]
    assert "wb_news.is_wb_api(h)" in prewarm_body

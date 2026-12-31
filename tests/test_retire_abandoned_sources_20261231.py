"""Hồi quy dọn 4 nguồn cơ quan tự bỏ hoang và cắt khóa health lịch sử cũ (31/12/2026)."""
import json
import time

import bot
import source_intelligence
import sources


def test_abandoned_sources_removed_from_config():
    official_urls = {s["url"] for s in sources.OFFICIAL_SITES}
    assert "https://cmac.gov.kh/news/" not in official_urls
    assert "https://mop.gov.kh/" not in official_urls
    assert "https://thailand.go.th/useful-rss" not in official_urls
    # Active counterparts remain
    assert "https://thailand.go.th/issue-rss" in official_urls
    assert "https://pressocm.gov.kh/" in official_urls

    channels = {c["u"].lower() for c in sources.DEFAULT_CHANNELS}
    assert "pressocmofficial" not in channels
    assert "cmaa_cambodia" in channels

    thgov_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:https://www.thailand.go.th/"]]
    assert "rss:https://thailand.go.th/useful-rss" not in thgov_fb
    assert "rss:https://thailand.go.th/issue-rss" in thgov_fb


def test_load_state_migration_removes_abandoned_press_ocm_channel_once(monkeypatch, tmp_path):
    st_path = tmp_path / "state.json"
    st_path.write_text(
        json.dumps({
            "channels": [
                {"u": "TheAKP", "title": "AKP", "official": True},
                {"u": "PressOCMOfficial", "title": "Press OCM", "official": True},
            ],
            "meta": {"seed_channels": 1},
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(bot, "STATE_FILE", str(st_path))
    st = bot.load_state()
    assert not any(c["u"].lower() == "pressocmofficial" for c in st["channels"])
    assert st["meta"].get("retire_abandoned_channels_20261231") == 1

    # If owner explicitly re-adds it later, migration must not strip it again
    st["channels"].append({"u": "PressOCMOfficial", "title": "Press OCM", "official": True})
    st_path.write_text(json.dumps(st), encoding="utf-8")
    st2 = bot.load_state()
    assert any(c["u"].lower() == "pressocmofficial" for c in st2["channels"])


def test_prune_state_purges_retired_health_and_registry_keys(monkeypatch):
    now = time.time()
    monkeypatch.setitem(bot.STATE, "health", {
        "https://www.bing.com/news/search?q=%E6%9F%AC%E5%9F%94%E5%AF%A8&format=rss&setmkt=zh-CN": {"last_ok": 0, "since": now - 60, "skip_until": now + 60},
        "src:https://search.worldbank.org/api/v2/news?format=json&count_exact=Cambodia&rows=10": {"last_ok": now - 60},
        "src:https://www.bot.or.th/th/news-and-media/news.html": {"last_ok": now - 60},
        "src:https://cmac.gov.kh/news/": {"last_ok": now - 60},
        "src:https://mop.gov.kh/": {"last_ok": now - 60},
        "src:https://thailand.go.th/useful-rss": {"last_ok": now - 60},
        "tgch:PressOCMOfficial": {"last_ok": now - 60},
        "https://www.bing.com/news/search?q=Cambodia+site%3Aworldbank.org%2Fen%2Fnews%2Fpress-release&format=rss&setmkt=en-US": {"last_ok": now - 60},
        "https://cdc.gov.kh/feed/": {"last_ok": now - 60},
        # Active keys must be kept!
        "src:https://webapi.worldbank.org/aemsite/everything/search": {"last_ok": now - 60},
        "https://www.bing.com/news/search?q=%E6%9F%AC%E5%9F%94%E5%AF%A8&format=rss&setmkt=zh-HK": {"last_ok": now - 60},
        "tgch:mocnewsfeed": {"last_ok": now - 60},
    })
    monkeypatch.setitem(bot.STATE, "resolved", {
        "https://cmac.gov.kh/news/": {"type": "rss", "url": "https://cmac.gov.kh/feed/", "at": now - 60},
        "https://www.cdc.gov.kh/": {"type": "rss", "url": "https://cdc.gov.kh/feed/", "at": now - 60},
        "https://pressocm.gov.kh/": {"type": "page", "url": "https://pressocm.gov.kh/", "at": now - 60},
    })
    monkeypatch.setitem(bot.STATE, "pg", {
        "https://mop.gov.kh/": {"https://mop.gov.kh/1": now - 60},
        "https://pressocm.gov.kh/": {"https://pressocm.gov.kh/1": now - 60},
    })

    bot.prune_state()

    h_keys = set(bot.STATE["health"].keys())
    assert h_keys == {
        "src:https://webapi.worldbank.org/aemsite/everything/search",
        "https://www.bing.com/news/search?q=%E6%9F%AC%E5%9F%94%E5%AF%A8&format=rss&setmkt=zh-HK",
        "tgch:mocnewsfeed",
    }
    assert "https://cmac.gov.kh/news/" not in bot.STATE["resolved"]
    assert "https://www.cdc.gov.kh/" not in bot.STATE["resolved"]
    assert "https://pressocm.gov.kh/" in bot.STATE["resolved"]
    assert "https://mop.gov.kh/" not in bot.STATE["pg"]
    assert "https://pressocm.gov.kh/" in bot.STATE["pg"]

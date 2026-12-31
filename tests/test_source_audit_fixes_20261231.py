"""Hồi quy kiểm toán toàn hệ thống nguồn 31/12/2026:
1. _fetch_fallback_items & _search_official_watchlist_urls dùng news_search_url (tránh đập news.google.com khi robots chặn).
2. Bổ sung 3 kênh Telegram chính thức đã xác minh: @mocnewsfeed (MOC), @cdc_cambodia (CDC), @gdcecambodia (GDCE).
3. Chặn cdc.gov.kh tự trỏ về RSS đóng băng 2024, bổ sung RSS chính thức Đại sứ quán Mỹ (kh.usembassy.gov/feed/) và truy vấn NBC.
"""
from types import SimpleNamespace

import bot
import economic_intelligence
import source_intelligence
import sources


def test_fallback_search_skips_gnews_when_google_news_robots_blocked(monkeypatch):
    called_urls = []
    bing_item = {"id": "b-nbc", "title": "NBC updates monetary stance", "link": "https://www.nbc.gov.kh/news/1"}

    def fake_fetch_feed(url):
        called_urls.append(url)
        if "bing.com/news/search" in url:
            return [bing_item]
        return []

    monkeypatch.setattr(bot, "google_news_temporarily_blocked", lambda now=None: True)
    monkeypatch.setattr(bot, "fetch_channel", lambda *_: [])
    monkeypatch.setattr(bot, "fetch_source", lambda *a, **k: [])
    monkeypatch.setattr(bot, "fetch_feed", fake_fetch_feed)

    items = bot._fetch_fallback_items("src:https://www.nbc.gov.kh/", reason="HTTP 403")
    assert items == [bing_item]
    assert called_urls
    assert all("bing.com/news/search" in u for u in called_urls)
    assert not any("news.google.com" in u for u in called_urls)


def test_watchlist_search_uses_bing_and_unwraps_links_when_gnews_blocked(monkeypatch):
    seen_urls = []
    rss_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?><rss><channel><item>'
        b'<title>IMF Cambodia Review</title>'
        b'<link>https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fwww.imf.org%2Fen%2FNews%2FArticles%2F2026%2F12%2F31%2Fkhm</link>'
        b'</item></channel></rss>'
    )

    def fake_robots_get(url, **kw):
        seen_urls.append(url)
        return SimpleNamespace(
            status_code=200,
            iter_content=lambda chunk_size=65536: [rss_xml],
            close=lambda: None,
        )

    monkeypatch.setattr(bot, "google_news_temporarily_blocked", lambda now=None: True)
    monkeypatch.setattr(bot, "robots_get", fake_robots_get)

    urls = bot._search_official_watchlist_urls("Cambodia IMF")
    assert seen_urls and "bing.com/news/search" in seen_urls[0]
    assert "news.google.com" not in seen_urls[0]
    assert urls == ["https://www.imf.org/en/News/Articles/2026/12/31/khm"]


def test_verified_economic_official_channels_moc_cdc_gdce_seeded_and_wired(monkeypatch):
    new = {"mocnewsfeed", "cdc_cambodia", "gdcecambodia"}
    rows = {c["u"]: c for c in sources.DEFAULT_CHANNELS}
    assert new.issubset(rows.keys())
    assert all(rows[u]["official"] is True for u in new)

    st = {
        "meta": {"seeded_ch": [c.lower() for c in rows if c not in new]},
        "channels": [{"u": "TheAKP"}],
    }
    monkeypatch.setattr(bot, "DEFAULT_CHANNELS", sources.DEFAULT_CHANNELS)
    assert set(bot.merge_default_channels(st)) == new
    st["channels"] = [c for c in st["channels"] if c["u"] not in new]
    assert bot.merge_default_channels(st) == []

    assert source_intelligence.FALLBACK_CHAINS["src:https://www.moc.gov.kh/"][0]["source_id"] == "tgch:mocnewsfeed"
    assert source_intelligence.FALLBACK_CHAINS["src:https://www.cdc.gov.kh/"][0]["source_id"] == "tgch:cdc_cambodia"
    assert source_intelligence.FALLBACK_CHAINS["src:https://cdc.gov.kh/recent-news/"][0]["source_id"] == "tgch:cdc_cambodia"
    assert source_intelligence.FALLBACK_CHAINS["src:https://www.customs.gov.kh/"][0]["source_id"] == "tgch:gdcecambodia"
    assert source_intelligence.FALLBACK_CHAINS["src:https://stats.customs.gov.kh/en"][0]["source_id"] == "tgch:gdcecambodia"

    assert "mocnewsfeed" in economic_intelligence.CORE_ECONOMIC_AGENCIES["MOC"]["channels"]
    assert "cdc_cambodia" in economic_intelligence.CORE_ECONOMIC_AGENCIES["CDC"]["channels"]
    assert "gdcecambodia" in economic_intelligence.CORE_ECONOMIC_AGENCIES["GDCE"]["channels"]


def test_cdc_blocks_frozen_rss_redirect_and_usembassy_rss_and_nbc_query_present():
    cdc_home = next(s for s in sources.OFFICIAL_SITES if s["url"] == "https://www.cdc.gov.kh/")
    assert cdc_home.get("no_rss_redirect") is True
    assert "https://www.cdc.gov.kh/" in bot._NO_RSS_REDIRECT_URLS

    official_urls = {s["url"] for s in sources.OFFICIAL_SITES}
    assert "https://kh.usembassy.gov/feed/" in official_urls

    gnews_en = sources.TOPICS["campuchia"]["gnews_en"]
    assert "National Bank of Cambodia" in gnews_en

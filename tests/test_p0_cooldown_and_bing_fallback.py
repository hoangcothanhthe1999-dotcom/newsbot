"""Hồi quy P0: giảm trần cooldown cho nguồn chiến lược/GDELT và dùng Bing News fallback khi search_fallback rỗng."""
import bot


def test_critical_source_and_gdelt_cooldown_caps(monkeypatch):
    now = 1_700_000_000.0
    monkeypatch.setattr(bot.time, "time", lambda: now)
    monkeypatch.setitem(bot.STATE, "health", {})   # STATE dùng chung: monkeypatch trả lại bản cũ sau test

    mef = "src:https://mef.gov.kh/"
    for _ in range(8):
        bot.mark_fail(mef, "Read timed out")
    assert bot.health(mef)["skip_until"] - now <= 1800

    monkeypatch.setitem(bot.STATE, "health", {})   # STATE dùng chung: monkeypatch trả lại bản cũ sau test
    for _ in range(8):
        bot.mark_fail("gdelt:cambodia", "HTTP 429 Too Many Requests")
    assert bot.health("gdelt:cambodia")["skip_until"] - now <= 7200


def test_fetch_fallback_items_falls_back_to_bing_when_gnews_empty(monkeypatch):
    called_urls = []
    bing_item = {"id": "b1", "title": "Cambodia Senate update", "link": "https://example.kh/senate-1"}

    def fake_fetch_feed(url):
        called_urls.append(url)
        if "bing.com/news/search" in url:
            return [bing_item]
        return []

    monkeypatch.setattr(bot, "fetch_channel", lambda *_: [])
    monkeypatch.setattr(bot, "fetch_source", lambda *a, **k: [])
    monkeypatch.setattr(bot, "fetch_feed", fake_fetch_feed)
    items = bot._fetch_fallback_items("src:https://mef.gov.kh/", reason="HTTP 403")
    assert items == [bing_item]
    assert any("news.google.com" in u for u in called_urls)
    assert any("bing.com/news/search" in u for u in called_urls)

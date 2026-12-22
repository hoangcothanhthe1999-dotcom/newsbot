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


def test_critical_source_429_is_transient_not_6h_lock_but_honors_retry_after(monkeypatch):
    now = 1_700_000_000.0
    monkeypatch.setattr(bot.time, "time", lambda: now)
    monkeypatch.setitem(bot.STATE, "health", {})

    mef = "src:https://mef.gov.kh/"
    for _ in range(8):
        bot.mark_fail(mef, "HTTP 429 Too Many Requests")
    assert bot.health(mef)["skip_until"] - now <= 1800

    # Explicit Retry-After from server must still be honored
    monkeypatch.setitem(bot.STATE, "health", {})
    bot.mark_fail(mef, "HTTP 429 Too Many Requests", retry_after=7200)
    assert bot.health(mef)["skip_until"] - now >= 7200

    # Genuine deliberate blocks (401/403/robots) keep long cooldown
    assert bot._is_deliberate_block("HTTP 403 Forbidden") is True
    assert bot._is_deliberate_block("HTTP 401 Unauthorized") is True
    assert bot._is_deliberate_block("robots.txt disallow") is True
    assert bot._is_deliberate_block("HTTP 429 Too Many Requests") is False


def test_runsum_includes_cooldown_top(monkeypatch):
    import json

    monkeypatch.setitem(
        bot.SESSION_STATS,
        "src",
        {
            "src:https://a.example/": {"n": 0, "ok": 0, "fail": 1, "cooldown_skip": 5, "err": ""},
            "src:https://b.example/": {"n": 0, "ok": 0, "fail": 1, "cooldown_skip": 42, "err": ""},
            "src:https://c.example/": {"n": 5, "ok": 5, "fail": 0, "cooldown_skip": 0, "err": ""},
        },
    )
    logged = []
    monkeypatch.setattr(bot.log, "info", lambda msg, *args: logged.append(msg % args if args else msg))
    monkeypatch.setattr(bot, "LEDGER_BUF", [])
    monkeypatch.setattr(bot, "DEC_BUF", [])
    bot.log_run_ledger()
    runsum_line = next(line for line in logged if line.startswith("RUNSUM "))
    data = json.loads(runsum_line[len("RUNSUM "):])
    assert data["cooldown_top"] == {"src:https://b.example/": 42, "src:https://a.example/": 5}

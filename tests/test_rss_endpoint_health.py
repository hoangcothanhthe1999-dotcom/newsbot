"""Regression tests for RSS endpoint health propagation."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "robots_allows", lambda _url: True)
    mod.SESSION_STATS["src"].clear()
    yield mod
    sys.path.remove(ROOT)


def test_rss_endpoint_failure_is_not_hidden_by_homepage_success(bot, monkeypatch):
    home = "https://rss-failure.example/"
    feed = "https://rss-failure.example/feed.xml"
    monkeypatch.setattr(bot, "resolve_source", lambda *_a, **_k: {
        "type": "rss", "url": feed, "name": "RSS Failure"
    })
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)

    def failed_feed(url):
        assert url == feed
        bot.mark_fail(url, "HTTP 502")
        return [{"id": "stale", "title": "Cached headline"}]

    monkeypatch.setattr(bot, "fetch_feed", failed_feed)
    items = bot.fetch_source(home, "RSS Failure")

    assert items and items[0]["id"] == "stale"
    assert bot.STATE["health"][feed]["fail"] == 1
    assert bot.STATE["health"]["src:" + home]["fail"] == 1
    assert bot.STATE["health"]["src:" + home]["ok"] == 0
    assert bot.SESSION_STATS["src"]["rss:" + feed]["fail"] == 1
    assert bot.SESSION_STATS["src"]["src:" + home]["fail"] == 1


def test_valid_empty_rss_is_not_misclassified_as_failure(bot, monkeypatch):
    home = "https://empty-feed.example/"
    feed = "https://empty-feed.example/feed.xml"
    monkeypatch.setattr(bot, "resolve_source", lambda *_a, **_k: {
        "type": "rss", "url": feed, "name": "Empty Feed"
    })
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)
    monkeypatch.setattr(bot, "fetch_feed", lambda _url: [])

    assert bot.fetch_source(home, "Empty Feed") == []
    assert bot.STATE["health"]["src:" + home]["ok"] == 1
    assert bot.STATE["health"]["src:" + home]["fail"] == 0
    assert bot.SESSION_STATS["src"]["rss:" + feed]["ok"] == 1


def test_http_304_refreshes_cached_rss_and_clears_failure_backoff(bot, monkeypatch):
    from contextlib import nullcontext

    url = "https://not-modified.example/feed.xml"
    cached = [{"id": "cached", "title": "Previously fetched headline"}]
    modified = "Tue, 01 Jan 2026 00:00:00 GMT"
    bot._feed_cache[url] = {
        "etag": '"v1"',
        "modified": modified,
        "items": cached,
        "at": 0,
    }
    bot.mark_fail(url, "HTTP 502")
    bot.health(url)["skip_until"] = 0

    class NotModifiedResponse:
        status_code = 304

        def __init__(self):
            self.headers = {}

    calls = {}

    def fake_get(requested_url, headers, timeout, allow_redirects, stream):
        calls["stream"] = stream
        calls["url"] = requested_url
        calls["headers"] = headers
        calls["timeout"] = timeout
        calls["allow_redirects"] = allow_redirects
        return NotModifiedResponse()

    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)
    monkeypatch.setattr(bot.HTTP, "get", fake_get)
    monkeypatch.setattr(bot, "domain_slot", lambda _url: nullcontext())
    monkeypatch.setattr(bot.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(bot.random, "uniform", lambda *_args: 0.1)

    items = bot.fetch_feed(url)

    assert items == cached
    assert calls == {
        "url": url,
        "headers": {"If-None-Match": '"v1"', "If-Modified-Since": modified},
        "timeout": 12,
        "allow_redirects": False,
        "stream": True,
    }
    assert bot.health(url)["fail"] == 0
    assert bot.health(url)["ok"] == 1
    assert bot._feed_cache[url]["items"] == cached
    assert bot._feed_cache[url]["at"] > 0

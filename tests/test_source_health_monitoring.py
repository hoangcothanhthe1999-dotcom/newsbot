"""Offline regression coverage for source health inventory and status semantics."""
import importlib
import os
import sys
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _NullContext:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "robots_allows", lambda _url: True)
    monkeypatch.setattr(mod, "public_url_ok", lambda _url: True)
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["health"].clear()
    mod.STATE["channels"] = []
    mod.STATE["chats"] = {}
    mod.STATE["resolved"] = {}
    mod._feed_cache.clear()
    mod.SESSION_STATS["src"].clear()
    yield mod
    sys.path.remove(ROOT)


def _row(bot, key):
    return next(row for row in bot.source_health_snapshot() if row["key"] == key)


def test_rss_with_new_items_is_healthy(bot):
    bot.ALL_FEEDS = ["https://rss.example/feed.xml"]
    bot.mark_ok("https://rss.example/feed.xml", item_count=3)
    assert _row(bot, "rss:https://rss.example/feed.xml")["status"] == "healthy"


def test_rss_with_zero_items_is_no_new_items_not_failed(bot):
    bot.ALL_FEEDS = ["https://rss.example/feed.xml"]
    bot.mark_ok("https://rss.example/feed.xml", item_count=0)
    row = _row(bot, "rss:https://rss.example/feed.xml")
    assert row["status"] == "no_new_items"
    assert row["fail"] == 0


def _patch_rss_response(bot, monkeypatch, content):
    from requests import Response

    response = Response()
    response.status_code = 200
    response._content = content
    url = "https://rss.example/feed.xml"
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_k: response)
    monkeypatch.setattr(bot, "domain_slot", lambda _url: _NullContext())
    monkeypatch.setattr(bot.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(bot.random, "uniform", lambda *_a: 0.1)
    return url


def test_rss_poll_with_new_item_updates_endpoint_health(bot, monkeypatch):
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Example</title><link>https://rss.example/</link><description>Test</description><item><title>New headline</title><link>https://rss.example/story/1</link><description>Story</description></item></channel></rss>"""
    url = _patch_rss_response(bot, monkeypatch, xml)
    items = bot._fetch_feed(url)
    assert len(items) == 1
    assert bot.health(url)["last_items"] == 1
    assert _row(bot, "rss:" + url)["status"] == "healthy"


def test_rss_poll_with_valid_empty_feed_updates_no_new_items(bot, monkeypatch):
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Example</title><link>https://rss.example/</link><description>Test</description></channel></rss>"""
    url = _patch_rss_response(bot, monkeypatch, xml)
    assert bot._fetch_feed(url) == []
    assert bot.health(url)["fail"] == 0
    assert bot.health(url)["last_items"] == 0
    assert _row(bot, "rss:" + url)["status"] == "no_new_items"


@pytest.mark.parametrize("failure", ["timeout", "http"])
def test_rss_timeout_and_http_error_are_failed(bot, monkeypatch, failure):
    from requests import Timeout

    url = "https://rss.example/feed.xml"
    if failure == "timeout":
        monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_k: (_ for _ in ()).throw(Timeout("timed out")))
    else:
        response = SimpleNamespace(status_code=503, headers={"Retry-After": ""})
        monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_k: response)
    monkeypatch.setattr(bot, "domain_slot", lambda _url: _NullContext())
    monkeypatch.setattr(bot.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(bot.random, "uniform", lambda *_a: 0.1)

    assert bot._fetch_feed(url) == []
    row = bot.health(url)
    assert row["fail"] == 1
    assert row["last_attempt"] > 0
    assert "timed out" in row["err"] or "HTTP 503" in row["err"]


def test_rss_parser_exception_is_recorded_without_network(bot, monkeypatch):
    from requests import Response

    url = "https://rss.example/feed.xml"
    response = Response()
    response.status_code = 200
    response._content = b"<rss><channel><item></rss>"
    monkeypatch.setattr(bot.HTTP, "get", lambda *a, **k: response)
    monkeypatch.setattr(bot, "domain_slot", lambda _url: _NullContext())
    monkeypatch.setattr(bot.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(bot.random, "uniform", lambda *_a: 0.1)

    def broken_parse(_content):
        raise ValueError("malformed XML")

    monkeypatch.setattr(bot.feedparser, "parse", broken_parse)
    assert bot._fetch_feed(url) == []
    assert bot.health(url)["fail"] == 1
    assert "RSS parsing error" in bot.health(url)["err"]


def test_proxy_parent_and_child_are_independently_healthy(bot, monkeypatch):
    bot.ALL_FEEDS = ["px:docho"]
    bot.PX_NEED = {"ADB": [], "ASEAN": []}
    monkeypatch.setattr(bot, "APPS_PROXY_URL", "https://script.google.com/macros/s/mock/exec")
    monkeypatch.setattr(bot, "domain_slot", lambda _url: _NullContext())

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return [
                {"source": "ADB", "title": "Cambodia update", "link": "https://adb.example/a"},
                {"source": "ASEAN", "title": "Regional update", "link": "https://asean.example/b"},
            ]

    monkeypatch.setattr(bot, "_proxy_fetch", lambda _url: FakeResponse())
    assert len(bot.fetch_proxy("px:docho")) == 2
    rows = {row["key"]: row for row in bot.source_health_snapshot()}
    assert rows["px:docho"]["status"] == "healthy"
    assert rows["px:ADB"]["status"] == "healthy"
    assert rows["px:ASEAN"]["status"] == "healthy"


def test_proxy_parent_item_count_counts_only_successful_child_items(bot, monkeypatch):
    bot.ALL_FEEDS = ["px:docho"]
    bot.PX_NEED = {"ADB": [], "ASEAN": [], "MOD": []}
    monkeypatch.setattr(bot, "APPS_PROXY_URL", "https://script.google.com/macros/s/mock/exec")

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return [
                {"source": "ADB", "title": "Valid ADB story", "link": "https://adb.example/story"},
                {"source": "ASEAN", "title": "Valid ASEAN story", "link": "https://asean.example/story"},
                {"source": "MOD", "error": "HTTP 502", "link": ""},
            ]

    monkeypatch.setattr(bot, "_proxy_fetch", lambda _url: FakeResponse())
    assert len(bot.fetch_proxy("px:docho")) == 2
    assert bot.health("px:docho")["last_items"] == 2
    assert bot.health("px:MOD")["fail"] == 1


def test_proxy_failure_does_not_overwrite_origin_health(bot, monkeypatch):
    bot.ALL_FEEDS = ["px:docho"]
    bot.PX_NEED = {"ADB": []}
    monkeypatch.setattr(bot, "APPS_PROXY_URL", "https://script.google.com/macros/s/mock/exec")
    bot.mark_ok("https://origin.example/feed.xml", item_count=2)
    monkeypatch.setattr(bot, "_proxy_fetch", lambda _url: (_ for _ in ()).throw(TimeoutError("proxy timeout")))

    assert bot.fetch_proxy("px:docho") == []
    assert bot.health("px:docho")["fail"] == 1
    assert bot.health("https://origin.example/feed.xml")["fail"] == 0
    assert bot.health("https://origin.example/feed.xml")["last_items"] == 2


def test_proxy_child_failure_degrades_parent_without_hiding_child(bot, monkeypatch):
    bot.ALL_FEEDS = ["px:docho"]
    bot.PX_NEED = {"ADB": [], "ASEAN": []}
    monkeypatch.setattr(bot, "APPS_PROXY_URL", "https://script.google.com/macros/s/mock/exec")
    bot.mark_ok("px:docho", item_count=2)
    bot.mark_fail("px:ADB", "HTTP 502")
    rows = {row["key"]: row for row in bot.source_health_snapshot()}
    assert rows["px:docho"]["status"] == "degraded"
    assert rows["px:ADB"]["status"] == "failed"
    assert rows["px:ASEAN"]["status"] == "not_polled"


def test_telegram_channels_are_listed_without_reader(bot, monkeypatch):
    bot.STATE["channels"] = [{"u": "official_news", "title": "Official News"}]
    monkeypatch.setattr(bot, "tg_reader", None)
    monkeypatch.setattr(bot, "web_reader", None)
    assert bot.channel_urls() == ["tgch:official_news"]
    assert bot.fetch_channel("official_news") == []
    assert bot.health("tgch:official_news")["fail"] == 1
    assert bot.health("tgreader:reader")["fail"] == 1


def test_telegram_reader_success_records_channel_and_reader(bot, monkeypatch):
    bot.STATE["channels"] = [{"u": "official_news", "title": "Official News"}]

    class Reader:
        def fetch(self, username, limit):
            assert username == "official_news"
            assert limit == 25
            return [{
                "text": "Border statement\nDetails",
                "id": 17,
                "channel": "official_news",
                "ts": 1_800_000_000,
                "photo": None,
            }]

    monkeypatch.setattr(bot, "tg_reader", SimpleNamespace(get_reader=lambda: Reader()))
    monkeypatch.setattr(bot, "web_reader", None)
    items = bot.fetch_channel("official_news")
    assert len(items) == 1
    assert items[0]["title"] == "Border statement"
    assert bot.health("tgch:official_news")["fail"] == 0
    assert bot.health("tgch:official_news")["last_items"] == 1
    assert bot.health("tgreader:reader")["fail"] == 0


def test_web_reader_fallback_is_used_when_telethon_initialization_raises(bot, monkeypatch):
    username = "public_fallback"
    bot.STATE["channels"] = [{"u": username, "title": "Public Fallback"}]

    def broken_reader():
        raise RuntimeError("Telethon session unavailable")

    def web_fetch(channel, limit):
        assert channel == username
        assert limit == 25
        return [{
            "text": "Fallback headline\nDetails",
            "id": 23,
            "channel": "Public Fallback",
            "ts": 1_800_000_100,
            "photo": False,
            "url": "https://kiripo.st/example-story",
        }]

    monkeypatch.setattr(bot, "tg_reader", SimpleNamespace(get_reader=broken_reader))
    monkeypatch.setattr(bot, "web_reader", SimpleNamespace(fetch=web_fetch))

    items = bot.fetch_channel(username)

    assert len(items) == 1
    assert items[0]["title"] == "Fallback headline"
    assert items[0]["link"] == "https://kiripo.st/example-story"
    assert items[0]["domain"] == "kiripo.st"
    assert bot.health("tgch:" + username)["fail"] == 0
    assert bot.health("tgch:" + username)["last_items"] == 1
    assert bot.health("tgreader:reader")["fail"] == 0
    assert bot.health("tgreader:reader")["ok"] == 1


def test_telegram_reader_fetch_failure_does_not_increment_reader_ok(bot, monkeypatch):
    username = "flaky_reader"
    bot.STATE["channels"] = [{"u": username, "title": "Flaky Reader"}]

    class Reader:
        def fetch(self, *_args):
            raise TimeoutError("Telegram reader timeout")

    monkeypatch.setattr(bot, "tg_reader", SimpleNamespace(get_reader=lambda: Reader()))
    monkeypatch.setattr(bot, "web_reader", None)
    assert bot.fetch_channel(username) == []
    reader_health = bot.STATE["health"]["tgreader:reader"]
    assert reader_health["ok"] == 0
    assert reader_health["fail"] == 1
    assert bot.source_health_status({"key": "tgreader:reader", "kind": "telegram_reader"}) == "failed"


def test_telegram_reader_cache_hit_does_not_count_as_poll(bot, monkeypatch):
    username = "cached_news"
    bot.STATE["channels"] = [{"u": username, "title": "Cached News"}]
    bot._feed_cache["tgch:" + username] = {
        "items": [{"id": "cached", "title": "Cached item"}],
        "at": bot.time.time(),
    }

    class Reader:
        def fetch(self, *_args):
            raise AssertionError("cache hit must not fetch Telegram")

    monkeypatch.setattr(bot, "tg_reader", SimpleNamespace(get_reader=lambda: Reader()))
    monkeypatch.setattr(bot, "web_reader", None)
    assert bot.fetch_channel(username)[0]["id"] == "cached"
    reader_health = bot.STATE["health"].get("tgreader:reader", {})
    assert reader_health.get("ok", 0) == 0
    assert reader_health.get("last_attempt", 0) == 0


def test_configured_telegram_channel_not_polled_is_visible(bot):
    bot.STATE["channels"] = [{"u": "unpolled", "title": "Unpolled Channel"}]
    row = _row(bot, "tgch:unpolled")
    assert row["status"] == "not_polled"


def test_one_source_success_does_not_hide_another_failure(bot):
    bot.ALL_FEEDS = ["src:https://good.example/", "src:https://bad.example/"]
    bot.mark_ok("src:https://good.example/", item_count=4)
    bot.mark_fail("src:https://bad.example/", "HTTP 500")
    rows = {row["key"]: row for row in bot.source_health_snapshot()}
    assert rows["src:https://good.example/"]["status"] == "healthy"
    assert rows["src:https://bad.example/"]["status"] == "failed"


def test_resolved_rss_endpoints_are_reported_independently(bot):
    bot.ALL_FEEDS = ["src:https://publisher.example/"]
    bot.STATE["resolved"] = {
        "https://publisher.example/": {"type": "rss", "url": "https://publisher.example/feed.xml"},
        "https://other.example/": {"type": "rss", "url": "https://other.example/rss"},
    }
    bot.mark_ok("https://publisher.example/feed.xml", item_count=5)
    bot.mark_fail("https://other.example/rss", "HTTP 403")
    rows = {row["key"]: row for row in bot.source_health_snapshot()}
    assert rows["rss:https://publisher.example/feed.xml"]["status"] == "healthy"
    assert rows["rss:https://other.example/rss"]["status"] == "failed"
    assert rows["src:https://publisher.example/"]["status"] == "not_polled"


def test_proxy_missing_configuration_is_not_configured(bot, monkeypatch):
    bot.ALL_FEEDS = ["px:docho"]
    bot.PX_NEED = {"ADB": [], "ASEAN": []}
    monkeypatch.setattr(bot, "APPS_PROXY_URL", "")
    rows = {row["key"]: row for row in bot.source_health_snapshot()}
    assert rows["px:docho"]["status"] == "not_configured"
    assert rows["px:ADB"]["status"] == "not_configured"
    assert rows["px:ASEAN"]["status"] == "not_configured"


def test_disabled_custom_source_is_not_polled(bot):
    url = "https://disabled.example/"
    source = {"url": url, "name": "Disabled source", "disabled": True}
    bot.ALL_FEEDS = []
    bot.STATE["chats"] = {"1": {"sources": [source]}}
    assert bot.custom_source_urls({"sources": [source]}) == []
    assert _row(bot, "src:" + url)["status"] == "disabled"


def test_disabled_chat_subscription_does_not_disable_global_feed(bot):
    url = "https://shared.example/"
    bot.ALL_FEEDS = ["src:" + url]
    bot.STATE["chats"] = {"1": {"sources": [{"url": url, "name": "Shared", "disabled": True}]}}
    entry = bot.source_health_inventory()["src:" + url]
    # URL vẫn nằm trong ALL_FEEDS nên nguồn toàn cục vẫn được poll dù một chat tắt đăng ký riêng.
    assert entry["disabled"] is False
    assert bot.source_health_status(entry) == "not_polled"


def test_disabled_channel_is_not_polled(bot):
    bot.STATE["channels"] = [{"u": "disabled_news", "title": "Disabled", "disabled": True}]
    row = _row(bot, "tgch:disabled_news")
    assert row["status"] == "disabled"
    assert "tgch:disabled_news" not in bot.channel_urls()


def test_recent_success_then_failure_is_degraded_not_hidden(bot):
    bot.ALL_FEEDS = ["src:https://flaky.example/"]
    bot.mark_ok("src:https://flaky.example/", item_count=1)
    bot.mark_fail("src:https://flaky.example/", "temporary timeout")
    assert _row(bot, "src:https://flaky.example/")["status"] == "degraded"

def test_health_report_explains_legacy_and_inventory_counts(bot, monkeypatch):
    class FixedDateTime(bot.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 17, 0, tzinfo=tz)

    sent = []
    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: (sent.append((cid, text)) or {"message_id": 1}))
    bot.ALL_FEEDS = ["src:https://failed.example/", "src:https://unpolled.example/"]
    bot.PX_NEED = {}
    bot.STATE["health"] = {"src:https://failed.example/": {"fail": 3}}
    bot.STATE["channels"] = []
    bot.STATE["chats"] = {}
    bot.STATE["resolved"] = {}
    bot.STATE["hr_day"] = ""

    bot.health_report()

    report = sent[0][1]
    assert "Nguồn: 0/1 đọc được." in report
    assert "Giám sát nguồn: 0/2 hoạt động" in report
    assert "bản ghi health đã phát sinh" in report


def test_health_report_retries_after_telegram_send_failure(bot, monkeypatch):
    class FixedDateTime(bot.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 17, 0, tzinfo=tz)

    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda *_a, **_k: None)
    bot.STATE["hr_day"] = ""

    bot.health_report()

    assert bot.STATE["hr_day"] == ""
    monkeypatch.setattr(bot, "send", lambda *_a, **_k: {"message_id": 2})
    bot.health_report()
    assert bot.STATE["hr_day"] == "2026-11-29"


@pytest.mark.parametrize("sources", [
    [
        {"url": "https://shared.example/", "name": "Shared", "disabled": True},
        {"url": "https://shared.example/", "name": "Shared", "disabled": False},
    ],
    [
        {"url": "https://shared.example/", "name": "Shared", "disabled": False},
        {"url": "https://shared.example/", "name": "Shared", "disabled": True},
    ],
])
def test_shared_custom_source_is_enabled_if_any_subscription_is_enabled(bot, sources):
    bot.ALL_FEEDS = []
    bot.STATE["chats"] = {"1": {"sources": sources}}
    row = _row(bot, "src:https://shared.example/")
    assert row["status"] == "not_polled"
    assert row["disabled"] is False


def test_health_report_shows_safe_error_and_last_poll_time(bot, monkeypatch):
    class FixedDateTime(bot.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 17, 0, tzinfo=tz)

    sent = []
    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda _cid, message, *a, **k: (sent.append(message) or {"message_id": 3}))
    bot.ALL_FEEDS = ["src:https://failed.example/"]
    bot.PX_NEED = {}
    bot.STATE["health"] = {
        "src:https://failed.example/": {
            "fail": 1, "ok": 0,
            "last_attempt": bot.datetime(2026, 11, 29, 16, 45, tzinfo=bot.VN_TZ).timestamp(),
            "last_ok": 0, "last_items": None,
            "err": "HTTP 403 https://failed.example/?api_key=must-not-leak",
        }
    }
    bot.STATE["channels"] = []
    bot.STATE["chats"] = {}
    bot.STATE["resolved"] = {}
    bot.STATE["hr_day"] = ""

    bot.health_report()

    report = sent[0]
    assert "failed: failed.example (HTTP 403; poll 29/11 16:45)." in report
    assert "must-not-leak" not in report



def test_resolve_source_discovers_valid_empty_rss_child(bot, monkeypatch):
    root = "https://empty.example/"
    feed_url = "https://empty.example/feed"
    empty_feed = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Empty feed</title><link>https://empty.example/</link><description>No current stories</description></channel></rss>"""

    def fake_get(url, **_kwargs):
        if url == root:
            return SimpleNamespace(
                status_code=200, content=b"<html><title>Empty Example</title></html>",
                text="<html><title>Empty Example</title></html>", url=root,
            )
        if url == feed_url:
            return SimpleNamespace(status_code=200, content=empty_feed, text=empty_feed.decode(), url=feed_url)
        return SimpleNamespace(status_code=404, content=b"", text="", url=url)

    monkeypatch.setattr(bot.HTTP, "get", fake_get)
    monkeypatch.setattr(bot, "domain_slot", lambda _url: _NullContext())
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)

    resolved = bot.resolve_source(root)

    assert resolved["type"] == "rss"
    assert resolved["url"] == feed_url
    assert resolved["url"] in [row["health_key"] for row in bot.source_health_inventory().values()] or (
        "rss:" + feed_url in bot.source_health_inventory()
    )

def test_public_web_reader_is_used_when_telethon_reader_is_not_configured(bot, monkeypatch):
    username = "web_only_channel"
    bot.STATE["channels"] = [{"u": username, "title": "Web Only"}]

    def web_fetch(channel, limit):
        assert channel == username
        assert limit == 25
        return [{
            "text": "Public web headline",
            "id": 24,
            "channel": "Web Only",
            "ts": 1_800_000_200,
            "photo": False,
        }]

    monkeypatch.setattr(bot, "tg_reader", None)
    monkeypatch.setattr(bot, "web_reader", SimpleNamespace(fetch=web_fetch))

    items = bot.fetch_channel(username)

    assert len(items) == 1
    assert items[0]["title"] == "Public web headline"
    assert items[0]["link"] == "https://t.me/web_only_channel/24"
    assert bot.health("tgch:" + username)["fail"] == 0
    assert bot.health("tgch:" + username)["last_items"] == 1
    assert bot.health("tgreader:reader")["fail"] == 0
    assert bot.health("tgreader:reader")["ok"] == 1

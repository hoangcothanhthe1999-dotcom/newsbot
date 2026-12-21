"""Robots policy: deny on unverifiable robots.txt, allow only when the file is absent."""
import importlib
import os
import sys
from types import SimpleNamespace
from urllib.robotparser import RobotFileParser

import pytest
import requests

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
    yield mod
    sys.path.remove(ROOT)


def response(status, text=""):
    return SimpleNamespace(status_code=status, text=text)


def test_robots_200_obeys_disallow_and_caches_rules(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(
        bot,
        "safe_get",
        lambda url, **_kw: calls.append(url) or response(200, "User-agent: *\nDisallow: /private\n"),
    )

    assert bot.robots_allows("https://example.com/private/story") is False
    assert bot.robots_allows("https://example.com/public/story") is True
    assert calls == ["https://example.com/robots.txt"]


@pytest.mark.parametrize("status", [404, 410])
def test_missing_robots_file_allows_fulltext(bot, monkeypatch, status):
    monkeypatch.setattr(bot, "safe_get", lambda *_a, **_kw: response(status))
    assert bot.robots_allows("https://missing-robots.example/story") is True


@pytest.mark.parametrize("status", [401, 403, 429, 451, 500, 503])
def test_unavailable_or_restricted_robots_status_fails_closed(bot, monkeypatch, status):
    monkeypatch.setattr(bot, "safe_get", lambda *_a, **_kw: response(status))
    assert bot.robots_allows("https://restricted-robots.example/story") is False


def test_robots_fetch_exception_fails_closed_and_retries_after_short_ttl(bot, monkeypatch):
    calls = []

    def fail(url, **_kw):
        calls.append(url)
        raise requests.Timeout("robots timeout")

    monkeypatch.setattr(bot, "safe_get", fail)
    url = "https://timeout-robots.example/story"

    assert bot.robots_allows(url) is False
    assert bot.robots_allows(url) is False
    assert len(calls) == 1

    cached = bot._robots["timeout-robots.example"]
    bot._robots["timeout-robots.example"] = (cached[0], bot.time.time() - 1)
    def missing(url, **_kw):
        calls.append(url)
        return response(404)

    monkeypatch.setattr(bot, "safe_get", missing)
    assert bot.robots_allows(url) is True
    assert len(calls) == 2


def test_temporary_robots_error_does_not_block_fulltext_for_24_hours(bot, monkeypatch):
    url = "https://temporary-robots.example/story"
    bot._robots["temporary-robots.example"] = (False, bot.time.time() + 300)
    monkeypatch.setattr(bot, "FETCH_FULLTEXT", True)
    monkeypatch.setattr(bot, "robots_allows", lambda _url: False)

    assert bot.fetch_text({"real_link": url}) == ""
    assert "temporary-robots.example" not in bot._article_block


def test_explicit_robots_disallow_keeps_24_hour_article_block(bot, monkeypatch):
    url = "https://disallowed-robots.example/story"
    parser = RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: /"])
    bot._robots["disallowed-robots.example"] = (parser, bot.time.time() + 3600)
    monkeypatch.setattr(bot, "FETCH_FULLTEXT", True)
    monkeypatch.setattr(bot, "robots_allows", lambda _url: False)

    assert bot.fetch_text({"real_link": url}) == ""
    assert bot._article_block["disallowed-robots.example"] > bot.time.time() + 23 * 3600


def test_resolve_source_does_not_fetch_homepage_when_robots_disallows_it(bot, monkeypatch):
    root = "https://blocked-home.example/"
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)
    calls = []
    monkeypatch.setattr(bot, "safe_get", lambda *_a, **_kw: response(200, "User-agent: *\nDisallow: /\n"))
    monkeypatch.setattr(bot.HTTP, "get", lambda url, **_kw: calls.append(url) or SimpleNamespace(
        status_code=200, content=b"<html><title>Blocked</title></html>",
        text="<html><title>Blocked</title></html>", url=url,
    ))

    resolved = bot.resolve_source(root, force=True)

    assert resolved["error"] == "robots.txt không cho phép theo dõi"
    assert calls == []


def test_resolve_source_does_not_probe_rss_endpoint_disallowed_by_robots(bot, monkeypatch):
    root = "https://feed-policy.example/"
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)
    calls = []
    rules = "User-agent: *\nDisallow: /feed.xml\n"
    monkeypatch.setattr(bot, "safe_get", lambda *_a, **_kw: response(200, rules))

    def fake_get(url, **_kw):
        calls.append(url)
        return SimpleNamespace(
            status_code=200,
            content=b"<html><link rel='alternate' type='application/rss+xml' href='/feed.xml'></html>",
            text="<html><link rel='alternate' type='application/rss+xml' href='/feed.xml'></html>",
            url=url,
        )

    monkeypatch.setattr(bot.HTTP, "get", fake_get)
    from contextlib import nullcontext
    monkeypatch.setattr(bot, "domain_slot", lambda _url: nullcontext())

    resolved = bot.resolve_source(root, force=True)

    assert resolved["type"] == "page"
    assert root in calls
    assert "https://feed-policy.example/feed.xml" not in calls


def test_fetch_source_does_not_fetch_cached_rss_endpoint_disallowed_by_robots(bot, monkeypatch):
    home = "https://cached-feed-policy.example/"
    feed = "https://cached-feed-policy.example/feed.xml"
    bot.STATE["resolved"][home] = {"type": "rss", "url": feed, "name": "Cached Feed"}
    calls = []
    monkeypatch.setattr(bot, "public_url_ok", lambda _u: True)
    monkeypatch.setattr(bot, "_reader_links", lambda _u, base_url=None: (None, "offline"))
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: response(404))
    monkeypatch.setattr(
        bot, "safe_get",
        lambda *_a, **_kw: response(200, "User-agent: *\nDisallow: /feed.xml\n"),
    )
    monkeypatch.setattr(bot, "fetch_feed", lambda url: calls.append(url) or [])

    assert bot.fetch_source(home) == []
    assert calls == []
    assert bot.health("src:" + home)["fail"] == 1


def test_resolve_source_checks_robots_before_following_redirect(bot, monkeypatch):
    root = "https://redirect-origin.example/"
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)
    target = "https://redirect-target.example/blocked"
    calls = []

    monkeypatch.setattr(bot, "robots_allows", lambda url: url != target)

    def fake_get(url, **_kwargs):
        calls.append(url)
        return SimpleNamespace(
            status_code=302,
            headers={"Location": target},
            url=url,
        )

    monkeypatch.setattr(bot.HTTP, "get", fake_get)

    resolved = bot.resolve_source(root, force=True)

    assert resolved["type"] == "page"
    assert "robots.txt" in resolved["error"]
    assert calls == [root]


def test_robots_get_rechecks_public_address_after_redirect(bot, monkeypatch):
    origin = "https://public-origin.example/story"
    private_target = "http://127.0.0.1/admin"
    calls = []

    monkeypatch.setattr(bot, "public_url_ok", lambda url: url != private_target)
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)
    monkeypatch.setattr(
        bot.HTTP,
        "get",
        lambda url, **_kwargs: calls.append(url) or SimpleNamespace(
            status_code=302, headers={"Location": private_target}, url=url
        ),
    )

    with pytest.raises(RuntimeError, match="không công khai"):
        bot.robots_get(origin)

    assert calls == [origin]


def test_fetch_text_checks_robots_on_article_redirect_target(bot, monkeypatch):
    origin = "https://publisher.example/story"
    blocked_target = "https://cdn.publisher.example/restricted/story"
    calls = []

    monkeypatch.setattr(bot, "FETCH_FULLTEXT", True)
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)
    monkeypatch.setattr(bot, "robots_allows", lambda url: url != blocked_target)
    monkeypatch.setattr(bot, "safe_get", lambda *_a, **_kw: pytest.fail("safe_get must not follow article redirects"))
    monkeypatch.setattr(bot, "domain_slot", lambda _url: __import__("contextlib").nullcontext())
    monkeypatch.setattr(
        bot.HTTP,
        "get",
        lambda url, **_kwargs: calls.append(url) or SimpleNamespace(
            status_code=302, headers={"Location": blocked_target}, url=url
        ),
    )

    assert bot.fetch_text({"real_link": origin}) == ""
    assert calls == [origin]



def test_robots_get_stops_multihop_redirect_before_private_target(bot, monkeypatch):
    origin = "https://public-a.example/story"
    public_target = "https://public-b.example/story"
    private_target = "http://10.0.0.8/admin"
    redirects = {origin: public_target, public_target: private_target}
    calls = []

    monkeypatch.setattr(bot, "public_url_ok", lambda url: url != private_target)
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)

    def fake_get(url, **_kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=302, headers={"Location": redirects[url]}, url=url)

    monkeypatch.setattr(bot.HTTP, "get", fake_get)

    with pytest.raises(RuntimeError, match="không công khai"):
        bot.robots_get(origin)

    assert calls == [origin, public_target]


def test_robots_get_checks_https_robots_after_scheme_redirect(bot, monkeypatch):
    origin = "http://same-host.example/story"
    https_target = "https://same-host.example/story"
    calls = []

    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)
    monkeypatch.setattr(bot, "robots_allows", lambda url: url != https_target)
    monkeypatch.setattr(
        bot.HTTP,
        "get",
        lambda url, **_kwargs: calls.append(url) or SimpleNamespace(
            status_code=301, headers={"Location": https_target}, url=url
        ),
    )

    with pytest.raises(PermissionError, match="robots.txt"):
        bot.robots_get(origin)

    assert calls == [origin]


def test_robots_get_stops_redirect_loop_at_hop_limit(bot, monkeypatch):
    first = "https://loop-a.example/story"
    second = "https://loop-b.example/story"
    calls = []

    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)

    def fake_get(url, **_kwargs):
        calls.append(url)
        target = second if url == first else first
        return SimpleNamespace(status_code=302, headers={"Location": target}, url=url)

    monkeypatch.setattr(bot.HTTP, "get", fake_get)

    with pytest.raises(RuntimeError, match="quá nhiều chuyển hướng"):
        bot.robots_get(first, hops=2)

    assert calls == [first, second, first]

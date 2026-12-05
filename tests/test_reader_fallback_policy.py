"""Reader fallback (r.jina.ai) must never bypass a refusal (BLOCK_CODES/robots), but stays available for non-block errors."""
import importlib
import os
import sys
from types import SimpleNamespace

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
    monkeypatch.setattr(mod, "robots_allows", lambda *_a, **_kw: True)
    yield mod
    sys.path.remove(ROOT)


def _resp(status, text="<html></html>", url: str | None = "https://example.com/", headers=None):
    def raise_for_status():
        if status >= 400:
            raise RuntimeError(f"HTTP {status}")
    return SimpleNamespace(
        status_code=status,
        text=text,
        url=url,
        headers=headers or {},
        raise_for_status=raise_for_status,
    )


@pytest.mark.parametrize("status", [401, 403, 406, 429, 451, 503])
def test_blocked_status_does_not_use_reader(bot, monkeypatch, status):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(status))
    monkeypatch.setattr(bot, "_reader_links", lambda url: calls.append(url) or ([], ""))
    with pytest.raises(bot.ReaderBlocked):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == []


@pytest.mark.parametrize("status", [404, 500])
def test_http_errors_outside_block_list_use_reader(bot, monkeypatch, status):
    calls = []
    reader_links = {f"https://example.com/news/{i}": f"Headline {i}" for i in range(3)}
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(status))
    monkeypatch.setattr(
        bot, "_reader_links",
        lambda url: calls.append(url) or (reader_links, "Reader-rendered page"),
    )
    items = bot.fetch_page("https://example.com/", "Example")
    assert calls == ["https://example.com/"]
    assert len(items) == 3


@pytest.mark.parametrize("status", [404, 500])
def test_http_error_reraised_when_reader_unavailable(bot, monkeypatch, status):
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(status))
    monkeypatch.setattr(bot, "_reader_links", lambda url: (None, None))
    with pytest.raises(RuntimeError, match=f"HTTP {status}"):
        bot.fetch_page("https://example.com/", "Example")


def test_network_timeout_uses_reader(bot, monkeypatch):
    calls = []
    reader_links = {f"https://example.com/news/{i}": f"Headline {i}" for i in range(3)}

    def timeout(*_args, **_kwargs):
        raise bot.requests.Timeout("source timed out")

    monkeypatch.setattr(bot.HTTP, "get", timeout)
    monkeypatch.setattr(
        bot, "_reader_links",
        lambda url: calls.append(url) or (reader_links, "Reader-rendered page"),
    )
    items = bot.fetch_page("https://example.com/", "Example")
    assert calls == ["https://example.com/"]
    assert len(items) == 3


def test_network_timeout_reraised_when_reader_unavailable(bot, monkeypatch):
    def timeout(*_args, **_kwargs):
        raise bot.requests.Timeout("source timed out")

    monkeypatch.setattr(bot.HTTP, "get", timeout)
    monkeypatch.setattr(bot, "_reader_links", lambda url: (None, None))
    with pytest.raises(bot.requests.Timeout):
        bot.fetch_page("https://example.com/", "Example")


def test_robots_disallow_does_not_use_reader(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "robots_allows", lambda *_a, **_kw: False)
    monkeypatch.setattr(bot, "_reader_links", lambda url: calls.append(url) or ({}, ""))
    with pytest.raises(PermissionError):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == []


def test_redirect_chain_checks_robots_before_fetching_each_hop(bot, monkeypatch):
    source = "https://example.com/"
    blocked = "https://blocked.example.net/"
    allowed_final = "https://allowed.example.org/"
    calls = []
    monkeypatch.setattr(bot, "robots_allows", lambda url: url != blocked)

    def get(url, **_kwargs):
        calls.append(url)
        if url == source:
            return _resp(302, url=source, headers={"Location": blocked})
        if url == blocked:
            return _resp(302, url=blocked, headers={"Location": allowed_final})
        raise AssertionError(f"Unexpected redirect request: {url}")

    monkeypatch.setattr(bot.HTTP, "get", get)
    monkeypatch.setattr(bot, "_page_links", lambda *_a: pytest.fail("must not parse blocked redirect"))
    monkeypatch.setattr(bot, "_reader_links", lambda *_a: pytest.fail("must not use Reader"))
    with pytest.raises(PermissionError):
        bot.fetch_page(source, "Example")
    assert calls == [source]


def test_allowed_redirect_is_checked_before_target_fetch(bot, monkeypatch):
    source = "https://example.com/"
    target = "https://news.example.net/"
    calls = []
    monkeypatch.setattr(bot, "robots_allows", lambda url: url in {source, target})

    def get(url, **_kwargs):
        calls.append(url)
        if url == source:
            return _resp(302, url=source, headers={"Location": target})
        return _resp(200, "ok", url=target)

    monkeypatch.setattr(bot.HTTP, "get", get)
    monkeypatch.setattr(bot, "_page_links", lambda *_a: {
        f"{target}news/{i}": f"Headline {i}" for i in range(3)
    })
    items = bot.fetch_page(source, "Example")
    assert calls == [source, target]
    assert len(items) == 3


def test_redirect_target_404_uses_reader_on_last_robots_checked_url(bot, monkeypatch):
    source = "https://example.com/"
    target = "https://news.example.net/"
    direct_calls = []
    reader_calls = []
    reader_links = {f"{target}news/{i}": f"Headline {i}" for i in range(3)}

    def get(url, **_kwargs):
        direct_calls.append(url)
        if url == source:
            return _resp(302, url=source, headers={"Location": target})
        return _resp(404, url=target)

    monkeypatch.setattr(bot.HTTP, "get", get)
    monkeypatch.setattr(
        bot, "_reader_links",
        lambda url: reader_calls.append(url) or (reader_links, "Reader-rendered page"),
    )
    items = bot.fetch_page(source, "Example")
    assert direct_calls == [source, target]
    assert reader_calls == [target]
    assert len(items) == 3


def test_redirect_target_timeout_uses_reader_on_last_robots_checked_url(bot, monkeypatch):
    source = "https://example.com/"
    target = "https://news.example.net/"
    direct_calls = []
    reader_calls = []
    reader_links = {f"{target}news/{i}": f"Headline {i}" for i in range(3)}

    def get(url, **_kwargs):
        direct_calls.append(url)
        if url == source:
            return _resp(302, url=source, headers={"Location": target})
        raise bot.requests.Timeout("target timed out")

    monkeypatch.setattr(bot.HTTP, "get", get)
    monkeypatch.setattr(
        bot, "_reader_links",
        lambda url: reader_calls.append(url) or (reader_links, "Reader-rendered page"),
    )
    items = bot.fetch_page(source, "Example")
    assert direct_calls == [source, target]
    assert reader_calls == [target]
    assert len(items) == 3


def test_missing_response_url_uses_requested_url(bot, monkeypatch):
    source = "https://example.com/"
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(200, "ok", url=None))
    monkeypatch.setattr(bot, "_page_links", lambda *_a: {
        f"{source}news/{i}": f"Headline {i}" for i in range(3)
    })
    items = bot.fetch_page(source, "Example")
    assert len(items) == 3


def test_js_page_with_few_links_uses_successful_reader_result(bot, monkeypatch):
    calls = []
    reader_links = {"https://example.com/news/1": "A real headline"}
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(200, "<html>no links</html>"))
    monkeypatch.setattr(
        bot, "_reader_links",
        lambda url: calls.append(url) or (reader_links, "Reader-rendered page"),
    )
    items = bot.fetch_page("https://example.com/", "Example")
    assert calls == ["https://example.com/"]
    assert [item["title"] for item in items] == ["A real headline"]


def test_parser_error_uses_reader(bot, monkeypatch):
    calls = []
    reader_links = {f"https://example.com/news/{i}": f"Headline {i}" for i in range(3)}
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(200, "valid"))
    monkeypatch.setattr(bot, "_page_links", lambda *_a: (_ for _ in ()).throw(ValueError("parser bug")))
    monkeypatch.setattr(
        bot, "_reader_links",
        lambda url: calls.append(url) or (reader_links, "Reader-rendered page"),
    )
    items = bot.fetch_page("https://example.com/", "Example")
    assert calls == ["https://example.com/"]
    assert len(items) == 3


def test_js_page_with_few_links_still_may_use_reader(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(200, "<html>no links</html>"))
    monkeypatch.setattr(bot, "_reader_links", lambda url: calls.append(url) or (None, ""))
    with pytest.raises(RuntimeError):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == ["https://example.com/"]

"""Reader fallback (r.jina.ai) must never be used to get around a source that refused access."""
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


def _resp(status, text="<html></html>", url="https://example.com/"):
    def raise_for_status():
        if status >= 400:
            raise RuntimeError(f"HTTP {status}")
    return SimpleNamespace(status_code=status, text=text, url=url, raise_for_status=raise_for_status)


@pytest.mark.parametrize("status", [401, 403, 406, 429, 451, 503])
def test_blocked_status_does_not_use_reader(bot, monkeypatch, status):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(status))
    monkeypatch.setattr(bot, "_reader_links", lambda url: calls.append(url) or ([], ""))
    with pytest.raises(bot.ReaderBlocked):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == []


@pytest.mark.parametrize("status", [404, 500])
def test_http_errors_outside_block_list_do_not_use_reader(bot, monkeypatch, status):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(status))
    monkeypatch.setattr(bot, "_reader_links", lambda url: calls.append(url) or ({}, ""))
    with pytest.raises(RuntimeError):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == []


def test_network_timeout_does_not_use_reader(bot, monkeypatch):
    calls = []

    def timeout(*_args, **_kwargs):
        raise bot.requests.Timeout("source timed out")

    monkeypatch.setattr(bot.HTTP, "get", timeout)
    monkeypatch.setattr(bot, "_reader_links", lambda url: calls.append(url) or ({}, ""))
    with pytest.raises(bot.requests.Timeout):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == []


def test_redirect_target_must_also_allow_robots(bot, monkeypatch):
    source = "https://example.com/"
    redirected = "https://blocked.example.net/"
    parsed = []
    reader_calls = []
    monkeypatch.setattr(bot, "robots_allows", lambda url: url == source)
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(200, "ok", url=redirected))
    monkeypatch.setattr(bot, "_page_links", lambda *_a: parsed.append(True) or {
        f"https://blocked.example.net/news/{i}": f"Headline {i}" for i in range(3)
    })
    monkeypatch.setattr(bot, "_reader_links", lambda url: reader_calls.append(url) or ({}, ""))
    with pytest.raises(PermissionError):
        bot.fetch_page(source, "Example")
    assert parsed == []
    assert reader_calls == []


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


def test_parser_error_does_not_use_reader(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(200, "valid"))
    monkeypatch.setattr(bot, "_page_links", lambda *_a: (_ for _ in ()).throw(ValueError("parser bug")))
    monkeypatch.setattr(bot, "_reader_links", lambda url: calls.append(url) or ({}, ""))
    with pytest.raises(ValueError, match="parser bug"):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == []


def test_js_page_with_few_links_still_may_use_reader(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(200, "<html>no links</html>"))
    monkeypatch.setattr(bot, "_reader_links", lambda url: calls.append(url) or (None, ""))
    with pytest.raises(RuntimeError):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == ["https://example.com/"]

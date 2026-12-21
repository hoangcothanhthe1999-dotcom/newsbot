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
    monkeypatch.setattr(mod, "public_url_ok", lambda *_a, **_kw: True)
    yield mod
    sys.path.remove(ROOT)


def _resp(status, text="<html></html>", url="https://example.com/"):
    def raise_for_status():
        if status >= 400:
            raise RuntimeError(f"HTTP {status}")
    return SimpleNamespace(status_code=status, text=text, url=url, raise_for_status=raise_for_status)


@pytest.mark.parametrize("status", [401, 403, 429, 451])   # 503 là lỗi tạm, xem test_audit_20261216_bot_fetch.py
def test_blocked_status_does_not_use_reader(bot, monkeypatch, status):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(status))
    monkeypatch.setattr(bot, "_reader_links", lambda url, base_url=None: calls.append(url) or ({}, ""))
    with pytest.raises(bot.ReaderBlocked):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == []


def test_js_page_with_few_links_still_may_use_reader(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(200, "<html>no links</html>"))
    monkeypatch.setattr(bot, "_reader_links", lambda url, base_url=None: calls.append(url) or (None, ""))
    with pytest.raises(RuntimeError):
        bot.fetch_page("https://example.com/", "Example")
    assert calls == ["https://example.com/"]

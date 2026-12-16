"""robots_get ghi chặng và miền bị chặn trong thông báo lỗi để chẩn đoán (chính URL hay đích chuyển hướng)."""
import os

import pytest

_PREV_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "0:test")
import bot

if _PREV_TOKEN is None:   # token giả chỉ cần lúc import bot: không để lọt sang các module test khác
    os.environ.pop("TELEGRAM_BOT_TOKEN", None)


class Resp:
    def __init__(self, status, location=None):
        self.status_code = status
        self.headers = {"Location": location} if location else {}


def test_blocked_redirect_target_is_named(monkeypatch):
    monkeypatch.setattr(bot, "public_url_ok", lambda u: True)
    monkeypatch.setattr(bot, "robots_allows", lambda u: "blocked.example" not in u)
    monkeypatch.setattr(bot.HTTP, "get", lambda url, **kw: Resp(302, "https://blocked.example/consent"))
    with pytest.raises(PermissionError) as e:
        bot.robots_get("https://news.example/rss/search?q=x")
    assert "chặng 1" in str(e.value) and "blocked.example" in str(e.value)


def test_blocked_first_url_is_hop_zero(monkeypatch):
    monkeypatch.setattr(bot, "public_url_ok", lambda u: True)
    monkeypatch.setattr(bot, "robots_allows", lambda u: False)
    with pytest.raises(PermissionError) as e:
        bot.robots_get("https://news.example/rss")
    assert "chặng 0" in str(e.value) and "news.example" in str(e.value)


def test_blocked_url_diagnostic_uses_hostname_only(monkeypatch):
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)
    monkeypatch.setattr(bot, "robots_allows", lambda _url: False)
    with pytest.raises(PermissionError) as e:
        bot.robots_get("https://user:password@news.example:8443/rss")
    message = str(e.value)
    assert "news.example" in message
    assert "user" not in message
    assert "password" not in message
    assert "8443" not in message

"""A4 (báo cáo MEF 08/12): fallback Google News `site:<nguồn chính thức>` chỉ có hiệu lực khi robots.txt của
news.google.com cho phép. Nếu Disallow: / thì URL fallback vẫn được sinh ra nhưng KHÔNG đọc được tin nào,
và lỗi phải được ghi rõ là robots chặn, không coi fallback là đang chạy."""
import importlib
import os
import sys
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEF = "src:https://mef.gov.kh/"
RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>MEF public debt</title><link>https://news.example/a</link><pubDate>Mon, 08 Dec 2026 02:00:00 GMT</pubDate></item>
</channel></rss>"""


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
    monkeypatch.setattr(mod, "public_url_ok", lambda _u: True)
    mod._robots.clear()
    mod._feed_cache.clear()
    yield mod
    mod._robots.clear()
    sys.path.remove(ROOT)


def _mef_gnews_url(bot):
    bot.mark_fail(MEF, "HTTP 403 (bị từ chối)")
    bot.mark_fail(MEF, "HTTP 403 (bị từ chối)")
    urls = [u for u in bot.official_gnews_fallback_urls() if "site%3Amef.gov.kh" in u]
    assert urls, "tiên quyết: nguồn chính thức lỗi phải sinh URL fallback"
    return urls[0]


def test_fallback_gnews_dead_when_google_robots_disallow(bot, monkeypatch):
    def fake_get(url, *a, **k):
        assert "robots.txt" in url, "không được tải RSS khi robots cấm"
        return SimpleNamespace(status_code=200, text="User-agent: *\nDisallow: /\n")
    monkeypatch.setattr(bot, "safe_get", fake_get)
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_k: pytest.fail("không được gọi HTTP tới Google News"))
    url = _mef_gnews_url(bot)
    assert bot.robots_allows(url) is False
    assert bot.fetch_feed(url) == []
    h = bot.health(url)
    assert h["fail"] >= 1 and "robots" in h["err"]


def test_fallback_gnews_works_when_google_robots_allow(bot, monkeypatch):
    monkeypatch.setattr(bot, "safe_get", lambda *_a, **_k: SimpleNamespace(status_code=200, text="User-agent: *\nAllow: /\n"))
    headers = SimpleNamespace(get=lambda *_a, **_k: "")
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_k: SimpleNamespace(
        status_code=200, content=RSS, headers=headers, url="x", raise_for_status=lambda: None))
    url = _mef_gnews_url(bot)
    assert bot.robots_allows(url) is True
    items = bot.fetch_feed(url)
    assert items and bot.health(url)["fail"] == 0

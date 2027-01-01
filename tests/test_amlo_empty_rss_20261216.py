"""AMLO: trang /en/ quảng cáo RSS Joomla hợp lệ nhưng rỗng nên nguồn luôn trả 0 bài (16/12/2026).

Fixture là HTML thật của /index.php/th/news (rút gọn: vài link menu + 3 bài đầu), tải từ runner GitHub 16/12/2026.
"""
import importlib
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://www.amlo.go.th/index.php/th/news"
HTML = (Path(__file__).parent / "fixtures" / "amlo_th_news_20261216.html").read_text(encoding="utf-8")


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    monkeypatch.syspath_prepend(ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    return mod


def test_amlo_direct_html_retired_in_favor_of_search(bot):
    entries = [s for s in bot.OFFICIAL_SITES if "amlo.go.th" in s["url"]]
    assert entries == []


def test_amlo_is_not_redirected_to_empty_joomla_feed(bot, monkeypatch):
    page = '<link href="/index.php/th/news?format=feed&type=rss" rel="alternate" type="application/rss+xml">' + HTML
    empty = b'<?xml version="1.0"?><rss version="2.0"><channel><title>Home</title></channel></rss>'

    def fake_get(url, **kwargs):
        body = empty if "format=feed" in url else page.encode()
        return SimpleNamespace(status_code=200, content=body, text=body.decode(), url=url)

    monkeypatch.setattr(bot, "_NO_RSS_REDIRECT_URLS", {URL})
    monkeypatch.setattr(bot, "robots_allows", lambda url: True)
    monkeypatch.setattr(bot, "robots_get", fake_get)
    res = bot.resolve_source(URL, force=True)
    assert (res["type"], res["url"]) == ("page", URL)


def test_amlo_parser_keeps_only_news_detail_links(bot):
    assert "/index.php/th/strategy/2017-06-20-08-32-57" in HTML  # link menu thật, phải bị loại
    links = bot._page_links(HTML, URL)
    assert len(links) >= 3
    assert all(re.search(r"/index\.php/th/news/detail/\d+$", link) for link in links), sorted(links)
    assert "https://www.amlo.go.th/index.php/th/news/detail/20495" in links

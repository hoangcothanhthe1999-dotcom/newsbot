"""Krungthep Turakij: trang chủ trả 403, đọc news sitemap khai trong robots.txt (16/12/2026).

Fixture rút gọn từ /sitemap/latest thật ngày 16/12/2026 (giữ nguyên loc, giờ đăng, tiêu đề).
"""
import importlib
import os
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://www.bangkokbiznews.com/sitemap/latest"
XML = (Path(__file__).parent / "fixtures" / "bangkokbiznews_sitemap_latest_20261216.xml").read_bytes()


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


def _serve(body, status=200):
    def get(url, **kwargs):
        def check():
            if status >= 400:
                raise RuntimeError(f"HTTP {status}")
        return SimpleNamespace(status_code=status, content=body, raise_for_status=check)
    return get


def test_configured_url_is_the_sitemap(bot):
    urls = [s["url"] for p in bot.LANG_SOURCES.values() for s in p if "bangkokbiznews.com" in s["url"]]
    assert urls == [URL]


def test_fetch_source_reads_sitemap_without_html_discovery(bot, monkeypatch):
    monkeypatch.setattr(bot, "robots_get", _serve(XML))
    monkeypatch.setattr(bot, "resolve_source", lambda *a, **k: pytest.fail("không được dò HTML/RSS"))
    items = bot.fetch_source(URL, "Krungthep Turakij", allow_fallback=False)
    assert [i["link"].rsplit("/", 1)[-1] for i in items] == ["1265070", "1265068", "1265066"]
    first = items[0]
    assert first["title"].startswith("ไขปมค่าจ้าง")
    assert first["source"] == "Krungthep Turakij" and first["lang"] == "th"
    assert first["published_at"] == int(datetime.fromisoformat("2026-12-16T19:12:00+07:00").timestamp())


@pytest.mark.parametrize("body", [b"<html>blocked</html>", b"<urlset", b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><urlset/>'])
def test_bad_payload_is_a_failure_not_an_empty_success(bot, monkeypatch, body):
    import bangkokbiznews_sitemap as sm
    with pytest.raises(ValueError):
        sm.fetch_items(_serve(body))


def test_foreign_links_are_dropped(bot):
    import bangkokbiznews_sitemap as sm
    xml = XML.replace(b"https://www.bangkokbiznews.com/news/royal/1265068", b"https://evil.example/news/1")
    assert len(sm.fetch_items(_serve(xml))) == 2

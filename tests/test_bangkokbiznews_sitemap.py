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


def test_double_escaped_html_entities_in_title_are_unescaped(bot):
    """W23 30/12: bangkokbiznews sitemap mã hóa kép &#039; thành &amp;#039; khiến tiêu đề còn nguyên chuỗi &#039;."""
    import bangkokbiznews_sitemap as sm
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
        ' xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">'
        '<url><loc>https://www.bangkokbiznews.com/politics/1266908</loc>'
        '<news:news><news:publication_date>2026-12-30T13:30:00+07:00</news:publication_date>'
        '<news:title>เร่งเคลียร์ &amp;#039;ชายแดนไทย-กัมพูชา&amp;#039; &amp;#039;TMAC&amp;#039; พบ ทุ่นระเบิดสังหารบุคคล 2,907 ทุ่น</news:title>'
        '</news:news></url></urlset>'
    ).encode()
    items = sm.parse_items(xml, "Krungthep Turakij")
    assert len(items) == 1
    assert items[0]["title"] == "เร่งเคลียร์ 'ชายแดนไทย-กัมพูชา' 'TMAC' พบ ทุ่นระเบิดสังหารบุคคล 2,907 ทุ่น"
    assert "&#039;" not in items[0]["title"]

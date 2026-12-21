"""Trang cơ quan: nhận diện WAF 'Request Rejected' (không đi vòng) và lấy nhãn từ ảnh/slug khi link không có chữ."""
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


def _resp(text, url="https://gov.example.gov.kh/"):
    return SimpleNamespace(status_code=200, text=text, url=url, raise_for_status=lambda: None)


WAF = ("<html><head><title>Request Rejected</title></head><body>The requested URL was rejected. "
       "Please consult with your administrator. Your support ID is: 9dccd285-0dc3-4222-ad94-2749493adb70"
       "<br><a href='javascript:history.back();'>[Go Back]</a></body></html>")


def test_waf_rejected_page_is_block_not_js_and_skips_reader(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "robots_get", lambda *_a, **_kw: _resp(WAF))
    monkeypatch.setattr(bot, "_reader_links", lambda url, base_url=None: calls.append(url) or ({}, ""))
    with pytest.raises(bot.ReaderBlocked) as ei:
        bot.fetch_page("https://gov.example.gov.kh/", "Gov")
    assert "bị từ chối" in str(ei.value)
    assert calls == []   # không đi vòng qua dịch vụ trung gian
    assert bot._is_deliberate_block(str(ei.value))   # cooldown dài 6 giờ


def test_normal_short_page_without_links_still_uses_reader(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "robots_get", lambda *_a, **_kw: _resp("<html><body>Please enable JavaScript</body></html>"))
    monkeypatch.setattr(bot, "_reader_links", lambda url, base_url=None: calls.append(url) or (None, None))
    with pytest.raises(RuntimeError):
        bot.fetch_page("https://gov.example.gov.kh/", "Gov")
    assert calls == ["https://gov.example.gov.kh/"]


def test_image_only_anchors_use_alt_title_and_slug(bot):
    html = (
        '<a href="/recent-news/a1/"><img src="x.jpg" alt="21 investment projects registered in November 2026"></a>'
        '<a href="/recent-news/b2/" title="Courtesy meeting with Australia Awards recipients"><img src="y.jpg"></a>'
        '<a href="/recent-news/working-meeting-with-hanil-electric-delegation/"><img src="z.jpg"></a>'
        '<a href="/about/"><img src="logo.jpg"></a>'
        '<a href="/news/12345/"><img src="n.jpg"></a>'
    )
    links = bot._page_links(html, "https://cdc.example.gov.kh/recent-news/")
    assert links["https://cdc.example.gov.kh/recent-news/a1/"].startswith("21 investment projects")
    assert links["https://cdc.example.gov.kh/recent-news/b2/"].startswith("Courtesy meeting")
    assert "working meeting with hanil" in links["https://cdc.example.gov.kh/recent-news/working-meeting-with-hanil-electric-delegation/"]
    assert "https://cdc.example.gov.kh/about/" not in links       # logo/menu: không nhãn, không đường dẫn tin
    assert "https://cdc.example.gov.kh/news/12345/" not in links  # slug chỉ là số


def test_text_label_unchanged(bot):
    html = '<a href="/x/1">Prime Minister receives the Japanese ambassador today</a>' * 1
    links = bot._page_links(html, "https://a.example.com/")
    assert links == {"https://a.example.com/x/1": "Prime Minister receives the Japanese ambassador today"}

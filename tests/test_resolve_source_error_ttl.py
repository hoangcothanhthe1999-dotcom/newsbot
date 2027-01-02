"""Regression tests for transient errors in resolve_source() caching TTL."""

import importlib
import os
import sys
from contextlib import nullcontext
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
    yield mod
    sys.path.remove(ROOT)


def test_resolve_source_error_expires_after_retry_ttl_not_7_days(bot, monkeypatch):
    url = "https://www.akp.gov.kh/kh/rss.xml"
    rss_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<rss version="2.0"><channel><title>AKP Khmer</title>'
        b"<item><title>Test</title><link>https://www.akp.gov.kh/kh/post/detail/389428</link></item>"
        b"</channel></rss>"
    )
    now = [1_700_000_000.0]
    monkeypatch.setattr(bot.time, "time", lambda: now[0])
    monkeypatch.setattr(bot, "domain_slot", lambda _u: nullcontext())
    monkeypatch.setattr(bot, "robots_allows", lambda _u: False)
    bot._robots_reason["www.akp.gov.kh"] = "unverifiable:HTTP 415"

    first = bot.resolve_source(url)
    assert first["type"] == "page"
    assert "HTTP 415" in first.get("error", "")

    # Advance past ROBOTS_RETRY_TTL (far short of 7 days) and recover robots + feed
    now[0] += bot.ROBOTS_RETRY_TTL + 5
    monkeypatch.setattr(bot, "robots_allows", lambda _u: True)
    monkeypatch.setattr(
        bot,
        "robots_get",
        lambda u, **_kw: SimpleNamespace(status_code=200, content=rss_xml, text=rss_xml.decode("utf-8"), url=u),
    )

    second = bot.resolve_source(url)
    assert second["type"] == "rss"
    assert second["url"] == url
    assert "error" not in second


def test_resolve_source_error_stays_cached_within_retry_ttl(bot, monkeypatch):
    url = "https://www.akp.gov.kh/kh/rss.xml"
    now = [1_700_000_000.0]
    calls = []
    monkeypatch.setattr(bot.time, "time", lambda: now[0])
    monkeypatch.setattr(bot, "robots_allows", lambda _u: calls.append(_u) or False)
    bot._robots_reason["www.akp.gov.kh"] = "unverifiable:HTTP 415"

    first = bot.resolve_source(url)
    assert "error" in first
    assert len(calls) == 1

    now[0] += 10
    second = bot.resolve_source(url)
    assert second["error"] == first["error"]
    assert len(calls) == 1


def _akp_site(bot, monkeypatch, home_title, rss_status):
    """Trang chủ trả 200; rss.xml trả rss_status[0] (415 lúc bị chặn, 200 khi đã hồi phục)."""
    home = f"<html><head><title>{home_title}</title></head><body></body></html>".encode()
    rss = b'<rss version="2.0"><channel><title>AKP</title><item><title>T</title><link>https://akp.gov.kh/post/detail/1</link></item></channel></rss>'
    calls = []

    def get(u, **_kw):
        calls.append(u)
        if u == "https://akp.gov.kh/":
            return SimpleNamespace(status_code=200, content=home, text=home.decode(), url=u)
        status = rss_status[0] if u.endswith("/rss.xml") else 404
        body = rss if status == 200 else b""
        return SimpleNamespace(status_code=status, content=body, text=body.decode(), url=u)

    monkeypatch.setattr(bot, "domain_slot", lambda _u: nullcontext())
    monkeypatch.setattr(bot, "robots_allows", lambda _u: True)
    monkeypatch.setattr(bot, "robots_get", get)
    return calls


@pytest.mark.parametrize("title", ["One moment, please...", "Just a moment...", "Request Rejected"])
def test_block_page_does_not_lock_out_rss_for_7_days(bot, monkeypatch, title):
    """24/12 07:19: AKP trả trang chờ + rss.xml 415, bot ghi "page" và bỏ RSS 7 ngày dù RSS đã chạy lại."""
    now, rss_status = [1_700_000_000.0], [415]
    monkeypatch.setattr(bot.time, "time", lambda: now[0])
    calls = _akp_site(bot, monkeypatch, title, rss_status)
    assert bot.resolve_source("https://akp.gov.kh/")["type"] == "page"

    rss_status[0], before = 200, len(calls)
    now[0] += 60
    assert bot.resolve_source("https://akp.gov.kh/")["type"] == "page"
    assert len(calls) == before   # chưa tới hạn thì không dò lại

    now[0] += bot.BLOCK_PAGE_RETRY_TTL if hasattr(bot, "BLOCK_PAGE_RETRY_TTL") else 6 * 3600
    again = bot.resolve_source("https://akp.gov.kh/")
    assert (again["type"], again["url"]) == ("rss", "https://akp.gov.kh/rss.xml")


def test_real_home_page_without_rss_is_still_cached_7_days(bot, monkeypatch):
    now = [1_700_000_000.0]
    monkeypatch.setattr(bot.time, "time", lambda: now[0])
    calls = _akp_site(bot, monkeypatch, "Agence Kampuchea Presse", [404])
    bot.resolve_source("https://akp.gov.kh/")
    before = len(calls)
    now[0] += 6 * 86400
    assert bot.resolve_source("https://akp.gov.kh/")["type"] == "page"
    assert len(calls) == before


@pytest.mark.parametrize("title", ["One moment, please...", "Just a moment...", "Request Rejected"])
def test_resolve_source_preserves_verified_rss_on_waf_block_page(bot, monkeypatch, title):
    """02/01/2027: AKP Khmer dang co RSS hop le; force re-resolve gap WAF 'One moment, please...' khong duoc ghi de thanh page."""
    home = "https://akp.gov.kh/kh"
    rss_url = "https://akp.gov.kh/kh/rss.xml"
    now = [1_700_000_000.0]
    monkeypatch.setattr(bot.time, "time", lambda: now[0])
    bot.STATE["resolved"][home] = {
        "type": "rss",
        "url": rss_url,
        "name": "AKP Khmer",
        "at": now[0] - 3600,
    }

    home_html = f"<html><head><title>{title}</title></head><body></body></html>".encode()

    def fake_get(u, **_kw):
        if u == home:
            return SimpleNamespace(status_code=200, content=home_html, text=home_html.decode(), url=u)
        return SimpleNamespace(status_code=415, content=b"", text="", url=u)

    monkeypatch.setattr(bot, "domain_slot", lambda _u: nullcontext())
    monkeypatch.setattr(bot, "robots_allows", lambda _u: True)
    monkeypatch.setattr(bot, "robots_get", fake_get)

    res = bot.resolve_source(home, force=True)
    assert res["type"] == "rss"
    assert res["url"] == rss_url
    assert res["name"] == "AKP Khmer"
    assert "error" not in res
    assert bot.STATE["resolved"][home]["type"] == "rss"
    assert bot.STATE["resolved"][home]["url"] == rss_url


def test_resolve_source_preserves_verified_rss_on_transient_http_and_unverifiable_robots(bot, monkeypatch):
    """Khi dò lại gặp HTTP 405/503 hoặc robots.txt không xác minh được (WAF 403), giữ nguyên RSS đã xác minh."""
    home = "https://www.dap-news.com/"
    rss_url = "https://dap-news.com/feed/"
    now = [1_700_000_000.0]
    monkeypatch.setattr(bot.time, "time", lambda: now[0])
    monkeypatch.setattr(bot, "domain_slot", lambda _u: nullcontext())

    # Trường hợp 1: trang chủ trả HTTP 405 (WAF chặn IP runner)
    bot.STATE["resolved"][home] = {"type": "rss", "url": rss_url, "name": "DAP News", "at": now[0] - 3600}
    monkeypatch.setattr(bot, "robots_allows", lambda _u: True)
    monkeypatch.setattr(
        bot,
        "robots_get",
        lambda u, **_kw: SimpleNamespace(status_code=405, content=b"", text="", url=u),
    )
    res_http = bot.resolve_source(home, force=True)
    assert (res_http["type"], res_http["url"]) == ("rss", rss_url)
    assert bot.STATE["resolved"][home]["type"] == "rss"

    # Trường hợp 2: robots.txt không xác minh được (HTTP 403 từ WAF)
    bot.STATE["resolved"][home] = {"type": "rss", "url": rss_url, "name": "DAP News", "at": now[0] - 3600}
    monkeypatch.setattr(bot, "robots_allows", lambda _u: False)
    bot._robots_reason["www.dap-news.com"] = "unverifiable:HTTP 403"
    res_robots = bot.resolve_source(home, force=True)
    assert (res_robots["type"], res_robots["url"]) == ("rss", rss_url)
    assert bot.STATE["resolved"][home]["type"] == "rss"


def test_resolve_source_does_not_preserve_rss_when_robots_explicitly_disallows(bot, monkeypatch):
    """Nếu robots.txt trả 200 và chủ động CẤM (disallow), không giữ lại RSS cũ."""
    home = "https://disallowed-rss.example/"
    rss_url = "https://disallowed-rss.example/feed/"
    bot.STATE["resolved"][home] = {"type": "rss", "url": rss_url, "name": "Example", "at": 1_700_000_000.0}
    monkeypatch.setattr(bot, "robots_allows", lambda _u: False)
    bot._robots_reason["disallowed-rss.example"] = "disallow"

    res = bot.resolve_source(home, force=True)
    assert res["type"] == "page"
    assert res["error"] == "robots.txt không cho phép theo dõi"
    assert bot.STATE["resolved"][home]["type"] == "page"


def test_resolve_source_still_switches_rss_to_page_on_real_homepage_without_rss(bot, monkeypatch):
    """Nếu trang chủ trả 200 với tiêu đề thật (không phải trang chặn WAF) và không còn RSS -> chuyển sang page."""
    home = "https://akp.gov.kh/"
    now = [1_700_000_000.0]
    monkeypatch.setattr(bot.time, "time", lambda: now[0])
    bot.STATE["resolved"][home] = {
        "type": "rss",
        "url": "https://akp.gov.kh/rss.xml",
        "name": "AKP",
        "at": now[0] - 3600,
    }
    _akp_site(bot, monkeypatch, "Agence Kampuchea Presse", [404])

    res = bot.resolve_source(home, force=True)
    assert res["type"] == "page"
    assert res["name"] == "Agence Kampuchea Presse"
    assert bot.STATE["resolved"][home]["type"] == "page"


def test_resolve_source_does_not_preserve_rss_for_no_rss_redirect_urls(bot, monkeypatch):
    """Nguồn nằm trong _NO_RSS_REDIRECT_URLS không bao giờ được giữ lại kiểu rss cũ."""
    home = "https://www.cdc.gov.kh/"
    now = [1_700_000_000.0]
    monkeypatch.setattr(bot.time, "time", lambda: now[0])
    monkeypatch.setattr(bot, "_NO_RSS_REDIRECT_URLS", {home})
    bot.STATE["resolved"][home] = {
        "type": "rss",
        "url": "https://www.cdc.gov.kh/feed/",
        "name": "CDC",
        "at": now[0] - 3600,
    }
    home_html = b"<html><head><title>One moment, please...</title></head><body></body></html>"
    monkeypatch.setattr(bot, "domain_slot", lambda _u: nullcontext())
    monkeypatch.setattr(bot, "robots_allows", lambda _u: True)
    monkeypatch.setattr(
        bot,
        "robots_get",
        lambda u, **_kw: SimpleNamespace(status_code=200, content=home_html, text=home_html.decode(), url=u),
    )

    res = bot.resolve_source(home, force=True)
    assert res["type"] == "page"
    assert bot.STATE["resolved"][home]["type"] == "page"

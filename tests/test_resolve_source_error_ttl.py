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

"""Hồi quy 31/12/2026: Gia cố độ tin cậy 3 lớp cho World Bank và ADB.

1. silence_monitor: nhận diện WB & ADB là nguồn chiến lược và phát hiện "chết ngầm HTTP 200"
   (last_published_item đóng băng quá ngưỡng ngày dù last_ok vẫn mới).
2. source_intelligence.FALLBACK_CHAINS: dự phòng chéo trực tiếp cho 2 API WB và 2 RSS ADB.
3. bot.fetch_source: khi WB API lỗi HTTP hoặc trả 0 bài (đổi schema) thì tự động gọi fallback.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

import silence_monitor
import source_intelligence
import wb_news


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", os.environ.get("TELEGRAM_BOT_TOKEN", "0:test"))
    import bot as bot_mod

    monkeypatch.setattr(bot_mod, "STATE_FILE", str(tmp_path / "state.json"))
    return bot_mod


def test_silence_monitor_tracks_wb_and_adb_http_outages():
    now = 1_800_000_000.0
    health = {
        "src:" + wb_news.AEM_API_URL: {
            "last_ok": now - 60 * 3600,
            "last_status": "err",
            "fail": 12,
            "err": "HTTP 503",
        },
        "src:https://feeds.feedburner.com/adb_news": {
            "last_ok": now - 52 * 3600,
            "last_status": "err",
            "fail": 8,
            "err": "timeout",
        },
        "src:https://feeds.feedburner.com/adb_publications": {
            "last_ok": now - 50 * 3600,
            "last_status": "err",
            "fail": 6,
            "err": "HTTP 502",
        },
        "px:ADB": {
            "last_ok": now - 72 * 3600,
            "last_status": "err",
            "fail": 15,
            "err": "proxy down",
        },
    }
    alerts = silence_monitor.detect_silent_sources(health, now=now, min_silence_hours=48.0)
    keys = {a["source_key"] for a in alerts}
    assert "src:" + wb_news.AEM_API_URL in keys
    assert "src:https://feeds.feedburner.com/adb_news" in keys
    assert "src:https://feeds.feedburner.com/adb_publications" in keys
    assert "px:ADB" in keys


def test_silence_monitor_detects_wb_and_adb_http200_content_freeze_without_false_positives():
    now = 1_800_000_000.0
    health = {
        # Frozen 60 days while HTTP 200 OK (exact failure mode of old WB v2/news!)
        "src:" + wb_news.AEM_API_URL: {
            "last_ok": now - 120,
            "last_published_item": now - 60 * 86400,
            "last_status": "ok",
            "fail": 0,
        },
        # Fresh within 20 days -> must NOT alert
        "src:" + wb_news.WDS_API_URL: {
            "last_ok": now - 120,
            "last_published_item": now - 20 * 86400,
            "last_status": "ok",
            "fail": 0,
        },
        # ADB publications frozen 40 days (> 30d threshold) -> MUST alert
        "src:https://feeds.feedburner.com/adb_publications": {
            "last_ok": now - 120,
            "last_published_item": now - 40 * 86400,
            "last_status": "ok",
            "fail": 0,
        },
        # ADB news fresh 5 days -> must NOT alert
        "src:https://feeds.feedburner.com/adb_news": {
            "last_ok": now - 120,
            "last_published_item": now - 5 * 86400,
            "last_status": "ok",
            "fail": 0,
        },
    }
    alerts = silence_monitor.detect_silent_sources(health, now=now, min_silence_hours=48.0)
    by_key = {a["source_key"]: a for a in alerts}
    assert set(by_key.keys()) == {
        "src:" + wb_news.AEM_API_URL,
        "src:https://feeds.feedburner.com/adb_publications",
    }
    for alert in by_key.values():
        assert alert["last_status"] == "content_frozen"
        assert alert["frozen_days"] >= 30.0
    report = silence_monitor.format_silence_report(alerts)
    assert "content_frozen" in report


def test_wb_and_adb_primary_endpoints_have_cross_failover_chains():
    aem_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:" + wb_news.AEM_API_URL]]
    assert "api:worldbank_cambodia_reports" in aem_fb
    assert "gnews:Cambodia site:worldbank.org" in aem_fb

    wds_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:" + wb_news.WDS_API_URL]]
    assert "api:worldbank_cambodia" in wds_fb
    assert "gnews:Cambodia site:worldbank.org" in wds_fb

    adb_news_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:https://feeds.feedburner.com/adb_news"]]
    assert "src:https://feeds.feedburner.com/adb_publications" in adb_news_fb
    assert "gnews:Cambodia site:adb.org" in adb_news_fb

    adb_pub_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:https://feeds.feedburner.com/adb_publications"]]
    assert "src:https://feeds.feedburner.com/adb_news" in adb_pub_fb
    assert "gnews:Cambodia site:adb.org" in adb_pub_fb


def test_wb_fetch_source_triggers_fallback_on_http_error_and_schema_break(bot, monkeypatch):
    fallback_item = {
        "id": "wb-fb-1",
        "title": "Cambodia Economic Update 2026",
        "link": "https://documents.worldbank.org/curated/en/test-fb-1",
        "desc": "Fallback report from WDS v3",
        "source": "Ngân hàng Thế giới – Campuchia (Báo cáo WDS)",
        "domain": "worldbank.org",
        "official": True,
    }
    fb_calls = []

    def fake_fallback(primary_key, reason="", seen_links=None):
        fb_calls.append((primary_key, reason))
        return [fallback_item]

    monkeypatch.setattr(bot, "_feed_cache", {})
    monkeypatch.setitem(bot.STATE, "health", {})
    monkeypatch.setattr(bot, "_fetch_fallback_items", fake_fallback)

    # Case 1: HTTP exception -> must mark_fail and return fallback items
    def broken_post(u, **kw):
        raise RuntimeError("HTTP 503 Service Unavailable")

    monkeypatch.setattr(bot, "robots_post", broken_post)
    items = bot.fetch_source(wb_news.AEM_API_URL, "WB AEM")
    assert len(items) == 1
    assert items[0]["id"] == "wb-fb-1"
    assert bot.health("src:" + wb_news.AEM_API_URL)["fail"] >= 1
    assert len(fb_calls) == 1

    # Case 2: HTTP 200 with changed schema (0 parsed items) -> must mark_fail and trigger fallback
    monkeypatch.setattr(bot, "_feed_cache", {})
    monkeypatch.setitem(bot.STATE, "health", {})
    monkeypatch.setattr(
        bot,
        "robots_post",
        lambda u, **kw: SimpleNamespace(status_code=200, json=lambda: {"unexpected_schema": []}, raise_for_status=lambda: None),
    )
    items2 = bot.fetch_source(wb_news.AEM_API_URL, "WB AEM")
    assert len(items2) == 1
    assert items2[0]["id"] == "wb-fb-1"
    assert bot.health("src:" + wb_news.AEM_API_URL)["fail"] >= 1
    assert len(fb_calls) == 2

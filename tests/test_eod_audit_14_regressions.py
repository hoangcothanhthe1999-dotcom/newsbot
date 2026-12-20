from __future__ import annotations

import time
from datetime import UTC, datetime

import bot


def test_prompt_compaction_keeps_all_new_dedupe_candidates():
    prompt = "A. Các tin ĐÃ GỬI:\n" + "A1. lịch sử " + ("x" * 11000)
    prompt += "\n\nB. Các tin MỚI:\n" + "\n".join(f"B{i}. tiêu đề ứng viên {i}" for i in range(1, 7))
    prompt += "\n\nChỉ trả JSON hợp lệ."
    compact = bot._compact_prompt_for_limit(prompt, 9500)
    assert len(compact) <= 9500
    assert all(f"B{i}. tiêu đề ứng viên {i}" in compact for i in range(1, 7))


def test_extra_gemini_key_counts_as_configured_and_ready(monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "")
    monkeypatch.setattr(bot, "GEMINI_KEYS_EXTRA", "K-extra")
    monkeypatch.setattr(bot, "GEMINI_KEYS_EXTRA_2", "")
    monkeypatch.setattr(bot, "GROQ_KEY", "groq")
    bot._gem_key_cool.clear()
    bot._gem_cool[0] = 0
    assert "gemini" in bot.configured_ai_providers()
    assert bot._active_gemini_keys() == ["K-extra"]
    assert bot._is_small_fallback_active() is False


def test_feed_url_date_is_used_when_published_time_is_missing():
    item = {"id": "old-url", "link": "https://example.test/news/2021/05/14/story"}
    now = datetime(2026, 12, 20, tzinfo=UTC).timestamp()
    bot.stamp_feed_time(item, "test", None, None, now)
    assert item["time_basis"] == "date_noon"
    assert float(item["ts"]) < now - 365 * 86400


def test_intelligence_fts_indexes_vietnamese_title_and_summary(tmp_path):
    from intelligence_db import IntelligenceDB

    with IntelligenceDB(tmp_path / "intel.db") as db:
        db.ingest_article({
            "id": "vi-title", "title": "Cambodia digital customs portal", "title_vi": "cổng hải quan số",
            "summary": "Campuchia triển khai hệ thống mới", "link": "https://example.test/1",
            "domain": "example.test", "ts": time.time(),
        })
        rows = db.search_articles_fts("hải quan số", limit=5)
        assert [row["article_id"] for row in rows] == ["vi-title"]

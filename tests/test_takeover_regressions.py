from __future__ import annotations

import logging
import sqlite3

import bot
import intelligence_ingest
import strategic_intelligence
from intelligence_db import IntelligenceDB


def test_detect_stance_does_not_match_substrings_and_respects_negation():
    assert strategic_intelligence.detect_stance("Officials discuss design and assignment") == "asserts"
    assert strategic_intelligence.detect_stance("The minister resigned yesterday") == "asserts"
    assert strategic_intelligence.detect_stance("The ministry did not sign the agreement") == "denies"
    assert strategic_intelligence.detect_stance("The ministry signed the agreement") == "commits"


def test_intelligence_ingest_queue_full_counts_dropped_items(monkeypatch):
    intelligence_ingest.reset_totals()
    monkeypatch.setattr(intelligence_ingest, "ENQUEUE_TIMEOUT_SEC", 0)
    monkeypatch.setattr(intelligence_ingest, "_ensure_worker", lambda: None)
    full_queue = __import__("queue").Queue(maxsize=1)
    full_queue.put_nowait(("existing.db", [], None))
    monkeypatch.setattr(intelligence_ingest, "_queue", full_queue)
    item = {"title": "Cambodia policy update", "link": "https://example.org/a"}

    assert intelligence_ingest.submit([item], db_path="unused.db") is False
    stats = intelligence_ingest.totals()
    assert stats["dropped_batches"] == 1
    assert stats["dropped_items"] == 1


def test_gdelt_warns_when_api_cap_is_reached(caplog):
    from global_discovery import fetch_gdelt_articles

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"articles": [{
                "title": f"Story {i}", "url": f"https://example.org/{i}",
                "seendate": "20261206T101500Z", "language": "English",
            } for i in range(250)]}

    class Session:
        def get(self, *_args, **_kwargs):
            return Response()

    with caplog.at_level(logging.WARNING, logger="global_discovery"):
        result = fetch_gdelt_articles(session=Session())
    assert len(result) == 250
    assert "may be truncated" in caplog.text


def test_telegram_media_only_message_is_retained_for_ocr(monkeypatch):
    message = {"id": 88, "ts": 1_800_000_000, "published_raw": "2027-01-15T12:00:00+00:00",
               "text": "", "photo": True, "needs_ocr": True, "channel": "Official Channel"}

    class Reader:
        def fetch(self, *_args, **_kwargs):
            return [message]

    monkeypatch.setattr(bot, "tg_reader", type("ReaderModule", (), {
        "get_reader": staticmethod(lambda: Reader())
    }))
    items = bot.fetch_channel("test-channel")
    assert len(items) == 1
    assert items[0]["media_only"] is True
    assert items[0]["needs_ocr"] is True
    assert items[0]["ocr_verified"] is False
    assert items[0]["lang"] == "unknown"
    assert "OCR pending" in items[0]["title"]


def test_intelligence_db_rejects_incompatible_schema_without_relabel(tmp_path):
    db_path = tmp_path / "future.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO schema_meta(key, value) VALUES ('schema_version', '999')")
    conn.commit()
    conn.close()

    try:
        IntelligenceDB(db_path)
        raise AssertionError("incompatible database schema was accepted")
    except RuntimeError as exc:
        assert "Unsupported IntelligenceDB schema version" in str(exc)

    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "999"
    assert conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='article'").fetchone() is None
    conn.close()

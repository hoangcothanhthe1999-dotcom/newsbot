"""Regression tests for persistent ai_review queue age and retry bookkeeping."""

import bot


def _filter_new_with_dedupe_outage(monkeypatch):
    monkeypatch.setattr(bot, "_DEDUPE_UNAVAILABLE_IDS", set())
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, review_candidates: (entries, []))
    monkeypatch.setattr(bot, "recent_titles", lambda _cs: [])
    monkeypatch.setattr(bot, "title_tokens", lambda title: {str(title)})
    monkeypatch.setattr(bot, "desc_tokens", lambda _item: set())
    monkeypatch.setattr(bot, "similar", lambda left, right: bool(left & right))
    monkeypatch.setattr(bot, "same_event_rule", lambda _left, _right: False)
    monkeypatch.setattr(bot, "prio_key", lambda _item, _config: (0,))
    monkeypatch.setattr(bot, "trace", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "log_dropped", lambda *args, **kwargs: None)

    def unavailable(entries, _sent_titles):
        bot._DEDUPE_UNAVAILABLE_IDS.clear()
        bot._DEDUPE_UNAVAILABLE_IDS.add("overflow")
        return [entry for entry in entries if entry[0]["id"] != "overflow"], []

    monkeypatch.setattr(bot, "ai_dedupe", unavailable)


def test_dedupe_outage_preserves_original_queue_age_and_increments_attempts(monkeypatch):
    _filter_new_with_dedupe_outage(monkeypatch)
    item = {"id": "overflow", "title": "overflow-title", "source": "test", "ts": 1}
    cs = {
        "_id": "test-chat",
        "titles": [],
        "sent": {},
        "ai_review": {
            "overflow": {
                "item": dict(item),
                "tags": ["economy"],
                "queued_at": 1_000.0,
                "last_attempt": 1_000.0,
                "attempts": 2,
            }
        },
    }
    entries = [
        ({"id": f"item-{index}", "title": f"title-{index}", "source": "test", "ts": index}, ["economy"])
        for index in range(12)
    ]
    entries.append((item, ["economy"]))

    for expected_attempts, now in ((3, 2_000.0), (4, 3_000.0), (5, 4_000.0)):
        kept = bot.filter_new(cs, {}, entries, now)
        record = cs["ai_review"]["overflow"]
        assert "overflow" not in {entry["id"] for entry, _tags in kept}
        assert record["queued_at"] == 1_000.0
        assert record["last_attempt"] == now
        assert record["attempts"] == expected_attempts


def test_ai_review_expires_at_24_hours_from_original_queue_time():
    record = {"queued_at": 1_000.0, "attempts": 5}
    assert not bot._ai_review_record_expired(record, 1_000.0 + 23 * 3600)
    assert bot._ai_review_record_expired(record, 1_000.0 + 24 * 3600)


def test_ai_review_invalid_queue_timestamp_is_expired():
    assert bot._ai_review_record_expired({"queued_at": True}, 10_000.0)
    assert bot._ai_review_record_expired({"queued_at": "1000"}, 10_000.0)
    assert bot._ai_review_record_expired(None, 10_000.0)

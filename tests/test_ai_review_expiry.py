"""Đếm quá tuổi không lặp; tin chờ AI: ghi sổ khi hết hạn, nhắc chủ bot trước hạn."""
import time

import bot


def test_stale_counted_once_per_item(monkeypatch):
    monkeypatch.setattr(bot, "STALE_DROPPED", {"n": 0})
    monkeypatch.setattr(bot, "_STALE_SEEN", set())
    now = time.time()
    item = {"id": "a1", "title": "Old news", "link": "https://example.com/a", "ts": now - 30 * 86400}
    for _ in range(3):
        assert not bot.fresh(item, now)
    assert bot.STALE_DROPPED["n"] == 1


def _expiring():
    return [("a1", {"id": "a1", "title": "Tin A", "link": "https://example.com/a"})]


def test_warning_marks_record_only_after_successful_send(monkeypatch):
    cs = {"ai_review": {"a1": {}}}
    monkeypatch.setattr(bot, "_owner_target", lambda: "1")
    monkeypatch.setattr(bot, "send", lambda *a, **k: None)
    bot.note_ai_review_expiry("1", cs, [], _expiring())
    assert not cs["ai_review"]["a1"].get("warned")

    texts = []
    monkeypatch.setattr(bot, "send", lambda _cid, text, **k: texts.append(text) or 1)
    bot.note_ai_review_expiry("1", cs, [], _expiring())
    assert cs["ai_review"]["a1"]["warned"] is True
    assert "Tin A" in texts[0]


def test_expired_item_is_logged(monkeypatch, caplog):
    monkeypatch.setattr(bot, "send", lambda *a, **k: 1)
    with caplog.at_level("WARNING"):
        bot.note_ai_review_expiry("1", {}, [{"id": "x", "title": "Tin het han", "source": "s"}], [])
    assert "Tin het han" in caplog.text

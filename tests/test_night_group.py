from datetime import datetime

import pytest

import bot


@pytest.fixture(autouse=True)
def _legacy_morning_format(monkeypatch):
    """Các kiểm thử này đo cách xả tin đêm cũ (MORNING_DIGEST=0); bản tin sáng gom: tests/test_morning_digest.py."""
    monkeypatch.setenv("MORNING_DIGEST", "0")


def _translate_for_test(items):
    for item in items:
        item["title_vi"] = "Tiêu đề đã dịch"
    return {item["id"] for item in items}


def ts_vn(h, d=23):
    return datetime(2026, 11, d, h, 0, tzinfo=bot.VN_TZ).timestamp()


def test_is_night_item_bounds():
    assert not bot.is_night_item({"ts": ts_vn(16)})
    assert not bot.is_night_item({"ts": ts_vn(20)})
    assert bot.is_night_item({"ts": ts_vn(21)})
    assert bot.is_night_item({"ts": ts_vn(23)})
    assert bot.is_night_item({"ts": ts_vn(3, 24)})
    assert bot.is_night_item({"ts": ts_vn(5, 24)})
    assert not bot.is_night_item({"ts": ts_vn(6, 24)})
    assert not bot.is_night_item({"ts": ts_vn(15)})
    assert not bot.is_night_item({"ts": None})


def test_newly_discovered_night_dated_items_send_as_daytime_news(monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append(text) or {"message_id": 1})
    monkeypatch.setattr(bot, "translate_titles", _translate_for_test)
    monkeypatch.setattr(
        bot, "fmt_item",
        lambda it, tags, summ: (("22:00 B\u00e1o s \u0111\u0103ng tin: " if it["id"] == "night1" else
                                "03:00 B\u00e1o s \u0111\u0103ng tin: ") if it["id"].startswith("night") else "08:00 B\u00e1o s \u0111\u0103ng tin: ") + "ITEM " + it["id"] + "\nhttps://x/" + it["id"],
    )
    monkeypatch.setattr(bot, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(bot, "remember_sent", lambda *a, **k: None)
    monkeypatch.setattr(bot, "claim_send", lambda cs, it: True)
    monkeypatch.setattr(bot, "queue_summary", lambda *a, **k: None)
    monkeypatch.setattr(bot, "should_ring", lambda cs, it: False)
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)
    mk = lambda i, h, d: ({"id": i, "title": i, "link": "http://x/" + i, "source": "s", "ts": ts_vn(h, d)}, ["t"])
    entries = [mk("day1", 8, 24), mk("night1", 22, 23), mk("night2", 3, 24)]
    # Discovered at 07:00: publish timestamps from last night no longer make these
    # newly found items part of the 06:00 accumulated night digest.
    bot.deliver("1", {"titles": [], "sent": {}}, {"summary": False, "topics": []}, entries, ts_vn(7, 24))
    assert len(sent) == 3
    assert all(not message.startswith("\U0001f319") for message in sent)
    assert {"night1", "night2", "day1"} == {
        next(item_id for item_id in ("night1", "night2", "day1") if f"ITEM {item_id}" in message)
        for message in sent
    }


def test_newly_discovered_night_dated_item_is_traced_as_regular_send(monkeypatch):
    traced = []
    monkeypatch.setattr(bot, "send", lambda *a, **k: {"message_id": 1})
    monkeypatch.setattr(bot, "translate_titles", _translate_for_test)
    monkeypatch.setattr(bot, "trace", lambda stage, status, reason, it, **kw: traced.append((stage, status, reason, it["id"])))
    monkeypatch.setattr(bot, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(bot, "remember_sent", lambda *a, **k: None)
    monkeypatch.setattr(bot, "save_state", lambda: None)
    it = {"id": "n1", "title": "n1", "link": "http://x/n1", "source": "s", "ts": ts_vn(22, 23)}
    bot.deliver("1", {"titles": [], "sent": {}}, {"summary": False, "topics": []}, [(it, ["t"])], ts_vn(7, 24))
    assert ("send", "sent", "sent", "n1") in traced


def test_night_send_failure_not_marked_sent(monkeypatch):
    marked = []
    monkeypatch.setattr(bot, "send", lambda *a, **k: None)
    monkeypatch.setattr(bot, "translate_titles", _translate_for_test)
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    monkeypatch.setattr(bot, "store_item", lambda *a, **k: marked.append("store"))
    monkeypatch.setattr(bot, "remember_sent", lambda *a, **k: marked.append("remember"))
    monkeypatch.setattr(bot, "save_state", lambda: None)
    it = {"id": "n2", "title": "n2", "link": "http://x/n2", "source": "s", "ts": ts_vn(22, 23)}
    bot.deliver("1", {"titles": [], "sent": {}}, {"summary": False, "topics": []}, [(it, ["t"])], ts_vn(7, 24))
    assert marked == []


def test_ledger_records_regular_send_for_news_discovered_in_morning(monkeypatch):
    traced = []
    monkeypatch.setattr(bot, "trace", lambda stage, status, reason, it, **kw: traced.append((stage, status, reason, it["id"], kw)))
    monkeypatch.setattr(bot, "send", lambda *a, **k: {"message_id": 7})
    monkeypatch.setattr(bot, "translate_titles", _translate_for_test)
    monkeypatch.setattr(bot, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(bot, "remember_sent", lambda *a, **k: None)
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "claim_send", lambda cs, it: True)
    monkeypatch.setattr(bot, "queue_summary", lambda *a, **k: None)
    monkeypatch.setattr(bot, "should_ring", lambda cs, it: False)
    monkeypatch.setattr(bot, "fmt_item", lambda *a: "x")
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)
    mk = lambda i, h, d: ({"id": i, "title": i, "link": "http://x/" + i, "source": "s", "ts": ts_vn(h, d)}, ["t"])
    bot.deliver("1", {"titles": [], "sent": {}}, {"summary": False, "topics": []}, [mk("d", 8, 24), mk("n", 22, 23)], ts_vn(7, 24))
    night = next(t for t in traced if t[2] == "sent" and t[3] == "n")
    assert night[4]["msg"] == 7
    day = next(t for t in traced if t[2] == "sent")
    assert day[4]["msg"] == 7


def test_title_dup_is_traced(monkeypatch):
    traced = []
    monkeypatch.setattr(bot, "trace", lambda stage, status, reason, it, **kw: traced.append((stage, reason)))
    it = {"id": "a", "title": "Cambodia border talks resume today", "desc": "", "ts": 1.0, "source": "s", "domain": "d"}
    cs = {"titles": [[sorted(bot.title_tokens(it["title"])), 1.0, it["title"]]], "sent": {}, "_id": "1"}
    bot.filter_new(cs, {"topics": []}, [(it, ["x"])], 10.0)
    assert ("title_dedupe", "duplicate_title") in traced

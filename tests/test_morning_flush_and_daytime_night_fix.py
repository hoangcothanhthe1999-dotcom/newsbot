from datetime import datetime

import bot


def _vn_ts(hour: int, minute: int = 0, day: int = 20) -> float:
    return datetime(2026, 12, day, hour, minute, tzinfo=bot.VN_TZ).timestamp()


def _translate_ok(items):
    for it in items:
        it["title_vi"] = f"Bản tin Campuchia cập nhật số {it['id']}"
    return {str(it["id"]) for it in items}


def test_deliver_during_daytime_does_not_send_night_list_or_moon(monkeypatch):
    sent = []
    traced = []
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append(text) or {"message_id": 1})
    monkeypatch.setattr(bot, "translate_titles", _translate_ok)
    monkeypatch.setattr(bot, "trace", lambda stage, status, reason, it, **kw: traced.append((stage, status, reason, it["id"])))
    monkeypatch.setattr(bot, "fmt_item", lambda it, tags, summ: f"{it['title_vi']}\n{it['link']}")
    monkeypatch.setattr(bot, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(bot, "remember_sent", lambda *a, **k: None)
    monkeypatch.setattr(bot, "claim_send", lambda cs, it: True)
    monkeypatch.setattr(bot, "queue_summary", lambda *a, **k: None)
    monkeypatch.setattr(bot, "should_ring", lambda cs, it: False)
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)

    night_published = {
        "id": "late-night-1",
        "title": "RCEP powers Cambodia agricultural exports",
        "link": "https://example.com/rcep",
        "source": "Example",
        "ts": _vn_ts(2, 15, day=20),
    }
    day_now = _vn_ts(13, 21, day=20)
    bot.deliver("1", {"titles": [], "sent": {}}, {"summary": False, "topics": []}, [(night_published, {"campuchia"})], day_now)

    assert len(sent) == 1
    assert not sent[0].startswith("\U0001f319")
    assert ("send", "sent", "sent", "late-night-1") in traced
    assert ("send", "sent", "sent_night_list", "late-night-1") not in traced


def test_morning_queue_sends_only_five_most_important_valid_items(monkeypatch):
    assert bot.MORNING_QUEUE_MAX_SEND == 5

    sent_ids = []
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (list(entries), []))
    monkeypatch.setattr(bot, "_dedupe_morning_batch", lambda cid, cs, entries, now: list(entries))
    monkeypatch.setattr(bot, "_ai_dedupe_morning_batch", lambda cid, cs, entries, now: list(entries))
    monkeypatch.setattr(bot, "_pre_send_screen_impl", lambda cid, cs, entries, now: list(entries))
    monkeypatch.setattr(bot, "translate_titles", _translate_ok)
    monkeypatch.setattr(bot, "news_target", lambda cid: cid)
    monkeypatch.setattr(bot, "_tg_chat_cooling", lambda to: False)
    monkeypatch.setattr(bot, "claim_send", lambda cs, it: True)
    monkeypatch.setattr(bot, "fmt_item", lambda it, tags, summ: f"{it['title_vi']}\n{it['link']}")
    monkeypatch.setattr(bot, "send", lambda to, text, *a, **k: {"message_id": 1})
    monkeypatch.setattr(bot, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    orig_complete = bot.complete_send_claim
    monkeypatch.setattr(
        bot,
        "complete_send_claim",
        lambda cs, it, now: (sent_ids.append(it["id"]), orig_complete(cs, it, now)),
    )

    cs = {"_id": "123", "sent": {}, "titles": [], "pending": {}}
    base_ts = _vn_ts(22, 0, day=19)
    items = [
        {"id": "other-1", "title": "Cambodia cultural festival opens", "link": "https://x/1", "source": "Fresh News", "ts": base_ts + 100},
        {"id": "other-2", "title": "Phnom Penh traffic campaign", "link": "https://x/2", "source": "AKP", "ts": base_ts + 200},
        {"id": "other-3", "title": "Sports delegation returns", "link": "https://x/3", "source": "Khmer Times", "ts": base_ts + 300},
        {"id": "econ-1", "title": "ADB approves Cambodia trade loan", "link": "https://www.adb.org/news/4", "source": "ADB", "ts": base_ts + 10},
        {"id": "econ-2", "title": "National Bank of Cambodia reports credit growth", "link": "https://www.nbc.gov.kh/news/5", "source": "NBC", "ts": base_ts + 20},
        {"id": "econ-3", "title": "GDCE customs revenue rises", "link": "https://www.customs.gov.kh/news/6", "source": "GDCE", "ts": base_ts + 30},
        {"id": "border-1", "title": "Cambodia Thailand border checkpoint talks", "link": "https://x/7", "source": "AKP", "ts": base_ts + 1},
        {"id": "border-2", "title": "Thai Cambodia border security patrol", "link": "https://x/8", "source": "Khmer Times", "ts": base_ts + 2},
    ]
    entries = []
    for it in items:
        entries.append((it, {"campuchia"}))
        cs["pending"][it["id"]] = {"item": it, "tags": ["campuchia"], "queued_at": base_ts}

    bot.deliver_deferred("123", cs, entries, _vn_ts(6, 5, day=20))

    assert len(sent_ids) == 5
    assert set(sent_ids) == {"econ-1", "econ-2", "econ-3", "border-1", "border-2"}
    assert cs["pending"] == {}


def test_morning_cap_runs_after_final_screen(monkeypatch):
    sent_ids = []
    observed_ids = []
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (list(entries), []))
    monkeypatch.setattr(bot, "_dedupe_morning_batch", lambda cid, cs, entries, now: list(entries))
    monkeypatch.setattr(bot, "_ai_dedupe_morning_batch", lambda cid, cs, entries, now: list(entries))
    monkeypatch.setattr(bot, "translate_titles", _translate_ok)
    monkeypatch.setattr(bot, "news_target", lambda cid: cid)
    monkeypatch.setattr(bot, "_tg_chat_cooling", lambda to: False)
    monkeypatch.setattr(bot, "claim_send", lambda cs, it: True)
    monkeypatch.setattr(bot, "_pre_send_screen_impl", lambda cid, cs, entries, now: [e for e in entries if not e[0].get("reject")])
    monkeypatch.setattr(bot, "_morning_digest_on", lambda: True)
    monkeypatch.setattr(bot, "format_morning_digest", lambda entries, **_kwargs: [("digest", list(entries))])
    monkeypatch.setattr(bot, "intelligence_observe", lambda entries: observed_ids.extend(it["id"] for it, _tags in entries))
    monkeypatch.setattr(bot, "is_border_news", lambda it: bool(it.get("important")))
    monkeypatch.setattr(bot, "_is_economic_morning_item", lambda it, tags: False)
    monkeypatch.setattr(bot, "item_tier", lambda it: 3)
    monkeypatch.setattr(bot, "is_statement", lambda it: False)
    monkeypatch.setattr(bot, "send", lambda to, text, *a, **k: {"message_id": 1})
    monkeypatch.setattr(bot, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    orig_complete = bot.complete_send_claim
    monkeypatch.setattr(
        bot, "complete_send_claim",
        lambda cs, it, now: (sent_ids.append(it["id"]), orig_complete(cs, it, now)),
    )

    cs = {"_id": "123", "sent": {}, "titles": [], "pending": {}}
    now = _vn_ts(6, 5, day=20)
    items = [
        {"id": f"reject-{i}", "title": "Old duplicate", "link": f"https://x/r{i}", "ts": now - 100 + i,
         "important": True, "hot": 99, "reject": True}
        for i in range(3)
    ] + [
        {"id": f"keep-{i}", "title": f"Valid news {i}", "link": f"https://x/k{i}", "ts": now - 50 + i}
        for i in range(8)
    ]
    entries = [(it, {"campuchia"}) for it in items]
    for it, tags in entries:
        cs["pending"][it["id"]] = {"item": it, "tags": list(tags), "queued_at": now}

    bot.deliver_deferred("123", cs, entries, now)

    assert len(observed_ids) == 5
    assert all(item_id.startswith("keep-") for item_id in observed_ids)
    assert all(item_id.startswith("keep-") for item_id in sent_ids)


def test_morning_window_closes_stale_pending_after_morning_window(monkeypatch):
    traced = []
    cs = {
        "_id": "123",
        "sent": {},
        "pending": {
            "stale-night": {
                "item": {
                    "id": "stale-night",
                    "title": "Overnight item",
                    "link": "https://x/stale",
                    "source": "S",
                    "ts": _vn_ts(1, 0, day=20),
                },
                "tags": ["campuchia"],
                "queued_at": _vn_ts(1, 5, day=20),
            }
        },
    }
    monkeypatch.setattr(bot, "trace", lambda stage, status, reason, it, **kw: traced.append((stage, status, reason, it["id"])))
    monkeypatch.setattr(bot, "save_state", lambda: None)

    assert bot._in_morning_flush_window(_vn_ts(6, 5, day=20)) is True
    assert bot._in_morning_flush_window(_vn_ts(9, 30, day=20)) is False

    dropped = bot._expire_closed_morning_queue(cs, _vn_ts(9, 30, day=20))

    assert dropped == 1
    assert cs["pending"] == {}
    assert "stale-night" in cs["sent"]
    assert ("queue", "dropped", "morning_window_closed", "stale-night") in traced

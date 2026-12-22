"""Hồi quy kiểm toán 08/12: lọc trùng không làm mất tin khi bản được giữ bị AI loại; gửi danh sách theo từng lô."""
import bot


def _it(i, title, ts, source="s"):
    return {"id": i, "title": title, "desc": "", "ts": ts, "source": source, "domain": "d",
            "link": "http://x/" + i}


def _cs():
    return {"titles": [], "sent": {}, "_id": "1"}


def test_duplicate_is_restored_when_kept_copy_is_dropped_irrelevant(monkeypatch):
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    a = _it("a", "Cambodia border talks resume today", 1.0)
    b = _it("b", "Cambodia border talks resume today", 2.0, source="official")

    def fake_drop(entries, review_candidates=None):
        kept = [(it, t) for it, t in entries if it["id"] != "a"]
        return kept, [it for it, _t in entries if it["id"] == "a"]

    monkeypatch.setattr(bot, "drop_irrelevant", fake_drop)
    monkeypatch.setattr(bot, "ai_dedupe", lambda out, recent, history=(): (out, []))
    cs = _cs()
    bot.filter_new(cs, {"topics": []}, [(a, ["x"]), (b, ["x"])], 10.0)
    assert "a" in cs["sent"]          # bản bị loại lạc đề: đã xử lý
    assert "b" not in cs["sent"]      # bản trùng KHÔNG bị nuốt: được xét lại ở lượt sau


def test_duplicate_is_marked_sent_when_kept_copy_survives(monkeypatch):
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    a = _it("a", "Cambodia border talks resume today", 1.0)
    b = _it("b", "Cambodia border talks resume today", 2.0)
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, rc=None: (list(entries), []))
    monkeypatch.setattr(bot, "ai_dedupe", lambda out, recent, history=(): (out, []))
    cs = _cs()
    out = bot.filter_new(cs, {"topics": []}, [(a, ["x"]), (b, ["x"])], 10.0)
    assert [it["id"] for it, _t in out] == ["a"]
    assert "b" in cs["sent"]


def test_duplicate_of_already_sent_title_is_still_marked_sent(monkeypatch):
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, rc=None: (list(entries), []))
    monkeypatch.setattr(bot, "ai_dedupe", lambda out, recent, history=(): (out, []))
    old = _it("o", "Cambodia border talks resume today", 1.0)
    cs = _cs()
    cs["titles"] = [[sorted(bot.title_tokens(old["title"])), 1.0, old["title"]]]
    b = _it("b", "Cambodia border talks resume today", 2.0)
    bot.filter_new(cs, {"topics": []}, [(b, ["x"])], 10.0)
    assert "b" in cs["sent"]


def test_send_returns_none_if_any_part_fails(monkeypatch):
    monkeypatch.setattr(bot, "split_message", lambda text: ["p1", "p2"])
    results = iter([None, {"message_id": 2}])
    monkeypatch.setattr(bot, "tg", lambda *a, **k: next(results))
    monkeypatch.setattr(bot, "_last_tg_error", [None], raising=False)
    assert bot.send("1", "x") is None


def test_send_returns_last_result_when_all_parts_ok(monkeypatch):
    monkeypatch.setattr(bot, "split_message", lambda text: ["p1", "p2"])
    results = iter([{"message_id": 1}, {"message_id": 2}])
    monkeypatch.setattr(bot, "tg", lambda *a, **k: next(results))
    assert bot.send("1", "x") == {"message_id": 2}


def test_send_retries_only_failed_later_part_after_part_1_sent(monkeypatch):
    monkeypatch.setattr(bot, "split_message", lambda text: ["p1", "p2"])
    monkeypatch.setattr(bot, "_last_tg_error", [None], raising=False)
    monkeypatch.setattr(bot.time, "sleep", lambda *_: None)
    calls = []
    results = iter([{"message_id": 1}, None, {"message_id": 2}])

    def fake_tg(method, **kwargs):
        calls.append(kwargs.get("text"))
        return next(results)

    monkeypatch.setattr(bot, "tg", fake_tg)
    assert bot.send("1", "x") == {"message_id": 2}
    assert calls == ["p1", "p2", "p2"]


def test_deliver_overflow_failure_only_retries_failed_batch(monkeypatch):
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    monkeypatch.setattr(bot, "fmt_item", lambda it, tags, summ: "T" + it["id"] + "x" * 1500)
    sent_texts, remembered, stored = [], [], []
    calls = {"n": 0}

    def fake_send(cid, text, *a, **k):
        calls["n"] += 1
        sent_texts.append(text)
        return None if calls["n"] == 2 else {"message_id": calls["n"]}

    monkeypatch.setattr(bot, "send", fake_send)
    monkeypatch.setattr(bot, "store_item", lambda it, *a, **k: stored.append(it["id"]))
    monkeypatch.setattr(bot, "remember_sent", lambda cs, it, now: remembered.append(it["id"]))
    entries = [(_it(str(i), f"t{i}", 1.0 + i), set()) for i in range(6)]
    cs = _cs()
    bot._grant_send_permits("1", entries, bot.time.time())
    bot.send_batch_groups("1", "1", cs, entries, 5.0, False, "sent_overflow_list", "send_error")
    assert len(sent_texts) >= 2
    groups = bot.format_item_batch_groups_marked(entries)
    failed_ids = {it["id"] for it, _t in groups[1][1]}
    ok_ids = {it["id"] for g in (groups[0], *groups[2:]) for it, _t in g[1]}
    assert set(remembered) == ok_ids and not (set(remembered) & failed_ids)

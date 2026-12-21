"""Soát trùng với tin đã gửi 72 giờ, thử lại AI trước loạt tin sáng, siết lọc tin nội bộ (Boss duyệt 17/12/2026)."""
import inspect
import time

import pytest

import bot


def _ai_down(monkeypatch):
    def fail(entries, sent, history=()):
        raise RuntimeError("quota")

    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "ai_dedupe", fail)


def _it(title, id_="a", ts=1.0):
    return {"id": id_, "title": title, "desc": "", "link": "https://x/" + id_, "source": "t", "ts": ts}


def test_history_candidates_pick_related_title_and_respect_limit():
    history = [f"Unrelated bulletin number{n} about rainfall" for n in range(60)]
    history.append("Hanil Electric plans water pump factory in Cambodia")
    got = bot._dedupe_history_candidates([(_it("Cambodia discusses Hanil Electric pump plant"), [])], history, set(), 10)
    assert "Hanil Electric plans water pump factory in Cambodia" in got
    assert len(got) <= 10


def test_history_candidates_skip_titles_already_listed():
    t = "Hanil Electric plans factory"
    assert bot._dedupe_history_candidates([(_it(t), [])], [t], {t}, 10) == []


def test_ai_dedupe_shows_older_sent_title_to_ai(monkeypatch):
    prompts = []

    def fake(prompt):
        prompts.append(prompt)
        return '[{"i": 1, "dup": true, "of": "A1"}]'

    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "gemini", fake)
    kept, dropped = bot.ai_dedupe([(_it("Hanil Electric pump factory proposal"), [])], [],
                                  history=["Hanil Electric eyes pump factory"])
    assert "Hanil Electric eyes pump factory" in prompts[0]
    assert kept == [] and [x["id"] for x in dropped] == ["a"]


def test_prune_keeps_72h_of_titles(monkeypatch):
    now = time.time()
    chat = {"sent": {}, "titles": [[["a"], now - 60 * 3600, "giu"], [["b"], now - 80 * 3600, "bo"]]}
    monkeypatch.setattr(bot, "STATE", {"chats": {"1": chat}, "health": {}, "items": {}})
    bot.prune_state()
    assert [t[2] for t in chat["titles"]] == ["giu"]


@pytest.mark.parametrize("elapsed,held", [(0, True), (600, True), (1200, False), (1800, False)])
def test_morning_batch_waits_at_most_20_minutes(monkeypatch, elapsed, held):
    _ai_down(monkeypatch)
    e = [(_it("A", "a"), []), (_it("B", "b", 2.0), [])]
    cs = {"morning_dedupe_wait": 1000.0}
    out = bot._ai_dedupe_morning_batch(1, cs, e, 1000.0 + elapsed)
    assert (out is None) if held else (out == e)


def test_morning_batch_success_clears_wait_and_uses_history(monkeypatch):
    seen = {}

    def fake(entries, sent, history=()):
        seen["history"] = list(history)
        return entries, []

    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "ai_dedupe", fake)
    cs = {"morning_dedupe_wait": 1.0, "titles": [[["x"], time.time() - 30 * 3600, "hôm qua"]]}
    e = [(_it("A"), [])]
    assert bot._ai_dedupe_morning_batch(1, cs, e, time.time()) == e
    assert seen["history"] == ["hôm qua"] and "morning_dedupe_wait" not in cs


def test_deliver_deferred_sends_nothing_while_waiting(monkeypatch):
    monkeypatch.setattr(bot, "_pending_pub_expiry", lambda it, now: None)
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held: (entries, []))
    monkeypatch.setattr(bot, "save_state", lambda: None)
    _ai_down(monkeypatch)
    monkeypatch.setattr(bot, "claim_send", lambda *a: pytest.fail("không được gửi khi đang chờ"))
    cs = {"pending": {"a": {}, "b": {}}, "sent": {}}
    bot.deliver_deferred(1, cs, [(_it("Alpha road opens", "a"), []), (_it("Zebra bank loan", "b", 2.0), [])], 1000.0)
    assert set(cs["pending"]) == {"a", "b"}


def test_relevance_prompt_has_internal_meeting_rule():
    src = inspect.getsource(bot.ai_relevant)
    assert "hội thảo, ca bệnh lẻ => KHÔNG" in src

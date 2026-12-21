"""Gộp theo sự kiện trước khi gửi: chỉ bỏ khi AI chấm same hai lần; mọi trường hợp khác gửi."""
import json
from datetime import datetime

import pytest

import bot
from scripts import soat_prep

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"
A = "Campuchia nhận khoản vay 52 triệu USD từ ADB cho y tế"
B = "ADB cấp khoản vay 52 triệu USD cho y tế Campuchia"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {"a": {"id": "a", "title": A, "title_vi": A, "summary": "",
                                                   "to": {CID: NOW - 7200}}})
    monkeypatch.setitem(bot.STATE, "event_merge_calls", {})
    monkeypatch.setitem(bot.STATE, "event_merged", [])
    monkeypatch.setitem(bot.STATE, "event_merge_seen", {})
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.delenv("EVENT_MERGE", raising=False)
    monkeypatch.delenv("EVENT_MERGE_MAX_CALLS", raising=False)


def _run(monkeypatch, *answers, cid=CID):
    queue, calls = list(answers), []

    def ai(prompt):
        calls.append(prompt)
        a = queue.pop(0)
        return None if a is None else json.dumps(a)

    monkeypatch.setattr(bot, "gemini", ai)
    it = {"id": "b", "title": B, "title_vi": B, "source": "t", "link": "https://example.com/b", "ts": NOW}
    return bot._event_merge_ids(cid, [(it, ["t"])], NOW), calls


SAME = [{"i": 1, "v": "same", "of": "C1"}]


def test_same_twice_is_merged_and_recorded(monkeypatch):
    merged, calls = _run(monkeypatch, SAME, SAME)
    assert merged == {"b"} and len(calls) == 2
    assert bot.STATE["event_merged"][0]["link"] == "https://example.com/b"


@pytest.mark.parametrize("answer", [
    [{"i": 1, "v": "update", "of": "C1"}], [{"i": 1, "v": "new"}], [{"i": 1, "v": "same"}],
    [{"i": 1, "v": "same", "of": "C9"}], SAME + [{"i": 1, "v": "new"}], [], None,
])
def test_first_answer_not_clearly_same_is_sent(monkeypatch, answer):
    merged, calls = _run(monkeypatch, answer)
    assert merged == set() and len(calls) == 1


@pytest.mark.parametrize("second", [[{"i": 1, "v": "update", "of": "C1"}], [{"i": 1, "v": "new"}], [], None])
def test_second_answer_disagrees_is_sent(monkeypatch, second):
    merged, _calls = _run(monkeypatch, SAME, second)
    assert merged == set() and bot.STATE["event_merged"] == []


def test_same_item_screened_again_does_not_ask_ai_again(monkeypatch):
    _merged, calls = _run(monkeypatch, [{"i": 1, "v": "new"}])
    assert len(calls) == 1
    merged, calls = _run(monkeypatch, SAME, SAME)
    assert merged == set() and calls == []


def test_item_is_asked_again_after_window(monkeypatch):
    _run(monkeypatch, [{"i": 1, "v": "new"}])
    bot.STATE["event_merge_seen"]["b"] = NOW - bot.EVENT_MERGE_SEEN_SEC - 1
    merged, calls = _run(monkeypatch, SAME, SAME)
    assert merged == {"b"} and len(calls) == 2


def test_no_history_for_chat_means_no_ai(monkeypatch):
    merged, calls = _run(monkeypatch, cid="other")
    assert merged == set() and not calls


def test_kill_switch(monkeypatch):
    monkeypatch.setenv("EVENT_MERGE", "0")
    merged, calls = _run(monkeypatch)
    assert merged == set() and not calls


def test_daily_cap_blocks_confirmation(monkeypatch):
    monkeypatch.setenv("EVENT_MERGE_MAX_CALLS", "1")
    merged, calls = _run(monkeypatch, SAME)
    assert merged == set() and len(calls) == 1


def test_screen_drops_merged_item(monkeypatch):
    monkeypatch.setattr(bot, "_final_dedupe_ids", lambda *_a: set())
    monkeypatch.setattr(bot, "log_dropped", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "_event_merge_ids", lambda *_a: {"b"})
    entries = [({"id": "b", "title": B}, []), ({"id": "c", "title": "khác"}, [])]
    assert [it["id"] for it, _t in bot._pre_send_screen(CID, {}, entries, NOW)] == ["c"]


def test_screen_sends_when_merge_raises(monkeypatch):
    monkeypatch.setattr(bot, "_final_dedupe_ids", lambda *_a: set())

    def boom(*_a):
        raise RuntimeError

    monkeypatch.setattr(bot, "_event_merge_ids", boom)
    entries = [({"id": "b", "title": B}, [])]
    assert bot._pre_send_screen(CID, {}, entries, NOW) == entries


def test_prep_lists_merged_items_of_the_window():
    state = {"items": {}, "event_merged": [{"at": NOW, "text": B, "of": A, "link": "l"},
                                           {"at": NOW - 5 * 86400, "text": "cũ", "of": "x"}]}
    out = "\n".join(soat_prep.lines(state, NOW + 60))
    assert "TIN BỊ GỘP, KHÔNG GỬI (1)" in out and B in out and "cũ" not in out

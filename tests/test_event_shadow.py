"""Chạy thử gộp tin theo sự kiện: chỉ ghi nhãn, không đụng việc gửi tin, có trần lời gọi AI."""
import copy
import json
from datetime import datetime

import pytest

import bot

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"
A = "Campuchia nhận khoản vay 52 triệu USD từ ADB cho y tế"
B = "ADB cấp khoản vay 52 triệu USD cho y tế Campuchia"
C = "Sân bay Techo nhận giải thưởng kiến trúc quốc tế"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "event_shadow_calls", {})
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.delenv("EVENT_SHADOW", raising=False)
    monkeypatch.delenv("EVENT_SHADOW_MAX_CALLS", raising=False)


def _sent(item_id, title, hours_ago, **kw):
    bot.STATE["items"][item_id] = {"id": item_id, "title": title, "title_vi": title, "summary": "",
                                   "to": {CID: NOW - hours_ago * 3600}, **kw}


def _ai(monkeypatch, answer):
    calls = []
    monkeypatch.setattr(bot, "gemini", lambda p: calls.append(p) or json.dumps(answer))
    return calls


def _ev(item_id):
    return bot.STATE["items"][item_id].get("ev", {}).get(CID)


@pytest.mark.parametrize("label", ["same", "update"])
def test_labels_against_earlier_item(monkeypatch, label):
    _sent("a", A, 20, ev={CID: {"v": "new"}})
    _sent("b", B, 1)
    _ai(monkeypatch, [{"i": 1, "v": label, "of": "C1"}])
    bot.event_shadow(NOW)
    assert _ev("b") == {"v": label, "of": "a"}


def test_only_adds_label(monkeypatch):
    _sent("a", A, 20, ev={CID: {"v": "new"}})
    _sent("b", B, 1)
    before = copy.deepcopy(bot.STATE["items"])
    _ai(monkeypatch, [{"i": 1, "v": "same", "of": "C1"}])
    bot.event_shadow(NOW)
    after = copy.deepcopy(bot.STATE["items"])
    after["b"].pop("ev")
    assert after == before


def test_no_candidate_means_new_without_ai(monkeypatch):
    _sent("c", C, 1)
    calls = _ai(monkeypatch, [])
    bot.event_shadow(NOW)
    assert not calls and _ev("c") == {"v": "new"}


@pytest.mark.parametrize("answer", [
    [{"i": 1, "v": "same", "of": "C9"}], [{"i": 1, "v": "same"}], [{"i": 7, "v": "new"}], [],
])
def test_bad_rows_become_unknown(monkeypatch, answer):
    _sent("a", A, 20, ev={CID: {"v": "new"}})
    _sent("b", B, 1)
    _ai(monkeypatch, answer)
    bot.event_shadow(NOW)
    assert _ev("b") == {"v": "unknown"}


def test_ai_failure_leaves_item_for_later(monkeypatch):
    _sent("a", A, 20, ev={CID: {"v": "new"}})
    _sent("b", B, 1)
    monkeypatch.setattr(bot, "gemini", lambda p: None)
    bot.event_shadow(NOW)
    assert _ev("b") is None


def test_waits_for_a_batch(monkeypatch):
    _sent("a", A, 20, ev={CID: {"v": "new"}})
    _sent("b", B, 0.1)
    calls = _ai(monkeypatch, [])
    bot.event_shadow(NOW)
    assert not calls and _ev("b") is None


def test_daily_cap(monkeypatch):
    monkeypatch.setenv("EVENT_SHADOW_MAX_CALLS", "0")
    _sent("a", A, 20, ev={CID: {"v": "new"}})
    _sent("b", B, 1)
    calls = _ai(monkeypatch, [])
    bot.event_shadow(NOW)
    assert not calls


def test_kill_switch(monkeypatch):
    monkeypatch.setenv("EVENT_SHADOW", "0")
    _sent("c", C, 1)
    bot.event_shadow(NOW)
    assert _ev("c") is None


def test_items_older_than_window_are_not_labelled(monkeypatch):
    _sent("c", C, 10)
    bot.event_shadow(NOW)
    assert _ev("c") is None


def test_store_item_keeps_label(monkeypatch):
    _sent("a", A, 1, ev={CID: {"v": "new"}})
    monkeypatch.setattr(bot, "item_info", lambda it: {})
    bot.store_item({"id": "a", "title": A, "link": "https://example.com/a", "source": "t", "ts": NOW, "desc": ""})
    assert _ev("a") == {"v": "new"}

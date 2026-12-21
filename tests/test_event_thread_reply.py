"""20/12: tin AI chấm là diễn biến mới (update) của một tin đã gửi được gửi dạng trả lời vào tin cũ trên Telegram."""
import json
from datetime import datetime

import pytest

import bot

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=bot.VN_TZ).timestamp()
CID, GROUP = "4242", "-1009"
A = "Thái Lan đóng cửa khẩu biên giới với Campuchia"
B = "Thái Lan mở lại một phần cửa khẩu biên giới với Campuchia"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {"a": {"id": "a", "title": A, "title_vi": A, "summary": "",
                                                   "to": {CID: NOW - 7200}, "mid": {GROUP: 77}}})
    for key in ("event_merge_calls", "event_merge_seen", "event_update_of"):
        monkeypatch.setitem(bot.STATE, key, {})
    monkeypatch.setitem(bot.STATE, "event_merged", [])
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    for env in ("EVENT_MERGE", "EVENT_MERGE_MAX_CALLS", "EVENT_THREAD", "EVENT_THREAD_MAX_HOURS"):
        monkeypatch.delenv(env, raising=False)


def _merge(monkeypatch, answer):
    monkeypatch.setattr(bot, "gemini", lambda prompt: json.dumps(answer))
    it = {"id": "b", "title": B, "title_vi": B, "source": "t", "link": "https://example.com/b", "ts": NOW}
    return it, bot._event_merge_ids(CID, [(it, ["t"])], NOW)


def test_update_is_threaded_to_earlier_message(monkeypatch):
    it, merged = _merge(monkeypatch, [{"i": 1, "v": "update", "of": "C1"}])
    assert merged == set()                                   # update vẫn được gửi, không bị loại
    assert it["_event_update_of"] == "a"
    assert bot._event_reply_target(it, GROUP) == ("a", 77)


def test_update_remembered_for_later_round(monkeypatch):
    it, _ = _merge(monkeypatch, [{"i": 1, "v": "update", "of": "C1"}])
    fresh_copy = {k: v for k, v in it.items() if k != "_event_update_of"}   # tin bị giữ, vòng sau là bản khác
    assert bot._event_reply_target(fresh_copy, GROUP) == ("a", 77)


@pytest.mark.parametrize("answer", [[{"i": 1, "v": "new"}], [{"i": 1, "v": "update", "of": "C9"}],
                                    [{"i": 1, "v": "update", "of": "C1"}, {"i": 1, "v": "new"}]])
def test_new_or_invalid_or_ambiguous_is_not_threaded(monkeypatch, answer):
    it, _ = _merge(monkeypatch, answer)
    assert bot._event_reply_target(it, GROUP) == (None, None)


def test_unknown_old_message_id_falls_back_to_normal_send(monkeypatch):
    it, _ = _merge(monkeypatch, [{"i": 1, "v": "update", "of": "C1"}])
    assert bot._event_reply_target(it, "-1555") == (None, None)       # tin gốc chưa có message_id ở chat này
    bot.STATE["items"]["a"].pop("mid")
    assert bot._event_reply_target(it, GROUP) == (None, None)


def test_kill_switch(monkeypatch):
    it, _ = _merge(monkeypatch, [{"i": 1, "v": "update", "of": "C1"}])
    monkeypatch.setenv("EVENT_THREAD", "0")
    assert bot._event_reply_target(it, GROUP) == (None, None)


def test_send_uses_reply_parameters_with_fallback(monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "tg", lambda method, **kw: calls.append(kw) or {"message_id": 5})
    bot.send(GROUP, "x", reply_to=77)
    assert calls[0]["reply_parameters"] == {"message_id": 77, "allow_sending_without_reply": True}


def test_deliver_passes_reply_to_only_for_updates(monkeypatch):
    import inspect
    src = inspect.getsource(bot.deliver)
    assert '**({"reply_to": reply_mid} if reply_mid else {})' in src
    assert "_event_reply_target(it, to, " in src


def test_old_original_is_not_threaded(monkeypatch):
    # 21/12: cặp update sai đa số cách tin gốc > 24 giờ (cùng chủ đề, khác sự kiện) => không nối
    bot.STATE["items"]["a"]["to"] = {CID: NOW - 30 * 3600}
    it, merged = _merge(monkeypatch, [{"i": 1, "v": "update", "of": "C1"}])
    assert merged == set()
    assert bot._event_reply_target(it, GROUP) == (None, None)


def test_thread_max_age_env(monkeypatch):
    bot.STATE["items"]["a"]["to"] = {CID: NOW - 30 * 3600}
    monkeypatch.setenv("EVENT_THREAD_MAX_HOURS", "48")
    it, _ = _merge(monkeypatch, [{"i": 1, "v": "update", "of": "C1"}])
    assert bot._event_reply_target(it, GROUP) == ("a", 77)

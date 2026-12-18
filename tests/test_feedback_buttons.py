"""Nút 👎 Rác / 🔁 Trùng dưới tin: chỉ chủ bot ghi được, bấm lại để bỏ."""
import pytest

import bot


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {"abc123": {"id": "abc123", "title": "t"}})
    monkeypatch.setitem(bot.STATE, "feedback_buttons", True)
    monkeypatch.setattr(bot, "_owner_target", lambda: "77")
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.delenv("FEEDBACK_BUTTONS", raising=False)
    out = []
    monkeypatch.setattr(bot, "tg", lambda method, **kw: out.append((method, kw)) or True)
    return out


def _press(data, user=77):
    bot.handle_callback({"id": "q", "data": data, "from": {"id": user},
                         "message": {"message_id": 5, "chat": {"id": -100}}})


@pytest.mark.parametrize("code,kind", [("j", "junk"), ("d", "dup")])
def test_owner_press_records_and_marks_button(calls, code, kind):
    _press(f"fb:{code}:abc123")
    assert bot.STATE["items"]["abc123"]["fb"] == kind
    edit = next(kw for method, kw in calls if method == "editMessageReplyMarkup")
    texts = [b["text"] for b in edit["reply_markup"]["inline_keyboard"][0]]
    assert sum(t.startswith("✅ ") for t in texts) == 1


def test_press_again_clears(calls):
    _press("fb:j:abc123")
    _press("fb:j:abc123")
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_stranger_cannot_record(calls):
    _press("fb:j:abc123", user=999)
    assert "fb" not in bot.STATE["items"]["abc123"]
    assert [m for m, _ in calls] == ["answerCallbackQuery"]


def test_no_owner_means_nobody_records(calls, monkeypatch):
    monkeypatch.setattr(bot, "_owner_target", lambda: None)
    _press("fb:j:abc123")
    assert "fb" not in bot.STATE["items"]["abc123"]


@pytest.mark.parametrize("data", ["fb:x:abc123", "fb:j:missing", "old:button", ""])
def test_unknown_data_changes_nothing(calls, data):
    _press(data)
    assert bot.STATE["items"] == {"abc123": {"id": "abc123", "title": "t"}}
    assert calls[-1][0] == "answerCallbackQuery"


def test_keyboard_and_kill_switch(calls, monkeypatch):
    kb = bot.item_kb({"id": "abc123"})
    assert kb is not None
    assert [b["callback_data"] for b in kb["inline_keyboard"][0]] == ["fb:j:abc123", "fb:d:abc123"]
    assert bot.item_kb({"id": "x" * 80}) is None
    monkeypatch.setenv("FEEDBACK_BUTTONS", "0")
    assert bot.item_kb({"id": "abc123"}) is None
    assert bot.feedback_enabled() is False


def test_store_item_keeps_feedback(calls, monkeypatch):
    bot.STATE["items"]["abc123"]["fb"] = "dup"
    monkeypatch.setattr(bot, "item_info", lambda it: {})
    bot.store_item({"id": "abc123", "title": "t", "link": "https://example.com/a", "source": "s", "ts": 1.0, "desc": ""})
    assert bot.STATE["items"]["abc123"]["fb"] == "dup"


def _menu(data, user=77):
    bot.handle_callback({"id": "q", "data": data, "from": {"id": user},
                         "message": {"message_id": 9, "chat": {"id": 77}}})


def test_default_is_off_and_hidden(monkeypatch):
    monkeypatch.delitem(bot.STATE, "feedback_buttons", raising=False)
    assert bot.feedback_enabled() is False
    assert bot.item_kb({"id": "abc123"}) is None


def test_menu_turns_on_and_off(calls):
    bot.STATE["feedback_buttons"] = False
    _menu("fbmenu:on")
    assert bot.STATE["feedback_buttons"] is True and bot.item_kb({"id": "abc123"}) is not None
    _menu("fbmenu:off")
    assert bot.STATE["feedback_buttons"] is False and bot.item_kb({"id": "abc123"}) is None
    assert any(m == "editMessageText" for m, _ in calls)


def test_stranger_cannot_use_menu(calls):
    _menu("fbmenu:off", user=999)
    assert bot.STATE["feedback_buttons"] is True


def test_off_keeps_labelled_items_and_queues_the_rest(calls, monkeypatch):
    now = 1_000_000.0
    bot.STATE["items"] = {
        "keep": {"id": "keep", "fb": "junk", "to": {"-1": now}, "mid": {"-1": 11}},
        "hide": {"id": "hide", "to": {"-1": now - 3600}, "mid": {"-1": 12}},
        "old": {"id": "old", "to": {"-1": now - 10 * 86400}, "mid": {"-1": 13}},
        "nomid": {"id": "nomid", "to": {"-1": now}},
    }
    assert bot.feedback_queue_hide(now) == 1
    assert bot.STATE["fb_hide_queue"] == [["-1", 12]]
    bot.STATE["feedback_buttons"] = False
    kb = bot.item_kb({"id": "keep"})
    assert kb is not None
    assert [b["text"] for b in kb["inline_keyboard"][0]] == ["✅ 👎 Rác"]
    assert bot.item_kb({"id": "hide"}) is None


def test_hide_queue_edits_then_empties(calls, monkeypatch):
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)
    bot.STATE["feedback_buttons"] = False
    bot.STATE["fb_hide_queue"] = [["-1", 12], ["-1", 13]]
    bot.process_feedback_hide_queue()
    edits = [kw for m, kw in calls if m == "editMessageReplyMarkup"]
    assert [e["message_id"] for e in edits] == [12, 13] and edits[0]["reply_markup"] == {"inline_keyboard": []}
    assert bot.STATE["fb_hide_queue"] == []


def test_hide_queue_dropped_when_turned_back_on(calls):
    bot.STATE["fb_hide_queue"] = [["-1", 12]]
    bot.process_feedback_hide_queue()
    assert not [m for m, _ in calls if m == "editMessageReplyMarkup"] and bot.STATE["fb_hide_queue"] == []


def test_pressing_old_button_while_off_does_not_record(calls):
    bot.STATE["feedback_buttons"] = False
    _press("fb:j:abc123")
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_store_item_keeps_message_ids(calls, monkeypatch):
    bot.STATE["items"]["abc123"]["mid"] = {"-1": 5}
    monkeypatch.setattr(bot, "item_info", lambda it: {})
    bot.store_item({"id": "abc123", "title": "t", "link": "https://example.com/a", "source": "s", "ts": 1.0, "desc": ""})
    assert bot.STATE["items"]["abc123"]["mid"] == {"-1": 5}

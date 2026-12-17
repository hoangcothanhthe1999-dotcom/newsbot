"""Nút 👎 Rác / 🔁 Trùng dưới tin: chỉ chủ bot ghi được, bấm lại để bỏ."""
import pytest

import bot


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {"abc123": {"id": "abc123", "title": "t"}})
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


def test_store_item_keeps_feedback(calls, monkeypatch):
    bot.STATE["items"]["abc123"]["fb"] = "dup"
    monkeypatch.setattr(bot, "item_info", lambda it: {})
    bot.store_item({"id": "abc123", "title": "t", "link": "https://example.com/a", "source": "s", "ts": 1.0, "desc": ""})
    assert bot.STATE["items"]["abc123"]["fb"] == "dup"

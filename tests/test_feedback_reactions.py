"""Chủ bot thả 👎 (rác/trùng) hoặc ❤ (quan trọng) lên tin gửi lẻ; nút cũ bị gỡ."""
import pytest

import bot


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {
        "abc123": {"id": "abc123", "title": "t", "mid": {"-100": 5}},
        "other": {"id": "other", "title": "u", "mid": {"-100": 6}},
    })
    monkeypatch.setattr(bot, "_owner_target", lambda: "77")
    monkeypatch.setattr(bot, "save_state", lambda: None)
    out = []
    monkeypatch.setattr(bot, "tg", lambda method, **kw: out.append((method, kw)) or True)
    return out


def _react(emojis, user=77, mid=5):
    bot.handle_reaction({"chat": {"id": -100}, "message_id": mid, "user": {"id": user},
                         "new_reaction": [{"type": "emoji", "emoji": e} for e in emojis]})


def test_dislike_marks_bad(calls):
    _react(["👎"])
    assert bot.STATE["items"]["abc123"]["fb"] == "bad"
    assert "fb" not in bot.STATE["items"]["other"]


@pytest.mark.parametrize("emoji", ["❤", "❤\ufe0f"])
def test_heart_marks_good(calls, emoji):
    _react([emoji])
    assert bot.STATE["items"]["abc123"]["fb"] == "good"


def test_removing_reaction_clears(calls):
    _react(["👎"])
    _react([])
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_other_emoji_clears_label(calls):
    _react(["👎"])
    _react(["👍"])
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_stranger_ignored(calls):
    _react(["👎"], user=999)
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_anonymous_or_unknown_message_ignored(calls):
    bot.handle_reaction({"chat": {"id": -100}, "message_id": 5, "new_reaction": [{"type": "emoji", "emoji": "👎"}]})
    _react(["👎"], mid=999)
    assert all("fb" not in v for v in bot.STATE["items"].values())


def test_old_button_press_removes_keyboard(calls):
    bot.handle_callback({"id": "q", "data": "fb:j:abc123", "from": {"id": 77},
                         "message": {"message_id": 5, "chat": {"id": -100}}})
    methods = [m for m, _ in calls]
    assert "editMessageReplyMarkup" in methods and "answerCallbackQuery" in methods
    assert "fb" not in bot.STATE["items"]["abc123"]


def test_store_item_keeps_label_and_mid(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {"x": {"id": "x", "fb": "bad", "mid": {"1": 2}}})
    monkeypatch.setattr(bot, "item_info", lambda it: {})
    bot.store_item({"id": "x", "title": "t", "link": "https://e.com/x", "source": "s", "ts": 1.0, "desc": ""}, "1", [])
    assert bot.STATE["items"]["x"]["fb"] == "bad" and bot.STATE["items"]["x"]["mid"] == {"1": 2}

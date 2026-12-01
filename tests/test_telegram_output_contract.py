import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def test_single_item_contains_only_title_and_original_link(bot, monkeypatch):
    item = {
        "id": "item-1",
        "title": "Original Khmer headline",
        "link": "https://news.google.com/rss/articles/example",
        "real_link": "https://example.com/story?a=1&b=2",
        "source": "Fresh News",
        "ts": 1795900000,
        "desc": "Cambodia Thailand border development",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: True)

    rendered = bot.fmt_item(item, {"campuchia"}, True)

    assert rendered == "[Biên giới] Tiêu đề tiếng Việt\nhttps://example.com/story?a=1&amp;b=2"
    assert "Fresh News" not in rendered
    assert "1795900000" not in rendered
    assert "đăng tin" not in rendered
    assert "tóm tắt" not in rendered


def test_night_batch_shows_marker_source_and_publication_time(bot, monkeypatch):
    from datetime import datetime

    item = {
        "id": "night-1",
        "title": "Night headline",
        "link": "https://example.com/night",
        "source": "Fresh News",
        "ts": datetime(2026, 11, 23, 23, 15, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {})
    rendered = bot.format_item_batch([(item, set())], night=True)[0]

    assert rendered.startswith("🌙 TIN BAN ĐÊM (16:00–06:00, giờ Việt Nam)")
    assert "Night headline" in rendered
    assert "Nguồn: Fresh News" in rendered
    assert "Đăng: 23/11/2026 23:15 (giờ VN)" in rendered
    assert "https://example.com/night" in rendered


def test_batch_messages_use_the_same_title_link_contract(bot, monkeypatch):
    items = [
        ({"id": "1", "title": "First title", "link": "https://a.example/1",
          "real_link": "https://a.example/1", "source": "Source A", "desc": "border Cambodia Thailand"},
         {"campuchia"}),
        ({"id": "2", "title": "Second title", "link": "https://b.example/2",
          "real_link": "https://b.example/2", "source": "Source B", "desc": "ordinary policy"},
         {"campuchia"}),
    ]
    monkeypatch.setattr(bot, "item_info", lambda item: {})
    monkeypatch.setattr(bot, "is_border_news", lambda item: item["id"] == "1")

    chunks = bot.format_item_batch(items)

    assert chunks == [
        "[Biên giới] First title\nhttps://a.example/1\n\nSecond title\nhttps://b.example/2"
    ]
    assert "Source A" not in chunks[0]
    assert "Source B" not in chunks[0]
    assert "TIN ĐÊM" not in chunks[0]
    assert "tin khác" not in chunks[0]


def test_only_bat_and_tat_change_pause_state(bot, monkeypatch):
    chat_state = {"paused": False}
    sent = []
    monkeypatch.setattr(bot, "allowed", lambda _uid: True)
    monkeypatch.setattr(bot, "chat_state", lambda _cid: chat_state)
    monkeypatch.setattr(bot, "send", lambda _cid, text, *_a, **_kw: sent.append(text))

    def message(command):
        return {
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 123},
            "text": command,
        }

    bot.handle_message(message("/pause"))
    bot.handle_message(message("/resume"))
    bot.handle_message(message("/help"))
    assert chat_state["paused"] is False

    bot.handle_message(message("/tat"))
    assert chat_state["paused"] is True
    bot.handle_message(message("/bat"))
    assert chat_state["paused"] is False
    assert any("chỉ có 2 lệnh" in text for text in sent)


def test_profile_exposes_only_bat_and_tat_and_project_description(bot, monkeypatch):
    calls = []

    def fake_tg(method, **kwargs):
        calls.append((method, kwargs))
        if method == "getMyName":
            return {"name": bot.BOT_NAME}
        return {}

    monkeypatch.setattr(bot, "tg", fake_tg)
    bot.setup_profile()

    commands = next(kwargs["commands"] for method, kwargs in calls if method == "setMyCommands")
    assert [command["command"] for command in commands] == ["tat", "bat"]

    short_description = next(
        kwargs["short_description"] for method, kwargs in calls if method == "setMyShortDescription"
    )
    description = next(
        kwargs["description"] for method, kwargs in calls if method == "setMyDescription"
    )
    assert "tiêu đề và link gốc" in short_description
    assert "tiêu đề và link gốc" in description
    assert "AI tóm tắt" not in description

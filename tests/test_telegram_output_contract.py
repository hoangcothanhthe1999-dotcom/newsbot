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


def _item(bot, title="Cambodia announces new border policy", link="https://example.org/story"):
    from datetime import datetime

    return {
        "id": "item-1",
        "title": title,
        "link": link,
        "real_link": link,
        "source": "Fresh News",
        "ts": datetime(2026, 11, 23, 13, 0, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "Cambodia Thailand border development",
    }


def test_single_item_contains_only_translated_title_and_original_link(bot, monkeypatch):
    item = _item(bot)
    item["real_link"] = "https://example.org/original?a=1&b=2"
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)

    assert bot.fmt_item(item, {"campuchia"}, True) == (
        "Tiêu đề tiếng Việt\\nhttps://example.org/original?a=1&amp;b=2"
    )


def test_border_item_keeps_required_border_label_and_only_title_link(bot, monkeypatch):
    item = _item(bot)
    monkeypatch.setattr(bot, "item_info", lambda _item: {})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: True)

    assert bot.fmt_item(item, set(), False) == (
        "[Biên giới] Cambodia announces new border policy\\nhttps://example.org/story"
    )


def test_official_item_has_no_source_or_publication_metadata(bot, monkeypatch):
    item = _item(bot, "Ministry announces new policy")
    item["source"] = "Ministry of Foreign Affairs"
    monkeypatch.setattr(bot, "item_info", lambda _item: {})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)

    assert bot.fmt_item(item, set(), False) == (
        "Ministry announces new policy\\nhttps://example.org/story"
    )


def test_output_html_escapes_title_and_original_link(bot, monkeypatch):
    item = _item(bot, "Cambodia & Thailand <update>", "https://example.org/?a=1&b=2")
    monkeypatch.setattr(bot, "item_info", lambda _item: {})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)

    assert bot.fmt_item(item, set(), False) == (
        "Cambodia &amp; Thailand &lt;update&gt;\\nhttps://example.org/?a=1&amp;b=2"
    )


def test_batch_output_has_no_metadata_or_night_decoration(bot, monkeypatch):
    item = _item(bot, "Night headline")
    monkeypatch.setattr(bot, "item_info", lambda _item: {})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)

    assert bot.format_item_batch([(item, set())], night=True) == [
        "Night headline\\nhttps://example.org/story"
    ]


def test_batch_respects_message_limit_without_changing_item_format(bot, monkeypatch):
    items = [
        (_item(bot, f"Headline {i}", f"https://example.org/{i}"), set())
        for i in range(3)
    ]
    monkeypatch.setattr(bot, "item_info", lambda _item: {})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)

    chunks = bot.format_item_batch(items, limit=60)

    assert len(chunks) == 3
    assert chunks == [
        f"Headline {i}\\nhttps://example.org/{i}" for i in range(3)
    ]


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

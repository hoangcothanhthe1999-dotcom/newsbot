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


def test_bootstrap_adds_cambodia_topics_even_when_keyword_exists_and_preserves_pause(bot):
    keyword = {"text": "Cambodia-Thailand border"}
    bot.STATE["chats"] = {
        "private-chat": {
            "topics": [],
            "keywords": [keyword],
            "paused": True,
        }
    }

    bot.ensure_cambodia_preset()

    chat = bot.STATE["chats"]["private-chat"]
    assert chat["topics"][0] == "campuchia"
    assert chat["keywords"] == [keyword]
    assert chat["paused"] is True
    assert {"km", "en", "th", "zh"}.issubset(set(chat["langs"]))
    assert chat["lang_order"] == ["km", "en", "th", "zh", "vi"]


def test_bootstrap_repairs_incomplete_cambodia_language_preset_without_unpausing(bot):
    bot.STATE["chats"] = {
        "private-chat": {
            "topics": ["campuchia"],
            "keywords": [],
            "langs": ["km"],
            "lang_order": ["vi", "en"],
            "paused": True,
        }
    }

    bot.ensure_cambodia_preset()

    chat = bot.STATE["chats"]["private-chat"]
    assert {"km", "en", "th", "zh"}.issubset(set(chat["langs"]))
    assert chat["lang_order"] == ["km", "en", "th", "zh", "vi"]
    assert chat["paused"] is True


def test_bootstrap_does_not_touch_revoked_chats(bot, monkeypatch):
    bot.STATE["chats"] = {
        "revoked-chat": {
            "topics": [],
            "keywords": ["old keyword"],
            "revoked": True,
            "paused": True,
        }
    }
    monkeypatch.setattr(bot, "apply_cambodia_preset", lambda _cid: pytest.fail("revoked chat must be skipped"))

    bot.ensure_cambodia_preset()

    assert bot.STATE["chats"]["revoked-chat"]["topics"] == []


def test_first_start_adds_cambodia_preset_even_when_chat_already_has_keyword(bot, monkeypatch):
    keyword = {"text": "Cambodia-Thailand border"}
    bot.STATE["chats"] = {
        "private-chat": {
            "topics": [],
            "keywords": [keyword],
            "paused": True,
        }
    }
    monkeypatch.setattr(bot, "allowed", lambda _uid: True)
    monkeypatch.setattr(bot, "send", lambda *_a, **_kw: {"message_id": 1})

    bot.handle_message({
        "chat": {"id": "private-chat", "type": "private"},
        "from": {"id": 123},
        "text": "/start",
    })

    chat = bot.STATE["chats"]["private-chat"]
    assert "campuchia" in chat["topics"]
    assert chat["keywords"] == [keyword]
    assert chat["paused"] is True

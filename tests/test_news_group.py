import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def load(monkeypatch, tmp_path):
    def _load(group):
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
        monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
        monkeypatch.setenv("ALLOWED_USERS", "111")
        monkeypatch.setenv("NEWS_CHAT_ID", group)
        monkeypatch.syspath_prepend(ROOT)
        sys.modules.pop("bot", None)
        mod = importlib.import_module("bot")
        monkeypatch.setattr(mod, "save_state", lambda: None)
        return mod

    return _load


def test_owner_news_goes_to_group_only(load):
    bot = load("-100999")
    assert bot.news_target("111") == "-100999"
    assert bot.news_target("222") == "222"


def test_unset_group_keeps_private_chat(load):
    assert load("").news_target("111") == "111"


def test_deliver_sends_to_group_and_records_under_owner(load, monkeypatch):
    bot = load("-100999")
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, *a, **k: sent.append(cid) or {"message_id": 1})
    monkeypatch.setattr(bot, "translate_titles", lambda items: {it["id"] for it in items})
    monkeypatch.setattr(bot, "fmt_item", lambda *a: "x")
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)
    cs = bot.chat_state("111")
    item = {"id": "i1", "title": "Headline", "link": "https://example.com/a", "source": "S",
            "ts": None, "desc": ""}
    bot.deliver("111", cs, {"summary": False, "lang_order": ["vi", "en"]}, [(item, {"t"})], 0)
    assert sent == ["-100999"]
    assert "i1" in cs["sent"]
    assert "-100999" not in bot.STATE["chats"]

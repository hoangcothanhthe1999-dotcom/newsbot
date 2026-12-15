import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def load(monkeypatch, tmp_path):
    def _load(group, *, actions=False):
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
        monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
        monkeypatch.setenv("ALLOWED_USERS", "111")
        monkeypatch.setenv("NEWS_CHAT_ID", group)
        monkeypatch.setenv("GITHUB_ACTIONS", "true" if actions else "false")
        monkeypatch.syspath_prepend(ROOT)
        sys.modules.pop("bot", None)
        mod = importlib.import_module("bot")
        monkeypatch.setattr(mod, "save_state", lambda: None)
        monkeypatch.setattr(mod, "PUBLISHER_TIME_ENABLED", 0)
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


def test_deliver_multiple_items_send_to_group(load, monkeypatch):
    bot = load("-100999", actions=True)
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, *a, **k: sent.append(cid) or {"message_id": len(sent)})
    monkeypatch.setattr(bot, "translate_titles", lambda items: {it["id"] for it in items})
    monkeypatch.setattr(bot, "fmt_item", lambda *a: "x")
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)
    cs = bot.chat_state("111")
    titles = [
        "Cambodia signs infrastructure agreement",
        "Border checkpoint trade rises sharply",
        "Central bank updates reserve policy",
    ]
    items = [
        ({"id": f"i{i}", "title": title, "link": f"https://example.com/{i}", "source": "S",
          "ts": None, "desc": ""}, {"t"})
        for i, title in enumerate(titles)
    ]
    bot.deliver("111", cs, {"summary": False, "lang_order": ["vi", "en"]}, items, 0)
    assert len(sent) >= 1
    assert set(sent) == {"-100999"}
    assert all(f"i{i}" in cs["sent"] for i in range(3))


def test_system_alerts_go_to_owner_only(load, monkeypatch):
    bot = load("-100999", actions=True)
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, text, **k: sent.append((cid, text)) or {"message_id": 1})
    bot.STATE["hb_day"] = ""
    fake_now = bot.datetime(2026, 12, 13, 6, 0, tzinfo=bot.VN_TZ)

    class FakeDatetime(bot.datetime):
        @classmethod
        def now(cls, tz=None):
            return fake_now

    monkeypatch.setattr(bot, "datetime", FakeDatetime)
    bot.heartbeat()
    assert len(sent) == 1
    assert sent[0][0] == "111"
    assert "-100999" not in [cid for cid, _ in sent]


def test_missing_news_chat_id_on_actions_blocks_private_news_and_alerts_owner(load, monkeypatch):
    bot = load("", actions=True)
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, text, **k: sent.append((cid, text)) or {"message_id": 1})
    monkeypatch.setattr(bot, "translate_titles", lambda items: {it["id"] for it in items})
    monkeypatch.setattr(bot, "fmt_item", lambda *a: "x")
    assert bot.news_target("111") is None
    cs = bot.chat_state("111")
    item = {"id": "i1", "title": "Headline", "link": "https://example.com/a", "source": "S",
            "ts": None, "desc": ""}
    bot.deliver("111", cs, {"summary": False, "lang_order": ["vi", "en"]}, [(item, {"t"})], 0)
    bot.deliver_deferred("111", cs, [(item, {"t"})], 0)
    assert "i1" not in cs.get("sent", {})
    assert len(sent) == 1
    assert sent[0][0] == "111"
    assert "NEWS_CHAT_ID" in sent[0][1]


def test_group_send_failure_does_not_mark_sent(load, monkeypatch):
    bot = load("-100999", actions=True)
    monkeypatch.setattr(bot, "send", lambda *a, **k: None)
    monkeypatch.setattr(bot, "translate_titles", lambda items: {it["id"] for it in items})
    monkeypatch.setattr(bot, "fmt_item", lambda *a: "x")
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)
    cs = bot.chat_state("111")
    item = {"id": "i1", "title": "Headline", "link": "https://example.com/a", "source": "S",
            "ts": None, "desc": ""}
    bot.deliver("111", cs, {"summary": False, "lang_order": ["vi", "en"]}, [(item, {"t"})], 0)
    assert "i1" not in cs.get("sent", {})


def test_newsbot_workflow_passes_and_guards_news_chat_id():
    import pathlib

    wf = pathlib.Path(ROOT, ".github", "workflows", "newsbot.yml").read_text(encoding="utf-8")
    assert "schedule:" in wf
    assert "workflow_dispatch:" in wf
    assert "NEWS_CHAT_ID: ${{ secrets.NEWS_CHAT_ID }}" in wf
    assert 'if [ -z "$NEWS_CHAT_ID" ]; then' in wf

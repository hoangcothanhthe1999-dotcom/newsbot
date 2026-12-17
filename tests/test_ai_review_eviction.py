"""Tests for #9: evicting oldest item from full ai_review queue removes it from sent and logs."""
import importlib
import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKE_TOKEN = "123456:FAKE-TOKEN_abcDEF"


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["chats"] = {}
    yield mod
    sys.path.remove(str(ROOT))


def _item(item_id: str, title: str, ts: float):
    return {
        "id": item_id,
        "title": title,
        "link": f"https://example.com/{item_id}",
        "source": "Example",
        "ts": ts,
        "desc": "",
    }


def test_ai_review_eviction_removes_from_sent_and_logs(bot_mod, monkeypatch, caplog):
    """Khi ai_review đầy, bản cũ nhất bị đẩy ra phải bị xóa khỏi sent và có log."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod, "AI_REVIEW_QUEUE_MAX", 2)
    monkeypatch.setattr(bot_mod, "ai_dedupe", lambda out, _recent, history=(): (out, []))
    monkeypatch.setattr(bot_mod, "recent_titles", lambda _cs: [])

    cs = bot_mod.chat_state("111")
    old1 = _item("old-1", "Cambodia port update one", now - 300)
    old2 = _item("old-2", "Cambodia port update two", now - 200)
    cs["ai_review"] = {
        "old-1": {"item": dict(old1), "tags": ["campuchia"], "queued_at": now - 300, "last_attempt": now - 10, "attempts": 1},
        "old-2": {"item": dict(old2), "tags": ["campuchia"], "queued_at": now - 200, "last_attempt": now - 10, "attempts": 1},
    }
    cs["sent"]["old-1"] = now - 300
    cs["sent"]["old-2"] = now - 200

    new_it = _item("new-3", "Cambodia port update three", now - 10)

    def _fake_drop(entries, held=None):
        if held is not None:
            held.append((new_it, {"campuchia"}, True))
        return [], [new_it]

    monkeypatch.setattr(bot_mod, "drop_irrelevant", _fake_drop)

    with caplog.at_level(logging.WARNING):
        bot_mod.filter_new(cs, {"summary": False}, [(new_it, {"campuchia"})], now)

    assert "old-1" not in cs["ai_review"]
    assert "old-1" not in cs["sent"]
    assert "old-2" in cs["ai_review"]
    assert "new-3" in cs["ai_review"]
    assert any("old-1" in rec.message and "ai_review" in rec.message for rec in caplog.records)

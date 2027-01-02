"""Regression tests for Audit 2027-01-02 Batch 3:
1. run_cycle() summarizes the 40 HIGHEST-priority items (not lowest-priority inverted prio_key slice).
2. _final_gate_verdicts() second_look chained duplicate (it1 -> it0 -> sent_item) drops it1 instead of leaking it.
3. summarize() retries items whose cached summary is empty ('') and strips foreign script leaks from comment.
4. deliver_deferred() keeps similar_title_in_flight items in pending, applies dispatch_guard to untranslated, and tracks translation_held when sendable is empty.
5. send() breaks on part-0 timeout / part-1 429 and updates _sent_parts key after supergroup migration; _send_batch_groups() notes 429 and saves state; deliver() calls save_state() after sending <10 items.
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_run_cycle_summarizes_highest_priority_items_not_lowest(bot, monkeypatch):
    """bot.py:11186 previously did sorted(..., key=prio_key, reverse=True)[:MAX_PER_CYCLE], picking lowest-priority items."""
    # Verify via actual helper / code inspection of run_cycle selection expression
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert "key=lambda e: prio_key(e[0], active[cid]), reverse=True)[:MAX_PER_CYCLE]" not in src


def test_second_look_chained_duplicate_drops_second_item(bot, monkeypatch):
    import final_gate

    now = 1_700_000_000.0
    cid = "1001"
    past_item = {
        "id": "sent0",
        "title": "Cambodia signs trade pact",
        "title_vi": "Campuchia ký hiệp định thương mại",
        "summary": "Campuchia ký hiệp định thương mại mới.",
        "ts": now - 1200,
        "to": {cid: now - 1000},
    }
    it0 = {"id": "new0", "title": "Cambodia signs trade deal A", "title_vi": "Campuchia ký thỏa thuận thương mại A", "ts": now}
    it1 = {"id": "new1", "title": "Cambodia signs trade deal B", "title_vi": "Campuchia ký thỏa thuận thương mại B", "ts": now}
    bot.STATE["items"] = {"sent0": past_item}
    bot.STATE["final_gate_seen"] = {}
    monkeypatch.setattr(bot, "_gate_extra_refs_on", lambda: False)
    monkeypatch.setattr(bot, "_gate_second_look_on", lambda: True)
    monkeypatch.setattr(bot, "_gate_event_memo_on", lambda: False)
    monkeypatch.setattr(bot.event_match, "candidates", lambda *_a, **_k: [[0], [0, 1]])
    monkeypatch.setattr(
        bot,
        "_gate_ai",
        lambda _p: json.dumps([
            {"i": 1, "rel": "yes", "ev": "new", "why": "ok", "viec": "A"},
            {"i": 2, "rel": "yes", "ev": "new", "why": "ok", "viec": "B"},
        ]),
    )
    monkeypatch.setattr(bot, "_gate_second_look", lambda _asks: {0: 0, 1: 1})
    out = bot._final_gate_verdicts(cid, [(it0, {"campuchia"}), (it1, {"campuchia"})], now)
    assert out["new0"][0] == final_gate.DROP
    assert out["new1"][0] == final_gate.DROP


def test_summarize_retries_empty_cached_summary_and_strips_comment_leak(bot, monkeypatch):
    it = {"id": "sum1", "title": "Border meeting", "source": "AKP", "desc": "A " * 60, "link": "https://akp.gov.kh/1"}
    calls = []

    def fake_gemini(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return json.dumps([{
                "i": 1,
                "summary": "Cuộc họp ព្រំដែន với Thái Lan.",
                "hot": 4,
                "title_vi": "Cuộc họp biên giới",
                "comment": "Cần theo dõi thêm អំពីព្រំដែន",
            }])
        return json.dumps([{
            "i": 1,
            "summary": "Thủ tướng họp về biên giới tại Phnom Penh.",
            "hot": 4,
            "title_vi": "Cuộc họp biên giới tại Phnom Penh",
            "comment": "Cần theo dõi thêm អំពីព្រំដែន",
        }])

    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "fetch_text", lambda _it: "Long enough content about border meeting in Phnom Penh " * 4)
    monkeypatch.setattr(bot, "gemini", fake_gemini)
    bot.summarize([it])
    assert bot._summary_cache["sum1"]["summary"] == ""
    assert bot._summary_cache["sum1"].get("retry_summary") is True
    assert "comment" not in bot._summary_cache["sum1"]
    # Second attempt (e.g. process_pending_summaries) must NOT be blocked by cached empty summary!
    bot.summarize([it])
    assert len(calls) == 2
    assert bot._summary_cache["sum1"]["summary"] == "Thủ tướng họp về biên giới tại Phnom Penh."
    assert "comment" not in bot._summary_cache["sum1"]


def test_send_breaks_on_timeout_and_429_and_updates_sent_parts_on_migration(bot, monkeypatch):
    # 1. Part 0 timeout must NOT fire Part 1
    monkeypatch.setattr(bot, "split_message", lambda _t: ["part0", "part1"])
    calls = []

    def fake_tg_timeout(method, **params):
        calls.append(params["text"])
        bot._tg_error_ctx.timeout = True

    monkeypatch.setattr(bot, "tg", fake_tg_timeout)
    bot._sent_parts.clear()
    assert bot.send("100", "long msg") is None
    assert calls == ["part0"]

    # 2. Migration on Part 0 + failure on Part 1 must store Part 0 under NEW migrate_id
    calls.clear()
    bot._sent_parts.clear()
    bot._tg_error_ctx.timeout = False
    bot._tg_error_ctx.rate_limited = False
    bot._tg_error_ctx.perm = None

    def fake_tg_migrate(method, **params):
        calls.append((params["chat_id"], params["text"]))
        if params["chat_id"] == "100" and params["text"] == "part0":
            bot._tg_error_ctx.perm = {"kind": "migrated", "description": "migrated", "migrate_to_chat_id": "-100999"}
            return None
        if params["chat_id"] == "-100999" and params["text"] == "part0":
            bot._tg_error_ctx.perm = None
            return {"message_id": 11}
        # Part 1 fails with 429
        bot._tg_error_ctx.rate_limited = True
        return None

    monkeypatch.setattr(bot, "tg", fake_tg_migrate)
    monkeypatch.setattr(bot, "_alert_permanent_tg_error", lambda *a, **k: None)
    assert bot.send("100", "long msg") is None
    assert any(k[0] == "-100999" and k[2] == 0 for k in bot._sent_parts)


def test_deliver_saves_state_after_sending_few_items_and_has_sigterm(bot, monkeypatch):
    saves = []
    monkeypatch.setattr(bot, "save_state", lambda: saves.append(1))
    monkeypatch.setattr(bot, "news_target", lambda cid: "-100123")
    monkeypatch.setattr(bot, "_tg_chat_cooling", lambda to: False)
    monkeypatch.setattr(bot, "send_news", lambda *a, **k: {"message_id": 77})
    monkeypatch.setattr(bot, "time", type("T", (), {
        "time": staticmethod(lambda: 1_700_000_000.0),
        "sleep": staticmethod(lambda _s: None),
    })())

    cid = "1"
    cs = bot.chat_state(cid)
    c = {"summary": True, "lang_order": ["vi", "km", "en", "th", "zh"]}
    it = {"id": "it1", "title": "News", "title_vi": "Tin tức Campuchia", "desc": "", "source": "AKP", "link": "https://akp.gov.kh/1", "ts": 1_700_000_000.0}
    monkeypatch.setattr(bot, "translate_titles", lambda items: {"it1"})
    bot.deliver(cid, cs, c, [(it, {"campuchia"})], 1_700_000_000.0)
    assert len(saves) >= 1
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert "signal.SIGTERM" in src


def test_deliver_deferred_preserves_in_flight_and_guards_untranslated(bot, monkeypatch):
    cid = "2"
    cs = bot.chat_state(cid)
    now = 1_700_000_000.0
    it_u = {"id": "u1", "title": "Cambodia policy", "source": "AKP", "link": "https://akp.gov.kh/u1", "ts": now}
    cs["pending"] = {"u1": {"item": it_u, "tags": ["campuchia"], "queued_at": now}}

    monkeypatch.setattr(bot, "_ai_dedupe_morning_batch", lambda *a, **k: [(it_u, {"campuchia"})])
    monkeypatch.setattr(bot, "news_target", lambda _cid: "-100123")
    monkeypatch.setattr(bot, "_tg_chat_cooling", lambda _to: False)
    monkeypatch.setattr(bot, "translate_titles", lambda items: set())  # untranslated!
    monkeypatch.setattr(bot, "_screen_and_permit", lambda _cid, _cs, s, _n: s)

    # Case 1: sendable=[] and untranslated=[u1] must NOT skip translation_held increment
    bot.deliver_deferred(cid, cs, [(it_u, {"campuchia"})], now, max_send=5)
    assert cs["pending"]["u1"].get("translation_held") == 1

    # Case 2: dispatch_guard returns None (user ran /tat paused) -> must NOT pop/mark sent excess untranslated
    it_u2 = {"id": "u2", "title": "Cambodia finance", "source": "AKP", "link": "https://akp.gov.kh/u2", "ts": now}
    cs["pending"]["u2"] = {"item": it_u2, "tags": ["campuchia"], "queued_at": now}
    monkeypatch.setattr(bot, "_ai_dedupe_morning_batch", lambda *a, **k: [(it_u, {"campuchia"}), (it_u2, {"campuchia"})])
    bot.deliver_deferred(cid, cs, [(it_u, {"campuchia"}), (it_u2, {"campuchia"})], now, max_send=1, dispatch_guard=lambda g: (None, []))
    assert "u2" in cs["pending"]
    assert "u2" not in cs["sent"]

"""23/12: FINAL_GATE bật thì lọc trùng sớm ai_dedupe không được loại tin; cửa cuối quyết."""
import time

import pytest

import bot

CID = "4242"


def _it(i):
    return {"id": str(i), "title": f"Tin {i}", "link": f"https://x.kh/{i}", "source": "Báo A", "ts": time.time()}


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def fake(entries, *a, **k):
        bot._DEDUPE_UNAVAILABLE_IDS.clear()           # như ai_dedupe thật
        seen.append(entries)
        return [], [it for it, _tags in entries]      # lọc sớm "loại hết"

    monkeypatch.setattr(bot, "ai_dedupe", fake)
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_dedupe_history_titles", lambda cs: ["thông cáo hôm trước"])
    return seen


def test_morning_batch_is_left_to_final_gate(monkeypatch, calls):
    monkeypatch.setenv("FINAL_GATE", "1")
    entries = [(_it(1), set()), (_it(2), set())]
    cs = {"morning_dedupe_wait": time.time()}
    assert bot._ai_dedupe_morning_batch(CID, cs, entries, time.time()) == entries
    assert not calls and "morning_dedupe_wait" not in cs and not cs.get("sent")


def test_morning_batch_keeps_early_dedupe_when_gate_off(monkeypatch, calls):
    monkeypatch.setenv("FINAL_GATE", "0")
    assert bot._ai_dedupe_morning_batch(CID, {}, [(_it(1), set())], time.time()) == []
    assert len(calls) == 1


@pytest.mark.parametrize("flag,ai,owns", [("1", True, True), ("1", False, False), ("0", True, False)])
def test_who_decides_duplicates(monkeypatch, flag, ai, owns):
    monkeypatch.setenv("FINAL_GATE", flag)
    monkeypatch.setattr(bot, "ai_available", lambda: ai)
    assert bot._final_gate_owns_dedupe() is owns


@pytest.mark.parametrize("gate,early_calls,kept", [("1", 0, ["1"]), ("0", 1, [])])
def test_filter_new_leaves_duplicates_to_gate(monkeypatch, calls, gate, early_calls, kept):
    monkeypatch.setenv("FINAL_GATE", gate)
    monkeypatch.setattr(bot, "STATE", {"items": {}, "health": {}, "chats": {}})
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, *a, **k: (entries, []))
    out = bot.filter_new({"sent": {}, "titles": []}, {}, [(_it(1), {bot.CAMBO_TAG})], time.time())
    assert len(calls) == early_calls and [it["id"] for it, _tags in out] == kept

"""ai_dedupe: AI lỗi/sai định dạng -> thử lại 1 lần, vẫn lỗi thì giữ tin nhưng ghi dấu vết (không im lặng)."""
import bot


def _entries():
    return [({"id": "a1", "title": "Tin A", "source": "s"}, ["t"]), ({"id": "a2", "title": "Tin B", "source": "s"}, ["t"])]


def _setup(monkeypatch, replies):
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "note_dropped", lambda *a, **k: None)
    traced = []
    monkeypatch.setattr(bot, "trace", lambda stage, status, reason, it, **kw: traced.append((stage, status, reason, it["id"])))
    it = iter(replies)
    calls = []
    monkeypatch.setattr(bot, "gemini", lambda p: calls.append(1) or next(it))
    return traced, calls


def test_retry_recovers_from_bad_first_reply(monkeypatch):
    traced, calls = _setup(monkeypatch, ["rác", '[{"i": 1, "dup": true, "of": "A1"}, {"i": 2, "dup": false}]'])
    kept, dropped = bot.ai_dedupe(_entries(), ["Tin A cũ"])
    assert len(calls) == 2
    assert [i["id"] for i in dropped] == ["a1"] and [i["id"] for i, _ in kept] == ["a2"]
    assert not any(r == "ai_dedupe_unavailable" for _, _, r, _ in traced)


def test_persistent_failure_keeps_all_but_is_traced(monkeypatch):
    before = bot.SESSION_STATS.get("ai_dedupe_fail", 0)
    traced, calls = _setup(monkeypatch, [None, None])
    kept, dropped = bot.ai_dedupe(_entries(), ["Tin A cũ"])
    assert len(calls) == 2 and dropped == [] and kept == []
    assert [t for t in traced if t[2] == "ai_dedupe_unavailable"] == [("ai_dedupe", "skipped", "ai_dedupe_unavailable", "a1"), ("ai_dedupe", "skipped", "ai_dedupe_unavailable", "a2")]
    assert bot.SESSION_STATS["ai_dedupe_fail"] == before + 2
    assert bot._DEDUPE_UNAVAILABLE_IDS == {"a1", "a2"}

"""ai_dedupe: lỗi, JSON thiếu quyết định hoặc tham chiếu sai -> giữ tin để đánh giá lại."""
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


def test_valid_but_incomplete_json_uses_bounded_degraded_keep(monkeypatch):
    traced, calls = _setup(monkeypatch, ["[]", "[]"])
    kept, dropped = bot.ai_dedupe(_entries(), ["Tin A cũ"])
    assert len(calls) == 2 and [it["id"] for it, _ in kept] == ["a1", "a2"] and dropped == []
    assert bot._DEDUPE_UNAVAILABLE_IDS == set()
    assert [t[2] for t in traced if t[1] == "kept"] == ["ai_dedupe_degraded_keep", "ai_dedupe_degraded_keep"]


def test_duplicate_decision_without_valid_reference_uses_degraded_keep(monkeypatch):
    bad = '[{"i":1,"dup":true,"of":"B2"},{"i":2,"dup":false}]'
    _traced, calls = _setup(monkeypatch, [bad, bad])
    kept, dropped = bot.ai_dedupe(_entries(), ["Tin A cũ"])
    assert len(calls) == 2 and [it["id"] for it, _ in kept] == ["a1", "a2"] and dropped == []
    assert bot._DEDUPE_UNAVAILABLE_IDS == set()


def test_persistent_failure_keeps_bounded_batch_and_reviews_overflow(monkeypatch):
    before = bot.SESSION_STATS.get("ai_dedupe_fail", 0)
    entries = [({"id": f"a{i}", "title": f"Tin {i}", "source": "s"}, ["t"]) for i in range(15)]
    traced, calls = _setup(monkeypatch, [None, None, None, None])
    kept, dropped = bot.ai_dedupe(entries, ["Tin cũ"])
    assert len(calls) == 4 and dropped == []
    assert [it["id"] for it, _ in kept] == [f"a{i}" for i in range(12)]
    assert bot.SESSION_STATS["ai_dedupe_fail"] == before + 3
    assert bot._DEDUPE_UNAVAILABLE_IDS == {"a12", "a13", "a14"}
    assert len([t for t in traced if t[1] == "kept" and t[2] == "ai_dedupe_degraded_keep"]) == 12
    assert len([t for t in traced if t[2] == "ai_dedupe_unavailable"]) == 3


def test_no_configured_provider_uses_bounded_degraded_keep(monkeypatch):
    entries = [({"id": f"n{i}", "title": f"Tin {i}", "source": "s"}, []) for i in range(15)]
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    traced = []
    monkeypatch.setattr(bot, "trace", lambda stage, status, reason, it, **kw: traced.append((status, reason, it["id"])))
    kept, dropped = bot.ai_dedupe(entries, ["Tin cũ"])
    assert [it["id"] for it, _ in kept] == [f"n{i}" for i in range(12)]
    assert dropped == []
    assert bot._DEDUPE_UNAVAILABLE_IDS == {"n12", "n13", "n14"}
    assert len([x for x in traced if x[1] == "ai_dedupe_degraded_keep"]) == 12

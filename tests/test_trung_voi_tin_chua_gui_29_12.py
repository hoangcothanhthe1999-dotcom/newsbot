"""29/12: tin bị loại vì "trùng" với một bản cùng loạt cũng đã bị loại, nên cả sự kiện không được gửi. AI được giả lập."""
import json
import re
import time

import bot
import final_gate as fg

NOW = time.time()
SENT = {"id": "s0", "title": "Họp ba bên", "title_vi": "Ba nước họp tại Quế Lâm", "summary": "Trung Quốc, Campuchia, Thái Lan họp ba bên."}


def _item(iid, name, k):
    return {"id": iid, "title": name, "title_vi": f"{name} họp tại Quế Lâm", "summary": f"{name}: Trung Quốc, Campuchia, Thái Lan họp tại Quế Lâm.", "ts": NOW + k}


def _run(monkeypatch, items, judge):
    """judge(tên tin, [tên tin C], lần hỏi thứ mấy) -> (rel, ev, tên tin C hoặc None)."""
    monkeypatch.setitem(bot.STATE, "items", {"s0": {**SENT, "ts": NOW - 3600, "to": {"1": NOW - 3600}}})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    monkeypatch.setenv("GATE_SECOND_LOOK", "0")
    names = ["Ba nước", *[it["title"] for it in items]]
    asked = {}

    def ask(prompt):
        rows = []
        for n, block in re.findall(r"^TIN (\d+) \[nguồn: (.*?)(?=^TIN \d+ \[nguồn: |\Z)", prompt, re.DOTALL | re.MULTILINE):
            lines = block.split("\n")
            name = next(x for x in names if x in lines[0])
            refs = {m[1]: next(x for x in names if x in line) for line in lines[1:] if (m := re.match(r"\s*(C\d+)\. ", line))}
            asked[name] = asked.get(name, 0) + 1
            answer = judge(name, list(refs.values()), asked[name])
            if answer is None:
                continue
            rel, ev, target = answer
            ref = next((c for c, x in refs.items() if x == target), "")
            rows.append({"i": int(n), "viec": name, "rel": rel, "ev": ev, "of": ref, "why": "x"})
        return json.dumps(rows, ensure_ascii=False)

    monkeypatch.setattr(bot, "_gate_ai", ask)
    monkeypatch.setattr(bot, "ai_track", lambda _p, fn, *a, **kw: fn(*a, **kw))
    monkeypatch.setattr(bot, "_count_ai_stage", lambda _s: None)
    return bot._final_gate_verdicts("1", [(it, set()) for it in items], NOW), asked


A, B, C = _item("a", "Alpha", 1), _item("b", "Bravo", 2), _item("c", "Charlie", 3)


def test_harness_sees_candidates(monkeypatch):
    seen = {}
    _run(monkeypatch, [dict(A), dict(B)], lambda n, refs, _k: seen.setdefault(n, refs) and ("yes", "new", None))
    assert "Ba nước" in seen["Alpha"] and "Alpha" in seen["Bravo"]


def test_same_as_a_dropped_item_is_asked_again_without_it(monkeypatch):
    def judge(name, refs, _k):
        if name == "Alpha":
            return "yes", "same", "Ba nước"
        return ("yes", "same", "Alpha") if "Alpha" in refs else ("yes", "new", None)

    out, asked = _run(monkeypatch, [dict(A), dict(B)], judge)
    assert out["a"] == (fg.DROP, "duplicate_event") and out["b"][0] == fg.KEEP
    assert asked == {"Alpha": 1, "Bravo": 2}


def test_same_as_sent_after_reask_stays_dropped(monkeypatch):
    def judge(name, refs, _k):
        return "yes", "same", "Alpha" if name == "Bravo" and "Alpha" in refs else "Ba nước"

    out, _asked = _run(monkeypatch, [dict(A), dict(B)], judge)
    assert out["a"] == out["b"] == (fg.DROP, "duplicate_event")


def test_reask_always_shows_the_sent_story_at_the_end_of_the_chain(monkeypatch):
    """Lần đầu danh sách C đầy bản cùng loạt; khi hỏi lại phải có bản đã gửi, nếu không tin trùng thật sẽ lọt."""
    monkeypatch.setattr(bot.event_match, "candidates", lambda items, past, *_k: (
        [[0], [1]] if len(items) == 2 else [[] for _ in items]))
    seen = []

    def judge(name, refs, k):
        seen.append((name, k, refs))
        return "yes", "same", "Alpha" if "Alpha" in refs else "Ba nước"

    out, _asked = _run(monkeypatch, [dict(A), dict(B)], judge)
    assert ("Bravo", 1, ["Alpha"]) in seen and ("Bravo", 2, ["Ba nước"]) in seen
    assert out["b"] == (fg.DROP, "duplicate_event")


def test_two_reports_of_one_lost_event_send_only_one(monkeypatch):
    def judge(name, refs, _k):
        if name == "Alpha":
            return "yes", "same", "Ba nước"
        if "Alpha" in refs:
            return "yes", "same", "Alpha"
        return ("yes", "same", "Bravo") if name == "Charlie" and "Bravo" in refs else ("yes", "new", None)

    out, _asked = _run(monkeypatch, [dict(A), dict(B), dict(C)], judge)
    assert out["b"][0] == fg.KEEP and out["c"] == (fg.DROP, "duplicate_event")


def test_irrelevant_twin_does_not_rescue_junk(monkeypatch):
    def judge(name, refs, _k):
        return ("no", "same", "Alpha") if name == "Bravo" and "Alpha" in refs else ("no", "new", None)

    out, _asked = _run(monkeypatch, [dict(A), dict(B)], judge)
    assert out["b"] == (fg.DROP, "not_relevant")


def test_twin_on_hold_holds_the_copy_and_is_not_remembered(monkeypatch):
    out, asked = _run(monkeypatch, [dict(A), dict(B)], lambda n, _r, _k: None if n == "Alpha" else ("yes", "same", "Alpha"))
    assert out["a"][0] == fg.HOLD and out["b"] == (fg.HOLD, "twin_on_hold")
    assert asked["Bravo"] == 1 and bot.STATE["final_gate_seen"]["1|b"]["sig"] == ""


def test_kept_twin_still_blocks_and_asks_once(monkeypatch):
    out, asked = _run(monkeypatch, [dict(A), dict(B)], lambda n, _r, _k: ("yes", "new", None) if n == "Alpha" else ("yes", "same", "Alpha"))
    assert out["a"][0] == fg.KEEP and out["b"] == (fg.DROP, "duplicate_event") and asked["Bravo"] == 1


def test_ai_that_keeps_pointing_nowhere_stops(monkeypatch):
    """Không lặp vô hạn: mỗi tin hỏi lại tối đa GATE_REASK_MAX lần."""
    items = [_item(f"i{k}", n, k) for k, n in enumerate(("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf"))]
    order = [it["title"] for it in items]

    def judge(name, refs, _k):
        prev = [x for x in refs if x in order]
        return "yes", "same", max(prev, key=order.index) if prev else "Ba nước"

    _out, asked = _run(monkeypatch, [dict(i) for i in items], judge)
    assert max(asked.values()) <= 1 + bot.GATE_REASK_MAX and len(_out) == len(items)

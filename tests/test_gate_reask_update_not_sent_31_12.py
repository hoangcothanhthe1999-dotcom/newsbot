"""31/12: tin bị loại update_without_new_fact vì trỏ tới bản cùng loạt chưa gửi phải được hỏi lại như duplicate_event."""
import json
import re
import time

import bot
import final_gate as fg

NOW = time.time()
SENT = {
    "id": "s0",
    "title": "Thuế tháng 12",
    "title_vi": "Thông báo hạn nộp thuế tháng 12 năm 2026 là ngày 20",
    "summary": "Hạn nộp thuế tháng 12 năm 2026 là ngày 20 tháng 1.",
}


def _item(iid, name, k):
    return {
        "id": iid,
        "title": name,
        "title_vi": f"{name} hạn nộp thuế tháng 12 năm 2026 là ngày 20",
        "summary": f"{name}: hạn nộp thuế tháng 12 năm 2026 là ngày 20 tháng 1.",
        "ts": NOW + k,
    }


def _run(monkeypatch, items, judge):
    monkeypatch.setitem(bot.STATE, "items", {"s0": {**SENT, "ts": NOW - 3600, "to": {"1": NOW - 3600}}})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    monkeypatch.setenv("GATE_SECOND_LOOK", "0")
    names = ["Thông báo hạn nộp thuế", *[it["title"] for it in items]]
    asked = {}

    def ask(prompt):
        rows = []
        for n, block in re.findall(
            r"^TIN (\d+) \[nguồn: (.*?)(?=^TIN \d+ \[nguồn: |\Z)", prompt, re.DOTALL | re.MULTILINE
        ):
            lines = block.split("\n")
            name = next(x for x in names if x in lines[0])
            refs = {
                m[1]: next(x for x in names if x in line)
                for line in lines[1:]
                if (m := re.match(r"\s*(C\d+)\. ", line))
            }
            asked[name] = asked.get(name, 0) + 1
            answer = judge(name, list(refs.values()), asked[name])
            if answer is None:
                continue
            rel, ev, target, fact, kind = answer
            ref = next((c for c, x in refs.items() if x == target), "")
            rows.append(
                {"i": int(n), "viec": name, "rel": rel, "ev": ev, "of": ref, "fact": fact, "kind": kind, "why": "x"}
            )
        return json.dumps(rows, ensure_ascii=False)

    monkeypatch.setattr(bot, "_gate_ai", ask)
    monkeypatch.setattr(bot, "ai_track", lambda _p, fn, *a, **kw: fn(*a, **kw))
    monkeypatch.setattr(bot, "_count_ai_stage", lambda _s: None)
    return bot._final_gate_verdicts("1", [(it, set()) for it in items], NOW), asked


A, B = _item("a", "Alpha", 1), _item("b", "Bravo", 2)


def test_update_without_new_fact_against_dropped_twin_is_reasked(monkeypatch):
    def judge(name, refs, _k):
        if name == "Alpha":
            return "no", "new", None, "", ""
        if "Alpha" in refs:
            return "yes", "update", "Alpha", "hạn nộp thuế ngày 20", "số liệu"
        return "yes", "new", None, "", ""

    out, asked = _run(monkeypatch, [dict(A), dict(B)], judge)
    assert out["a"] == (fg.DROP, "not_relevant")
    assert out["b"][0] == fg.KEEP
    assert asked == {"Alpha": 1, "Bravo": 2}


def test_update_without_new_fact_against_sent_story_stays_dropped(monkeypatch):
    def judge(name, _refs, _k):
        return "yes", "update", "Thông báo hạn nộp thuế", "hạn nộp thuế ngày 20", "số liệu"

    out, asked = _run(monkeypatch, [dict(A)], judge)
    assert out["a"] == (fg.DROP, "update_without_new_fact")
    assert asked == {"Alpha": 1}


def test_update_without_new_fact_against_held_twin_holds_item(monkeypatch):
    def judge(name, refs, _k):
        if name == "Alpha":
            return None
        return "yes", "update", "Alpha", "hạn nộp thuế ngày 20", "số liệu"

    out, asked = _run(monkeypatch, [dict(A), dict(B)], judge)
    assert out["a"][0] == fg.HOLD
    assert out["b"] == (fg.HOLD, "twin_on_hold")
    assert asked["Bravo"] == 1


def test_irrelevant_update_without_new_fact_against_dropped_twin_stays_dropped(monkeypatch):
    def judge(name, refs, _k):
        if name == "Alpha":
            return "no", "new", None, "", ""
        if "Alpha" in refs:
            return "no", "update", "Alpha", "hạn nộp thuế ngày 20", "số liệu"
        return "no", "new", None, "", ""

    out, asked = _run(monkeypatch, [dict(A), dict(B)], judge)
    assert out["b"] == (fg.DROP, "not_relevant")
    assert asked == {"Alpha": 1, "Bravo": 2}

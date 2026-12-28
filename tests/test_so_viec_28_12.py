"""28/12: sổ việc. Câu "ai làm gì, ở đâu, khi nào" AI tự ghi được lưu theo tin và dùng khi soát trùng lần hai. AI được giả lập."""
import json
import time

import bot
import final_gate as fg
from scripts import eval_final_gate as ev

NOW = time.time()
OLD = {"id": "w9", "title": "ก", "title_vi": "Anutin chưa thấy khả năng mở cửa khẩu", "summary": "Thủ tướng Thái Lan Anutin nói về cửa khẩu.",
       "viec": "Anutin nói chưa mở cửa khẩu, 26/12"}
NEW = {"id": "w12", "title": "ข", "title_vi": "Anutin: mở cửa khẩu phải lắng nghe người dân", "summary": "Thủ tướng Thái Lan Anutin nói về cửa khẩu."}
MAIN = json.dumps([{"i": 1, "viec": "Anutin nói về\n mở cửa khẩu, 26/12", "rel": "yes", "ev": "new", "why": "x"}], ensure_ascii=False)
SAME = '[{"i":1,"gan":"C1","khac":"","trung":"co"}]'


def _run(monkeypatch, memo, item):
    monkeypatch.setitem(bot.STATE, "items", {"w9": {**OLD, "ts": NOW - 1920, "to": {"1": NOW - 1920}}})
    monkeypatch.setenv("GATE_SECOND_LOOK", "1")
    monkeypatch.setenv("GATE_EVENT_MEMO", memo)
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return SAME if "soát tin trùng" in prompt else MAIN

    monkeypatch.setattr(bot, "_gate_ai", ask)
    monkeypatch.setattr(bot, "ai_track", lambda _p, fn, *a, **kw: fn(*a, **kw))
    monkeypatch.setattr(bot, "_count_ai_stage", lambda _s: None)
    return bot._final_gate_verdicts("1", [(item, set())], NOW), prompts


def test_memo_compares_both_events_only_when_enabled(monkeypatch):
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    _out, prompts = _run(monkeypatch, "0", {**NEW, "ts": NOW})
    assert "[việc:" not in prompts[1] and fg._MEMO_RULE not in prompts[1]
    out, prompts = _run(monkeypatch, "1", {**NEW, "ts": NOW})          # đổi công tắc thì phải hỏi lại, không dùng kết luận cũ
    assert out["w12"] == (fg.DROP, "duplicate_event")
    assert "TIN 1: [việc: Anutin nói về mở cửa khẩu, 26/12]" in prompts[1]
    assert "C1 [gửi 0.5 giờ trước]. [việc: Anutin nói chưa mở cửa khẩu, 26/12]" in prompts[1]


def test_event_is_kept_with_the_item_even_when_verdict_comes_from_cache(monkeypatch):
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    first, again = {**NEW, "ts": NOW}, {**NEW, "ts": NOW}
    _run(monkeypatch, "0", first)
    _out, prompts = _run(monkeypatch, "0", again)
    assert prompts == [] and first["viec"] == again["viec"] == "Anutin nói về mở cửa khẩu, 26/12"


def test_viec_is_cleaned_and_old_items_without_it_still_work():
    assert fg.clean_viec(None) == fg.clean_viec(["x"]) == "" and len(fg.clean_viec("a" * 999)) == 160
    assert fg.with_viec("tin", "") == fg.with_viec("tin", None) == "tin"
    assert fg.parse_viec([{"i": 2, "viec": " a  b "}, {"i": 9, "viec": "x"}, "x"], 2) == ["", "a b"]


def test_eval_asks_each_reference_once_and_uses_it(monkeypatch):
    monkeypatch.setenv("GATE_EVENT_MEMO", "0")
    case = {**NEW, "label": "trùng", "refs": ["tin C"], "viec": "Anutin nói"}
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return SAME if "soát tin trùng" in prompt else '[{"i":1,"viec":"việc C"}]'

    rows = [(case, fg.KEEP, "ok", "m", ""), (dict(case), fg.KEEP, "ok", "m", "")]
    memo = ev.memo_refs(rows, ask)
    assert memo == {"tin C": "việc C"} and len(asked) == 1
    ev.second_look(rows, ask, memo)
    ev.second_look(rows, ask)
    assert "[việc:" not in asked[2]
    assert "[việc: việc C] tin C" in asked[1] and "TIN 1: [việc: Anutin nói]" in asked[1]


def test_store_item_saves_the_event(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    item = {**NEW, "link": "https://vi-du.example/1", "source": "x", "desc": "", "ts": NOW, "viec": "Anutin nói, 26/12"}
    bot.store_item(item, cid="1", tags=["t"])
    assert bot.STATE["items"]["w12"]["viec"] == "Anutin nói, 26/12"
    bot.store_item({k: v for k, v in item.items() if k != "viec"}, cid="1", tags=["t"])      # ghi lại thiếu trường thì giữ câu cũ
    assert bot.STATE["items"]["w12"]["viec"] == "Anutin nói, 26/12"

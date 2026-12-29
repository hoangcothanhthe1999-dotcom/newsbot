"""26/12: 5/8 tin trùng lọt dù bản gốc nằm sẵn trong danh sách tin C (dữ liệu thật rút gọn). AI được giả lập."""
import json
import time

import bot
import final_gate as fg
from scripts import eval_final_gate as ev

NOW = time.time()
OLD = {"id": "w9", "title": "อนุทิน สยบข่าวเปิดด่าน", "title_vi": "Anutin nhấn mạnh chưa thấy khả năng mở cửa khẩu",
       "summary": "Thủ tướng Thái Lan Anutin Charnvirakul khẳng định việc mở cửa khẩu với Campuchia hiện chưa khả thi."}
NEW = {"id": "w12", "title": "อนุทิน ย้ำการเปิดด่าน", "title_vi": "Anutin: mở cửa khẩu Thái-Campuchia phải lắng nghe người dân",
       "summary": "Thủ tướng Thái Lan Anutin Charnvirakul khẳng định việc mở lại cửa khẩu với Campuchia cần lắng nghe người dân.",
       "desc": "คุยกับนายกฯ อนุทิน https://x.y/a"}


def _run(monkeypatch, second, first=None, on="1", items=(NEW,), sent=(OLD,), keep_seen=False):
    """second: chuỗi AI trả cho lần hỏi thứ hai, None = AI hỏng. Trả (kết luận, các câu hỏi đã gửi)."""
    monkeypatch.setitem(bot.STATE, "items", {i["id"]: {**i, "ts": NOW - 1920, "to": {"1": NOW - 1920}} for i in sent})
    if not keep_seen:
        monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    monkeypatch.setenv("GATE_SECOND_LOOK", on)
    first = first or [{"i": n, "rel": "yes", "ev": "new", "why": "x"} for n in range(1, len(items) + 1)]
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return second if "soát tin trùng" in prompt else json.dumps(first, ensure_ascii=False)

    monkeypatch.setattr(bot, "_gate_ai", ask)
    monkeypatch.setattr(bot, "ai_track", lambda _p, fn, *a, **kw: fn(*a, **kw))
    monkeypatch.setattr(bot, "_count_ai_stage", lambda _s: None)
    entries = [({**i, "ts": NOW + n}, set()) for n, i in enumerate(items)]
    return bot._final_gate_verdicts("1", entries, NOW), prompts


SAME = '[{"i":1,"gan":"C1","khac":"","trung":"co"}]'
OTHER = '[{"i":1,"gan":"C1","khac":"cuộc gặp khác","trung":"khong"}]'


def test_duplicate_missed_by_the_main_question_is_dropped(monkeypatch):
    out, prompts = _run(monkeypatch, SAME)
    assert out["w12"] == (fg.DROP, "duplicate_event")
    assert len(prompts) == 2 and "[gửi 0.5 giờ trước]" in prompts[1] and "https://" not in prompts[1]


def test_real_news_and_malformed_answer_keep_the_main_answer(monkeypatch):
    for answer in (OTHER, "không phải JSON", '[{"i":1,"gan":"C9","trung":"co"}]', '[{"i":1,"trung":"co"}]'):
        assert _run(monkeypatch, answer)[0]["w12"] == (fg.KEEP, "ok"), answer


def test_ai_down_during_second_look_holds_then_sends_after_the_limit(monkeypatch):
    """28/12 16:28: Google 503 ở lần soát thứ hai thì tin phải chờ, không được gửi khi chưa ai soát trùng."""
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    key = f"1|{NEW['id']}"
    assert _run(monkeypatch, None)[0]["w12"] == (fg.HOLD, "second_look_unavailable")
    seen = bot.STATE["final_gate_seen"][key]
    assert seen["sig"] == "" and seen["wait"] == NOW
    # vòng sau AI sống lại: hỏi lại cả hai câu và chặn được tin trùng
    waiting = {key: {**seen, "wait": NOW - 300, "at": NOW - 300}}
    monkeypatch.setitem(bot.STATE, "final_gate_seen", dict(waiting))
    out, prompts = _run(monkeypatch, SAME, keep_seen=True)
    assert out["w12"] == (fg.DROP, "duplicate_event") and len(prompts) == 2
    # vẫn hỏng nhưng chưa đủ 10 phút: giữ, và mốc chờ không bị đặt lại
    monkeypatch.setitem(bot.STATE, "final_gate_seen", dict(waiting))
    assert _run(monkeypatch, None, keep_seen=True)[0]["w12"][0] == fg.HOLD
    assert bot.STATE["final_gate_seen"][key]["wait"] == NOW - 300
    # quá 10 phút: gửi theo câu chính, không giữ mãi
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {key: {**seen, "wait": NOW - 601, "at": NOW - 60}})
    assert _run(monkeypatch, None, keep_seen=True)[0]["w12"] == (fg.KEEP, "ok")


MET = {"id": "met", "title": "x", "title_vi": "Hun Manet tiếp ông Mo Dingge, Chủ tịch Tập đoàn Kỹ thuật Hóa chất Quốc gia Trung Quốc",
       "summary": "Thủ tướng Hun Manet tiếp xã giao và thảo luận công việc với ông Mo Dingge."}
REFINERY = {"id": "loc", "title": "y", "title_vi": "Hun Manet: Lọc dầu là ưu tiên chiến lược của Chính phủ nhằm đảm bảo an ninh năng lượng",
            "summary": "Thủ tướng Hun Manet nói với ông Mo Dingge rằng lọc dầu là ưu tiên chiến lược của Chính phủ."}
REFINERY_ROW = {"i": 1, "rel": "yes", "ev": "update", "of": "C1", "why": "x", "kind": "quyết định",
                "fact": "Lọc dầu là ưu tiên chiến lược của Chính phủ nhằm đảm bảo an ninh năng lượng"}


def test_new_decision_found_by_the_main_question_is_not_turned_into_a_duplicate(monkeypatch):
    """29/12 14:08: tin gốc chỉ báo cuộc tiếp xã giao, tin mới nêu chính sách lọc dầu."""
    out, prompts = _run(monkeypatch, SAME, first=[REFINERY_ROW], items=(REFINERY,), sent=(MET,))
    assert out["loc"] == (fg.KEEP, "update") and len(prompts) == 2


def test_rounded_figure_is_still_a_duplicate_but_a_new_figure_is_kept():
    ref = "Thương mại Campuchia - Việt Nam 11 tháng đạt gần 7,9 tỷ USD, tăng 7% so với cùng kỳ"
    row = {"ev": "update", "ref": 0, "kind": "số liệu", "fact": "gần 8 tỷ USD"}
    assert not fg.update_beats_second_look(row, 0, ref)
    assert fg.update_beats_second_look({**row, "fact": "vốn đầu tư 890 triệu USD"}, 0, ref)
    assert not fg.update_beats_second_look({**row, "fact": "tăng mạnh"}, 0, ref)


def test_second_look_still_wins_when_it_names_another_sent_item_or_the_main_answer_was_new():
    row = {"ev": "update", "ref": 0, "kind": "quyết định", "fact": "thông qua Đồng thuận Quế Lâm"}
    assert fg.update_beats_second_look(row, 0, "")
    assert not fg.update_beats_second_look(row, 1, "")
    assert not fg.update_beats_second_look({**row, "ev": "new", "ref": None}, 0, "")
    assert not fg.update_beats_second_look(None, 0, "")


def test_eval_applies_the_same_rule_as_the_bot():
    case = {**REFINERY, "label": "ổn", "refs": ["Hun Manet tiếp ông Mo Dingge"], "gate_row": {**REFINERY_ROW, "ref": 0}}
    out = ev.second_look([(case, fg.KEEP, "update", "m", "")], lambda _p: SAME)
    assert out[0][1:3] == (fg.KEEP, "update")


def test_off_by_default_asks_only_once(monkeypatch):
    out, prompts = _run(monkeypatch, SAME, on="0")
    assert out["w12"] == (fg.KEEP, "ok") and len(prompts) == 1
    monkeypatch.delenv("GATE_SECOND_LOOK")
    assert not bot._gate_second_look_on()


def test_item_already_dropped_is_not_asked_again_and_never_comes_back(monkeypatch):
    out, prompts = _run(monkeypatch, OTHER, first=[{"i": 1, "rel": "no", "ev": "new", "why": "x"}],
                        items=({**NEW, "title_vi": "Lễ hội ẩm thực", "summary": "Lễ hội Thủ tướng Thái Lan mở cửa khẩu", "title": "x"},))
    assert out["w12"] == (fg.DROP, "not_relevant") and len(prompts) == 1


def test_twin_dropped_in_the_same_batch_does_not_block_the_next_one(monkeypatch):
    junk = {**OLD, "id": "junk", "title": "x", "title_vi": "Chương trình mở cửa khẩu", "desc": ""}
    first = [{"i": 1, "rel": "no", "ev": "new", "why": "x"}, {"i": 2, "rel": "yes", "ev": "new", "why": "x"}]
    out, prompts = _run(monkeypatch, SAME, first=first, items=(junk, NEW), sent=())
    assert "C1 [cùng loạt]" in prompts[1]
    assert out == {"junk": (fg.DROP, "not_relevant"), "w12": (fg.KEEP, "ok")}


def test_same_batch_twin_that_is_sent_blocks_the_later_copy(monkeypatch):
    out, _p = _run(monkeypatch, SAME, items=(OLD, NEW), sent=())      # tin đầu không có tin C nên không bị hỏi lại
    assert out == {"w9": (fg.KEEP, "ok"), "w12": (fg.DROP, "duplicate_event")}


def test_parse_ignores_repeated_and_malformed_rows():
    rows = [{"i": 1, "gan": "C1", "trung": "có"}, {"i": 1, "gan": "C1", "trung": "co"}, {"i": 2, "gan": "c2", "trung": "CO"},
            {"i": True, "gan": "C1", "trung": "co"}, "x", {"i": 7, "gan": "C1", "trung": "co"}]
    assert fg.parse_second_look(rows, [2, 2]) == {1: 1}
    assert fg.parse_second_look(None, [1]) == {}


def test_eval_measures_the_same_question_the_bot_asks():
    case = {**NEW, "label": "trùng", "refs": ["Anutin chưa mở cửa khẩu"], "ages_h": [0.5]}
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return SAME

    out = ev.second_look([(case, fg.KEEP, "ok", "m", ""), (case, fg.DROP, "not_relevant", "m", "")], ask)
    assert [r[1:3] for r in out] == [(fg.DROP, "second_look"), (fg.DROP, "not_relevant")]
    assert len(asked) == 1 and "[gửi 0.5 giờ trước]" in asked[0] and asked[0] == fg.build_second_look(asked[0].split("giờ gửi.\n\n")[1].split("\n\nVới từng TIN")[0])


def test_second_look_names_the_cases_that_are_not_duplicates():
    prompt = fg.build_second_look("TIN 1: x")
    for phrase in ("tổ chức KHÁC", "ý chính khác", "không tin C nào có"):
        assert phrase in prompt

"""Bản thử câu hỏi cửa cuối (25/12): đo được, nhưng bot không dùng cho tới khi Boss duyệt."""
import inspect
import json

import bot
import final_gate as fg
from scripts import eval_final_gate as ev

REF = "Hàn Quốc hồi hương 146 tội phạm từ 7 quốc gia"


def _update(fact, kind):
    return {"rel": "yes", "ev": "update", "ref": 0, "why": "", "fact": fact, "kind": kind}


def test_bot_keeps_the_current_question_and_rule():
    src = inspect.getsource(bot._final_gate_verdicts)
    assert 'final_gate.build_prompt("\\n\\n".join(blocks)))' in src and "title=" not in src
    assert "gan" not in json.loads(fg.build_prompt("X").split("mọi TIN: ")[1])[0]


def test_candidate_only_adds_the_nearest_item_rule():
    old, new = fg.build_prompt("X"), fg.build_prompt("X", True)
    assert fg._CANDIDATE_RULE in new and fg._CANDIDATE_RULE not in old
    assert json.loads(new.split("mọi TIN: ")[1])[0]["gan"] == "C2"
    assert new.replace(fg._CANDIDATE_RULE, "").replace(',"gan":"C2","khac":"..."', "") == old


def test_update_whose_new_number_is_only_a_side_detail_is_dropped():
    text = "Cảnh sát Hàn Quốc vinh danh lực lượng trục xuất 146 tội phạm — 3 thành viên được thăng cấp, 25 người nhận bằng khen"
    row, title = _update("25 người nhận bằng khen", "số liệu"), text.split(" — ")[0]
    assert fg.decide(row, text, [REF], False) == (fg.KEEP, "update")
    assert fg.decide(row, text, [REF], False, title=title) == (fg.DROP, "update_not_in_title")
    assert fg.decide(row, text, [REF], True, title=title)[0] == fg.KEEP      # tin biên giới: không siết


def test_update_with_the_news_in_the_title_is_kept():
    title = "CDC duyệt dự án 391 triệu USD, tạo 3.000 việc làm"
    assert fg.decide(_update("dự án 391 triệu USD", "số liệu"), title, ["CDC họp xét dự án đầu tư"], False, title=title)[0] == fg.KEEP
    title = "NBC cấm chuyển khoản vượt hạn mức trong hai tuần"
    assert fg.decide(_update("cấm chuyển khoản vượt hạn mức", "quyết định"), title, ["NBC họp về an ninh mạng"], False, title=title)[0] == fg.KEEP


def test_2412_case_file_is_valid_and_separate_from_the_confirm_set():
    new, confirm = ev.load(ev.SET_2412), ev.load(ev.HOLDOUT)
    assert not {c["id"] for c in new} & {c["id"] for c in confirm}

"""22/12 (PR 3/5 sửa gốc): một cửa kiểm cuối, không đường nào đi vòng; cập nhật phải có số liệu/quyết định mới."""
import ast
import json
import re
import time
from pathlib import Path

import pytest

import bot
import event_match
import final_gate as fg
from scripts import eval_final_gate

CID = "4242"
NOW = time.time()
REF = "Campuchia và Mỹ hội đàm tại Phnôm Pênh về thương mại và biên giới; kim ngạch đạt 10 tỷ USD."


def _it(i, title="Bộ trưởng Thương mại Campuchia ký hiệp định thuế quan với Mỹ", **kw):
    return {"id": str(i), "title": title, "title_vi": title, "desc": "", "summary": "", "source": "Báo A", "link": f"https://x.kh/{i}",
            "ts": NOW - 600 + int(i), "published_at": NOW - 600, "time_basis": "source", **kw}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("FINAL_GATE", "1")
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "STATE", {"items": {}, "chats": {}})
    monkeypatch.setattr(bot, "save_state", lambda *a, **k: None)
    monkeypatch.setattr(bot, "news_target", lambda cid: "-1")
    bot._send_permits.clear()


def _answer(monkeypatch, rows):
    calls = []

    def fake(prompt):
        calls.append(prompt)
        return rows if isinstance(rows, str) or rows is None else json.dumps(rows)
    monkeypatch.setattr(bot, "gemini", fake)
    return calls


def _screen(entries, cs=None, now=NOW):
    return [it["id"] for it, _t in bot._pre_send_screen(CID, {} if cs is None else cs, entries, now)]


def _remember(i, title, hours=5):
    bot.STATE["items"][str(i)] = {**_it(i, title), "to": {CID: NOW - hours * 3600}}


# --- quyết định ---
def test_relevance_no_and_unsure_are_dropped_but_border_is_protected(monkeypatch):
    _answer(monkeypatch, [{"i": 1, "rel": "no", "ev": "new"}, {"i": 2, "rel": "unsure", "ev": "new"}, {"i": 3, "rel": "unsure", "ev": "new"}])
    items = [_it(1, "Hội thảo nuôi ong tại tỉnh Preah Vihear"), _it(2, "Diễn đàn doanh nghiệp trẻ khai mạc hôm nay"),
             _it(3, "Quân đội Thái Lan dựng rào ở biên giới Campuchia")]
    assert _screen([(x, set()) for x in items]) == ["3"]


def test_same_event_dropped_even_on_border(monkeypatch):
    _remember(9, "Quân đội Thái Lan dựng rào thép gai ở biên giới Campuchia")
    _answer(monkeypatch, [{"i": 1, "rel": "yes", "ev": "same", "of": "C1"}])
    assert _screen([(_it(1, "Thái Lan dựng rào thép gai tại biên giới Campuchia"), set())]) == []


@pytest.mark.parametrize("fact,kind,text,ok", [
    ("kim ngạch 12,5 tỷ USD", "số liệu", "Hai bên công bố kim ngạch 12,5 tỷ USD.", True),
    ("kim ngạch 10 tỷ USD", "số liệu", "Hai bên nhắc lại kim ngạch 10 tỷ USD.", False),          # số đã có
    ("ngày 21/12/2026", "số liệu", "Cuộc gặp ngày 21/12/2026.", False),                              # chỉ khác ngày
    ("kim ngạch 99 tỷ USD", "số liệu", "Hai bên hội đàm.", False),                                   # AI bịa
    ("miễn thị thực cho công dân Mỹ", "quyết định", "Campuchia miễn thị thực cho công dân Mỹ.", True),
    ("hội đàm về thương mại biên giới", "quyết định", "Hai bên hội đàm về thương mại biên giới.", False),
    ("miễn thị thực cho công dân Mỹ", "khác", "Campuchia miễn thị thực cho công dân Mỹ.", False),
    ("", "số liệu", "x", False),
])
def test_update_needs_a_grounded_new_figure_or_decision(fact, kind, text, ok):
    assert fg.fact_is_new(fact, kind, text, REF) is ok
    row = {"rel": "yes", "ev": "update", "ref": 0, "fact": fact, "kind": kind}
    assert (fg.decide(row, text, [REF], False)[0] == fg.KEEP) is ok


# --- AI hỏng ---
@pytest.mark.parametrize("answer", [None, "không phải json", "{}", [{"i": 1, "rel": "yes"}], [{"i": 1, "rel": "yes", "ev": "same", "of": "C9"}],
                                    [{"i": 1, "rel": "yes", "ev": "new"}, {"i": 1, "rel": "no", "ev": "new"}]])
def test_unjudged_items_are_held_not_sent_not_lost(monkeypatch, answer):
    _answer(monkeypatch, answer)
    cs = {"pending": {"1": {"x": 1}}}
    assert _screen([(_it(1), set())], cs) == []
    assert "1" not in cs.get("sent", {}) and "1" in cs["pending"]


def test_gate_crash_holds_everything(monkeypatch):
    monkeypatch.setattr(bot, "_final_gate_verdicts", lambda *a: 1 / 0)
    cs = {}
    assert _screen([(_it(1), set())], cs) == [] and "1" not in cs.get("sent", {})


def test_after_hold_expires_only_certain_topics_go(monkeypatch):
    _answer(monkeypatch, None)
    late = NOW + bot.DEDUPE_HOLD_MAX_SEC + 60
    cs = {}
    items = [(_it(1, "Diễn đàn doanh nghiệp trẻ khai mạc"), set()), (_it(2, "Đấu súng ở biên giới Campuchia Thái Lan"), set())]
    assert _screen(items, cs) == []
    assert _screen(items, cs, late) == ["2"]


def test_verdict_is_reused_until_comparison_set_changes(monkeypatch):
    calls = _answer(monkeypatch, [{"i": 1, "rel": "yes", "ev": "new"}])
    entry = [(_it(1), set())]
    assert _screen(entry) == ["1"] and _screen(entry) == ["1"] and len(calls) == 1
    _remember(8, "Bộ trưởng Thương mại Campuchia ký hiệp định thuế quan tại Washington")
    _screen(entry)
    assert len(calls) == 2


def test_old_event_never_reaches_ai(monkeypatch):
    calls = _answer(monkeypatch, [{"i": 1, "rel": "yes", "ev": "new"}])
    assert _screen([(_it(1, summary="Vào ngày 25/7/2025, quân đội sơ tán người dân."), set())]) == [] and not calls


# --- không đường nào đi vòng ---
def test_send_news_refuses_items_without_permit(monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "send", lambda *a, **k: sent.append(a) or {"message_id": 1})
    good, bad = (_it(1), set()), (_it(2), set())
    bot._grant_send_permits(CID, [good], time.time())
    assert bot.send_news("-1", CID, "x", [good]) and len(sent) == 1
    assert bot.send_news("-1", CID, "x", [good, bad]) is None
    assert bot.send_news("-1", CID, "x", []) is None
    assert bot.send_news("-1", "khác", "x", [good]) is None and len(sent) == 1


def test_every_function_that_records_a_sent_item_uses_send_news():
    """Hàm nào ghi store_item (đánh dấu đã gửi tin) phải phát qua send_news và không gọi thẳng send()."""
    tree = ast.parse(Path(bot.__file__).read_text(encoding="utf-8"))
    top = [n for n in tree.body if isinstance(n, ast.FunctionDef)]

    def called(fn):
        return {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    senders = {f.name for f in top if {"store_item", "complete_send_claim"} <= called(f)}
    assert senders == {"deliver", "_deliver_deferred_impl", "_send_batch_groups"}
    for f in top:
        if f.name in senders:
            assert "send_news" in called(f) and "send" not in called(f), f.name
    granters = {f.name for f in top if "_grant_send_permits" in called(f)}
    assert granters == {"_pre_send_screen"}


def test_no_failure_branch_lets_items_through():
    src = Path(bot.__file__).read_text(encoding="utf-8")
    body = src[src.index("def _pre_send_screen_impl"):src.index("def _ai_dedupe_morning_batch")]
    assert "gửi như thường" not in body
    assert len(re.findall(r"except Exception", body)) == len(re.findall(r"_DEDUPE_HOLD_IDS\.update|verdicts = \{\}\n", body))


# --- tìm bản gốc và bộ ca đo AI thật ---
def test_same_leader_same_day_is_always_a_candidate():
    hist = ["Hun Manet kêu gọi hiện đại hóa ngành may mặc"] + [f"Tin khác số {i} về cầu đường" for i in range(20)]
    key = ("hun_manet", "2026-12-17")
    got = event_match.candidates(["Thủ tướng nêu tám hướng ưu tiên công nghiệp"], hist, [key], [key] + [None] * 20)[0]
    assert 0 in got


def _cases(n=90):
    return [{"label": ("ổn", "rác", "trùng")[i % 3], "title": f"Tin {i}", "refs": ["tin cũ"]} for i in range(n)]


def test_eval_scores_and_never_passes_on_missing_answers():
    cases = eval_final_gate.validate(_cases())
    lines, ok = eval_final_gate.report([(c, fg.KEEP if c["label"] == "ổn" else fg.DROP, "", "m", "") for c in cases])
    assert ok and any("ĐẠT | ổn" in x for x in lines)
    assert not eval_final_gate.report([(c, fg.HOLD, "", "m", "") for c in cases])[1]
    assert not eval_final_gate.report([])[1]


@pytest.mark.parametrize("bad", [[], _cases(10), [{**c, "label": "ổn"} for c in _cases()], [{**c, "refs": []} for c in _cases()]])
def test_eval_refuses_a_broken_case_file(bad):
    with pytest.raises(SystemExit):
        eval_final_gate.validate(bad)

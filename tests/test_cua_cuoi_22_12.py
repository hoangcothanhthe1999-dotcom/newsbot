"""22/12 (PR 3/5 sửa gốc): một cửa kiểm cuối, không đường nào đi vòng; cập nhật phải có số liệu/quyết định mới."""
import json
import time
from pathlib import Path

import pytest

import bot
import final_gate as fg
from scripts import eval_final_gate

CID = "4242"
NOW = time.time()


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
    monkeypatch.setattr(bot, "_gate_ai", fake)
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


# --- phép đo AI thật ---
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


@pytest.mark.parametrize("gate,early_calls", [("1", 0), ("0", 2)])
def test_every_chat_is_still_delivered_when_gate_replaces_early_merge(monkeypatch, gate, early_calls):
    """Cửa cuối chỉ thay bước gộp sớm; vòng quét vẫn phải giao tin cho MỌI chat."""
    monkeypatch.setenv("FINAL_GATE", gate)
    chat = {"topics": ["campuchia"], "keywords": [], "watch_topics": [], "paused": False, "summary": False, "scope": {"intl": False},
            "hot_only": False, "langs": [], "sources": [], "lang_order": [], "init": {"t:campuchia": True}, "sent": {}, "titles": []}
    monkeypatch.setattr(bot, "STATE", {"items": {}, "health": {}, "chats": {c: json.loads(json.dumps(chat)) for c in ("1", "2")}})
    merged, delivered = [], []
    noon = time.mktime(time.struct_time((2026, 12, 23, 5, 0, 0, 0, 0, 0)))
    monkeypatch.setattr(bot, "should_defer_to_morning", lambda now: False)
    monkeypatch.setattr(bot, "_in_morning_flush_window", lambda now: False)
    monkeypatch.setattr(bot, "should_release_morning_queue", lambda now: False)
    monkeypatch.setattr(bot, "fetch_many", lambda urls: {})
    monkeypatch.setattr(bot, "chat_subs", lambda c, f, n, *a: [("t:campuchia", bot.CAMBO_TAG, [_it(1, ts=noon)])])
    monkeypatch.setattr(bot, "filter_new", lambda cs, c, entries, now: entries)
    monkeypatch.setattr(bot, "_event_merge_ids", lambda cid, e, n: merged.append(cid) or set())
    monkeypatch.setattr(bot, "deliver", lambda cid, *a, **k: delivered.append(cid))
    for name in ("release_pending_queues", "ensure_expansions", "note_ai_review_expiry", "shadow_observe", "run_dynamic_watchlist",
                 "prune_state", "observe_discovery_publishers", "probe_discovery_publishers"):
        monkeypatch.setattr(bot, name, lambda *a, **k: None)
    bot.run_cycle()
    assert sorted(delivered) == ["1", "2"] and len(merged) == early_calls


class _Resp:
    def __init__(self, code, body=None, text=""):
        self.status_code, self._body, self.text, self.headers = code, body, text, {}

    def json(self):
        return self._body


def _reply(text):
    return _Resp(200, {"candidates": [{"content": {"parts": [{"text": "đang nghĩ", "thought": True}, {"text": text}]}}]})


def _gate_ai_setup(monkeypatch, replies):
    calls = []

    def post(url, headers, json, timeout):
        calls.append((url.split("models/")[1].split(":")[0], headers["x-goog-api-key"], json["generationConfig"].get("thinkingConfig"), timeout))
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setenv("FINAL_GATE_TIERS", "manh,nhe:high")
    monkeypatch.setattr(bot, "STATE", {})
    monkeypatch.setattr(bot, "_pref_model_cool", {})
    monkeypatch.setattr(bot, "_active_gemini_keys", lambda now=None: ["k1", "k2"])
    monkeypatch.setattr(bot.requests, "post", post)
    monkeypatch.setattr(bot, "GATE_BUSY_WAITS", (0.0, 0.0))
    return calls


def test_gate_ai_waits_long_enough_and_skips_thoughts(monkeypatch):
    calls = _gate_ai_setup(monkeypatch, [_reply("[1]")])
    assert bot._gate_ai("p") == "[1]"
    assert calls == [("manh", "k1", None, bot.FINAL_GATE_TIMEOUT_SEC)] and bot.FINAL_GATE_TIMEOUT_SEC >= 100


def test_gate_ai_slow_model_falls_to_thinking_tier(monkeypatch):
    calls = _gate_ai_setup(monkeypatch, [bot.requests.ReadTimeout(), _reply("[2]")])
    assert bot._gate_ai("p") == "[2]"
    assert [c[:3] for c in calls] == [("manh", "k1", None), ("nhe", "k1", {"thinkingLevel": "high"})]


def test_gate_ai_quota_tries_next_key_and_remembers(monkeypatch):
    calls = _gate_ai_setup(monkeypatch, [_Resp(429, text="quota per day"), _reply("[3]"), _reply("[4]")])
    assert (bot._gate_ai("p"), bot._gate_ai("p")) == ("[3]", "[4]")
    assert [c[1] for c in calls] == ["k1", "k2", "k2"]      # khóa hết lượt không bị gọi lại


def test_gate_ai_all_down_returns_none(monkeypatch):
    calls = _gate_ai_setup(monkeypatch, [_Resp(503), _Resp(503), _Resp(503), _Resp(400, text="bad")])
    assert bot._gate_ai("p") is None
    assert [c[0] for c in calls] == ["manh"] * 3 + ["nhe"]


def test_gate_ai_retries_a_quick_overload(monkeypatch):
    calls = _gate_ai_setup(monkeypatch, [_Resp(503), _reply("[5]")])
    assert bot._gate_ai("p") == "[5]" and [c[0] for c in calls] == ["manh", "manh"]


def test_eval_workflow_can_measure_one_model_at_a_time_without_paid_keys():
    wf = Path(bot.__file__).with_name(".github").joinpath("workflows", "eval-golden.yml").read_text(encoding="utf-8")
    assert "gate_tiers:" in wf and "GATE_TIERS: ${{ inputs.gate_tiers }}" in wf
    assert "github.ref == 'refs/heads/main'" in wf and "GROQ" not in wf


def test_eval_waiting_is_capped_when_model_is_down(monkeypatch):
    slept = []
    monkeypatch.setattr(eval_final_gate.time, "sleep", slept.append)
    monkeypatch.setattr(bot, "_gate_ai", lambda prompt: None)
    ask = eval_final_gate.Patient(tries=3, wait=65, max_wait=200)
    assert [ask("p") for _ in range(15)] == [None] * 15
    assert sum(slept) <= 200


def test_both_live_case_files_exist_are_valid_and_do_not_overlap():
    """Bộ xác nhận (#513) phải có thật, đúng dạng và không chứa tin nào của bộ dùng để chỉnh câu hỏi."""
    tune, confirm = eval_final_gate.load(eval_final_gate.PATH), eval_final_gate.load(eval_final_gate.HOLDOUT)
    assert not {c["id"] for c in tune} & {c["id"] for c in confirm}


def test_production_turns_gate_on_with_measured_model_and_has_quick_off_switch():
    wf = Path(bot.__file__).with_name(".github").joinpath("workflows", "newsbot.yml").read_text(encoding="utf-8")
    assert "FINAL_GATE: ${{ vars.FINAL_GATE || '1' }}" in wf
    assert bot.FINAL_GATE_TIERS_DEFAULT.startswith("gemini-3.5-flash-lite:high")      # đúng model đã đo đạt


def test_gate_busy_retries_cover_a_few_minutes_of_overload_and_stay_bounded():
    """23/12: đợt 503 kéo dài vài phút làm 4 tin bị giữ; thử lại phải đủ dài nhưng không vô hạn (STOP vẫn ngắt được)."""
    assert len(bot.GATE_BUSY_WAITS) >= 4
    assert 60 <= sum(bot.GATE_BUSY_WAITS) <= 180


def test_long_overload_is_answered_by_asking_more_often_not_by_waiting_longer(monkeypatch):
    """28/12 17:16-18:31: 5 lần hỏi trong 110 giây đều gặp 503 nên tin bị giữ. Nay cùng 110 giây phải hỏi được ít nhất 10 lần."""
    waited = []
    monkeypatch.setattr(bot, "_gemini_model_is_cooled", lambda *_a: False)
    real_waits = bot.GATE_BUSY_WAITS
    calls = _gate_ai_setup(monkeypatch, [_Resp(503)] * 9 + [_reply("[9]")])
    monkeypatch.setattr(bot, "GATE_BUSY_WAITS", real_waits)
    monkeypatch.setattr(bot.STOP, "wait", lambda sec: waited.append(sec) or False)
    assert bot._gate_ai("p") == "[9]"
    assert [c[0] for c in calls] == ["manh"] * 10 and sum(waited) <= 110


def _slow_overload(monkeypatch, sec, last):
    """Mỗi lần 503 mất `sec` giây, tới khi hết số lần thì trả `last`. Trả danh sách model đã hỏi."""
    clock, asked = [1000.0], []
    waits = bot.GATE_BUSY_WAITS
    _gate_ai_setup(monkeypatch, [])
    monkeypatch.setattr(bot, "GATE_BUSY_WAITS", waits)
    monkeypatch.setattr(bot.time, "time", lambda: clock[0])
    monkeypatch.setattr(bot.STOP, "wait", lambda s: clock.__setitem__(0, clock[0] + s) or False)

    def call(_prompt, model, _level, _key):
        asked.append(model)
        clock[0] += sec
        return last(len(asked), model)

    monkeypatch.setattr(bot, "_gate_tier_call", call)
    return asked, clock


def test_one_overload_reported_after_11_seconds_still_retries_the_main_model(monkeypatch):
    """29/12 18:02: 503 sau 11,3 giây làm bot bỏ model chính ngay lần đầu, tin bị giữ."""
    asked, _clock = _slow_overload(monkeypatch, 11.3, lambda n, _m: ("[1]", "ok") if n == 2 else (None, "busy"))
    assert bot._gate_ai("p") == "[1]" and asked == ["manh", "manh"]


def test_slow_overloads_together_cannot_hold_the_batch_for_long(monkeypatch):
    asked, clock = _slow_overload(monkeypatch, 25.0, lambda _n, _m: (None, "busy"))
    assert bot._gate_ai("p") is None
    assert asked[-1] == "nhe" and asked.count("nhe") == 1
    assert clock[0] - 1000.0 <= bot.GATE_BUSY_TOTAL_SEC + 15 + 25 + 25


def test_overload_retries_rotate_keys(monkeypatch):
    calls = _gate_ai_setup(monkeypatch, [_Resp(503), _Resp(503), _reply("[6]")])
    assert bot._gate_ai("p") == "[6]"
    assert [c[1] for c in calls] == ["k1", "k2", "k1"]


def test_key_out_of_quota_is_skipped_during_overload_retries(monkeypatch):
    calls = _gate_ai_setup(monkeypatch, [_Resp(503), _Resp(429, text="quota per day"), _Resp(503), _reply("[7]")])
    assert bot._gate_ai("p") == "[7]"
    assert [c[1] for c in calls] == ["k1", "k2", "k1", "k1"]


def test_fallback_model_is_asked_once_when_overloaded(monkeypatch):
    calls = _gate_ai_setup(monkeypatch, [_Resp(503)] * 4 + [_reply("[8]")])
    assert bot._gate_ai("p") is None
    assert [c[0] for c in calls] == ["manh"] * 3 + ["nhe"]

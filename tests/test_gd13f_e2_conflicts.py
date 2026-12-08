"""GD13-F E2: giới hạn TÍCH LŨY của scrub_conflicts, timestamp thiếu/sai/trùng, báo cáo không dùng chung giữa luồng.

Dữ liệu giả lập; không đọc state hoặc decisions thật.
"""
import importlib
import json
import math
import os
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW = "FakePassE2"


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "d.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    yield mod
    sys.path.remove(ROOT)


@pytest.fixture()
def scrub():
    sys.path.insert(0, ROOT)
    import userinfo_scrub
    yield userinfo_scrub
    sys.path.remove(ROOT)


def _dirty_state(n, run):
    """n cặp khoá health trùng sau khi che; `run` làm giá trị khác nhau giữa các lần (mô phỏng state cũ được khôi phục lại)."""
    health = {}
    for i in range(n):
        clean = f"src:https://h{i}.example/feed"
        dirty = f"src:https://u{run}:{PW}@h{i}.example/feed"
        health[clean] = {"fail": run, "ok": 0, "last_attempt": 100 + run}
        health[dirty] = {"fail": run + 1, "ok": 0, "last_attempt": 50 + run}
    return {"health": health}


def _write(bot, st):
    with open(bot.STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f)


# ---- Giới hạn tích lũy qua nhiều lần nạp ------------------------------------------------------------------------

def test_cumulative_cap_across_many_loads(bot, monkeypatch, scrub):
    monkeypatch.setattr(scrub, "MAX_CONFLICTS", 50)
    monkeypatch.setattr(bot, "accumulate_conflicts",
                        lambda st, rep, limit=50: scrub.accumulate_conflicts(st, rep, limit))
    total_conflicts = 0
    carried = {}
    for run in range(1, 8):                      # 7 lần chạy, mỗi lần 20 xung đột mới khác nhau -> 140 > 50
        st = _dirty_state(20, run)
        st.update(carried)                        # mang scrub_conflicts của lần trước sang (như GitHub Actions)
        _write(bot, st)
        loaded = bot.load_state()
        total_conflicts += 20
        carried = {k: loaded[k] for k in ("scrub_conflicts", "scrub_conflicts_overflow") if k in loaded}
        assert len(loaded["scrub_conflicts"]) <= 50
        # Không mất SỐ LƯỢNG: lưu + tràn = tổng số xung đột đã gặp
        assert len(loaded["scrub_conflicts"]) + loaded.get("scrub_conflicts_overflow", 0) == total_conflicts
        assert PW not in json.dumps(loaded)
    # giữ các mục ĐẦU TIÊN (lần chạy 1, 2, rồi 10 mục của lần 3)
    others = [c["other"]["fail"] for c in carried["scrub_conflicts"]]
    assert others[:20] == [2] * 20 and others[20:40] == [3] * 20


def test_reloading_same_dirty_state_does_not_grow(bot):
    st = _dirty_state(5, 1)
    loaded: dict = {}
    for _ in range(4):
        _write(bot, st)
        loaded = bot.load_state()
        st = dict(_dirty_state(5, 1), scrub_conflicts=loaded["scrub_conflicts"])
    assert len(loaded["scrub_conflicts"]) == 5
    assert loaded.get("scrub_conflicts_overflow", 0) == 0


def test_legacy_oversized_list_is_trimmed_and_counted(scrub):
    st = {"scrub_conflicts": [{"path": ["x", str(i)], "other": i} for i in range(1200)]}
    res = scrub.accumulate_conflicts(st, scrub.new_scrub_report(), limit=1000)
    assert len(st["scrub_conflicts"]) == 1000 and st["scrub_conflicts_overflow"] == 200
    assert res["dropped"] == 200
    assert st["scrub_conflicts"][0]["other"] == 0          # giữ mục cũ nhất


@pytest.mark.parametrize("bad_list", [{"a": 1}, "chuỗi", 7])
@pytest.mark.parametrize("bad_over", ["abc", -3, 2.5, True, None, [1]])
def test_corrupt_conflict_fields_do_not_crash_and_are_preserved(bot, bad_list, bad_over):
    st = _dirty_state(1, 1)
    st["scrub_conflicts"] = bad_list
    st["scrub_conflicts_overflow"] = bad_over
    _write(bot, st)
    loaded = bot.load_state()                             # bản trước E2: chuỗi bị tách thành từng ký tự; int("abc") lỗi khi có tràn
    assert isinstance(loaded["scrub_conflicts"], list)
    assert isinstance(loaded["scrub_conflicts_overflow"], int) and loaded["scrub_conflicts_overflow"] >= 0
    paths = [c.get("path") for c in loaded["scrub_conflicts"] if isinstance(c, dict)]
    assert ["scrub_conflicts"] in paths                   # giá trị hỏng cũ không bị vứt
    if bad_over is not None and not (isinstance(bad_over, int) and not isinstance(bad_over, bool) and bad_over >= 0):
        assert ["scrub_conflicts_overflow"] in paths


def test_save_state_keeps_conflicts_from_runtime_dirty_keys(bot):
    """Khoá bẩn xuất hiện lúc chạy (ghi ngoài _sk) bị gộp khi save_state: bản thua phải được giữ, không mất im lặng."""
    _write(bot, {})
    bot.STATE = bot.load_state()
    bot.STATE["health"]["src:https://h.example/f"] = {"fail": 1, "last_attempt": 300}
    bot.STATE["health"][f"src:https://u:{PW}@h.example/f"] = {"fail": 9, "last_attempt": 100}
    bot.save_state()
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        saved = json.load(f)
    assert PW not in json.dumps(saved)
    assert saved["health"]["src:https://h.example/f"]["fail"] == 1
    assert {"path": ["health", "src:https://h.example/f"], "other": {"fail": 9, "last_attempt": 100}} \
        in saved["scrub_conflicts"]
    bot.save_state()                                      # lưu lần 2: không nhân đôi
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        assert len(json.load(f)["scrub_conflicts"]) == 1


# ---- Timestamp thiếu / sai định dạng / trùng ---------------------------------------------------------------------

def _merge_health(scrub, a, b):
    rep = scrub.new_scrub_report()
    out = scrub.scrub_userinfo_obj({"health": {"src:https://h.example/f": a,
                                               f"src:https://u:{PW}@h.example/f": b}}, report=rep)
    return out["health"]["src:https://h.example/f"], rep


@pytest.mark.parametrize("a_ts,b_ts,winner", [
    (100, 200, "b"),            # hợp lệ, b mới hơn
    (200, 100, "a"),            # hợp lệ, a mới hơn
    (150, 150, "a"),            # trùng -> khoá vốn sạch (a) thắng
    (None, 100, "b"),           # a thiếu
    (100, None, "a"),           # b thiếu
    (None, None, "a"),          # cả hai thiếu
    ("abc", 100, "b"),          # a sai định dạng
    (100, "abc", "a"),          # b sai định dạng
    ("300", 100, "a"),          # chuỗi số: runtime dùng float(...) nên được tính
    (100, "300", "b"),
    (float("nan"), 100, "b"),   # NaN không thắng giá trị hợp lệ
    (100, float("nan"), "a"),
    (float("inf"), 100, "b"),   # inf không thắng giá trị hợp lệ
    (True, 100, "b"),           # bool không phải thời điểm
    ("", 100, "b"),
])
def test_record_recency_rules(scrub, a_ts, b_ts, winner):
    a = {"fail": 1, "last_attempt": a_ts, "only_a": 1}
    b = {"fail": 2, "last_attempt": b_ts, "only_b": 2}
    if a_ts is None:
        del a["last_attempt"]
    if b_ts is None:
        del b["last_attempt"]
    got, rep = _merge_health(scrub, a, b)
    win, lose = (a, b) if winner == "a" else (b, a)
    assert got == win
    # bản ghi thua (kể cả trường duy nhất của nó) được giữ nguyên trong báo cáo
    assert rep["conflicts"] == [{"path": ["health", "src:https://h.example/f"], "other": lose}]


def test_record_merge_is_order_independent(scrub):
    a = {"fail": 1, "last_attempt": "xx"}
    b = {"fail": 2, "last_attempt": "yy"}
    k1, k2 = f"src:https://u1:{PW}@h.example/f", f"src:https://u2:{PW}@h.example/f"
    r1 = scrub.scrub_userinfo_obj({"health": {k1: a, k2: b}}, report=scrub.new_scrub_report())
    r2 = scrub.scrub_userinfo_obj({"health": {k2: b, k1: a}}, report=scrub.new_scrub_report())
    assert r1 == r2


def test_recency_helper(scrub):
    assert scrub._recency(" 12.5 ") == 12.5
    for bad in (None, True, False, "x", "", float("nan"), float("-inf"), [1], {}):
        assert scrub._recency(bad) is None
    assert not math.isnan(scrub._recency(0.0) or 0.0)


# ---- Báo cáo riêng cho từng lần gọi (không race giữa luồng) ------------------------------------------------------

def test_explicit_report_does_not_touch_global(scrub):
    scrub.reset_scrub_report()
    rep = scrub.new_scrub_report()
    scrub.scrub_userinfo_obj({"pg": {"https://h.example/": {"a": 1}, f"https://u:{PW}@h.example/": {"a": 2}}}, report=rep)
    assert rep["stats"]["key_collisions"] == 1 and rep["stats"]["conflict_fields"] == 1
    assert scrub.take_scrub_report()["stats"]["key_collisions"] == 0


def test_concurrent_scrubs_keep_separate_reports(scrub):
    errors = []

    def work(i):
        for _ in range(200):
            rep = scrub.new_scrub_report()
            scrub.scrub_userinfo_obj({"health": {"src:https://h.example/": {"last_attempt": i},
                                                 f"src:https://u{i}:{PW}@h.example/": {"last_attempt": -1}}},
                                     report=rep)
            if rep["stats"]["key_collisions"] != 1 or len(rep["conflicts"]) != 1:
                errors.append(rep)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_decision_log_does_not_pollute_global_report(bot, scrub):
    scrub.reset_scrub_report()
    rec = {"https://h.example/": 1, f"https://u:{PW}@h.example/": 2}
    bot.scrub_userinfo_obj(rec, report=bot.new_scrub_report())
    assert scrub.SCRUB_STATS["key_collisions"] == 0

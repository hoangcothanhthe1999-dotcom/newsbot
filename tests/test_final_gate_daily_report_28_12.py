"""Regression tests: final_gate must not drop a newer-day official daily report as duplicate_event
when matched against an older day's report with the same truncated prefix (28/12/2026 audit)."""
import importlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VN = timezone(timedelta(hours=7))

PREFIX = (
    "English Below ក្រសួងមហាផ្ទៃ នៃរាជរដ្ឋាភិបាលកម្ពុជា "
    "ចេញសេចក្ដីប្រកាសព័ត៌មានស្ដីពីការបន្តកាន់កាប់ដែនដីកម្ពុជាដោយខុសច្បាប់ "
    "ការរារាំងជនភៀសសឹកមិនឱ្យវិលចូលលំនៅឋាន និងវិនាសកម្មសង្គម ប្រព្រឹត្តដោយយោធាថៃ"
)


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GATE_EXTRA_REFS", raising=False)
    monkeypatch.delenv("GATE_SECOND_LOOK", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "ai_track", lambda _p, fn, *a, **k: fn(*a, **k))
    yield mod
    sys.path.remove(ROOT)


def _setup_state(bot, old_id, old_ts, old_desc, *, cid="100"):
    bot.STATE["items"] = {
        old_id: {
            "id": old_id,
            "title": f"{PREFIX} គិតត្រឹមថ្ងៃទី២៣ ខែធ្នូ ឆ្នាំ២០២៦",
            "title_vi": "Bộ Nội vụ ra thông cáo báo chí về việc chiếm đóng lãnh thổ",
            "desc": old_desc,
            "summary": "",
            "source": "Bộ Nội vụ Campuchia",
            "official": True,
            "to": {cid: old_ts},
        }
    }
    bot.STATE["final_gate_seen"] = {}


def _moi_item(item_id, desc, ts, *, official=True, src="Bộ Nội vụ Campuchia"):
    return {
        "id": item_id,
        "title": f"{PREFIX} គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦",
        "title_vi": "Bộ Nội vụ ra thông cáo báo chí ngày 28/12 về việc chiếm đóng lãnh thổ",
        "desc": desc,
        "source": src,
        "link": f"https://t.me/moi_news/{item_id}",
        "official": official,
        "ts": ts,
    }


def test_newer_daily_official_report_kept_when_gate_marks_duplicate(bot, monkeypatch):
    dec23 = datetime(2026, 12, 23, 16, 32, tzinfo=VN).timestamp()
    dec28 = datetime(2026, 12, 28, 20, 16, tzinfo=VN).timestamp()
    _setup_state(bot, "old19248", dec23, "as of 23 December 2026")
    it = _moi_item("new19323", "គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦ The Ministry of Interior as of 28 December 2026", dec28)
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: json.dumps([
        {"i": 1, "rel": "yes", "ev": "same", "of": "C1", "why": "Thông cáo giống nhau"}
    ]))
    verdicts = bot._final_gate_verdicts("100", [(it, {"t"})], dec28 + 180)
    assert verdicts["new19323"][0] == "keep"


def test_newer_daily_official_report_kept_when_second_look_marks_same(bot, monkeypatch):
    dec23 = datetime(2026, 12, 23, 16, 32, tzinfo=VN).timestamp()
    dec28 = datetime(2026, 12, 28, 20, 16, tzinfo=VN).timestamp()
    _setup_state(bot, "old19248", dec23, "as of 23 December 2026")
    it = _moi_item("new19323", "គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦", dec28)
    monkeypatch.setenv("GATE_SECOND_LOOK", "1")
    calls = {"n": 0}

    def fake_gate(_p):
        calls["n"] += 1
        if calls["n"] == 1:
            return json.dumps([{"i": 1, "rel": "yes", "ev": "new", "why": "Ngày mới"}])
        return json.dumps([{"i": 1, "trung": "có", "gan": "C1"}])

    monkeypatch.setattr(bot, "_gate_ai", fake_gate)
    verdicts = bot._final_gate_verdicts("100", [(it, {"t"})], dec28 + 180)
    assert verdicts["new19323"][0] == "keep"


def test_newer_daily_official_report_kept_on_update_without_new_fact(bot, monkeypatch):
    dec23 = datetime(2026, 12, 23, 16, 32, tzinfo=VN).timestamp()
    dec28 = datetime(2026, 12, 28, 20, 16, tzinfo=VN).timestamp()
    _setup_state(bot, "old19248", dec23, "as of 23 December 2026")
    it = _moi_item("new19323", "គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦", dec28)
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: json.dumps([
        {"i": 1, "rel": "yes", "ev": "update", "of": "C1", "kind": "khác", "fact": "", "why": "Không rõ chi tiết mới"}
    ]))
    verdicts = bot._final_gate_verdicts("100", [(it, {"t"})], dec28 + 180)
    assert verdicts["new19323"][0] == "keep"


def test_same_day_duplicate_and_unofficial_still_dropped(bot, monkeypatch):
    dec28_am = datetime(2026, 12, 28, 15, 0, tzinfo=VN).timestamp()
    dec28_pm = datetime(2026, 12, 28, 20, 16, tzinfo=VN).timestamp()
    _setup_state(bot, "sent28", dec28_am, "as of 28 December 2026")
    bot.STATE["items"]["sent28"]["title"] = f"{PREFIX} គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦"
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: json.dumps([
        {"i": 1, "rel": "yes", "ev": "same", "of": "C1", "why": "Cùng ngày 28/12"}
    ]))
    same_day = _moi_item("dup28", "គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦", dec28_pm)
    assert bot._final_gate_verdicts("100", [(same_day, {"t"})], dec28_pm + 60)["dup28"] == ("drop", "duplicate_event")

    dec23 = datetime(2026, 12, 23, 16, 32, tzinfo=VN).timestamp()
    _setup_state(bot, "old19248", dec23, "as of 23 December 2026")
    unoff = _moi_item("unoff28", "as of 28 December 2026", dec28_pm, official=False, src="Example Blog")
    assert bot._final_gate_verdicts("100", [(unoff, {"t"})], dec28_pm + 60)["unoff28"] == ("drop", "duplicate_event")


def _verdict_same_of(bot, monkeypatch, it, ref, now):
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: json.dumps([
        {"i": 1, "rel": "yes", "ev": "same", "of": ref, "why": "Thông cáo giống nhau"}
    ]))
    bot.STATE["final_gate_seen"] = {}
    return bot._final_gate_verdicts("100", [(it, {"t"})], now)[it["id"]]


def test_todays_report_already_sent_is_dropped_even_if_ai_points_to_older_copy(bot, monkeypatch):
    """Bộ trưởng đăng 15:52 (đã gửi), Bộ đăng lại 20:16: AI chỉ vào bản 23/12 thì vẫn là trùng."""
    dec23 = datetime(2026, 12, 23, 16, 32, tzinfo=VN).timestamp()
    am = datetime(2026, 12, 28, 15, 52, tzinfo=VN).timestamp()
    pm = datetime(2026, 12, 28, 20, 16, tzinfo=VN).timestamp()
    _setup_state(bot, "old19248", dec23, "as of 23 December 2026")
    sent_today = _moi_item("sar41942", "គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦", am)
    sent_today["to"] = {"100": am + 60}
    bot.STATE["items"]["sar41942"] = sent_today
    it = _moi_item("new19323", "គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦", pm)
    for ref in ("C1", "C2"):
        assert _verdict_same_of(bot, monkeypatch, it, ref, pm + 60) == ("drop", "duplicate_event")


def test_other_ministry_report_of_same_day_does_not_block_rescue(bot, monkeypatch):
    dec23 = datetime(2026, 12, 23, 16, 32, tzinfo=VN).timestamp()
    pm = datetime(2026, 12, 28, 20, 16, tzinfo=VN).timestamp()
    _setup_state(bot, "old19248", dec23, "as of 23 December 2026")
    bot.STATE["items"]["mef1"] = {
        "id": "mef1", "title": "Customs revenue collection as of 28 December 2026", "title_vi": "Thu hải quan",
        "desc": "Customs revenue reached a record as of 28 December 2026", "to": {"100": pm - 3600}, "ts": pm - 3600}
    it = _moi_item("new19323", "គិតត្រឹមថ្ងៃទី២៨ ខែធ្នូ ឆ្នាំ២០២៦", pm)
    old_ref = {"C1", "C2"}
    assert ("keep", "newer_daily_official_report") in {
        _verdict_same_of(bot, monkeypatch, it, ref, pm + 60) for ref in old_ref}

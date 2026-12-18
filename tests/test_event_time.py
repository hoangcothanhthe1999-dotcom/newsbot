"""Test offline cho dòng 📅 thời điểm sự kiện (event_time.py)."""
import os
from datetime import date

import event_time as et

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUB = date(2026, 12, 4)       # Thứ Sáu
TODAY = date(2026, 12, 4)
HAY = "Cambodian PM visits Vietnam. The visit took place on Monday and ended Tuesday, officials said."


def ok(d, hay=HAY, pub=PUB):
    return et.parse_entry(d, pub, hay)


def test_valid_past_single_day_with_lag():
    ev, why = ok({"d": "2026-11-30", "p": "day", "c": "hi", "q": "took place on Monday"})
    assert why == "ok" and ev["start"] == date(2026, 11, 30)
    line = et.format_line(ev, PUB, TODAY)
    assert line == "📅 Diễn ra: Thứ Hai 30/11 (đã qua, báo đăng trễ ~4 ngày)"


def test_weekday_mismatch_rejected():
    ev, why = ok({"d": "2026-12-01", "p": "day", "c": "hi", "q": "took place on Monday"})   # 01/12 là Thứ Ba
    assert ev is None and why == "weekday_mismatch"


def test_evidence_must_appear_in_text():
    ev, why = ok({"d": "2026-11-30", "c": "hi", "q": "on Monday morning in Hanoi"})
    assert ev is None and why == "evidence_not_in_text"


def test_missing_or_low_confidence_gives_no_event():
    assert ok({"d": None})[0] is None
    assert ok({"d": "2026-11-30", "c": "lo", "q": "on Monday"})[1] == "low_conf"
    assert ok({"d": "2026-11-30", "c": "hi", "q": ""})[1] == "no_evidence"
    assert ok("không phải dict")[0] is None
    assert ok({"d": "2026-13-45", "c": "hi", "q": "on Monday"})[1] == "bad_date"


def test_window_rejects_absurd_dates():
    assert ok({"d": "2025-01-01", "c": "hi", "q": "on Monday"})[1] == "out_of_window"
    assert ok({"d": "2027-12-01", "c": "hi", "q": "on Monday"})[1] == "out_of_window"


def test_upcoming_and_range_and_today():
    hay = "Hun Manet will visit Hanoi from 11 to 13 December and a talk today."
    ev, _ = et.parse_entry({"d": "2026-12-11", "d2": "2026-12-13", "p": "day", "c": "hi", "q": "from 11 to 13 December"}, PUB, hay)
    assert et.format_line(ev, PUB, TODAY) == "📅 Dự kiến: 11/12–13/12 (sắp tới, còn 7 ngày)"
    ev, _ = et.parse_entry({"d": "2026-12-04", "c": "hi", "q": "a talk today"}, PUB, hay)
    assert et.format_line(ev, PUB, TODAY) == "📅 Diễn ra: hôm nay (Thứ Sáu 04/12)"
    ev, _ = et.parse_entry({"d": "2026-12-03", "d2": "2026-12-06", "c": "hi", "q": "from 11 to 13 December"}, PUB, hay)
    assert et.format_line(ev, PUB, TODAY).startswith("📅 Đang diễn ra: 03/12–06/12")


def test_month_precision_and_other_year():
    ev, why = et.parse_entry({"d": "2026-11", "p": "month", "c": "hi", "q": "in November"}, PUB, "Trade rose in November")
    assert why == "ok" and et.format_line(ev, PUB, TODAY) == "📅 Diễn ra: tháng 11/2026 (đã qua)"
    ev, _ = et.parse_entry({"d": "2027-01-05", "c": "hi", "q": "on January 5"}, PUB, "Signing on January 5")
    assert et.format_line(ev, PUB, TODAY).endswith("05/01/2027 (sắp tới, còn 32 ngày)")


def test_vietnamese_weekday_cross_check_and_khmer_quote():
    hay = "Thủ tướng thăm Hà Nội hôm thứ Hai vừa qua. ព្រឹកនេះ"
    assert et.parse_entry({"d": "2026-11-30", "c": "hi", "q": "hôm thứ Hai"}, PUB, hay)[1] == "ok"
    assert et.parse_entry({"d": "2026-12-02", "c": "hi", "q": "hôm thứ Hai"}, PUB, hay)[1] == "weekday_mismatch"
    assert et.parse_entry({"d": "2026-12-04", "c": "hi", "q": "ព្រឹកនេះ"}, PUB, hay)[1] == "ok"


def test_prompt_contains_anchor_and_rules():
    p = et.build_prompt([(1, "Khmer Times", "Title", "Body text", PUB)])
    assert "2026-12-04 (Thứ Sáu)" in p and "không đoán" in p.lower() and "null" in p

"""Loại tin có sự kiện cũ hơn hôm qua (Boss 18/12/2026): đọc ngày trong tiêu đề và ngày sự việc AI đọc ra."""
from datetime import date, datetime

import pytest

import event_age as ea

TODAY = date(2026, 12, 18)


@pytest.mark.parametrize("title, expected", [
    # Anh
    ("Hun Manet meets Thai PM on 16 December 2026", date(2026, 12, 16)),
    ("Border talks held Dec. 16, 2026 in Bangkok", date(2026, 12, 16)),
    ("Border talks held on December 17", date(2026, 12, 17)),
    ("Ministers to meet on 22nd Dec", date(2026, 12, 22)),
    # Việt
    ("Ngày 16/12, Campuchia và Thái Lan họp biên giới", date(2026, 12, 16)),
    ("Hội nghị ngày 17 tháng 12 năm 2026 tại Phnom Penh", date(2026, 12, 17)),
    ("Họp ngày 16-12-2026", date(2026, 12, 16)),
    # Khmer (số Khmer)
    ("កិច្ចប្រជុំថ្ងៃទី១៦ ខែធ្នូ ឆ្នាំ២០២៦", date(2026, 12, 16)),
    ("ថ្ងៃព្រហស្បតិ៍ ទី១៧ ខែធ្នូ", date(2026, 12, 17)),
    # Thái (năm Phật lịch, số Thái)
    ("ประชุมวันที่ 16 ธันวาคม 2569", date(2026, 12, 16)),
    ("ประชุม ๑๖ ธ.ค. ๒๕๖๙", date(2026, 12, 16)),
    # Trung
    ("柬泰2026年12月16日举行会谈", date(2026, 12, 16)),
    ("柬埔寨12月17日宣布", date(2026, 12, 17)),
    # ISO
    ("Report 2026-12-16", date(2026, 12, 16)),
])
def test_title_formats(title, expected):
    assert ea.title_event_date(title, TODAY) == expected


@pytest.mark.parametrize("title", [
    "Cambodia, Thailand agree to reopen border",              # không có ngày
    "Score 16/12 in friendly match",                         # số trơ trọi, không năm, không chữ 'ngày'
    "Meeting on 05/06/2026",                                 # mơ hồ ngày/tháng kiểu Anh – Mỹ
    "Cambodia marks 47th anniversary of 7 January 1979",     # kỷ niệm
    "Lễ kỷ niệm ngày 16/12",                                 # kỷ niệm
    "Remembering the 17 April 1975 evacuation",              # mốc lịch sử ngoài cửa sổ
])
def test_title_without_usable_date(title):
    assert ea.title_event_date(title, TODAY) is None


def test_latest_date_in_title_wins():
    # khoảng ngày hoặc tin mới nhắc vụ cũ: lấy ngày muộn nhất nên không loại nhầm
    assert ea.title_event_date("Talks on Dec 22 after Dec 10 clash", TODAY) == date(2026, 12, 22)
    assert ea.title_event_date("Hội chợ từ ngày 10/12 đến ngày 20/12", TODAY) == date(2026, 12, 20)


def test_missing_year_picks_nearest_year():
    assert ea.title_event_date("Talks on 30 December", date(2027, 1, 2)) == date(2026, 12, 30)
    assert ea.title_event_date("Talks on 2 January", date(2026, 12, 30)) == date(2027, 1, 2)


def test_is_old_rule():
    assert ea.is_old(date(2026, 12, 16), TODAY)
    assert not ea.is_old(date(2026, 12, 17), TODAY)       # hôm qua: giữ
    assert not ea.is_old(date(2026, 12, 18), TODAY)
    assert not ea.is_old(date(2026, 12, 22), TODAY)       # sắp diễn ra: giữ
    assert not ea.is_old(None, TODAY)                     # không rõ ngày: giữ


def test_ai_event_date_needs_confidence_and_evidence():
    text = "Tòa án xử vụ án xảy ra ngày 10/12. Phiên xử diễn ra hôm qua tại Phnom Penh."
    pub = date(2026, 12, 18)
    good = {"event_date": "2026-12-17", "event_quote": "hôm qua", "event_conf": "hi"}
    assert ea.ai_event_date(good, pub, text) == date(2026, 12, 17)
    assert ea.ai_event_date({**good, "event_conf": "lo"}, pub, text) is None
    assert ea.ai_event_date({**good, "event_quote": "tuần trước"}, pub, text) is None   # câu không có trong bài
    assert ea.ai_event_date({**good, "event_date": None}, pub, text) is None
    assert ea.ai_event_date({**good, "event_date": "2026-13-40"}, pub, text) is None
    assert ea.ai_event_date("x", pub, text) is None


def test_stored_date():
    assert ea.stored_date("2026-12-16") == date(2026, 12, 16)
    assert ea.stored_date("") is None
    assert ea.stored_date("hỏng") is None


def _now(y, m, d, h):
    import bot
    return datetime(y, m, d, h, 0, tzinfo=bot.VN_TZ).timestamp()


def test_bot_title_rule_and_pre_send(monkeypatch):
    import bot
    now = _now(2026, 12, 18, 9)
    old = {"id": "a1", "title": "Ngày 16/12, hai nước họp biên giới", "ts": now - 3600}
    yesterday = {"id": "a2", "title": "Ngày 17/12, hai nước họp biên giới", "ts": now - 3600}
    assert bot.title_event_too_old(old, now)
    assert not bot.title_event_too_old(yesterday, now)
    # chốt trước khi phát: ưu tiên ngày AI đã soát
    monkeypatch.setitem(bot._summary_cache, "a3", {"summary": "x", "event_date": "2026-12-15"})
    monkeypatch.setitem(bot._summary_cache, "a4", {"summary": "x", "event_date": "2026-12-17"})
    assert bot._event_date_is_old({"id": "a3", "title": "Border talks"}, now)
    assert not bot._event_date_is_old({"id": "a4", "title": "Ngày 16/12 họp"}, now)   # AI đọc cả bài: ngày 17
    assert not bot._event_date_is_old({"id": "a5", "title": "Border talks"}, now)     # không rõ ngày: giữ


def test_morning_queue_uses_send_day():
    import bot
    # tin quét chiều 17/12 về sự kiện 16/12: lúc quét vẫn là "hôm qua" nên giữ trong hàng đợi,
    # nhưng phát lúc 06:00 ngày 18/12 thì 16/12 đã cũ hơn hôm qua nên loại.
    item = {"id": "q1", "title": "Border talks on 16 December 2026"}
    assert not bot._event_date_is_old(item, _now(2026, 12, 17, 18))
    assert bot._event_date_is_old(item, _now(2026, 12, 18, 6))
    # sự kiện chiều 17/12 phát sáng 18/12: giữ
    assert not bot._event_date_is_old({"id": "q2", "title": "Border talks on 17 December 2026"}, _now(2026, 12, 18, 6))

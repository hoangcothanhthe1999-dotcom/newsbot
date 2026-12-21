"""Kiểm toán gọn 21/12 (Boss duyệt sửa lỗi 1 và 2).
Lỗi 1: "ngày d/m" không ghi năm, cuối tháng 12 thì "ngày 1/1" bị coi là tháng 1 năm nay => tin sắp tới bị bỏ như tin cũ.
Lỗi 2: tin Thái biến động chính phủ lớn bị bỏ chỉ vì lý do tác động AI nêu có chữ "có thể"."""
from datetime import date, datetime

import pytest

import bot
import filter_rules as fr

DEC21 = datetime(2026, 12, 21, 12, 0, tzinfo=bot.VN_TZ).timestamp()
JAN5 = datetime(2027, 1, 5, 12, 0, tzinfo=bot.VN_TZ).timestamp()


def _undated(summary):
    return {"id": "u-" + summary[:20], "summary": summary, "time_basis": "discovered"}


@pytest.mark.parametrize("summary", [
    "Luật mới có hiệu lực từ ngày 1/1, Bộ Tài chính cho biết.",
    "Hai bên sẽ họp vòng tiếp theo vào ngày 5/1 tại Phnom Penh.",
    "Ngày 19/12, hai bên ký thỏa thuận.",
])
def test_late_december_upcoming_or_recent_day_month_is_not_old(summary):
    assert not bot._undated_content_is_old(_undated(summary), DEC21)


def test_old_day_month_still_old():
    assert bot._undated_content_is_old(_undated("Ngày 2/12, hai bên ký thỏa thuận."), DEC21)


def test_early_january_reads_late_december_as_last_year():
    assert not bot._undated_content_is_old(_undated("Ngày 30/12, hai bên ký thỏa thuận."), JAN5)
    assert bot._undated_content_is_old(_undated("Ngày 20/12, hai bên ký thỏa thuận."), JAN5)


def test_nearest_year_date():
    today = date(2026, 12, 21)
    assert bot._nearest_year_date(1, 1, today).year == 2027
    assert bot._nearest_year_date(19, 12, today).year == 2026
    assert bot._nearest_year_date(1, 3, date(2026, 1, 1)).year == 2026
    assert bot._nearest_year_date(1, 6, date(2026, 1, 1)).year == 2025


SPECULATIVE = "Thủ tướng Thái từ chức, chính phủ mới có thể đổi lập trường đàm phán biên giới với Campuchia"


def test_gov_upheaval_keeps_speculative_but_concrete_reason():
    assert not fr.thai_cambodia_link_ok(SPECULATIVE)
    assert fr.thai_cambodia_link_ok(SPECULATIVE, gov_upheaval=True)


def test_gov_upheaval_still_needs_cambodia_and_mechanism():
    assert not fr.thai_cambodia_link_ok("Chính phủ mới có thể làm tình hình khu vực ổn định hơn nói chung", gov_upheaval=True)
    assert not fr.thai_cambodia_link_ok("Ngắn quá", gov_upheaval=True)


@pytest.mark.parametrize("title,expected", [
    ("Thai PM resigns after court ruling", True),
    ("ฝ่ายค้านยื่นญัตติอภิปรายไม่ไว้วางใจนายกฯ", True),
    ("Cabinet reshuffle: three new ministers sworn in", True),
    ("Thailand raises tariff on steel imports", False),
    ("Anutin says government is stable", False),
])
def test_is_thai_gov_upheaval(title, expected):
    assert fr.is_thai_gov_upheaval({"title": title}) is expected


def test_trade_markers_still_reach_ai():
    it = {"title": "Thailand raises tariff on steel imports", "domain": "bangkokpost.com", "source": "Bangkok Post"}
    assert not fr.is_thai_domestic_only_news(it)

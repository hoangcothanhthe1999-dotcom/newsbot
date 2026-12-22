"""21/12 kiểm toán T3, T8, T9, T10, T11 và các lỗi khớp chuỗi con."""
from datetime import date

import bot
import event_age
import filter_rules as f
import strategic_intelligence as si


def test_fallback_khong_khop_chuoi_con():
    assert not bot.fallback_strict_ok({"title": "Thailand rice prices skyrocket as export orders surge"})


def test_tu_khoa_nhan_so_nhieu():
    assert f._marker_matches("us hikes tariffs on thai rice", "tariff")
    assert f._marker_matches("king dissolves parliament", "dissolve")
    assert not f._marker_matches("the coupon campaign", "coup")


def test_tu_rac_theo_ranh_gioi_tu():
    for title in ("bank weathers the storm", "marathon talks on tariffs", "concerted effort on trade"):
        assert not f.has_junk_title(title), title
    for title in ("city marathon this sunday", "weather forecast", "vaccination drive", "students win prize"):
        assert f.has_junk_title(title), title


def test_lap_truong_khop_nguyen_tu():
    assert si.detect_stance("Minister disagrees with the plan") != "commits"


def test_may_march_la_dong_tu():
    ref = date(2026, 12, 21)
    assert event_age.title_dates("3 may be missing after boat sinks", ref) == []
    assert event_age.title_dates("Troops march 3 km", ref) == []
    assert event_age.title_dates("Talks set for 3 May 2027", ref) == [date(2027, 5, 3)]


def test_thang_ba_nam_viet_thuong_van_la_ngay():
    # Tiêu đề viết thường hoàn toàn: "3 march 2026" vẫn là ngày; động từ chỉ khi theo sau là be/have/km/days...
    ref = date(2026, 12, 22)
    assert event_age.title_dates("talks held on 3 march 2026", ref) == [date(2026, 3, 3)]
    assert event_age.title_dates("attack on 3 may 2026", ref) == [date(2026, 5, 3)]
    assert event_age.title_dates("troops march 3 km", ref) == []
    assert event_age.title_dates("3 may be missing", ref) == []

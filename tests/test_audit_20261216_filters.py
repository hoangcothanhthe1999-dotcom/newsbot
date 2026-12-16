"""Hồi quy cho các lỗi kiểm toán 16/12/2026: filter_rules, ai_pipeline, item_time, event_time, economic_intelligence."""
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

import ai_pipeline
import economic_intelligence as ei
import event_time as et
import filter_rules as fr
import item_time


def _it(title, desc="", source="", domain="", link=""):
    return {"title": title, "desc": desc, "source": source, "domain": domain, "link": link}


# 1. is_protected_timely_report: "stat" không còn khớp chuỗi con
@pytest.mark.parametrize("item", [
    _it("Cambodia, Thailand issue joint statement on border talks"),
    _it("Cambodian man injured near Phnom Penh railway station"),
    _it("Cambodia hosts trade fair", source="United States embassy"),
    _it("Cambodian real estate prices climb"),
    _it("Cambodia: new lawsuit filed against developer"),
])
def test_protected_timely_report_ignores_stat_substrings(item):
    assert fr.is_protected_timely_report(item) is False


@pytest.mark.parametrize("title", [
    "Cambodia releases monthly statistics on exports",
    "Cambodia publishes statistical yearbook",
    "Cambodia adopts new law on cybersecurity",
    "Cambodia issues prakas on rice exports",
])
def test_protected_timely_report_keeps_real_reports(title):
    assert fr.is_protected_timely_report(_it(title)) is True


# 2. Quy mô lớn có dấu phân cách hàng nghìn / danh từ người nước ngoài
@pytest.mark.parametrize("title", [
    "300 Chinese nationals arrested in raid on online scam compound in Cambodia",
    "Cambodian police detain 1,200 foreigners in raid on scam compound",
    "Cambodia arrest 2,000 people in raid on scam compound",
    "Police raid scam compound, detain 1.200 foreign nationals",
])
def test_large_scam_raids_are_not_routine(title):
    assert fr.is_routine_scam_enforcement(_it(title)) is False


def test_small_scam_arrest_stays_routine():
    assert fr.is_routine_scam_enforcement(_it("Police arrest 5 suspects in online scam raid")) is True


def test_large_trafficking_rescue_is_not_routine():
    item = _it("Police rescue 1,000 human trafficking victims")
    assert fr.is_routine_trafficking_rescue(item) is False
    assert fr.LARGE_RESCUE_RE.search(fr._cambo_text(item))
    assert fr.is_routine_trafficking_rescue(_it("Police rescue 3 human trafficking victims")) is True


# 3. Quy tắc "vụ án nước ngoài" không loại tin biên giới Thái – Campuchia
def test_thai_border_landmine_not_foreign_incident_noise():
    item = _it(
        "Thai soldier killed in landmine blast near Sisaket border",
        "Officials from Japan and the United States condemned the use of mines.",
    )
    assert fr.is_clear_non_news_noise(item) is False
    villager = _it(
        "Thai villager killed in landmine blast in Sisaket",
        "Japan has funded demining programmes in the area.",
    )
    assert fr.is_clear_non_news_noise(villager) is False


def test_foreign_crime_still_noise():
    assert fr.is_clear_non_news_noise(_it("Man shot dead in Osaka robbery", "Police in Japan said.")) is True


# 4. Mốc hành chính thường kỳ theo ranh giới từ
def test_fallback_routine_admin_word_boundaries():
    assert fr.has_fallback_routine_admin_word("cambodia agriculture exports rise") is False
    assert fr.has_fallback_routine_admin_word("new transports link opens") is False
    assert fr.has_fallback_routine_admin_word("cambodia hosts culture festival") is True
    assert fr.has_fallback_routine_admin_word("students join workshops") is True
    assert fr.has_fallback_routine_admin_word("ទេសចរណ៍ កម្ពុជា") is True


# 5. Số tiền Khmer/Thái/Trung
@pytest.mark.parametrize("text", [
    "កម្ចី ១០០ លានដុល្លារ",
    "เงินกู้ 10 ล้านบาท",
    "贷款5亿美元",
    "$50 million loan",
])
def test_finance_amount_non_latin_units(text):
    assert fr.FALLBACK_FINANCE_AMOUNT_RE.search(text)


# 6. Mốc thực chất ngắn trong tin xã giao
def test_courtesy_said_is_not_aid():
    item = _it(
        "Hun Manet sends congratulatory message to Lao PM on National Day",
        "The message said Cambodia wishes Laos peace and prosperity.",
    )
    assert fr.is_pure_courtesy_title(item) is True
    aid_item = _it("Hun Manet sends congratulatory message to Lao PM", "He pledged aid for flood victims.")
    assert fr.is_pure_courtesy_title(aid_item) is False
    assert fr._has_courtesy_substantive("taxi driver on the lawn") is False
    assert fr._has_courtesy_substantive("new tax laws") is True


# 7. ai_json
def test_ai_json_single_object_and_trailing_text():
    assert ai_pipeline.ai_json('{"i":1,"dup":true}') == [{"i": 1, "dup": True}]
    assert ai_pipeline.ai_json('[{"i":1,"ok":true}]\nGhi chú: xem [1] và [2]') == [{"i": 1, "ok": True}]
    assert ai_pipeline.ai_json('Kết quả: {"items": [{"i": 2}]} (xong) [hết]') == [{"i": 2}]
    assert ai_pipeline.ai_json('{"en": ["a"]}', key="en") == ["a"]
    assert ai_pipeline.ai_json("không có json") is None


# 8. Kiểm tra bản dịch tiếng Việt
def test_short_vietnamese_translations_accepted():
    assert ai_pipeline._valid_vietnamese_translation("Hun Manet gặp Anutin", "Hun Manet meets Anutin")
    assert ai_pipeline._valid_vietnamese_translation(
        "Campuchia – Thái Lan: ngừng bắn", "Cambodia–Thailand: ceasefire"
    )


def test_untranslated_english_rejected():
    assert not ai_pipeline._valid_vietnamese_translation(
        "Prak Sokhonn and Cho Tae-yul discuss trade", "Prak Sokhonn, Cho Tae-yul talk trade"
    )
    assert not ai_pipeline._valid_vietnamese_translation(
        "Hun Manet visits Việt Nam", "Hun Manet visits Vietnam"
    )
    assert not ai_pipeline._valid_vietnamese_translation(
        "Campuchia – Thái Lan: ngừng bắn", "Campuchia – Thái Lan: ngừng bắn"
    )


# 9. item_time: AM/PM
def test_parse_raw_datetime_applies_am_pm():
    pm = item_time.parse_raw_datetime("December 16, 2026 3:05 pm")
    assert pm == datetime(2026, 12, 16, 15, 5, tzinfo=UTC).timestamp()
    am = item_time.parse_raw_datetime("Dec 16, 2026 12:30 am")
    assert am == datetime(2026, 12, 16, 0, 30, tzinfo=UTC).timestamp()
    tz = item_time.parse_raw_datetime("December 16, 2026 3:05 PM +0700")
    assert tz == datetime(2026, 12, 16, 15, 5, tzinfo=timezone(timedelta(hours=7))).timestamp()


def test_am_pm_without_timezone_follows_utc_convention():
    src = item_time.classify("December 16, 2026 3:05 pm")
    assert src["kind"] == "exact" and "tz_assumed_utc" in src["flags"]
    assert src["ts"] == datetime(2026, 12, 16, 15, 5, tzinfo=UTC).timestamp()


# 10. event_time: báo đăng trước ngày diễn ra
def test_event_published_before_event_day():
    ev = {"start": date(2026, 12, 10), "end": date(2026, 12, 10), "prec": "day"}
    line = et.format_line(ev, date(2026, 12, 7), date(2026, 12, 16))
    assert "báo đăng trước ~3 ngày" in line and "cùng ngày" not in line
    same = et.format_line(ev, date(2026, 12, 10), date(2026, 12, 16))
    assert "báo đăng cùng ngày" in same


# 11–12. economic_intelligence
def test_parse_decimal_thousands_comma():
    assert ei._parse_decimal("1,200") == 1200.0
    assert ei._parse_decimal("12,345,678") == 12345678.0
    assert ei._parse_decimal("2,5") == 2.5
    assert ei._parse_decimal("2,75") == 2.75
    assert ei._extract_metrics("Cambodia secures $1,200 million loan")["amount_usd_m"] == 1200.0


@pytest.mark.parametrize("verb", ["reach", "reaches", "reached"])
def test_trade_metrics_reach_forms(verb):
    m = ei._extract_metrics(f"Exports {verb} 12.5 billion USD; imports {verb} 10 billion USD; total trade {verb} 22.5 billion USD")
    assert m["exports_bn"] == 12.5 and m["imports_bn"] == 10.0 and m["total_trade_bn"] == 22.5


def test_bot_dung_helper_ranh_gioi_tu_cho_tu_khoa_hanh_chinh():
    """bot.py phải dùng has_fallback_routine_admin_word, không so khớp chuỗi con (agriculture ≠ culture)."""
    import pathlib

    src = (pathlib.Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    assert "any(w in text for w in FALLBACK_ROUTINE_ADMIN_WORDS)" not in src
    assert src.count("has_fallback_routine_admin_word(text)") >= 2

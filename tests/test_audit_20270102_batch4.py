"""Regression tests for Audit 2027-01-02 Batch 4:
1. event_age.py: date ranges (January 1-3, 2027 / Dec 28-31, 2026 / 1月1日至3日), Khmer ZWSP, Thai 2-digit BE years (69->2026) without mangling '50 ล้านบาท'.
2. item_time.classify() AM/PM +0700 fix when feedparser provides parsed_ts + _fetch_feed() preserves raw_time when published_parsed is None.
3. event_reminder.confirmed_day() cross-year 2026->2027 multi-day range.
4. daily_digest.classify() retains Day 2+ of ongoing multi-day events.
5. filter_rules.py: Khmer monthly tax REVENUE (ចំណូលពន្ធប្រចាំខែ) not dropped & Thai Mekong (แม่น้ำโขง) NFKC matched.
6. final_gate.py: hectares (120ha vs 100ha) & single-digit numerical facts ('tăng 5%').
7. event_match.py: Khmer ZWSP stripped in norm() so shingles stay intact.
"""
from __future__ import annotations

import calendar
import datetime
import importlib
import sys
from pathlib import Path

import feedparser
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_event_age_ranges_khmer_zwsp_and_thai_2digit_be():
    import event_age

    # 1. Ongoing multi-day ranges must include end date so event isn't dropped as old
    assert datetime.date(2027, 1, 3) in event_age.title_dates(
        "ASEAN Summit January 1-3, 2027 in Phnom Penh", datetime.date(2027, 1, 3)
    )
    assert datetime.date(2026, 12, 31) in event_age.title_dates(
        "JBC border talks December 28-31, 2026", datetime.date(2027, 1, 1)
    )
    assert datetime.date(2027, 1, 3) in event_age.title_dates(
        "柬泰会议1月1日至3日举行", datetime.date(2027, 1, 3)
    )

    # 2. Khmer ZWSP between day/month/year must still parse
    assert event_age.title_dates("ថ្ងៃទី១៦\u200bខែធ្នូ\u200bឆ្នាំ២០២៦", datetime.date(2027, 1, 2)) == [
        datetime.date(2026, 12, 16)
    ]

    # 3. Thai 2-digit BE year '69' = 2569 BE = 2026 CE (NOT 2027!)
    assert event_age.title_dates("เหตุปะทะชายแดน 3 ม.ค. 69", datetime.date(2027, 1, 2)) == [
        datetime.date(2026, 1, 3)
    ]
    # But amounts like '50 ล้านบาท' after a Thai date must NOT be converted to a year!
    assert "2007" not in event_age.thai_years_to_gregorian("เมื่อ 2 ม.ค. 50 ล้านบาท")


def test_item_time_ampm_with_feedparser_parsed_ts_and_raw_fallback(bot, monkeypatch):
    import item_time

    fp = feedparser.parse(
        "<rss><channel><item><title>T</title>"
        "<pubDate>Sat, 02 Jan 2027 03:05:00 PM +0700</pubDate>"
        "</item></channel></rss>"
    )
    entry = fp.entries[0]
    pts = calendar.timegm(entry.published_parsed)
    c_with = item_time.classify(entry.published, pts)
    c_without = item_time.classify(entry.published, None)
    assert c_with["ts"] == c_without["ts"]

    # Feed entry with unparseable published_parsed (None) must STILL pass raw published string to stamp_feed_time
    xml_old = (
        b"<rss><channel><item><title>Old Archive Story</title>"
        b"<link>https://example.org/old-story</link>"
        b"<pubDate>28 Dec 2023 14:30:00 +07</pubDate>"
        b"</item></channel></rss>"
    )
    from types import SimpleNamespace
    monkeypatch.setattr(
        bot,
        "robots_get",
        lambda u, **_k: SimpleNamespace(status_code=200, content=xml_old, headers={}, raise_for_status=lambda: None),
    )
    monkeypatch.setattr(bot, "domain_slot", lambda _u: __import__("contextlib").nullcontext())
    items = bot._fetch_feed("https://example.org/rss.xml")
    assert len(items) == 1
    assert items[0].get("published_raw") == "28 Dec 2023 14:30:00 +07"


def test_event_reminder_cross_year_range():
    import event_reminder

    assert event_reminder.confirmed_day(
        datetime.date(2027, 1, 2),
        "Hội nghị diễn ra từ ngày 30/12/2026 đến 02/01/2027 tại Phnom Penh",
        datetime.date(2026, 12, 29),
    ) == datetime.date(2026, 12, 30)
    assert event_reminder.confirmed_day(
        datetime.date(2027, 1, 2),
        "Hội nghị diễn ra từ ngày 30/12 đến 02/01 tại Phnom Penh",
        datetime.date(2026, 12, 29),
    ) == datetime.date(2026, 12, 30)


def test_filter_rules_khmer_tax_revenue_and_thai_mekong():
    import filter_rules

    tax_it = {
        "title": "ចំណូលពន្ធប្រចាំខែធ្នូ ឆ្នាំ២០២៦ របស់អគ្គនាយកដ្ឋានពន្ធដារ កើនឡើង ១២%",
        "desc": "",
        "link": "https://www.tax.gov.kh/article?key=1",
    }
    assert filter_rules.is_out_of_scope_cambo_content(tax_it) is False

    mekong_it = {
        "title": "ข่าวแม่น้ำโขง: โครงการเขื่อนใหม่",
        "desc": "รายงานสถานการณ์แม่น้ำโขง",
        "link": "https://example.com/international/123",
    }
    assert filter_rules.is_foreign_only_without_cambodia_anchor(mekong_it) is False


def test_final_gate_hectares_and_single_digit_numbers():
    import final_gate

    assert final_gate.fact_is_new(
        "tăng lên 120ha mìn",
        "số liệu",
        "Campuchia phá tăng lên 120ha mìn tại biên giới",
        "Campuchia phá 100ha mìn tại biên giới",
    ) is True
    assert final_gate.fact_is_new(
        "tăng 5%",
        "số liệu",
        "GDP tăng 5% năm 2027",
        "GDP ổn định",
    ) is True


def test_event_match_khmer_shingles_strips_zwsp():
    import event_match

    plain = "ស្ថានភាពព្រំដែនកម្ពុជាថៃមានភាពតានតឹង"
    zwsp = "ស្ថានភាព\u200bព្រំដែន\u200bកម្ពុជា\u200bថៃ\u200bមាន\u200bភាព\u200bតានតឹង"
    assert event_match.khmer_shingles(zwsp) == event_match.khmer_shingles(plain)

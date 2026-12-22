"""22/12 (PR 2/5 sửa gốc): bài cũ không được biến thành tin mới. Ca lấy từ tin thật đã gửi 19-22/12."""
from datetime import date, datetime

import pytest

import body_check
import bot
import event_age
import item_time

NOW = datetime(2026, 12, 22, 15, 39, tzinfo=bot.VN_TZ).timestamp()
TODAY = date(2026, 12, 22)
BING_RAW = "Mon, 21 Dec 2026 16:00:00 GMT"


def _item(**kw):
    it = {"id": "x1", "title": "‘กองทัพบก’ อพยพคนด่วนกว่า 6 หมื่นคน", "link": "https://www.dailynews.co.th/news/4952495/",
          "published_at": NOW - 17 * 3600, "ts": NOW - 17 * 3600, "time_basis": "source", "desc": "", "source": "dailynews"}
    return {**it, **kw}


# --- ngày sự kiện ---
def test_ai_date_older_than_90_days_is_kept_as_evidence():
    row = {"event_date": "2026-07-25", "event_quote": "25 ก.ค.", "event_conf": "hi"}
    assert event_age.ai_event_date(row, date(2026, 12, 21), "เมื่อวันที่ 25 ก.ค. กองทัพบก") == date(2026, 7, 25)


@pytest.mark.parametrize("row,text", [
    ({"event_date": "2026-07-25", "event_quote": "25 ก.ค.", "event_conf": "lo"}, "25 ก.ค."),
    ({"event_date": "2026-07-25", "event_quote": "bịa ra", "event_conf": "hi"}, "25 ก.ค."),
    ({"event_date": "1907-03-23", "event_quote": "23 March 1907", "event_conf": "hi"}, "treaty of 23 March 1907"),
])
def test_old_ai_date_still_needs_confidence_quote_and_recent_years(row, text):
    assert event_age.ai_event_date(row, date(2026, 12, 21), text) is None


@pytest.mark.parametrize("summary", [
    "Vào ngày 25/7, Quân đội Hoàng gia Thái Lan sơ tán khẩn cấp hơn 60.000 người.",
    "Vào ngày 19/05/2026, Bộ Môi trường và Bộ Y tế Campuchia đã ra thông cáo chung.",
])
def test_summary_that_states_an_old_date_is_not_unknown(summary):
    assert bot._event_date_is_old(_item(title="Bài", summary=summary), NOW)


@pytest.mark.parametrize("title,summary", [
    ("Bài", ""),                                                             # thật sự không rõ ngày: Boss chọn 1c, cho qua
    ("Bài", "Quân đội Campuchia bác bỏ cáo buộc về mìn mới."),
    ("Bài", "Vào ngày 21/12/2026, Thủ tướng tiếp Trợ lý Ngoại trưởng Mỹ."),
    ("Tòa tuyên án vụ đụng độ", "Vào ngày 8/12/2026, hai bên đụng độ; nay tòa tuyên án."),
])
def test_unknown_recent_or_followup_passes(title, summary):
    assert not bot._event_date_is_old(_item(title=title, summary=summary), NOW)


# --- giờ của chỉ mục Bing ---
def test_bing_day_only_placeholder_is_a_date():
    assert item_time.index_day_only(BING_RAW) == "2026-12-22"
    assert item_time.index_day_only("Mon, 21 Dec 2026 16:34:00 GMT") is None
    assert item_time.index_day_only("") is None


def _bing_items(monkeypatch, raw):
    xml = ('<rss version="2.0"><channel><title>Bing</title><item><title>Quân đội sơ tán người dân biên giới</title>'
           '<link>https://www.dailynews.co.th/news/4952495/</link>'
           f'<pubDate>{raw}</pubDate></item></channel></rss>').encode()

    class R:
        status_code, content, headers, url = 200, xml, {}, ""

        def raise_for_status(self):
            return None

    monkeypatch.setattr(bot, "robots_get", lambda *a, **k: R())
    monkeypatch.setattr(bot, "robots_allows", lambda *a, **k: True)
    monkeypatch.setattr(bot, "_read_capped", lambda *a, **k: None)
    url = f"https://www.bing.com/news/search?q={abs(hash(raw))}&format=rss"
    return bot.fetch_feed(url)


def test_fetch_feed_does_not_trust_bing_placeholder(monkeypatch):
    items = _bing_items(monkeypatch, BING_RAW)
    assert items and items[0]["published_at"] is None and "date_only" in items[0]["time_flags"]


def test_index_dated_item_uses_seven_day_content_check():
    it = _item(title="Bài", discovery="bing_news", summary="Hơn 60.000 người sơ tán. Vụ việc xảy ra ngày 5/12.")
    assert bot._undated_content_is_old(it, NOW)
    assert not bot._undated_content_is_old({**it, "discovery": None}, NOW)


# --- năm Phật lịch ---
@pytest.mark.parametrize("text,expected", [
    ("วันที่ 16 ธ.ค.68 เวลา 16.00 น.", "วันที่ 16 ธ.ค. 2025 เวลา 16.00 น."),
    ("16 ธันวาคม 2568", "16 ธันวาคม 2025"),
    ("16 ธ.ค. เวลา 10.00 น.", "16 ธ.ค. เวลา 10.00 น."),
    ("ทหาร 68 นาย", "ทหาร 68 นาย"),
])
def test_thai_years(text, expected):
    assert event_age.thai_years_to_gregorian(text) == expected


# --- thân bài của bài khác (Fresh News 18-19/12) ---
def test_body_of_another_article_is_rejected():
    title = "អ៊ុយក្រែនវាយប្រហារស្ពានគ្រីមេ មិនដល់មួយសប្តាហ៍មុនបទឈប់បាញ់បុណ្យចុងឆ្នាំ"
    other = "សម្តេចមហាបវរធិបតី ហ៊ុន ម៉ាណែត អញ្ជើញជាអធិបតីភាពក្នុងពិធីបើកមហោស្រពសមុទ្រលើកទី១២ នៅខេត្តព្រះសីហនុ " * 3
    assert not body_check.matches_title(title, other)
    assert body_check.matches_title(title, "(ភ្នំពេញ)៖ " + title + " នេះបើតាមការចេញផ្សាយ")
    assert body_check.matches_title("ពត៌មាន", other)

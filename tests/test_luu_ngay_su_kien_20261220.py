"""20/12: sáng 20/12 bot gửi tin có sự kiện ngày 17–18. (1) Ngày sự kiện AI đã soát (event_date) phải được lưu cùng bản
tóm tắt trong state để lượt chạy sau (kể cả hàng chờ sáng) vẫn loại được; (2) bỏ các từ quá rộng khỏi danh sách từ chỉ
diễn biến mới để tiêu đề "… over Dec 17 clash" vẫn bị loại theo ngày."""
from datetime import date

import pytest

import ai_pipeline
import event_age

REF = date(2026, 12, 20)


def test_event_date_survives_state_round_trip():
    st = {}
    ai_pipeline.record_sum_cache(st, "x1", {"summary": "s", "title_vi": "t", "event_date": "2026-12-17"}, now=1000)
    rel, summ = {}, {}
    ai_pipeline.hydrate_ai_cache_from_state(st, rel, summ, now=1001)
    assert summ["x1"]["event_date"] == "2026-12-17"
    assert event_age.is_old(event_age.stored_date(summ["x1"]["event_date"]), REF)


@pytest.mark.parametrize("title", [
    "Thailand and Cambodia trade accusations over Dec 17 clash",
    "Border tension since 17 December, talks stalled",
    "Following Dec 18 meeting, ministers sign plan",
])
def test_broad_words_no_longer_save_old_title_dates(title):
    ev = event_age.title_event_date(title, REF)
    assert ev is not None and event_age.is_old(ev, REF)


def test_real_followup_words_still_skip_title_date():
    assert event_age.title_event_date("Cambodia rejects Thai claims about 17 December clash", REF) is None

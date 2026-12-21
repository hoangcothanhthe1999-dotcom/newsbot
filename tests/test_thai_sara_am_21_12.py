"""21/12: NFKC tách "ำ" (U+0E33) nên từ khóa Thái phải được chuẩn hóa cùng cách với văn bản."""
import pytest

import filter_rules as f

_MARKERS = sorted({
    m for m in f.THAI_DOMESTIC_KEEP_MARKERS + f.THAI_MAJOR_CHANGE_MARKERS if "\u0e33" in m
})


def test_co_tu_khoa_sara_am():
    assert _MARKERS


@pytest.mark.parametrize("marker", _MARKERS)
def test_tu_khoa_sara_am_khop(marker):
    assert f._marker_matches(f._norm_text("ข่าว " + marker + " วันนี้"), marker)


@pytest.mark.parametrize("marker", ["คว่ำบาตร", "ห้ามนำเข้า", "พ้นจากตำแหน่ง", "กองกำลัง"])
def test_tin_thai_khong_bi_coi_la_noi_bo(marker):
    it = {"title": "รัฐบาล " + marker, "desc": "", "domain": "bangkokpost.com",
          "link": "https://www.bangkokpost.com/x"}
    assert f.is_thai_outlet(it)
    assert not f.is_thai_domestic_only_news(it)


def test_viec_thuong_ngay_tieng_thai():
    assert f.is_routine_minor_item({"title": "ชาวบ้านร่วมกิจกรรมวิ่งรำลึก"})

"""22/12 (sửa gốc): phần thuần của cửa kiểm cuối. Cập nhật phải có số liệu/quyết định mới; trả lời sai dạng là chưa chấm."""
import pytest

import event_match
import final_gate as fg

REF = "Campuchia và Mỹ hội đàm tại Phnôm Pênh về thương mại và biên giới; kim ngạch đạt 10 tỷ USD."


@pytest.mark.parametrize("fact,kind,text,ok", [
    ("kim ngạch 12,5 tỷ USD", "số liệu", "Hai bên công bố kim ngạch 12,5 tỷ USD.", True),
    ("kim ngạch 10 tỷ USD", "số liệu", "Hai bên nhắc lại kim ngạch 10 tỷ USD.", False),          # số đã có
    ("ngày 21/12/2026", "số liệu", "Cuộc gặp ngày 21/12/2026.", False),                              # chỉ khác ngày
    ("kim ngạch 99 tỷ USD", "số liệu", "Hai bên hội đàm.", False),                                   # AI bịa
    ("miễn thị thực cho công dân Mỹ", "quyết định", "Campuchia miễn thị thực cho công dân Mỹ.", True),
    ("hội đàm về thương mại biên giới", "quyết định", "Hai bên hội đàm về thương mại biên giới.", False),
    ("miễn thị thực cho công dân Mỹ", "khác", "Campuchia miễn thị thực cho công dân Mỹ.", False),
    ("", "số liệu", "x", False),
])
def test_update_needs_a_grounded_new_figure_or_decision(fact, kind, text, ok):
    assert fg.fact_is_new(fact, kind, text, REF) is ok
    row = {"rel": "yes", "ev": "update", "ref": 0, "fact": fact, "kind": kind}
    assert (fg.decide(row, text, [REF], False)[0] == fg.KEEP) is ok


@pytest.mark.parametrize("row,protected,expected", [
    ({"rel": "yes", "ev": "new"}, False, fg.KEEP),
    ({"rel": "no", "ev": "new"}, False, fg.DROP),
    ({"rel": "unsure", "ev": "new"}, False, fg.DROP),       # Boss chọn 2b
    ({"rel": "unsure", "ev": "new"}, True, fg.KEEP),        # tin biên giới
    ({"rel": "yes", "ev": "same"}, True, fg.DROP),
    (None, True, fg.HOLD),                                   # AI không chấm được: giữ
])
def test_decide(row, protected, expected):
    full = row and {"ref": 0, "fact": "", "kind": "", **row}
    assert fg.decide(full, "tin", [REF], protected)[0] == expected


def test_parse_drops_malformed_and_repeated_rows():
    good = {"i": 1, "rel": "yes", "ev": "same", "of": "C2"}
    assert fg.parse([good], [2])[0]["ref"] == 1
    for bad in (None, {}, "x", [{"i": 1}], [{**good, "of": "C3"}], [{**good, "i": True}], [{**good, "rel": "maybe"}], [good, good]):
        assert fg.parse(bad, [2]) == {}


def test_same_leader_same_day_is_always_a_candidate():
    hist = ["Hun Manet kêu gọi hiện đại hóa ngành may mặc"] + [f"Tin khác số {i} về cầu đường" for i in range(20)]
    key = ("hun_manet", "2026-12-17")
    got = event_match.candidates(["Thủ tướng nêu tám hướng ưu tiên công nghiệp"], hist, [key], [key] + [None] * 20)[0]
    assert 0 in got


@pytest.mark.parametrize("fact,ref,new", [
    ("dư nợ cho vay đạt 5,6 tỷ USD", "វិស័យមីក្រូហិរញ្ញវត្ថុបញ្ចេញឥណទានជាង ៥.៦ពាន់លានដុល្លារ", False),   # cùng số, chữ số Khmer
    ("cầu đạt 88% tiến độ hoàn thành", "Dự án cầu đạt 87,80% tiến độ", False),                            # làm tròn
    ("cầu đạt 92% tiến độ hoàn thành", "Dự án cầu đạt 87,80% tiến độ", True),
    ("xuất khẩu tăng lên 12.500 tấn gạo", "xuất khẩu đạt 12,500 tấn gạo", False),                          # dấu ngăn hàng nghìn
    ("xuất khẩu tăng lên 12.900 tấn gạo", "xuất khẩu đạt 12,500 tấn gạo", True),
])
def test_same_number_in_another_script_or_rounding_is_not_new(fact, ref, new):
    assert fg.fact_is_new(fact, "số liệu", fact, ref) is new


MEETING = "XEM VIDEO: Ông Chea Thirith trình bày kết quả cuộc gặp giữa Samdech Techo Hun Sen và ông Vương Hữu Ninh"


@pytest.mark.parametrize("fact,text,new", [
    # Boss 23/12: giữ tin nêu cam kết cụ thể sau cuộc gặp đã báo
    ("phía Trung Quốc cam kết thúc đẩy thực hiện nhanh chóng",
     "Campuchia đề nghị đẩy nhanh các dự án đã cam kết, phía Trung Quốc cam kết thúc đẩy thực hiện nhanh chóng sau cuộc gặp với Samdech Techo", True),
    ("kết quả cuộc gặp giữa Samdech Techo Hun Sen và ông Vương Hữu Ninh",
     "Fresh News: kết quả cuộc gặp giữa Samdech Techo Hun Sen và ông Vương Hữu Ninh", False),
])
def test_concrete_commitment_after_a_reported_meeting_is_an_update(fact, text, new):
    assert fg.fact_is_new(fact, "quyết định", text, MEETING) is new


def test_prompt_counts_concrete_commitments_but_not_friendship_talk():
    prompt = fg.build_prompt("TIN 1")
    assert "Cam kết hay thỏa thuận cụ thể giữa hai bên" in prompt and "tình hữu nghị, ủng hộ chung chung thì không" in prompt

"""Boss chốt 27/12 23:00 từ 5 tin lưng chừng: câu hỏi cửa cuối phải nêu đủ, và luật bảo vệ tin biên giới không cứu nhầm.
Tiêu đề là dữ liệu thật ngày 27/12. AI có làm đúng câu hỏi hay không thì chỉ EvalGolden mới đo được."""
import pytest

import bot
import final_gate as fg

BO = [
    ("ครบรอบ 1 ปี กกล.สุรนารี ทำบุญสดุดี 3 ทหารกล้า ผู้เสียสละชีวิต ในการสู้รบไทย-กัมพูชา รอบ 2",
     "Tròn 1 năm, Lực lượng Suranaree tổ chức lễ tưởng niệm 3 dũng sĩ hy sinh trong cuộc giao tranh Thái Lan - Campuchia đợt 2"),
    ("", "\"Yoschanan\" chuẩn bị thảo luận Trung Quốc-Myanmar-Lào, giải quyết chất độc xuyên biên giới, công bố danh sách 33 mỏ"),
    ("", "Hai cựu thành viên nhóm công tác của đảng Cứu quốc cũ tại tỉnh Stung Treng tuyên bố gia nhập Đảng Nhân dân Campuchia"),
    ("", "Giá trị thương mại giữa Trung Quốc và năm quốc gia dọc sông Mê Kông tăng hơn 500.000 triệu đô la Mỹ trong 10 năm"),
]


@pytest.mark.parametrize("title, title_vi", BO)
def test_ai_cham_no_thi_tin_boss_bo_khong_duoc_luat_bien_gioi_cuu_lai(title, title_vi):
    it = {"id": "x", "title": title or title_vi, "title_vi": title_vi, "source": "Matichon", "link": "https://example.com/1"}
    row = {"rel": "no", "ev": "new", "ref": None, "fact": "", "kind": ""}
    assert fg.decide(row, title_vi, [], bot._gate_protected(it), protected_no=bot._gate_protected_title(it)) == (
        fg.DROP, "not_relevant")


def test_cau_hoi_cua_cuoi_neu_du_quy_tac_boss_27_12():
    prompt = fg.build_prompt("TIN 1")
    no_part = prompt.split("Cũng là no:")[1].split("- unsure:")[0]
    for phrase in ("ô nhiễm sông, mỏ", "không nhắc Campuchia", "không tách số", "cấp tỉnh trở xuống sang CPP",
                   "nhân vật cấp quốc gia thì yes", "tưởng niệm, tri ân binh sĩ Thái tử trận", "trừ khi có diễn biến mới",
                   "Người phát ngôn Chính phủ"):
        assert phrase in no_part

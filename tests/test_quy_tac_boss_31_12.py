"""Boss chốt 7 tin lưng chừng 31/12 + W31 (lịch nghỉ lễ) + siết trùng loại (b) từ soát 30/12."""
import final_gate as fg


def test_cau_hoi_neu_du_quyet_dinh_31_12_va_w31():
    rule = fg.build_prompt("TIN 1").split("Người đọc chốt 30/12")[1].split("- unsure:")[0]
    yes, no = rule.split("+ no:")
    assert "phỏng vấn hay podcast đại sứ" in yes
    for phrase in (
        "lịch nghỉ lễ hằng năm",
        "vé máy bay",
        "không có số liệu hay mốc mới",
        "tích hợp biểu mẫu",
        "định danh cá nhân",
        "Bộ Công vụ",
    ):
        assert phrase in no


def test_cau_hoi_va_soat_lan_hai_siet_trung_loai_b_30_12():
    main_ev = fg.build_prompt("TIN 1").split("B. ev:")[1]
    second = fg.build_second_look("TIN 1")
    for text in (main_ev.lower(), second.lower()):
        assert "con số thành phần" in text
        assert "nhắc lại chỉ đạo cũ" in text
        assert "tổng hợp nhiều nghị định" in text

"""Kiểm thử 31/12 (W31<-W0): update_beats_second_look không để nhãn 'quyết định'
ghi đè second_look=same khi fact chỉ là bước tố tụng trước (chuyển hồ sơ) so với tin C đã báo bước sau (tạm giam / buộc tội).
"""

import final_gate as fg


def test_prior_case_transfer_does_not_override_second_look_after_detention():
    """W31<-W0 31/12: W0 đã báo tòa ra quyết định tạm giam; W31 chỉ báo CCOS chuyển hồ sơ trước đó."""
    ref_text = (
        "Campuchia buộc tội một công dân Triều Tiên liên quan đến lừa đảo trực tuyến và giao dịch tiền điện tử hơn 1,2 tỷ USD — "
        "Tòa án Campuchia đã ra quyết định tạm giam một nam thanh niên 25 tuổi người Triều Tiên vì lừa đảo trực tuyến và rửa tiền."
    )
    row = {
        "ev": "update",
        "ref": 0,
        "kind": "quyết định",
        "fact": "CCOS đã chuyển hồ sơ vụ án của một công dân Triều Tiên 25 tuổi tên TONG KANG RYOK",
    }
    assert fg.update_beats_second_look(row, 0, ref_text) is False


def test_blank_fact_with_decision_kind_does_not_override_second_look():
    ref_text = "Tòa án đã tuyên án 5 năm tù."
    row = {"ev": "update", "ref": 0, "kind": "quyết định", "fact": "   "}
    assert fg.update_beats_second_look(row, 0, ref_text) is False


def test_genuinely_later_court_decision_still_overrides_second_look():
    """Bước sau thực sự (tuyên án / kết án sau khi đã tạm giam) vẫn được giữ."""
    ref_text = "Tòa án Campuchia đã ra quyết định tạm giam một nam thanh niên 25 tuổi người Triều Tiên."
    row = {
        "ev": "update",
        "ref": 0,
        "kind": "quyết định",
        "fact": "Tòa án tuyên án 15 năm tù giam đối với bị cáo người Triều Tiên",
    }
    assert fg.update_beats_second_look(row, 0, ref_text) is True


def test_refinery_decision_over_courtesy_meeting_still_preserved():
    """Không làm hỏng ca 29/12: quyết định chính sách sau tin tiếp xã giao."""
    ref_text = "Hun Manet tiếp ông Mo Dingge tại Phnom Penh"
    row = {
        "ev": "update",
        "ref": 0,
        "kind": "quyết định",
        "fact": "Lọc dầu là ưu tiên chiến lược của Chính phủ nhằm đảm bảo an ninh năng lượng",
    }
    assert fg.update_beats_second_look(row, 0, ref_text) is True

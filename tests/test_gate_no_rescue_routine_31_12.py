"""Kiểm thử 31/12-1: _gate_rescue_no không tự cứu tin rel=no mang lý do thường ngày / ca ngợi / không có việc mới
(dù it['official'] = True), nhưng vẫn giữ phát trực tiếp lãnh đạo, tin xung đột/tản cư biên giới, và phân tích biên giới (30/12).
"""

import bot


def test_official_routine_border_reception_not_rescued():
    """W47 31/12: GDIOfficial/32277 — AI chấm rel=no vì tiếp nhận 91 công dân thường ngày ở Poipet."""
    it = {
        "title": "ប៉ុស្តិ៍នគរបាលច្រកទ្វារព្រំដែនអន្តរជាតិប៉ោយប៉ែត ទទួលពលរដ្ឋខ្មែរចំនួន ៩១នាក់ ពីអាជ្ញាធរថៃ",
        "title_vi": "Đồn Công an Cửa khẩu Quốc tế Poipet tiếp nhận 91 công dân Campuchia từ nhà chức trách Thái Lan",
        "source": "Tổng cục Xuất nhập cảnh Campuchia (GDI)",
        "official": True,
    }
    row = {"rel": "no", "why": "Hoạt động tiếp nhận công dân thường ngày ở biên giới."}
    assert bot._gate_rescue_no(it, row) is False


def test_official_praise_no_new_fact_not_rescued():
    """W45 31/12: freshnewsasia/315924 — AI chấm rel=no vì ca ngợi ngoại giao, không có việc mới."""
    it = {
        "title": "Jean-François Tan: Tuyên bố chung hội nghị Pháp ngữ và biên giới Campuchia-Thái Lan là thành công lớn",
        "title_vi": "Jean-François Tan: Tuyên bố chung là thành công ngoại giao lớn về biên giới Campuchia-Thái Lan",
        "source": "Fresh News",
        "official": True,
    }
    row = {"rel": "no", "why": "Phát biểu ca ngợi ngoại giao, không có việc mới."}
    assert bot._gate_rescue_no(it, row) is False


def test_official_border_conflict_and_displaced_still_rescued():
    """Xung đột hoặc người tản cư ở biên giới vẫn được cứu ngay cả khi AI chấm rel=no với lý do thường ngày."""
    conflict_it = {
        "title": "Pháo kích tại biên giới Campuchia - Thái Lan khiến 20.000 dân thường tản cư",
        "title_vi": "Pháo kích tại biên giới Campuchia - Thái Lan khiến 20.000 dân thường tản cư",
        "source": "Fresh News",
        "official": True,
    }
    row = {"rel": "no", "why": "Không có việc mới."}
    assert bot._gate_rescue_no(conflict_it, row) is True


def test_leader_live_always_rescued():
    """Phát trực tiếp của Hun Manet/Hun Sen luôn được cứu theo luật lãnh đạo."""
    live_it = {
        "title": "LIVE: Samdech Thipadei Hun Manet phát biểu tại khu vực biên giới Campuchia - Thái Lan",
        "title_vi": "Phát trực tiếp: Thủ tướng Hun Manet phát biểu tại biên giới Campuchia - Thái Lan",
        "source": "Dr Hun Manet",
        "official": True,
    }
    row = {"rel": "no", "why": "Phát biểu ca ngợi ngoại giao, không có việc mới."}
    assert bot._gate_rescue_no(live_it, row) is True


def test_border_analysis_without_praise_still_rescued():
    """Theo quyết định 30/12, bài phân tích biên giới Campuchia-Thái vẫn được cứu dù không có việc mới."""
    analysis_it = {
        "title": "Thailand-Cambodia border dispute analysis after ceasefire",
        "title_vi": "Phân tích tranh chấp biên giới Campuchia - Thái Lan sau lệnh ngừng bắn",
        "source": "Khmer Times",
        "official": False,
    }
    row = {"rel": "no", "why": "Bài phân tích tình hình biên giới, không có việc mới."}
    assert bot._gate_rescue_no(analysis_it, row) is True


def test_w15_border_trade_summary_still_rescued():
    """W15 31/12: lý do thương mại tổng hợp Thái Lan nhưng tiêu đề có Campuchia vẫn được cứu."""
    it = {
        "title": "Thương mại biên giới tháng 11 vượt 2.23 nghìn tỷ baht, Campuchia vẫn đóng cửa khẩu",
        "title_vi": "Thương mại biên giới tháng 11 vượt 2.23 nghìn tỷ baht, Campuchia vẫn đóng cửa khẩu",
        "source": "th.headtopics.com",
        "official": False,
    }
    row = {"rel": "no", "why": "Số liệu thương mại tổng hợp của Thái Lan, không tách riêng Campuchia."}
    assert bot._gate_rescue_no(it, row) is True

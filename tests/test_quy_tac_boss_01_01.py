"""Boss chốt 01/01/2027 (4 nhóm lưng chừng W5, W8, W11, W18 đều BỎ):
- Bỏ thông báo điều chỉnh giá bán lẻ xăng dầu định kỳ 10 ngày tại trạm (chỉ giữ nhập khẩu, dự trữ, nguồn cung, gián đoạn cung ứng).
- Bỏ kế hoạch/dự án khu công nghiệp cấp tỉnh (như KCN điều cấp tỉnh).
- Bỏ tin trực ban an ninh biên giới định kỳ theo ca không có diễn biến mới (kể cả nguồn official không tự cứu khi AI chấm rel=no).
- Bỏ bài/video tổng kết năm chung chung kiểu #2026 in Review không có số liệu hay quyết định mới.
"""
import bot
import final_gate as fg


def test_final_gate_prompt_includes_four_boss_01_01_drop_rules():
    rule = fg.build_prompt("TIN 1").split("Người đọc chốt 30/12")[1].split("- unsure:")[0]
    _yes, no = rule.split("+ no:")
    for phrase in (
        "giá bán lẻ xăng dầu định kỳ",
        "khu công nghiệp cấp tỉnh",
        "trực ban an ninh biên giới định kỳ",
        "tổng kết năm chung chung",
    ):
        assert phrase in no
    # Vẫn giữ nhập khẩu, dự trữ, nguồn cung xăng dầu
    assert "nhập khẩu, dự trữ, nguồn cung" in no


def test_gate_rescue_no_does_not_rescue_routine_border_shift_duty_even_official():
    # W18 (01/01/2027): Cảnh sát Quốc gia trực ban biên giới Campuchia - Thái Lan ca 4 không có diễn biến mới
    item = {
        "title": "នាយឧត្តមសេនីយ៍ ប្រចាំការវេនទី៤ តាមដានសភាពការណ៍សន្តិសុខព្រំដែនកម្ពុជា-ថៃ",
        "title_vi": "Đại tướng Chea Pov dẫn đầu nhóm trực ban thứ 4 theo dõi an ninh biên giới Campuchia - Thái Lan",
        "source": "Tổng cục Cảnh sát Quốc gia Campuchia (GCNP)",
        "official": True,
    }
    row = {"rel": "no", "ev": "new", "why": "Trực ban định kỳ theo ca tại biên giới"}
    assert bot._gate_rescue_no(item, row) is False


def test_gate_rescue_no_still_keeps_border_clash_or_ceasefire_official():
    # Ca ngược: tin chính thức biên giới Campuchia - Thái Lan có giao tranh/tản cư/ngừng bắn vẫn được cứu
    critical = {
        "title": "សេចក្តីប្រកាសព័ត៌មាន ស្តីពី ស្ថានភាពជម្លោះព្រំដែនកម្ពុជា-ថៃ និងការជម្លៀសពលរដ្ឋភៀសសឹក",
        "title_vi": "Thông cáo về giao tranh biên giới Campuchia - Thái Lan và sơ tán người dân tản cư",
        "source": "Bộ Nội vụ Campuchia",
        "official": True,
    }
    row = {"rel": "no", "ev": "new", "why": "Trực ban định kỳ theo ca"}
    assert bot._gate_rescue_no(critical, row) is True

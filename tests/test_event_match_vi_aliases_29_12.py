"""Hồi quy: chuẩn hóa biến thể phiên âm/đồng nghĩa tiếng Việt trong event_match.features()
để không rớt bản gốc khỏi top ứng viên cửa cuối. Không gọi mạng, không gọi AI."""
import event_match


def test_aliases_match_ly_khuong_and_song_lap():
    history = [
        "Thủ tướng Campuchia hội đàm song phương với người đồng cấp Trung Quốc Lý Cường tại Bắc Kinh.",
        "Nghệ sĩ họ Lý biểu diễn song ca trong đêm nhạc cuối tuần.",
        "Giá xăng dầu trong nước điều chỉnh nhẹ trong kỳ đầu tháng.",
    ]
    new_text = "Lãnh đạo Campuchia gặp gỡ song lập với ông Lý Khường bên lề diễn đàn."
    assert {"lý cường", "song phương"} <= event_match.features(new_text)
    got = event_match.candidates([new_text], history)[0]
    assert got[0] == 0


def test_aliases_match_tam_phuong_and_guangxi_guilin():
    history = [
        "Cuộc họp ba bên giữa Campuchia, Thái Lan và Trung Quốc diễn ra tại Quế Lâm, Quảng Tây.",
        "Ngân hàng Quốc gia công bố báo cáo ổn định tài chính quý mới.",
        "Dự án cầu vượt nội đô thủ đô hoàn thành hạng mục trụ chính.",
    ]
    new_text = "Thông cáo chung sau đối thoại tam phương ở Guilin, Guangxi."
    got = event_match.candidates([new_text], history)[0]
    assert 0 in got


def test_aliases_do_not_conflate_li_keqiang_or_unrelated_stories():
    # Lý Khắc Cường (Li Keqiang) != Lý Cường (Li Qiang), and unrelated news stays unmatched.
    assert "lý cường" not in event_match.features("Cựu Thủ tướng Lý Khắc Cường phát biểu về kinh tế.")
    assert "lý cường" in event_match.features("Thủ tướng Lý Khường tham dự diễn đàn khu vực.")
    history = [
        "Hội nghị thượng đỉnh về nông nghiệp bền vững tại thủ đô.",
        "Xuất khẩu gạo thơm tăng mạnh sang thị trường châu Âu.",
    ]
    unrelated = "Đội tuyển bóng đá nữ tập huấn trước giải khu vực."
    assert event_match.candidates([unrelated], history)[0] == []

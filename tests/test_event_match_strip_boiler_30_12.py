"""Bỏ câu đệm do AI tự sinh ('Tuyên bố này được đưa ra trong bối cảnh...') trước khi tách đặc trưng event_match.

Dữ liệu thật 26-30/12 (nhiều cặp trùng bị các bài không liên quan chen lên trên chỉ vì dùng chung câu đệm AI):
- Trung Quốc cam kết đóng vai trò công bằng... vs ...duy trì lập trường công bằng, không thiên vị (#18 -> #2)
- Công ty TQ nhắm lọc dầu vs Thủ tướng tiếp Tổng giám đốc Fuhai (#26 -> #3)
"""
import event_match


def test_ai_filler_sentence_does_not_bury_matching_event():
    orig = (
        "Thủ tướng Trung Quốc: Trung Quốc sẽ tiếp tục duy trì lập trường công bằng, không thiên vị để hỗ trợ tiến trình "
        "hòa giải Campuchia-Thái Lan — Thủ tướng Trung Quốc khẳng định nước này sẽ tiếp tục duy trì lập trường công bằng, "
        "không thiên vị nhằm hỗ trợ tiến trình hòa giải giữa Campuchia và Thái Lan."
    )
    filler = (
        " Tuyên bố này được đưa ra trong bối cảnh căng thẳng biên giới giữa hai quốc gia đang diễn biến phức tạp."
    )
    distractors = [
        "Trung Quốc và Campuchia thảo luận hợp tác biên giới và hòa bình — Hai nước thảo luận." + filler,
        "Thủ tướng Thái Lan cảnh báo dừng đàm phán biên giới với Campuchia — Thái Lan cảnh báo." + filler,
        "Trung Quốc kêu gọi Campuchia và Thái Lan giải quyết tranh chấp hòa bình — Kêu gọi đối thoại." + filler,
        "Thủ tướng Thái Lan phát biểu về nỗ lực mở cửa lại biên giới — Phát biểu mới." + filler,
        "Đóng cửa biên giới làm đình trệ thương mại Campuchia và Thái Lan — Thương mại bị ảnh hưởng." + filler,
        "Họp ba bên Campuchia Thái Lan Trung Quốc bàn nỗ lực hòa bình — Ba thủ tướng họp." + filler,
        "Campuchia và Trung Quốc hội đàm song phương về an ninh biên giới — Hai thủ tướng hội đàm." + filler,
        "Trung Quốc cam kết hỗ trợ an ninh và hòa bình giữa hai nước láng giềng — Họp báo ngoại giao." + filler,
    ]
    query = (
        "Trung Quốc cam kết đóng vai trò công bằng và khách quan trong các nỗ lực hòa bình giữa Campuchia và Thái Lan — "
        "Trung Quốc cam kết đóng vai trò công bằng và khách quan trong các nỗ lực hòa bình giữa Campuchia và Thái Lan."
        + filler
    )
    history = [orig] + distractors
    got = event_match.candidates([query], history, limit=8)[0]
    assert 0 in got, f"expected original index 0 in top 8, got {got}"


def test_filler_sentence_removed_but_mid_sentence_and_real_content_preserved():
    filler = (
        "Trung Quốc cam kết đóng vai trò công bằng. "
        "Tuyên bố này được đưa ra trong bối cảnh căng thẳng biên giới giữa hai quốc gia đang diễn biến phức tạp."
    )
    feats_filler = event_match.features(filler)
    assert "bối cảnh" not in feats_filler
    assert "phức tạp" not in feats_filler
    assert "công bằng" in feats_filler

    mid_sentence = "Rút lui khỏi thị trường diễn ra trong bối cảnh tẩy chay hàng hóa kéo dài gây sụt giảm doanh thu."
    feats_mid = event_match.features(mid_sentence)
    assert "tẩy chay" in feats_mid
    assert "sụt giảm" in feats_mid


def test_real_matching_news_without_filler_still_ranks_first():
    history = [
        "Campuchia khởi công xây dựng thủy điện tích năng 1.000 MW để đạt mục tiêu năng lượng sạch.",
        "Trung tâm Hành động Mìn Thái Lan TMAC báo cáo thu gom 3.162 vật liệu nổ dọc biên giới.",
    ]
    query = "Đẩy nhanh dọn dẹp biên giới, TMAC phát hiện 2.907 quả mìn sát thương dọc biên giới."
    got = event_match.candidates([query], history, limit=8)[0]
    assert got[0] == 1

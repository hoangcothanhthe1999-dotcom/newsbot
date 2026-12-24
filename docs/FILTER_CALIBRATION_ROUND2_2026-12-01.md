# NEWSBOT — Hiệu chỉnh quy tắc lọc sau trắc nghiệm Boss vòng 1–2

> Đã thay (24/12/2026): lừa đảo trực tuyến chỉ giữ khi thành vấn đề quốc tế; truy quét, bắt giữ thường ngày bị loại.
**Ngày:** 01/12/2026  
**Trạng thái:** Đề xuất đã đưa vào nhánh riêng; chưa merge, chưa deploy.

## 1. Nhãn nghiệp vụ do Boss chọn

### Vòng 1
1. Hun Manet dự khai mạc triển lãm, có phát biểu chúc mừng, không có quyết sách/thỏa thuận: GIỮ.
2. Bộ trưởng Kinh tế phát biểu tại hội nghị doanh nghiệp, quảng bá đầu tư, không có chính sách/số liệu mới: GIỮ.
3. Bổ nhiệm Tư lệnh Lục quân mới: GIỮ.
4. Quân đội Thái tập trận thường kỳ với Mỹ ở xa biên giới, có nội dung tác chiến/vũ khí/phối hợp: GIỮ.
5. Doanh nghiệp Campuchia ký dự án nhà máy quy mô vừa, không có yếu tố Chính phủ/chiến lược: LOẠI.
6. Triệt phá đường dây lừa đảo trực tuyến xuyên biên giới, bắt nghi phạm: LOẠI.
7. Hợp tác thương mại cấp tỉnh có biện pháp mở rộng cửa khẩu/tạo thuận lợi xuất nhập khẩu: GIỮ.
8. Báo cáo quốc tế đánh giá riêng rủi ro rửa tiền Campuchia và khuyến nghị giám sát: GIỮ.
9. Tỉnh trưởng dự lễ hội nông sản, trao giấy khen, không có thỏa thuận/chính sách/an ninh: LOẠI.
10. Thỏa thuận mới về cơ chế giám sát ngừng bắn: GIỮ, vì là diễn biến mới thực chất.

### Vòng 2
1. Tập trận thực chất của quân đội Thái ở xa biên giới: GIỮ.
2. Đột kích cơ sở lừa đảo trực tuyến, bắt vài chục người, chưa rõ mạng lưới lớn/bảo kê: GIỮ.
3. Mạng lưới lừa đảo xuyên quốc gia quy mô lớn: GIỮ.
4. Bộ trưởng chỉ tham dự, không phát biểu/hành động/kết quả: LOẠI.
5. Họp hợp tác cấp tỉnh nhưng chưa có biện pháp/thỏa thuận cụ thể: CÂN NHẮC.
6. Dự án tư nhân lớn trong lĩnh vực chiến lược (năng lượng, cảng, logistics, hạ tầng số): GIỮ.
7. Báo cáo quốc tế chỉ xếp Campuchia vào danh sách rủi ro rửa tiền: GIỮ.
8. Giải cứu nạn nhân buôn người đơn lẻ, không có mạng lưới/quy mô/bảo kê: LOẠI.

## 2. Quy tắc đã hiệu chỉnh trong prompt AI
- Lãnh đạo cấp cao: giữ khi có phát biểu, chủ trì, chỉ đạo, ký kết, gặp gỡ, thăm chính thức hoặc trực tiếp tham gia sự kiện có ý nghĩa; không giữ chỉ vì bị nhắc tên thoáng qua.
- Bộ trưởng: giữ phát biểu có nội dung thực chất về lĩnh vực cần theo dõi, công bố/chủ trì/chỉ đạo hoặc hành động/kết quả đáng kể; loại chỉ dự lễ hoặc lời chúc mừng/xã giao ngắn không có nội dung thực chất.
- Lãnh đạo cấp tỉnh: loại lễ hội/trao thưởng thuần túy; họp hợp tác chung chung phải đánh giá thận trọng, chỉ giữ khi có hành động/kết quả cụ thể.
- Quân đội Thái: giữ tập trận thực chất, kể cả thường kỳ, đa quốc gia, xa biên giới; loại nghi lễ, thể thao, hành chính hoặc tập huấn nội bộ không phải tập trận.
- Lừa đảo trực tuyến: giữ đột kích cơ sở scam có quy mô đáng kể; vài chục người bị bắt ngay tại cơ sở là ví dụ đủ điều kiện dù chưa chứng minh mạng lưới/bảo kê. Cũng giữ mạng lưới xuyên quốc gia có tổ chức và quy mô lớn, chiến dịch nhiều nước có quy mô, giải cứu nhiều nạn nhân/bảo kê cấp cao. Fallback loại vụ bắt vài nghi phạm nhỏ lẻ không xác định cơ sở/quy mô; phối hợp nước ngoài đơn thuần chưa đủ. Ngoại lệ: giữ tin mạng lưới scam có liên hệ Campuchia do cơ quan an ninh Thái chính thức công bố để không làm mất cảnh báo xuyên biên giới.
- Buôn người: loại vụ giải cứu/bắt giữ đơn lẻ nếu không có mạng lưới có tổ chức, quy mô lớn, bảo kê cấp cao hoặc chiến dịch/chính sách lớn.
- Đầu tư: giữ dự án lớn hoặc thuộc lĩnh vực chiến lược kể cả không có nghi thức cấp Chính phủ; loại đầu tư doanh nghiệp thông thường.
- Rửa tiền: giữ báo cáo đáng tin cậy nêu Campuchia là nước có rủi ro AML/rửa tiền, kể cả trong danh sách nhiều nước; không yêu cầu có chương/khuyến nghị riêng cho Campuchia.

## 3. Thay đổi fallback từ khóa
Bổ sung tín hiệu AML/rửa tiền (money laundering, anti-money laundering, AML, FATF, financial crime) vào nhóm chủ đề và nhóm ưu tiên để fallback khi AI lỗi có thể nhận diện báo cáo liên quan. Bổ sung tín hiệu dự án đầu tư chiến lược (strategic investment, energy/port/logistics/digital infrastructure) vào nhóm ưu tiên.

## 4. Điểm cần kiểm chứng
- Các lựa chọn là nhãn của Boss trên tình huống giả lập; chưa phải bộ ngưỡng số liệu phổ quát. Cụm "vài chục người" là ví dụ tình huống, không được hiểu là ngưỡng cứng.
- Tập trận Thái Lan cần phân biệt tập trận tác chiến thực chất với tập huấn nội bộ/hành chính; AI cần đọc ngữ cảnh.
- Cần kiểm tra các trường hợp Khmer/Thái/Trung tương đương; bộ fallback AML hiện mới bổ sung thuật ngữ tiếng Anh. Nhận diện buôn người đã có một số cụm Khmer/Thái/Trung nhưng chưa được xác minh bằng tập mẫu đa ngôn ngữ.
- Fallback hiện có quy tắc loại vụ giải cứu buôn người đơn lẻ; tuy nhiên chưa có bộ nhận diện tương đương để phân biệt vụ bắt giữ scam đơn lẻ với đột kích cơ sở quy mô. Khi AI hoàn toàn không khả dụng, nhánh fallback vẫn có thể giữ một số tin scam mơ hồ; cần replay dữ liệu thật trước khi thêm hard-drop để tránh bỏ sót chiến dịch lớn.
- Chưa có replay trên dữ liệu thật, chưa đo precision/recall/false positive/false negative.
- Chưa chạy CI/reviewer ở thời điểm tạo tài liệu.

## 5. An toàn triển khai
Nhánh riêng: `calibrate/filter-rules-round2-20261201`. Không sửa `main`, không thay secrets/state, không chạy bot production, không gửi tin Telegram. Chỉ merge khi CI và reviewer độc lập đạt yêu cầu; production vẫn cần phê duyệt riêng theo quy trình dự án.


## 6. Kiểm thử hồi quy sau hiệu chỉnh
- python -m py_compile bot.py sources.py: PASS trên bản clone của nhánh PR.
- pytest tests/test_thai_military_filter.py tests/test_filter_calibration_round2.py: 7 PASS, gồm kiểm tra AML fallback và phân biệt vụ scam nhỏ với đột kích quy mô lớn.
- Toàn bộ bộ test trên Windows: 579 PASS, 1 test được chủ động loại khỏi lần chạy (test_collect_changed_context_rejects_symlinked_changed_file) do tài khoản Windows hiện tại không có quyền tạo symlink (WinError 1314). GitHub Actions CI chạy trên ubuntu-latest đã báo Pytest PASS, vì vậy kiểm thử symlink cũng đã được thực thi trong môi trường Linux.
- Lần chạy toàn bộ đầu tiên đã phát hiện test tập trận Thái cũ mâu thuẫn với yêu cầu mới; đã cập nhật kỳ vọng test theo quy tắc Boss duyệt. Không sửa mã nghiệp vụ để chiều theo test cũ.
- Đây là kiểm thử offline, không gọi AI thật, không dùng Secrets, không replay dữ liệu production và không gửi Telegram.

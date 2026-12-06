# NEWSBOT – Quy trình kiểm định PR sau khi thay thế AI reviewer

## Quyết định

Từ ngày 07/12/2026, NEWSBOT không còn gọi Gemini, Groq, OpenRouter hoặc Cloudflare Workers AI để tự động đưa ra kết luận review PR trong GitHub Actions.

**G (ChatGPT) đảm nhiệm vai trò reviewer độc lập** trong quy trình làm việc của dự án. G không phải một tiến trình nền trong GitHub Actions: việc review được thực hiện qua phiên ChatGPT có quyền đọc repository, không dùng OpenAI API key hoặc dịch vụ API trả phí.

## Hai lớp kiểm soát

### 1. CI tự động – bắt buộc

Workflow CI tiếp tục chạy:
- Ruff: kiểm tra lint.
- Pyright: kiểm tra kiểu.
- Pytest: kiểm thử hồi quy.

CI xanh chỉ chứng minh các cổng kỹ thuật trên đạt; không tự động chứng minh thay đổi đúng nghiệp vụ hoặc an toàn để merge.

### 2. G review độc lập – bắt buộc trước khi merge

Với mỗi PR do G xử lý hoặc được Boss giao kiểm định, G phải:
1. Ghim đúng base SHA và head SHA; xác nhận review đúng commit mới nhất.
2. Đọc toàn bộ diff, không kết luận từ tiêu đề hoặc mô tả PR.
3. Đọc mã liên quan và test hiện hữu; truy vết tác động đến nguồn tin, bộ lọc, chống trùng, hàng đợi, gửi Telegram, state, workflow và bảo mật tùy phạm vi.
4. Kiểm tra lỗi logic, ngoại lệ, dữ liệu rỗng/sai kiểu, múi giờ, giới hạn Telegram, gửi trùng/gửi hàng loạt, bỏ sót tin quan trọng và lọt tin rác.
5. Đánh giá chất lượng test: test phải bắt được lỗi nếu chạy trên mã cũ khi đó là mục tiêu hồi quy.
6. Ghi nhận phát hiện theo mức NGHIÊM TRỌNG / THÔNG THƯỜNG / CẢNH BÁO, kèm tệp, dòng và bằng chứng.
7. Chỉ kết luận PASS khi đã đọc hết diff và không còn lỗi nghiêm trọng chưa xử lý. Thiếu dữ liệu, diff bị cắt hoặc không xác minh được commit ⇒ INCONCLUSIVE, không được coi là PASS.

## Quy tắc merge

- Chỉ merge khi CI bắt buộc đã PASS và G đã hoàn thành review đúng head SHA.
- Nếu G không thể truy cập repository, không thể đọc hết diff hoặc không thể xác minh kết quả, PR giữ trạng thái chưa được duyệt.
- Không dùng kết quả CI thay cho review nghiệp vụ.
- Không gọi mô hình/API bên ngoài, không thêm secrets và không tạo chi phí API để review.
- Không thay đổi quyền branch protection hoặc tự động merge trong thay đổi này.

## Giới hạn vận hành

G có thể review khi được giao việc hoặc khi đang chủ động xử lý PR trong phiên làm việc có quyền GitHub. Đây không phải GitHub App chạy nền và không tự thức dậy để review PR khi không có phiên làm việc. Không tuyên bố đã review hoặc đã phê duyệt nếu chưa thực sự đọc và kiểm tra PR.

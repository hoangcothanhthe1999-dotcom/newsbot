# Báo cáo tiếp quản NewsBot — 2026-12-18

## Trạng thái và nguồn thay đổi

- Checkout: `C:\Users\ADMIN\Documents\Codex\2026-11-28\newsbot`.
- Nhánh gốc `main` tại `865d1c6` chậm hơn `origin/main` 59 commit; nhánh audit mới `codex/newsbot-takeover-20261218` được tạo từ `origin/main` tại `b614d79`.
- Các thay đổi ban đầu ở `bot.py`, `tests/test_operational_regressions.py`, `tests/test_url_userinfo_redaction.py` được lưu trong stash và bản patch tại `work/preflight-local-changes-20261218/`. Chúng chưa bị áp lại tự động. Đổi exception root JSON sang `TypeError` bị loại khỏi áp dụng vì origin có regression contract yêu cầu `RuntimeError`.
- Không tìm thấy nhánh/commit có tên `codex-remediation`, `20261217` hoặc Antigravity trong refs được kiểm tra. Antigravity checkout ngoài không được đối chiếu.

## Các vấn đề đã xác nhận và xử lý trên nhánh này

- **B2 một phần:** Telegram Reader giữ message có media dù không có text; pipeline tạo item `[Telegram media; OCR pending]`, `media_only=True`, `needs_ocr=True`, `ocr_verified=False`. Intelligence ingest giữ các cờ media.
- **F1 một phần:** Intelligence ingest áp backpressure tối đa 1 giây thay vì bỏ batch tức thời; nếu queue vẫn đầy, đếm cả batch và item bị rơi. Chưa có disk spool nên chưa bảo đảm durability khi queue quá tải kéo dài.
- **A1/A4 một phần:** stance matcher dùng whole-word matching cho marker ASCII, tránh các false positive như `design`, `resigned`, `assignment`; thêm xử lý phủ định tiếng Anh cho một số động từ. Đây chưa phải NLP/claim matching đa ngôn ngữ hoàn chỉnh.
- **B1:** cảnh báo khi GDELT trả đủ 250 bản ghi, biểu thị có thể bị cắt cụt.
- **F2:** IntelligenceDB từ chối schema version không tương thích trước DDL và không ghi đè version; test xác nhận DB cũ không bị đổi.

## Các hạng mục đã rà qua mã nguồn

- Source health, watchdog, Event Store/Shadow Ledger có module và test đáng kể trên origin. `watchdog.py` nhận diện trạng thái run, có cửa sổ chống cảnh báo lặp; chưa xác nhận production runtime.
- OSINT assistant gắn citations với article; claim verification dùng `independence_group`, nhưng nhóm kiểm chứng hiện khóa theo event/predicate khá rộng và stance heuristic chưa đủ phân biệt cùng một mệnh đề.
- Economic intelligence đã phân loại một số kỳ monthly/YTD/quarterly/annual/event; chưa xác minh đầy đủ các trường hợp sign/unit, `design/resign/assign` ngoài phần stance.
- Không có OCR engine trong dependencies hoặc triển khai được xác nhận. Chỉ gắn cờ OCR pending; OCR đa ngôn ngữ, PDF và các trường hợp retry/timeout chưa làm.
- Event Store có backup/restore tests, ledger, idempotency và provenance; chưa xác nhận mọi tầng DB/runtime đều được đối chiếu.

## Kiểm chứng

- Regression + các test mục tiêu ban đầu: 120 passed.
- Ruff trên các module thay đổi: PASS.
- `git diff --check`: PASS trước cập nhật tài liệu.
- `ruff check .`: FAIL do 2 lỗi lint nền đã có: SIM102 tại `bot.py:4738`, I001 tại `tests/test_intelligence_enhancements.py:1`.
- Pyright: chưa chạy được, executable không có trên PATH.
- Full pytest: 2.132 test được collect; lần chạy toàn bộ bị dừng thủ công ở khoảng 30% sau hơn 60 giây không có tiến độ/output (process còn CPU hoạt động). Không có kết quả đầy đủ để tuyên bố pass/fail. Các nhóm trọng tâm chạy riêng đều pass.
- Chưa có runtime production, AI/API thật, Telegram gửi thật, VPS hoặc database production xác minh.

## Việc còn lại / giới hạn

- Xây benchmark đa ngôn ngữ có schema, synthetic set được gắn nhãn rõ và hướng dẫn annotate; chưa tuyên bố metric thực tế.
- OCR engine và kiểm thử ảnh/PDF thực tế.
- Event Store/Shadow Ledger end-to-end và crash/lock tests rộng hơn.
- Durable queue/spool và Telegram delivery recovery verification.
- Security/dependency scan và integration flow toàn hệ thống.
- Cập nhật docs triển khai/backup theo trạng thái hiện tại.
- Chưa commit, push hoặc tạo PR; chờ kiểm tra suite và rà soát diff cuối trên nhánh riêng.

# PR219 – Báo cáo nghiệm thu cuối, Release Candidate 2 – 2026-12-08

> **RC2 (sau review GD17):** review lần cuối phát hiện và đã sửa 2 lỗi trong `userinfo_scrub.py`:
> lọt mật khẩu thứ hai khi trong cùng một chuỗi có cả link có scheme và link không có scheme (High),
> và quét chậm theo bình phương độ dài chuỗi (Medium, DoS).
> CI tại `fb36ea6`: success, 1632 passed. Chi tiết: `docs/PR219_GD17_INDEPENDENT_REVIEW_2026-12-08.md`.

Nhánh `rnd/pr219-integration-20261208`, PR #273 (draft, chỉ chạy CI, **chưa merge**). Base: `main` tại `1a1ce11`.
Trạng thái: **RC2 – sẵn sàng để Boss nghiệm thu. Chưa tích hợp vào main, chưa triển khai production.**

## A. Tổng quan
- **Mục tiêu PR219:** Event Store và A1 chạy song song với Newsbot ở chế độ shadow (chỉ quan sát, mặc định TẮT), không làm đổi hành vi bot. Gồm cả các bản sửa bảo mật phát sinh khi kiểm toán.
- **Trạng thái ban đầu (8.12, sáng):** lõi Event Store/A1 đã ở `main` (PR #265). Các bản sửa nằm rải trên #269, #270, #272 và GD13-A, chưa có nhánh tổng hợp. Còn mở F5, R3 (dữ liệu shadow mất giữa các lần chạy), Golden replay.
- **Trạng thái cuối:** một nhánh tổng hợp, 24 commit trên `main`. CI xanh. F5 đã đóng. R3 đã có công cụ và thiết kế (chưa nối vào workflow). Golden replay vẫn NOT TESTED.

## B. Thay đổi kỹ thuật (so với `main` 1a1ce11: 35 file, +5684/−93)
| File | Loại | Nội dung |
|---|---|---|
| `bot.py` | sửa | (1) Che `user:pass@` trong URL trước khi ghi ra `state.json`, `decisions.jsonl`, log, danh sách tin bị lọc. Áp dụng **luôn luôn**, không phụ thuộc cờ shadow. (2) Hook shadow chỉ xếp hàng, không chờ ổ đĩa. (3) `shadow_shutdown(10)` lúc thoát. |
| `userinfo_scrub.py` | mới | Logic che userinfo dùng chung (RFC 3986, fail-closed), gộp khoá trùng có giới hạn. |
| `event_store.py` | sửa | Thêm tham số `busy_timeout_ms` (mặc định 3000, các nơi gọi cũ không đổi). |
| `event_store_shadow_ingest.py` | sửa | Che userinfo ở `original_url`, đếm/log lỗi, đóng kết nối hỏng, luồng ghi riêng + hàng đợi 64 lô. |
| `scripts/scrub_decisions_jsonl.py` | mới | Migration làm sạch `decisions.jsonl` cũ: mặc định dry-run, backup SHA-256, thay file nguyên tử, khôi phục. |
| `scripts/shadow_db_snapshot.py` | mới | Snapshot/khôi phục shadow DB có kiểm tra toàn vẹn (cho R3). Chưa nối vào workflow. |
| 13 file test, 12 tài liệu | mới/sửa | Xem mục C và thư mục `docs/`. |

Không đổi: workflow GitHub Actions, cấu hình Telegram, lịch chạy, dữ liệu production.

## C. Kiểm thử
| Nguồn | Kết quả |
|---|---|
| CI GitHub tại `6c862a8` (Python 3.12, ruff, pyright, pytest) | **success, 1612 passed, 0 failed** |
| Sandbox (Python 3.13) | 1606 passed, 6 failed. 6 test này cần DNS, sandbox không có; trên CI và máy Windows của Boss đều pass |
| ruff 0.16.9, pyright 1.1.414, `git diff --check` | sạch |
| Test lặp 8 lần các file có luồng | 101/101 mỗi lần |

Các nhóm test chính: che userinfo (E1 57 ca, E2 42, E3 15), shadow hook trên `run_cycle` thật, F5 ổ đĩa treo (8), snapshot (10), 3 lần chạy Actions liên tiếp (2). Mỗi bản sửa có test fail trên code cũ.

Phân loại bằng chứng: chạy `run_cycle`, SQLite và CLI thật trên **dữ liệu tổng hợp**. Mạng, AI và Telegram được giả lập. Không có test nào chạy trên dữ liệu production.

**Chưa kiểm chứng:** Golden-16 replay (không có bộ phân loại offline; NOT TESTED). Ổ đĩa treo thật. Restore trên Windows khi bot đang chạy. Chạy thật trên GitHub Actions với workflow mới. Migration trên dữ liệu thật.

## D. An toàn
- Production không bị tác động: không đổi workflow, Telegram, dữ liệu. Shadow vẫn TẮT (không đặt biến môi trường là tắt).
- **Lưu ý khi merge:** phần che userinfo trong `bot.py` chạy cả khi shadow TẮT. Lần chạy đầu sau merge, `state.json` sẽ được viết lại không còn userinfo. Khoá cũ vẫn khớp nên dedup và health không đổi (có test).
- **Chi phí đo được:** mỗi lần `save_state` phải che toàn bộ state. Với state tổng hợp 6,4 MB, việc này mất khoảng 120 ms (json.dump mất 41 ms), trong lúc giữ `state_lock`. Chấp nhận được với nhịp lưu hiện tại. Nếu state thật lớn hơn nhiều thì cần đo lại.
- Rollback: `git revert` theo commit, hoặc revert commit merge. Không đổi định dạng dữ liệu, không có migration bắt buộc. Snapshot shadow: xoá `runtime-state/shadow/` và bỏ biến môi trường.
- Backup: script migration tạo backup SHA-256 trước khi ghi. Chưa chạy trên dữ liệu thật.
- Quét diff: không có token hay khoá API, không có file tạm hoặc file DB, không còn lệnh debug trong mã chạy.

## E. Bàn giao
- Nhánh `rnd/pr219-integration-20261208`, HEAD: commit chứa báo cáo này (trên `6c862a8`).
- PR #273 (draft). Các PR #269, #270, #272 đã gộp hết vào #273, có thể đóng sau khi Boss chọn #273.
- PR #271 (không thuộc PR219, cũng sửa `bot.py`): đã thử gộp với #273, **không xung đột**.
- Tài liệu: `docs/PR219_GD13H_FINDINGS_CLOSURE`, `GD14`, `GD15`, `GD16`, `A1_SHADOW_HOOK_AND_BACKUP_PLAN`, `A1_OPERATIONS_ROLLBACK`, báo cáo này.

**Còn tồn tại:**
1. Golden-16 replay: NOT TESTED.
2. R3: workflow chưa nối (cần Boss duyệt). Chưa có quy tắc xoay vòng snapshot trong `newsbot-ops`.
3. Migration `decisions.jsonl` thật: chưa chạy. Trên Windows chỉ chạy khi bot dừng.
4. F4 (gộp tiêu đề): DEFERRED.
5. Job "Pull request target startup probe" lỗi khởi động trên mọi nhánh. Lỗi có từ trước, ngoài PR219.
6. Review GD17 do C làm (Opus), không phải người thứ hai. R17-3 và R17-4 (Low) để mở, đã ghi trong báo cáo GD17.

## F. Đề xuất
- **Đủ điều kiện nghiệm thu kỹ thuật ở mức RC1:** có. Các finding nghiêm trọng đã đóng, CI xanh, có tài liệu và phương án rollback. Mục 1 và 6 ở trên vẫn mở, cần ghi nhận khi nghiệm thu.
- **G Desktop tích hợp:** không cần.
- **Kiểm toán thêm:** đã review GD17 xong và sửa 2 lỗi. Không bắt buộc phải review thêm trước khi merge.
- **Thứ tự triển khai đề xuất (mỗi bước cần Boss duyệt riêng):**
  1. Merge #273 vào `main`, shadow vẫn TẮT, rồi theo dõi 1–2 ngày.
  2. Chạy migration `decisions.jsonl` (dry-run trước).
  3. Nối snapshot vào workflow và chốt quy tắc xoay vòng.
  4. Bật shadow trên production.

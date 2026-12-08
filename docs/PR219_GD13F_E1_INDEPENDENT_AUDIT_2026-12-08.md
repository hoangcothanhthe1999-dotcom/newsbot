# PR219 – GD13-F E1: Kiểm toán độc lập Step 3G

Người kiểm toán: C (Claude Opus 5.5) · Ngày: 2026-12-08 · Người giao: Boss
Phạm vi: `userinfo_scrub.py` (che `user:pass@` trong URL) và các test liên quan. Không đụng production, workflow, Telegram, Event Store.

**Kết luận: E1 = PASS (có điều kiện).** Step 3G nguyên bản **không đạt** (hồi quy bảo mật). Sau các sửa đổi ở commit `01d3433`, E1 đạt tiêu chí bảo vệ dữ liệu và hồi quy. Ba rủi ro còn lại được ghi ở mục 5. Commit sửa `01d3433` do chính C viết, nên chưa có bên thứ hai review.

## 1. Bằng chứng nguồn gốc

| Mục | Giá trị |
|---|---|
| Branch | `rnd/pr219-gd13f-userinfo-restore-hardening` |
| Checkpoint (máy R&D của Boss) | tag `checkpoint/gd13f-pre-change-20261207` → `01de094` (đã kiểm) |
| Step 3G | Trước 08/12 chỉ là thay đổi CHƯA commit trên máy R&D. C nhập vào commit `2f8cf95` (SHA-256 tệp gốc `bb7fdfd5…9014`, CRLF chuẩn hoá về LF) |
| Commit kiểm toán | `01d3433` |

## 2. Phát hiện

| Mã | Mức | Phát hiện | Xử lý | Test chứng minh |
|---|---|---|---|---|
| E1-A1 | **Cao** | **Hồi quy bảo mật (fail-open).** 3G chỉ che khi host hợp lệ, nên URL có scheme với host "lạ" bị giữ nguyên mật khẩu: cổng > 65535, cổng rỗng hoặc chữ, `_` trong host, nhãn bắt đầu bằng `-`, nhãn > 63 octet, host > 253 octet, IPv4 sai (`999.1.1.1`), chữ số Ả Rập, user rỗng (`https://:p@…`). Bản trước 3G (`01de094`) che được tất cả các trường hợp này. | Thêm nhánh dự phòng theo RFC 3986: authority kéo đến ký tự `/?#` hoặc khoảng trắng đầu tiên, và userinfo là mọi thứ đến dấu `@` CUỐI trong authority. Nhánh này luôn chạy khi bộ parse chặt không tìm thấy, bất kể host có hợp lệ không. | `test_audit_scheme_url_with_invalid_host_still_redacted` (8 case): **8/8 FAIL** trên `2f8cf95`, PASS trên `01d3433` |
| E1-A2 | Cao | Bộ test 3G **chốt hành vi fail-open thành hành vi đúng**: 7 case `*-rejected` khẳng định `u:p@` được giữ nguyên. | Đổi thành `*-still-redacted`, kỳ vọng che và `has_userinfo` = True | 7 case trên |
| E1-A3 | Thấp | Dương tính giả mới: `C:\users\a@b.com` bị xoá thành `b.com`. | Bỏ qua ký tự ổ đĩa ASCII đơn theo sau là `\` hoặc `/` ở dạng không scheme | `test_audit_windows_drive_path_not_treated_as_credentials` (2 case) |
| E1-A4 | Trung bình | Báo cáo cũ ghi `git diff --check` sạch, nhưng tệp thực tế là CRLF nên mọi dòng đều bị báo. | Chuẩn hoá LF (`2f8cf95`) | `git diff --check` sạch |
| E1-A5 | Trung bình | Pyright báo 3 lỗi `reportPossiblyUnboundVariable` (`host`, `ascii_host`), nên CI gate sẽ FAIL. | Khởi tạo biến; điều kiện `[` dùng chỉ số an toàn | `pyright`: 0 lỗi |
| E1-A6 | Trung bình | 3 test lỗi trên Windows (1 ở `test_url_userinfo_redaction`, 2 ở `test_gd13d`). Nguyên nhân: `subprocess.run(text=True)` giải mã bằng code page ANSI (`windows-1258`), nên tiến trình con in tiếng Việt thành chuỗi escape. Đây là lỗi bộ test, KHÔNG phải lỗi logic E1. | Tiến trình con chạy với `-X utf8` (có hiệu lực cả khi dùng `-I`) và giải mã bằng UTF-8 | Windows: 3 FAIL tái hiện trên test cũ, 0 FAIL trên test mới |

## 3. Kết quả test

| Môi trường | Lệnh | Kết quả |
|---|---|---|
| Linux, Py 3.13, `01d3433` | 4 tệp userinfo¹ | **234 passed** |
| Windows 11 của Boss, Py 3.12, cp `windows-1258`, `01d3433` | 4 tệp userinfo¹ | **230 passed, 4 skipped** (test quyền POSIX, bỏ qua trên Windows) |
| Windows, test của `2f8cf95` | `test_url_userinfo_redaction.py`, `test_gd13d_…` | 3 failed (đúng 3 lỗi đã báo) |
| Linux, toàn bộ suite | `python -m pytest -q` | 1444 passed, 6 failed (lỗi nền, xem dưới) |
| Windows (có mạng) | 6 test lỗi nền | **7 passed** (cả tệp `test_reader_fallback_policy.py`) |
| Linux | `ruff check .` / `pyright` | PASS / 0 lỗi |

¹ `tests/test_url_userinfo_redaction.py tests/test_gd13d_state_decisions_userinfo.py tests/test_gd13e_userinfo_hardening.py tests/test_gd13f_e1_reproducers.py`

6 lỗi nền (`test_reader_fallback_policy[401/403/429/451/503]`, `test_fetch_source_accepts_valid_empty_rss_feed`) **đã xác minh** là do sandbox không có DNS: chúng PASS trên máy có mạng. Lưu ý ngoài phạm vi: các test này phụ thuộc mạng thật (robots.txt của `example.com`), nên có thể chập chờn trên CI.

## 4. Bộ thử tấn công (probe)

44 chuỗi kiểm tra lọt credential và 15 chuỗi kiểm tra xoá nhầm văn bản thường (`/home/claude/probe/e1_probe.py`, không commit).

| Phiên bản | Lọt credential | Xoá nhầm |
|---|---|---|
| `01de094` (trước 3G) | 6 | 1 |
| `2f8cf95` (3G) | 10 | 2 |
| `01d3433` (sau kiểm toán) | **2** | **1** |

## 5. Rủi ro còn lại (đã có từ trước 3G, chấp nhận và ghi nhận)

1. **R-E1-1:** khoảng trắng hoặc tab chưa mã hoá trong mật khẩu (`https://u:p\t@host`), là URL dị dạng.
2. **R-E1-2:** scheme thiếu dấu `:` (`https//u:p@host`).
3. **R-E1-3 (xoá nhầm):** dạng giờ `10:30@example.com` trong văn bản tự do bị coi là `user:pass@`. Không làm lộ dữ liệu, chỉ mất 6 ký tự ở dòng log hoặc tiêu đề.
4. Dạng không scheme, có `/?#` trong mật khẩu VÀ host không hợp lệ: vẫn có thể lọt (không phân biệt được với đường dẫn).

## 6. Tái kiểm

```bash
git checkout rnd/pr219-gd13f-userinfo-restore-hardening
pip install -r requirements.txt ruff==0.16.9 pyright==1.1.414 pytest==9.1.1
ruff check . && pyright
python -m pytest -q tests/test_url_userinfo_redaction.py tests/test_gd13d_state_decisions_userinfo.py \
  tests/test_gd13e_userinfo_hardening.py tests/test_gd13f_e1_reproducers.py
# Chứng minh test bắt được hồi quy 3G:
git checkout 2f8cf95 -- userinfo_scrub.py && python -m pytest -q tests/test_gd13f_e1_reproducers.py -k audit   # kỳ vọng 8 failed
git checkout HEAD -- userinfo_scrub.py
```

Rollback: `git revert 01d3433 2f8cf95` đưa branch về `01de094`. Production không bị ảnh hưởng vì branch chưa merge.

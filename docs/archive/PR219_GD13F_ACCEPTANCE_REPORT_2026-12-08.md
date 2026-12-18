# PR219 – GD13-F Acceptance Report (E1, E2, E3)

Người thực hiện và kiểm toán: C (Claude Opus 5.5) · Ngày: 2026-12-08 · Người giao: Boss
Branch: `rnd/pr219-gd13f-userinfo-restore-hardening` · PR nháp chỉ để chạy CI: **#272 (KHÔNG merge)**
Phạm vi: `userinfo_scrub.py`, `bot.py` (chỉ `load_state`/`save_state`/ghi decisions), `scripts/scrub_decisions_jsonl.py`, test.
Không đụng: workflow, Telegram, secrets, Event Store, dữ liệu thật. Shadow Mode vẫn OFF.

## 1. Kết luận

| Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|
| E1 – che userinfo | **PASS (có điều kiện)** | `docs/PR219_GD13F_E1_INDEPENDENT_AUDIT_2026-12-08.md`; 4 rủi ro còn lại đã ghi rõ |
| E2 – xung đột state | **PASS** | mục 3; 42 test |
| E3 – backup/migration/restore | **PASS (POSIX)**, Windows: PASS có giới hạn | mục 4; 15 test, có tiêm lỗi |
| Chạy trên dữ liệu thật | **NOT TESTED** (cố ý) | Cần Boss phê duyệt riêng |
| Review độc lập bởi bên thứ hai | **NOT TESTED** | Các commit sửa do chính C viết và tự kiểm toán |

Lưu ý tính độc lập: C kiểm toán Step 3G (do Codex viết) một cách độc lập. Còn các bản sửa E1-audit, E2, E3 thì do chính C viết. Mỗi lỗi đều có test chứng minh nó tồn tại trên code cũ và hết trên code mới, nhưng chưa có người thứ hai review.

## 2. Commit

| Commit | Nội dung |
|---|---|
| `2f8cf95` | Nhập E1 Step 3G từ máy R&D (trước đó chưa commit); CRLF→LF; sửa 3 lỗi pyright |
| `01d3433` | E1 audit: che fail-closed (RFC 3986), sửa xoá nhầm `C:\…`, test subprocess UTF-8 |
| `f3130c9` | Báo cáo kiểm toán E1 |
| `26f65b7` | E2 |
| `16677d2` | E3 |
| `5b41bbb` | E3: lint test cho CI gate |

## 3. E2 – Xung đột state sau khi che khoá

### Quy tắc (xác định, không phụ thuộc thứ tự khoá)

| Nhóm | Giữ | Bị thay (lưu trong `scrub_conflicts`) |
|---|---|---|
| `health` / `resolved` | Bản ghi NGUYÊN KHỐI có `last_attempt` / `at` mới hơn | Bản ghi kia, nguyên vẹn (kể cả trường chỉ nó có) |
| Timestamp trùng, hoặc cả hai thiếu/sai | Khoá vốn sạch (rồi theo thứ tự chữ) | Bản kia |
| Timestamp thiếu, sai định dạng, NaN, ±inf, bool | Không bao giờ thắng timestamp hợp lệ | – |
| Chuỗi số (`"300"`) | Tính như số (runtime dùng `float(...)`) | – |
| `pg` | Giờ thấy SỚM nhất | Giờ muộn hơn |
| `pg_sig` | `[min born, max last_seen]` | Cặp bị thay |
| Số khác / bool / None / chuỗi | `since`: nhỏ nhất khác 0; số khác: lớn nhất; bool: OR; None thua; còn lại giữ khoá đứng trước | Giá trị kia |

### Giới hạn tích lũy
- `state["scrub_conflicts"]` tối đa **1000 mục cộng dồn qua mọi lần nạp/lưu**. Giữ các mục cũ nhất; phần vượt chỉ được ĐẾM vào `scrub_conflicts_overflow`. **Quyết định kỹ thuật của C, Boss có thể đổi:** khi vượt giới hạn, giá trị của mục mới không được lưu.
- Mục trùng y hệt bị bỏ qua, nên nạp lại cùng dữ liệu bẩn không làm danh sách lớn dần.
- Giá trị hỏng (`scrub_conflicts` không phải list, `overflow` không phải số nguyên ≥ 0) được giữ thành một mục, không làm hỏng `load_state`.

### Lỗi đã chứng minh trên code trước E2 (`f3130c9`)
| # | Lỗi | Sau E2 |
|---|---|---|
| E2-1 | Nạp lại cùng state bẩn 5 lần → 5 mục (tăng không giới hạn) | 1 mục |
| E2-2 | `last_attempt = NaN` thắng 100 | 100 thắng |
| E2-3 | `"300"` thua 100 | `"300"` thắng |
| E2-4 | `scrub_conflicts = "chuoi"` → `['c','h','u','o','i', …]` | Giữ nguyên thành 1 mục |
| E2-5 | `save_state` gộp khoá trùng phát sinh lúc chạy và **vứt bản thua im lặng** | Bản thua được lưu |
| E2-6 | Báo cáo xung đột là biến toàn cục, dùng chung với luồng worker ghi decisions (`ThreadPoolExecutor`) | Mỗi lần gọi có `report` riêng; test 8 luồng × 200 lần |

## 4. E3 – Migration / backup / restore (`scripts/scrub_decisions_jsonl.py`)

| # | Rủi ro | Trước E3 (đã chứng minh bằng test) | Sau E3 |
|---|---|---|---|
| E3-1 | Tệp đích là symlink | `os.replace` thay chính link bằng tệp thường; **tệp thật vẫn chứa mật khẩu**, nhưng script báo "đã làm sạch" | Từ chối (exit 2); tệp thật nguyên vẹn |
| E3-2 | Backup / `.pre-restore-` / nguồn restore là symlink | Chấp nhận nếu SHA khớp | Từ chối |
| E3-3 | TOCTOU: bot ghi nối giữa lần kiểm tra cuối và `os.replace` | **Dòng mới mất hẳn** | POSIX: giữ inode cũ, làm sạch phần ghi thêm rồi nối vào tệp mới (`late_appended_lines`). Sửa khác kiểu ghi nối → lưu `<tệp>.raced-<sha12>` (0600), exit 2 |
| E3-4 | Lỗi xảy ra SAU `os.replace` | Báo "tệp gốc giữ nguyên" (sai) | Báo đúng: tệp ĐÃ bị thay, backup ở đâu |
| E3-5 | `chown` thất bại | Giữ mode gốc với group khác, có thể mở rộng quyền đọc | Bỏ quyền nhóm/khác (`mode_narrowed`), báo `owner_preserved: false` |
| E3-6 | Restore khi tệp đích không tồn tại | Lấy mode của backup (có thể 0400, bot không ghi nối được) | 0600 |
| E3-7 | Tệp đích đổi trong lúc restore | Ghi đè, mất dòng mới | Dừng, giữ nguyên tệp hiện tại |
| E3-8 | `fsync` thư mục lỗi | Bỏ qua, không báo | Báo `dir_fsync: ok / unsupported / failed` |

Giữ nguyên từ GD13-D/E: dry-run mặc định; dòng không có userinfo giữ từng byte; dòng JSON hỏng che theo văn bản hoặc thay bằng `{"_unsafe_line": n}` (bản gốc ở backup); idempotent; SHA-256 đủ 64 ký tự; backup tạo bằng O_EXCL với mode ≤ 0600; không tự xoá backup.

Test ngắt giữa chừng: `KeyboardInterrupt` ở bước ghi tệp tạm và ở `os.replace` → tệp gốc giữ nguyên SHA, không sót tệp tạm, backup (nếu có) khớp SHA gốc.

## 5. Kết quả test

| Môi trường | Phạm vi | Kết quả |
|---|---|---|
| Linux, Py 3.13 | 6 tệp test GD13-C/D/E/F | 291 passed |
| Linux, Py 3.13 | Toàn bộ suite | 1501 passed, 6 failed (lỗi nền do sandbox không có DNS; đã xác minh PASS trên máy có mạng) |
| Windows 11 của Boss, Py 3.12, `windows-1258` | 6 tệp test GD13-C/D/E/F | **277 passed, 14 skipped** (symlink/quyền/inode POSIX) |
| Linux | `ruff check .`, `pyright` | PASS, 0 lỗi |
| **GitHub Actions `ci.yml`** (Ubuntu, Py 3.12, có mạng) | Toàn bộ suite tại `5b41bbb` | **1507 passed, 0 failed**; Ruff PASS; Pyright 0 lỗi |

Test trên code cũ (chứng minh test bắt được lỗi): E1-audit 8/8 FAIL trên 3G; E3 12/15 FAIL trên `26f65b7` (9 do lỗi hành vi, 3 chỉ do thiếu trường báo cáo mới); E2 chứng minh bằng probe dùng API cũ (mục 3).

## 6. Rủi ro còn lại

1. E1: 4 dạng URL dị dạng (xem báo cáo E1, mục 5).
2. E3 trên **Windows**: không đối soát được sau `os.replace` (tệp đang mở thì Windows không cho thay), nên dòng ghi nối đúng trong khoảng kiểm tra → thay vẫn có thể mất. **Khuyến nghị: chỉ chạy migration khi bot đã dừng.** Production chạy trên Linux (GitHub Actions).
3. E3: không có khoá liên tiến trình với bot (bot không dùng khoá khi ghi decisions). Cơ chế đối soát chỉ bảo vệ trường hợp ghi NỐI.
4. Script đọc cả tệp vào bộ nhớ (chưa đo với tệp lớn).
5. Ownership khi chạy bằng user khác root: kiểm bằng giả lập (monkeypatch), chưa chạy với user thật không phải root.
6. `state.json` có thêm khoá `scrub_conflicts` / `scrub_conflicts_overflow` khi có xung đột.

## 7. Rollback

- Code: `git revert 5b41bbb 16677d2 26f65b7 01d3433 2f8cf95` (hoặc dùng lại `01de094` / tag `checkpoint/gd13f-pre-change-20261207` trên máy R&D).
- Production không bị tác động: branch chưa merge, PR #272 là draft.
- Dữ liệu: script chưa chạy trên dữ liệu thật. Khi chạy (sau khi Boss duyệt): dry-run → `--apply` → nếu cần thì `--restore <tệp>.bak-<12hex> --expect-sha256 <64hex> --apply`.

## 8. CI

PR nháp #272, job `gate` (run 47959078752, job 147116436949): checkout → cài phụ thuộc → Ruff → Pyright → Pytest đều **success**; `1507 passed, 1 warning in 53.46s`. 6 lỗi nền trong sandbox PASS trên CI, xác nhận chúng chỉ do sandbox không có mạng.

# GD13-D – KHẮC PHỤC RÒ RỈ USERINFO TRONG STATE.JSON VÀ DECISIONS.JSONL (CHỜ G KIỂM ĐỊNH ĐỘC LẬP)

Người thực hiện: C (Claude Sonnet 5.5). Phạm vi R&D, không đụng production. Không merge, không deploy, không bật Shadow Mode, không mở PR.
Credential trong mọi test/bằng chứng đều là GIẢ LẬP (`fakeuser:FakePass123`).

## 1. Branch và HEAD
- Repo: hoangcothanhthe1999-dotcom/newsbot. Branch R&D: `rnd/pr219-gd13d-state-decisions-userinfo`, rẽ từ đầu GD13-C `rnd/pr219-gd13c-r3-url-userinfo` @ `fbdfdb80a97e8ef01d7545d05f2369bab6705167` (`main` chưa có GD13-C: main = `1a1ce11`).
- HEAD sau sửa: xem commit SHA bàn giao ở tin nhắn cuối (commit chứa báo cáo này, SHA không tự ghi vào chính nó được).

## 2. Checkpoint / backup
- Tag cục bộ `gd13d-checkpoint-pre` = `fbdfdb8` (tạo trước khi sửa dòng nào); working tree sạch trước khi sửa. Rollback: `git checkout fbdfdb8` hoặc bỏ branch.
- Baseline trước sửa: Ruff PASS; Pyright 0 errors; pytest 6 FAIL / 1294 PASS (6 FAIL sẵn có, xem mục 10).
- Script migration tự tạo backup `decisions.jsonl.bak-<sha256[:12]>` (bản backup CHỨA credential gốc: cất riêng, KHÔNG commit).

## 3. Tệp đã thay đổi
| Tệp | Thay đổi |
|---|---|
| `userinfo_scrub.py` (mới) | Logic che userinfo tách khỏi bot.py (không side-effect khi import); `scrub_userinfo_obj` nay che cả KHOÁ dict, gộp khoá trùng không mất dữ liệu |
| `bot.py` | import từ module mới; `load_state` chuẩn hoá khoá/giá trị của tệp cũ; `save_state` che khoá; `_sk()` bọc mọi tra cứu khoá URL (`health`, `resolved`, `pg`, `pg_sig`); `trace`, `dropped`, `source_stats` che TRƯỚC khi cắt ngắn; `source_stats` (đường ghi decisions chưa che) nay được che |
| `scripts/scrub_decisions_jsonl.py` (mới) | migration hồi tố decisions.jsonl: dry-run mặc định, `--apply`, `--check` |
| `tests/test_gd13d_state_decisions_userinfo.py` (mới) | 18 test, ứng với 14 ca bắt buộc |
| `tests/test_url_userinfo_redaction.py` | 1 test đổi đặc tả (khoá nay bị che; trước là "giữ nguyên" = R3-K) |
| `claude/PR219_GD13D_...md` | báo cáo này |
Không đụng: `.github/workflows`, secrets, Telegram, canonical_url, event_store*, id bài, DB production.

## 4. Nguyên nhân gốc
1. `scrub_userinfo_obj` chỉ đệ quy vào giá trị, giữ khoá (GD13-C cố ý, vì khoá `health/resolved/pg/pg_sig` là khoá định danh/dedup). Hệ quả: `state.json` còn `user:pass@` ở khoá (`pg[url]`, `pg[url][link]`, `health["src:"+url]`, `resolved[url]`, `pg_sig[url]`).
2. `decisions.jsonl` append-only: dòng cũ không được xử lý hồi tố. Phát hiện thêm: dòng cũ ghi trường `url` dạng `netloc+path` KHÔNG có `scheme://` (`user:pass@host/path`) nên regex URL của GD13-C KHÔNG bắt được dạng này; migration phải xử lý riêng trường `url`.
3. Phát hiện thêm khi rà (Bước 4): (a) `trace`/`dropped` cắt ngắn (`[:140]`, `[:300]`, `[:200]`) TRƯỚC khi che: cắt giữa `user:pa|ss@` làm lọt một phần mật khẩu (test_08 bắt lỗi này trên code GD13-C); (b) bản ghi `source_stats` ghi `SRC_NAMES.get(k) or k` vào decisions.jsonl không qua che.

## 5. Cách khắc phục
- Che khoá khi ghi. Để KHÔNG đổi dedup/identity: khoá đã che được dùng nhất quán ở cả hai đầu: `load_state` chuẩn hoá tệp cũ, và mọi tra cứu/ghi khoá URL đi qua `_sk()` (= `strip_userinfo_text`; với URL không có userinfo trả về đúng chuỗi cũ nên hành vi không đổi). Link gốc vẫn dùng để tải, băm `id` bài, `trace_id`, `born_of`.
- Khoá trùng sau khi che (cùng host/đường dẫn, khác userinfo): gộp, dict gộp đệ quy, xung đột lá ưu tiên khoá vốn sạch; đếm ở `SCRUB_STATS["key_collisions"]`.
- Migration: không tự chạy, không nằm trong bot/CI. Dòng không đổi giữ nguyên từng byte; dòng JSON hợp lệ che giá trị + khoá + trường `url` dạng cũ; dòng hỏng che theo văn bản, nếu vẫn lộ thì thay bằng `{"_unsafe_line": N}` (bản gốc ở backup, báo cáo số dòng). Backup trước, ghi tệp tạm + fsync, kiểm tra (số dòng, không còn userinfo, dòng sạch giữ nguyên), `os.replace` nguyên tử; từ chối ghi nếu tệp đổi giữa chừng; chạy lại trên tệp sạch không đổi và không tạo backup mới.

## 6. Kiểm thử trước/sau
| | Trước (GD13-C @ fbdfdb8) | Sau |
|---|---|---|
| Ruff | PASS | PASS (All checks passed) |
| Pyright | 0 errors | 0 errors, 0 warnings |
| Pytest | 6 FAIL / 1294 PASS | 6 FAIL / 1312 PASS (+18 test mới; cùng 6 FAIL) |
Test mới chạy trên bot.py GD13-C: 5 FAIL (01, 07, 08, 12/13, 13b), tức bắt được lỗi thật.

## 7. Bằng chứng state.json (PASS)
- Test 01/02/03/04/05/06/07 PASS. Mô phỏng thực: `state_old.json` cũ có `FakePass123` (1 tệp) → nạp bằng `bot.load_state` + `bot.save_state` → `FakePass123` = 0 lần; khoá `pg` = `['https://news.example/p']`.
- Test 06: STATE không userinfo → `state.json` giống hệt từng byte.

## 8. Bằng chứng decisions.jsonl (PASS cho dòng mới; migration PASS trên dữ liệu giả lập)
- Dòng mới (test 08, gồm tiêu đề cắt giữa userinfo): không còn credential.
- Migration trên tệp mô phỏng 4 dòng: dry-run (không ghi) → `--apply` đổi 3 dòng (2 JSON + 1 văn bản), backup `.bak-9826f138e388` sha256 khớp tệp gốc → `FakePass123` trong decisions = 0, trong backup = 3 (bản gốc nguyên vẹn) → chạy lại: "đã sạch, không đổi gì", không có backup mới. Test 09/10/10b PASS.

## 9. Canonical URL, Article ID, dedup, lọc/gửi (PASS)
- Test 11: `canonical_url`, `domain_of` trước/sau trace + save_state giống hệt.
- Test 12/13: `id` bài = `sha1(link gốc)[:16]`; `fetch_page` hai lần qua save/load (và qua tệp state CŨ có khoá userinfo) cho cùng `id` và cùng `ts` (không thành tin mới).
- Test 13b: `health`/`is_unhealthy`/`resolve_source` tìm đúng khoá đã che. Test 14: `claim_send` vẫn chặn gửi trùng theo `id`, `sent` giữ khoá băm link gốc.
- Tổng hợp: ứng với tiêu chí Regression, đã có test hành vi cho `claim_send`, dedup theo dõi trang và tra cứu health/resolved; chưa chạy toàn pipeline `filter_new` với dữ liệu thật (NOT VERIFIED).

## 10. Vấn đề còn tồn tại
- 6 pytest FAIL sẵn có từ GD13-C (`test_fetch_source_accepts_valid_empty_rss_feed`, 5 ca `test_blocked_status_does_not_use_reader`), không do thay đổi này; nguyên nhân gốc 5/6 ca vẫn CHƯA xác định (sandbox chặn mạng, cần chạy trên runner có mạng): NOT VERIFIED.
- Dòng `decisions.jsonl` thật và state thật trên production/artifact cũ: CHƯA quét, CHƯA migration (không được phép). Cần Boss duyệt rồi chạy `scripts/scrub_decisions_jsonl.py` (dry-run trước). Nếu có credential thật bị lộ trong repo công khai/artifact: nên xoay (rotate) credential. Lịch sử git của repo state và artifact Actions cũ vẫn chưa khảo sát.
- Stderr ngoài `logging` (traceback chết tiến trình) vẫn không được che: NOT VERIFIED/chưa xử lý.
- Hồi tố `state.json` cũ: tự sạch ở lần `save_state` kế tiếp; lịch sử git của `state.json` (repo state) vẫn chứa bản cũ.
- Link không có scheme dạng `user:pw@host/p` đi vào `_trace_url` có thể lọt `pw@host`: không gặp trong dữ liệu thực, chưa xử lý.
- Ngoài phạm vi, chỉ ghi nhận: `event_store_shadow_ingest.build_rows` lưu `original_url` thô; `robots_allows` dựng URL robots.txt từ `netloc` có userinfo (gửi credential tới chính host đó); R1 (query token) và R2 (fragment token) KHÔNG xử lý, chờ Boss.
- Hệ quả thiết kế đã chấp nhận: feed dùng Basic-Auth nhúng URL sẽ mất xác thực nếu URL gốc lấy lại từ state (không có nguồn cấu hình như vậy, NOT VERIFIED trên dữ liệu thật).

## 11. Đề xuất bước tiếp theo
1. G kiểm định độc lập commit này, chạy pytest trên runner có mạng để làm rõ 6 FAIL.
2. Boss quyết định: quét read-only artifact/state cũ, chạy migration (dry-run → apply) ở nơi riêng, xoay credential nếu phát hiện thật.
3. Boss quyết định R1/R2 và `original_url` của event store.

## Bảng nghiệm thu
| Tiêu chí | Kết quả |
|---|---|
| State dictionary keys | PASS |
| State dictionary values | PASS |
| Decisions mới | PASS |
| Decisions cũ | PASS về phương án + backup + xác minh (trên dữ liệu giả lập); NOT VERIFIED trên dữ liệu thật |
| Logs và exceptions | PASS qua `logging` (GD13-C, không đổi); stderr ngoài logging NOT VERIFIED |
| Canonical URL | PASS |
| Article ID | PASS |
| Identity/dedup | PASS (test `fetch_page`, `claim_send`) |
| Regression lọc/gửi | PASS trên các test hiện có (cùng 6 FAIL sẵn có); pipeline đầy đủ NOT VERIFIED |
| Ruff | PASS |
| Pyright | PASS, 0 errors |
| Pytest | 1312 passed, 6 failed (6 FAIL sẵn có, không đổi so với baseline) |

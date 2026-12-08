# GD13-C – R3 SECURITY REMEDIATION (ĐÃ RÀ SOÁT OPUS, CHỜ G KIỂM ĐỊNH ĐỘC LẬP)

Người thực hiện: C (Claude Sonnet 5.5). Phạm vi: R&D, không đụng production. Không merge, không deploy, không mở PR.

## 1. Branch và commit gốc
- Repo: hoangcothanhthe1999-dotcom/newsbot
- Commit gốc: `1a1ce11bb652e7e9ca1f15beae1cb078e00f941d` (main, Merge PR #268), working tree sạch trước khi sửa.
- Branch R&D: `rnd/pr219-gd13c-r3-url-userinfo`
- Commit sửa: `4b54658a049984f553c1f54eb8f1fb96321ae668`

## 2. Checkpoint
- Tag `gd13c-checkpoint-pre-r3` trỏ đúng commit gốc 1a1ce11 (tạo trước khi sửa dòng nào). Do working tree sạch nên checkpoint là tag, không cần commit riêng.
- Rollback: `git checkout 1a1ce11` hoặc bỏ branch.

## 3. File sửa
| File | Thay đổi |
|---|---|
| `bot.py` | +40/−4: thêm `strip_userinfo_text`, `scrub_userinfo_obj`, `_ScrubFormatter`; dùng ở `_trace_url`, `trace()`, `save_state()`, `_redact()`, handler log |
| `tests/test_url_userinfo_redaction.py` | mới, 84 test, chỉ dùng credential giả |
| `claude/PR219_GD13C_R3_SECURITY_REMEDIATION_2026-12-07.md` | báo cáo này |

Không đụng: workflow, secrets, cấu hình Telegram, event_store*, canonical_url, trace_id, tạo id bài.

## 4. Đường đi dữ liệu trước và sau sửa
| Đường ghi | Trước | Sau |
|---|---|---|
| `decisions.jsonl` trường `url` (`trace()` → `_trace_url`) | `netloc+path`, netloc chứa `user:pass@` → LỘ | `_trace_url` bỏ userinfo trước khi parse |
| `decisions.jsonl` các trường `extra` / `title` | ghi nguyên | `scrub_userinfo_obj(rec)` trước khi `json.dumps` |
| `state.json` (`save_state`) | `json.dump(STATE)` nguyên | `json.dump(scrub_userinfo_obj(STATE))`: bản sao, bộ nhớ giữ nguyên |
| Log (basicConfig + file `newsbot.log`) | `logging.Formatter` | `_ScrubFormatter` che cả message, args và traceback |
| `_redact()` (dùng cho lỗi/ state) | che khoá proxy | thêm bỏ userinfo |
| Dòng `DEC|…` và `LEDGER` in vào log | thô | được che bởi `_ScrubFormatter` |

## 5. Nguyên nhân rò rỉ
`urlparse().netloc` gồm cả `user:pass@host`. `_trace_url` ghép `netloc + path` nên credential vào `decisions.jsonl`. `save_state` ghi mọi chuỗi URL trong STATE (`items[].link`, `dropped[].link`, `resolved[].url`…) nguyên văn. Log ghi URL thô ở nhiều chỗ (`log.warning("Lỗi tải %s", url)`…).

## 6. Cách khắc phục
Hàm `strip_userinfo_text` dùng hai regex: (a) `scheme://` + phần authority đến `@` cuối cùng (xử lý mật khẩu chứa `@`, percent-encoding); (b) URL hỏng, mật khẩu chứa `/` làm authority bị cắt sai. Link không có userinfo giữ nguyên từng ký tự (có test so sánh byte). Chỉ chuỗi được GHI RA bị đổi.

Lựa chọn thiết kế để tránh đổi định danh:
- KHÔNG đổi khoá dict trong STATE (khoá `pg`, `pg_sig`, `resolved`, `health`… là khoá dedup/định danh).
- KHÔNG đổi `trace_id` (vẫn băm link gốc), id bài (băm link gốc), `canonical_url`, thứ tự lọc, trạng thái sent, gửi Telegram.

## 7. Test và kết quả
- Test mới: 84 PASS. Chạy lại trên code gốc (stash `bot.py`): 60 FAIL, 24 PASS, tức test thật sự bắt được lỗi.
- 10 trường hợp bắt buộc đều có test: HTTP, HTTPS, mật khẩu chứa `@`, percent-encoding, IPv4, IPv6 (có và không port), port, path+query+fragment, URL thường, URL sai định dạng, URL thiếu host.
- Ruff: All checks passed (baseline cũng sạch). Pyright: 0 errors.
- Full pytest: trước sửa 6 FAIL / 1210 PASS / 0 SKIP; sau sửa 6 FAIL / 1294 PASS / 0 SKIP (+84 test mới, cùng 6 FAIL).

## 8. Kết quả kiểm tra dữ liệu giả lập
- `decisions.jsonl` mới: không còn credential (mọi case). Dòng cũ đã có sẵn trong file thì KHÔNG bị sửa (file chỉ append).
- `state.json`: mọi giá trị chuỗi sạch; mô phỏng nạp file cũ có credential rồi `save_state` → số lần xuất hiện giảm 5 → 2. Hai lần còn lại đều nằm ở KHOÁ dict (`pg` và khoá lồng trong `pg`), chủ ý không đổi (xem mục 12).
- Log và exception: tiến trình con chạy `bot.py` thật, `log.warning` và `log.exception` với URL credential → stdout/stderr sạch, kể cả traceback.

## 9. Kết quả regression
6 FAIL sẵn có ở commit gốc, y hệt sau sửa, không do thay đổi này:
- `tests/test_audit_fixes.py::test_fetch_source_accepts_valid_empty_rss_feed`: log cho thấy `robots.txt không cho phép`; sandbox chặn mạng ra example.com (`curl` → CONNECT 403). Khả năng cao là lỗi môi trường, CHƯA kiểm chứng bằng mock.
- `tests/test_reader_fallback_policy.py::test_blocked_status_does_not_use_reader[401/403/429/451/503]` (5 test): `AttributeError: 'list' object has no attribute 'items'` tại `bot.py:913` (nhánh `fetch_page`). Nguyên nhân gốc CHƯA xác định, có thể phụ thuộc môi trường (robots/mạng) hoặc là lỗi thật ở main. C không quy cho môi trường. Đề nghị G kiểm tra trên runner có mạng.

## 10. Ảnh hưởng đến canonical URL và article identity
Không ảnh hưởng, có bằng chứng:
- `event_store_shadow_ingest.canonical_url`, `domain_of`: không sửa; test gọi trước/sau `trace()` + `save_state()` cho kết quả y hệt.
- `canonical_url` vốn đã dùng `hostname` nên không chứa userinfo.
- Test xác nhận `trace_id == sha1(link gốc)[:8]`, item gốc không bị sửa, id trong state không đổi, `save_state` không đổi khoá và không đổi bộ nhớ, nội dung không có userinfo ghi ra byte-identical.

## 11. Dữ liệu cũ và phương án đề xuất (KHÔNG tự thực hiện, chờ Boss duyệt)
- `state.json` cũ: giá trị tự sạch ở lần `save_state` kế tiếp (đã mô phỏng). Khoá dict cũ vẫn giữ credential nếu có.
- `decisions.jsonl` cũ (artifact các run trước): có thể chứa `user:pass@` trong trường `url`; file append-only nên giữ nguyên.
- Lịch sử git của repo state riêng và artifact Actions cũ: CHƯA khảo sát (không có quyền và ngoài phạm vi).
- Đề xuất: (1) quét đọc-chỉ (read-only) các artifact/state cũ tìm `://[^/]*@`; (2) nếu tìm thấy credential thật thì xoay (rotate) credential trước; (3) kế hoạch làm sạch riêng, có backup, cho Boss phê duyệt; (4) di chuyển khoá dict cần ánh xạ dedup riêng.

## 12. Rủi ro còn lại
- R3-K: khoá dict chứa URL (`pg`, `pg_sig`, `resolved`, `health`, `discovery_publishers`…) vẫn có thể giữ `user:pass@` nếu URL nguồn/link trang có credential. Đổi khoá sẽ làm mất khoá dedup `seen` → nguy cơ đổi hành vi, nên dừng, chờ Boss.
- `resolved[url]["url"]` sau khi nạp lại sẽ là URL đã bỏ credential: feed có xác thực kiểu Basic-Auth nhúng URL sẽ mất xác thực sau reload (không thấy dùng trong cấu hình hiện tại; NOT VERIFIED trên dữ liệu thật).
- Regex heuristic: URL mật khẩu chứa `/`, `?`, `#` chưa mã hoá có thể không bắt hết mọi biến thể; mật khẩu chứa `?` hoặc `#` chưa mã hoá cắt authority sớm → phần sau có thể còn.
- Traceback không đi qua `logging` (lỗi chết tiến trình in ra stderr) không được che.
- R1 (token query) và R2 (fragment) KHÔNG xử lý, đúng phạm vi: `state.json` và log vẫn chứa query/fragment.

## 13. Việc chưa xác minh (và phát hiện ngoài phạm vi, chỉ ghi nhận)
- Phát hiện: `event_store_shadow_ingest.build_rows` lưu `original_url = item["link"]` thô vào Event Store (shadow đang tắt) → cần xem xét trong thiết kế riêng, không sửa ở đây.
- Phát hiện: `robots_allows` dùng `netloc` (có userinfo) để dựng URL `robots.txt`; không ghi ra file/log nhưng gửi credential tới host đó. Không sửa.
- Chưa chạy trên runner GitHub thật; chưa xác minh Telegram không gửi link có credential cho người dùng (không phải đường ghi file).

## Rà soát diff bằng Opus (`git diff 1a1ce11..HEAD`)
Không phát hiện lỗi chặn. Các điểm đã kiểm chứng:
- Dedup gửi tin (`claim_send`) dựa trên `it["id"]` trong `cs["sent"]`. Id băm từ link gốc lúc tải, không đọc lại từ `state.json`, nên việc làm sạch giá trị không đổi trạng thái sent.
- `pg_sig` lưu số (`[born, now]`), không lưu URL. `pg` giữ nguyên khoá.
- Không nguồn cấu hình nào (`bot.py`, `sources.py`, `global_discovery.py`) có `user:pass@`, nên thay đổi `resolved[].url` sau reload không ảnh hưởng nguồn hiện có.
- Dòng `DEC|` và `LEDGER|` in qua `log.info`, nên đã được `_ScrubFormatter` che.
- Quét 443 URL trong toàn repo: chỉ 3 URL bị đổi, cả 3 đều thật sự có userinfo (fixture test cũ). URL thường không bị đổi.
- Chi phí: state giả lập 4,6 MB, `json.dumps` 0,02 s, có làm sạch 0,03 s; nội dung không có userinfo giống hệt từng byte.
- Sửa test: thay một assertion vô nghĩa trong `test_trace_url_malformed_no_crash_no_leak` bằng kiểm tra cụ thể `user:pw`, `u:p@`.

Rủi ro chấp nhận thêm (fail-safe, che thừa chứ không lọt):
- Chuỗi có URL không có path, nối liền bằng dấu phẩy với chuỗi chứa `@` (ví dụ `https://a.example,mailto:x@y.z`) sẽ bị cắt thành `https://y.z`. Chỉ ảnh hưởng nội dung hiển thị trong log/state, không ảnh hưởng định danh.
- URL hỏng dạng `https://h:abc/x@y` bị rút thành `https://y`.

Ghi chú bàn giao: push tag `gd13c-checkpoint-pre-r3` bị proxy từ chối (HTTP 403); tag chỉ có ở bản clone của C. Commit gốc `1a1ce11` vẫn là điểm rollback trên remote.

## Bảng kết luận
| Hạng mục | Kết quả |
|---|---|
| `_trace_url` | PASS |
| `decisions.jsonl` | PASS (bản ghi mới; dòng cũ không bị sửa) |
| `state.json` | PASS cho giá trị chuỗi; khoá dict chưa xử lý (R3-K, chờ Boss) |
| Log và exception | PASS qua `logging`; NOT VERIFIED với stderr ngoài logging |
| Canonical URL | PASS |
| Article identity | PASS |
| Regression | PASS so với baseline (6 FAIL sẵn có, giữ nguyên; nguyên nhân 5/6 chưa xác định) |
| Production isolation | PASS (không đụng prod, workflow, secrets, Telegram, DB; không merge/PR) |

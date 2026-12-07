# PR219 – GD13-E: Khắc phục điểm rò rỉ userinfo còn lại sau GD13-D

Người thực hiện: C (Claude) · Kiểm định độc lập: G · Người giao: Boss · Ngày: 2026-12-07
Phạm vi: chỉ R&D, dữ liệu GIẢ LẬP. Không đụng production, không chạy migration trên dữ liệu thật, không push, không mở PR, không merge.
**Trạng thái: đã code + đã chạy test trong sandbox. Chưa tích hợp, chưa triển khai. C KHÔNG tự tuyên bố GD13-E đã nghiệm thu – chờ G.**

---

## 1. Branch, base, HEAD

| Mục | Giá trị |
|---|---|
| Branch | `rnd/pr219-gd13e-userinfo-migration-hardening` (cục bộ, CHƯA push) |
| Base GD13-D | `fbdfdb80a97e8ef01d7545d05f2369bab6705167` |
| HEAD trước khi sửa | `068e98ad425d31256a0e32d1757ce8191680c4ad` (đúng commit GD13-D; đã xác nhận trùng `origin/rnd/pr219-gd13d-state-decisions-userinfo`) |
| Commit code GD13-E | `91dc26b9eabd8fde0db8c6bbf9f8447cb29bf6c9` |
| HEAD sau khi sửa | commit chứa báo cáo này (con trực tiếp của `91dc26b`; xem `git log -2`) |

Không sửa lịch sử GD13-D. Working tree sạch sau commit.

## 2. Checkpoint và backup (trước khi sửa)

- Tag cục bộ: `checkpoint/pr219-gd13e-pre` → `068e98a`.
- Bundle git: `/home/claude/backup/gd13d-068e98a.bundle`, SHA-256 đầy đủ
  `8cc3a5af86672e1a3b3ae1481a3e489be060142c176de80f194ab2c942a2b868`.
- Lưu ý trung thực: bundle nằm trong sandbox (tồn tại tối đa ~30 ngày), tag chưa được push. Commit GD13-D còn nguyên ở `origin`, nên đây là lớp dự phòng thứ hai, không phải duy nhất.

## 3. Tệp thay đổi (4 tệp, +1020/−88)

| Tệp | Nội dung |
|---|---|
| `userinfo_scrub.py` | E1: che URL không scheme; `has_userinfo()`; E2: gộp khoá trùng xác định + báo cáo xung đột |
| `bot.py` | E1: `_trace_url`, che trước khi cắt ngắn ở các đường ghi; E2: `load_state` ghi thống kê/lưu xung đột |
| `scripts/scrub_decisions_jsonl.py` | E3: permissions/owner, SHA-256 đủ 64, ghi an toàn, `--restore` |
| `tests/test_gd13e_userinfo_hardening.py` | 75 test mới (E1/E2/E3/quét cuối) |

Không đụng: `event_store*.py`, workflow, cấu hình Telegram, secrets, `claim_send`, dedup, canonical URL.

## 4. Lỗi tìm thấy và cách khắc phục

### E1 – URL không scheme
| # | Lỗi (đã tái hiện trước khi sửa) | Cách sửa |
|---|---|---|
| E1-1 | `strip_userinfo_text("fakeuser:FakePass123@news.example/a")` giữ nguyên. `_trace_url` trả `FakePass123@news.example/a/b` vì `urlparse` coi `fakeuser` là scheme. | Thêm `URL_USERINFO_SCHEMELESS_RE` (xem quy tắc bên dưới). `_trace_url` che trước, rồi parse với tiền tố `//` nếu vừa bỏ userinfo không scheme (giữ `host:port`). |
| E1-2 | Cắt ngắn TRƯỚC khi che: `str(err)[:120]` cắt giữa mật khẩu, còn `fakeuser:FakeP` (không còn `@` nên regex không bắt). Có cả với URL CÓ scheme. Vị trí: `mark_fail`, `mark_not_reported`, `resolve_source`, `stat_src`, `log_dropped`, `publisher error`, log `url[:90]`, log tiêu đề, `trace()` reason. | Che (`_sk`) rồi mới cắt ở tất cả các vị trí trên. |

Quy tắc nhận diện URL không scheme (chặt, để không biến đổi văn bản thường): bắt đầu ở đầu chuỗi hoặc sau khoảng trắng/nháy/`(`/`[`/`<`/`,`/`;` (không sau `=`); dạng `user:pass@` bắt buộc có `:`; `pass` được chứa nhiều `@`; sau `@` cuối là host hợp lệ (tên miền có dấu chấm, `localhost`, IPv4, `[IPv6]`, hoặc `tên:cổng`) theo sau bởi ranh giới từ. Tiền tố khoá `src:`/`px:` được giữ. Dạng "trần" (không có `/path`, `?`, `#`, `:cổng`) bỏ qua nhãn email thường gặp (`mailto`, `email`, `to`, `from`, `cc`, `reply-to`…) và ổ đĩa Windows (`C:\…`).

### E2 – Khoá state trùng
| # | Lỗi GD13-D (đã tái hiện) | Cách sửa |
|---|---|---|
| E2-1 | Bản ghi `health` mới hơn (`fail=5`, `last_attempt=200`) bị bản cũ hơn của khoá sạch ghi đè, không báo gì. | `health`/`resolved`: bản ghi có `last_attempt`/`at` mới hơn thắng NGUYÊN KHỐI (không trộn trường). |
| E2-2 | `pg`: giờ thấy lần đầu của một link bị đè im lặng (50 → 90). | `pg`: hợp mọi link; link xung đột lấy giờ SỚM nhất (bài đã thấy không thành "mới hơn"). |
| E2-3 | Xung đột lá khác: giữ một bên, vứt bên kia, không dấu vết. Kết quả phụ thuộc thứ tự khoá khi có hai khoá bẩn. | Thứ tự xử lý cố định (khoá vốn sạch trước, rồi theo thứ tự chữ). `pg_sig`: `[min born, max last_seen]`. Số khác: `since` lấy nhỏ nhất khác 0, còn lại lấy lớn nhất; bool OR; `None` thua giá trị thật; khác kiểu/chuỗi: giữ khoá đứng trước. |
| E2-4 | Không có thống kê trường xung đột. | `SCRUB_STATS`: `key_collisions`, `conflict_fields`, `conflicts_overflow`. Mọi giá trị bị thay thế được giữ trong `state["scrub_conflicts"]` (`{"path": [...], "other": giá trị}`), tối đa 1000 mục mỗi lần nạp (vượt thì chỉ đếm vào `scrub_conflicts_overflow`). Log chỉ ghi SỐ LƯỢNG, không ghi giá trị. |

Thay đổi cấu trúc state: chỉ THÊM khoá `scrub_conflicts` (và `scrub_conflicts_overflow` nếu có), và chỉ khi thực sự có xung đột. Không đổi khoá/cấu trúc nào khác.

### E3 – Migration
| # | Lỗi GD13-D (đã tái hiện) | Cách sửa |
|---|---|---|
| E3-1 | Tệp mode `600` thành `644` sau `--apply` (umask 022): làm GIẢM bảo vệ tệp chứa dữ liệu nhạy cảm. | Tệp tạm `mkstemp` (cùng thư mục), `chmod` về mode gốc, `chown` về owner gốc (best-effort); kiểm lại mode sau `os.replace`. |
| E3-2 | Backup/xác minh chỉ so 12 ký tự đầu SHA-256; backup tạo bằng `copy2` kế thừa quyền gốc. | So SHA-256 ĐỦ 64 ký tự (backup, backup có sẵn, tệp ngay trước khi thay). Backup tạo `O_EXCL` mode `0600`, không bao giờ rộng hơn gốc. |
| E3-3 | Tên tệp tạm cố định; ngắt giữa chừng có thể để tệp dở. | Tên tạm duy nhất; dọn khi lỗi hoặc `KeyboardInterrupt`. |
| E3-4 | Không có cách khôi phục. | `--restore BACKUP [--apply] [--expect-sha256 HEX64]`: dry-run mặc định, kiểm SHA-256 đủ, giữ bản hiện tại ở `.pre-restore-<12 hex>`, không xoá backup. `--expect-sha256` bị từ chối nếu không đủ 64 ký tự. |
| E3-5 | Script dùng regex cũ nên bỏ sót userinfo không scheme. | Dùng `has_userinfo()` chung; kiểm tra sau ghi dùng cùng bộ nhận diện. |

Giữ nguyên từ GD13-D: dry-run mặc định, dòng không có userinfo giữ từng byte, dòng JSON hỏng được che theo văn bản hoặc thay bằng `{"_unsafe_line": n}` (bản gốc ở backup, có báo cáo), idempotent, từ chối ghi nếu tệp đổi giữa chừng, không tự xoá backup.

## 5–6. Kết quả test và công cụ

| Công cụ | Python 3.13 (sandbox) | Python 3.12.3 (đúng phiên bản CI) |
|---|---|---|
| Ruff 0.16.9 | PASS | PASS |
| Pyright 1.1.414 | 0 errors | 0 errors |
| Pytest toàn bộ | 1387 pass, 6 fail | 1387 pass, 6 fail |

Test GD13-E: 75 test. Trên mã GD13-D (trước sửa): **48 FAIL / 27 pass** (27 pass là test hồi quy "giữ nguyên"). Sau sửa: **75/75 PASS**. Chạy cùng GD13-D (`test_gd13d_state_decisions_userinfo.py`) và GC-R3 (`test_url_userinfo_redaction.py`): 177/177 PASS.

### 6 test fail là LỖI NỀN (có ở base `fbdfdb80` TRƯỚC GD13-D, không do GD13-E)
- `tests/test_reader_fallback_policy.py::test_blocked_status_does_not_use_reader[401/403/429/451/503]` (5 test)
- `tests/test_audit_fixes.py::test_fetch_source_accepts_valid_empty_rss_feed` (1 test)

Nguyên nhân:
- 5 test đầu: **ĐÃ XÁC MINH**. Sandbox không phân giải DNS (`getaddrinfo("example.com")` → `gaierror`), nên `robots_get` ném `RuntimeError: Địa chỉ không công khai` và đi nhầm nhánh. Khi giả lập DNS cho `example.com`, 5 test này PASS.
- Test thứ 6: **CHƯA XÁC MINH HẾT**. Cùng chữ ký (robots.txt của `example.com` không đọc được), cùng fail trên base, nhưng giả lập DNS chưa đủ làm nó pass (cần tải robots.txt thật). Chưa thể khẳng định là lỗi sandbox hay lỗi thật. Cần chạy trên GitHub Actions để biết.

Không xoá/bỏ qua test nào.

## 7. Migration trên dữ liệu giả lập (kết quả chạy thật)

6 dòng: URL không scheme ở trường `url`, tiêu đề, khoá dict lồng nhau (password nhiều `@`), URL có scheme, dòng JSON sạch, dòng JSON hỏng có userinfo.

| Bước | Kết quả |
|---|---|
| dry-run | 3 dòng cần đổi, không ghi gì |
| `--apply` | `đã làm sạch`; backup `decisions.jsonl.bak-b64e1b40c1a7` |
| chạy lần 2 | `đã sạch, không đổi gì`, không backup mới |
| `--check` | thoát 0 |
| `--restore` dry-run | không ghi gì |
| `--restore --apply` | `sha256_after` = hash gốc; bản đã làm sạch giữ ở `.pre-restore-39abb1769b67` |

## 8. Hash đầy đủ (dữ liệu giả lập)

- Trước migration: `b64e1b40c1a76e42a0c9685d897c12020e9c2e7631f50b4cfd7f03bcb93f0bc9`
- Backup: `b64e1b40c1a76e42a0c9685d897c12020e9c2e7631f50b4cfd7f03bcb93f0bc9` (khớp 64/64)
- Sau migration: `39abb1769b676105c2a10e0816b7226b6d17b95a4c1a4256f31a07b1602f236c`
- Sau restore: `b64e1b40c1a76e42a0c9685d897c12020e9c2e7631f50b4cfd7f03bcb93f0bc9` (= trước migration)

## 9. Permissions

Test tham số hoá: mode `0600→0600`, `0640→0640`, `0644→0644`, `0400→0400` cho tệp chính; backup luôn `0600` (hoặc `0400` nếu gốc `0400`), không có bit nhóm/khác. Chạy với `umask 022` để chứng minh tệp tạm không thừa hưởng `0644`. Bản demo: `600` giữ `600`, backup `600`, `owner_preserved: true`.

Giới hạn: sandbox chạy bằng root nên chủ/nhóm không đổi → **NOT VERIFIED** việc giữ owner khi chạy bằng user khác root và `chown` bị từ chối. Không kiểm trên Windows.

## 10. Khoá trùng và xung đột state

Test: health/resolved (bản mới hơn thắng, bản thua được giữ), pg (hợp link, giờ sớm nhất), pg_sig (`[min,max]`), bản ghi bằng nhau (0 xung đột), xung đột lá chuỗi, lệch kiểu, độc lập thứ tự (mọi hoán vị 3 khoá gồm trường hợp hoà), báo cáo không chứa credential, `load_state` ghi thống kê và giữ xung đột, nạp lần 2 ổn định (idempotent, không thêm xung đột).

Ví dụ từ test: `health` hai bản ghi → `key_collisions=1`, `conflict_fields=1`, `conflicts=[{"path":["health","https://h.example/p"],"other":{…bản cũ…}}]`.

## 11. Bằng chứng bất biến nghiệp vụ

| Bất biến | Bằng chứng | Mức |
|---|---|---|
| Canonical URL không đổi | `event_store_shadow_ingest.py` không nằm trong diff; test cố định giá trị `canonical_url(...) == "https://news.example/a?b=1"` (đo trên GD13-D, trước khi sửa); GD13-D test 11 vẫn PASS | Đã kiểm trong test |
| Article ID không đổi | `fetch_page` trả `id == sha1(link gốc)[:16]` và `link` gốc không bị sửa (cả khi khoá `pg` cũ có userinfo); GD13-D test 12 PASS | Đã kiểm trong test |
| Bài đã thấy không thành bài mới | Nạp state cũ có khoá `pg` bẩn → `fetch_page` trả `ts` cũ (111, 222) của link đã thấy | Đã kiểm trong test |
| `claim_send` và trạng thái đã gửi | Hàm `claim_send` không nằm trong diff; test: id đã gửi → `False`, id mới → `True`, lặp lại → `False`; `chats[*].sent/titles` giữ nguyên sau `load_state` | Đã kiểm trong test |
| Quy tắc nhận diện bài trùng (title_dedupe, event_dedupe, ai_dedupe) | Không có hàm nào trong diff; toàn bộ test dedup hiện có PASS | Gián tiếp. Không có test mới riêng → **NOT VERIFIED** theo nghĩa trực tiếp |
| Không mất lịch sử nguồn / trạng thái polling | Xung đột `health`/`pg_sig` giữ giá trị thua trong `scrub_conflicts` | Đã kiểm trong test; **NOT VERIFIED** trên state thật |

## 12. Chưa xác minh

1. Test `test_fetch_source_accepts_valid_empty_rss_feed` (xem mục 6).
2. Chạy GitHub Actions: chưa (chưa được phép mở PR). Python 3.12 đã chạy cục bộ.
3. State/`decisions.jsonl` thật: chưa chạm. Mọi kết quả là trên dữ liệu giả lập.
4. Ownership khi chạy bằng user khác root; Windows.
5. Event Store `original_url`, R1, R2: ngoài phạm vi, không kiểm, không sửa.
6. Dedup trực tiếp (xem mục 11).
7. Không tuyên bố toàn repository sạch userinfo: chỉ kiểm các đường ghi thuộc GD13-E (state.json, decisions.jsonl, log `newsbot.log`, thông báo lỗi lưu trong state/decisions, `_trace_url`, `log_dropped`). Quét tìm kiếm văn bản trên repo cho thấy 22/305 dòng có `@` bị đổi, tất cả đều là credential giả trong test fixtures (và một dòng chú thích của chính module); không có dòng thông thường nào bị đổi.

## 13. Rủi ro còn tồn tại

1. **Dương tính giả còn có thể:** chuỗi dạng `NHÃN:abc@host.com` không có dấu cách, `NHÃN` ngoài danh sách (ví dụ `Liên-hệ:abc@x.com`) và không có `/path` sẽ bị coi là userinfo và bỏ `NHÃN:abc@`. Rất hiếm trong tiêu đề tin, nhưng chưa bằng 0.
2. **Âm tính giả còn có thể (lọt credential):**
   - Mật khẩu chứa `/`, `?` hoặc `#` chưa mã hoá ở dạng KHÔNG scheme (không phân biệt được với đường dẫn).
   - Host một nhãn không có cổng (ví dụ `user:pw@intranet/x`) trong văn bản tự do. Riêng trường `url` cũ trong migration vẫn được xử lý bằng `LEGACY_HOSTPATH_RE`.
   - Dạng `url=user:pw@host/x` (đứng sau `=`): cố ý không nhận để không đụng tham số query.
3. State có thêm khoá `scrub_conflicts` khi có xung đột; code khác không đọc khoá này nhưng nó nằm trong `state.json`. Nếu Boss muốn giữ state "thuần", cần quyết định chuyển sang tệp riêng.
4. Quy tắc "bản mới hơn thắng" của `health`/`resolved` là quyết định kỹ thuật của C; bản thua không mất nhưng không còn được dùng trong runtime. G nên xem xét.
5. Bundle checkpoint nằm trong sandbox.
6. Nếu `decisions.jsonl` thật quá lớn: script đọc cả tệp vào bộ nhớ (như GD13-D). Chưa đo.

## 14. Commit SHA

- `91dc26b9eabd8fde0db8c6bbf9f8447cb29bf6c9` – code + test GD13-E.
- Commit báo cáo: con trực tiếp của `91dc26b` (SHA nằm ở `git log -1`).

## 15. Hướng dẫn G tái kiểm định độc lập

```bash
git fetch && git checkout rnd/pr219-gd13e-userinfo-migration-hardening   # sau khi Boss cho phép push
git diff 068e98a..91dc26b --stat            # phải đúng 4 tệp
git diff 068e98a..91dc26b -- bot.py userinfo_scrub.py scripts/scrub_decisions_jsonl.py

pip install -r requirements.txt ruff==0.16.9 pyright==1.1.414 pytest==9.1.1   # Python 3.12
ruff check . && pyright
python -m pytest -q tests/test_gd13e_userinfo_hardening.py            # kỳ vọng 75 pass
python -m pytest -q tests/test_gd13d_state_decisions_userinfo.py tests/test_url_userinfo_redaction.py
python -m pytest -q                                                    # kỳ vọng chỉ 6 fail nền (có thể 0 nếu CI có mạng)

# Chứng minh test bắt được lỗi: chạy test GD13-E trên mã GD13-D (kỳ vọng 48 fail / 27 pass)
git worktree add /tmp/w_gd13d 068e98a
cp tests/test_gd13e_userinfo_hardening.py /tmp/w_gd13d/tests/
(cd /tmp/w_gd13d && python -m pytest -q tests/test_gd13e_userinfo_hardening.py)
git worktree remove --force /tmp/w_gd13d

# Migration thủ công trên dữ liệu GIẢ LẬP (tự tạo tệp, KHÔNG dùng dữ liệu thật)
python -I scripts/scrub_decisions_jsonl.py <tệp>                       # dry-run
python -I scripts/scrub_decisions_jsonl.py --apply <tệp>; sha256sum <tệp>*
python -I scripts/scrub_decisions_jsonl.py --restore <tệp>.bak-<12hex> --expect-sha256 <64hex> --apply <tệp>
```

Điểm G nên soi kỹ: (a) quy tắc nhận diện `URL_USERINFO_SCHEMELESS_RE` và danh sách nhãn bỏ qua; (b) `_merge` (quy tắc thắng/thua từng nhóm); (c) thứ tự `os.replace` / kiểm tra băm trong `process()`; (d) mục 12–13.

Dừng tại đây theo lệnh. Không push, không PR, không merge, không deploy, không chạy migration thật, không bật Shadow Mode.

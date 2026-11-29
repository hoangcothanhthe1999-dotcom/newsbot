# Newsbot — Tiến độ kiểm toán 2026-11-29

**Repo:** `hoangcothanhthe1999-dotcom/newsbot`  
**Main hiện tại:** `58797a425a10d27a5cc7a64af809c22a96c576f1`  
**Phạm vi:** kiểm toán tĩnh, kiểm thử offline/mocked và trạng thái GitHub. Không triển khai production.

## 1. Thay đổi đã hoàn tất

### PR #114 — Fail closed khi không xác minh được robots.txt
- **Đã merge** vào `main`; merge SHA: `58797a425a10d27a5cc7a64af809c22a96c576f1`.
- CI trên head PR: Ruff PASS, Pyright PASS, Pytest PASS.
- Gemini review: PASS trên đúng SHA `319494b46e1c02f60edaae093c7335da89443cb3`.
- Kiểm thử local tập trung: 25 test liên quan robots/source health PASS.
- Quy tắc mới: HTTP 2xx đọc và cache; 404/410 coi là không có robots.txt; lỗi mạng/HTTP không xác minh được thì tạm dừng và thử lại sau 5 phút; lệnh Disallow rõ ràng tiếp tục chặn 24 giờ.
- Không thay đổi lịch chạy, state, nguồn, bộ lọc tin, lệnh hoặc định dạng Telegram.
- **Lưu ý tác động:** `robots_allows()` được dùng ở cả `fetch_page()` và `fetch_text()`; vì vậy lỗi xác minh robots có thể khiến nguồn HTML bị tạm ghi nhận lỗi/cooldown, không chỉ ảnh hưởng đọc toàn văn. Cần theo dõi health nguồn HTML sau merge.

## 2. Đối chiếu các phát hiện audit ban đầu

| Phát hiện | Trạng thái trên main hiện tại | Bằng chứng |
|---|---|---|
| F-01 robots bị ghi nhận thành công dù bị chặn | Đã sửa; PR #114 bổ sung fail-closed khi không xác minh được robots | `tests/test_source_health.py`, `tests/test_robots_policy.py`; CI PR #114 |
| F-02 RSS lỗi bị trạng thái homepage che | Đã sửa | `tests/test_rss_endpoint_health.py` |
| F-03 Telegram channel thiếu thống kê phiên | Đã sửa | `fetch_channel()` gọi `stat_src()`; `tests/test_source_health.py` |
| F-04 proxy thiếu health từng nguồn con | Đã có health và thống kê riêng theo nguồn con; cooldown riêng chưa được chứng minh | `fetch_proxy()`, `tests/test_proxy_source_health.py`; cần mã/log Apps Script |
| H-05 fallback giữ nguồn tier 1 quá rộng | Chưa kết luận; cần replay có nhãn | Không thay đổi trong vòng này |
| H-06 foreign official bypass rộng | Chưa kết luận; cần replay có nhãn | Không thay đổi trong vòng này |
| V-07 Apps Script/Cloudflare Worker | Chưa kiểm chứng | Chưa có mã nguồn/log dịch vụ ngoài repo |

## 3. Kiểm thử và PR đang mở

### PR #111 — Loại các tin ngoài phạm vi đã xác nhận từ production
- CI: PASS trên head `b8f32d2eede6033bab8b2029c837758878925ffb`.
- Gemini review trên head hiện tại: INCONCLUSIVE sau lần chạy lại; không đủ điều kiện merge.
- Local targeted tests: 34 passed.
- Diff: `bot.py` và `tests/test_production_false_positive_guards.py`.
- EvalGolden/Holdout trước merge: chưa chạy. Workflow yêu cầu dispatch thủ công và gọi AI thật; chưa có công cụ dispatch phù hợp trong phiên kiểm toán.
- **Quyết định:** giữ mở, chưa merge.

### PR #108 — Thu hẹp ngoại lệ từ đơn trong bộ lọc tin ma túy
- CI: PASS trên head `0c572c389fcde98513601557984996e37db6bff5`.
- Gemini review: INCONCLUSIVE trên head hiện tại.
- Local targeted tests: 25 passed.
- Cần review độc lập PASS và EvalGolden trước khi xét merge.
- **Quyết định:** giữ mở, chưa merge.

### PR #112 — Bổ sung nguồn an ninh/thực thi pháp luật Thái Lan
- CI: PASS trên head `0fe246395ea4ad4bb8c6f245bcbe336b24cb3647`.
- Gemini review: INCONCLUSIVE trên head hiện tại.
- Local targeted tests: 23 passed.
- Bốn nguồn được cấu hình polling trực tiếp: DSI, AMLO, Royal Thai Police, ONCB. NSC chỉ được đánh dấu trusted cho kết quả tìm kiếm, chưa bật polling trực tiếp do chưa xác minh truy cập ổn định.
- **Quyết định:** giữ Draft, chưa merge.

### PR #99 — Chuyển runtime state sang private repository
- Workflow kiểm tra quyền truy cập private state đã PASS bước checkout read-only và xác minh cấu trúc; điều này chứng minh quyền đọc, chưa chứng minh quyền ghi/push.
- So sánh Git blob SHA (không đọc hoặc xuất nội dung state) cho thấy state trên `newsbot/main` và `newsbot-ops/main` hiện không còn trùng nhau. Private state không thể được coi là bản mới nhất.
- Private repo commit cập nhật gần nhất được ghi nhận ngày 28/11; public state tiếp tục được cập nhật ngày 29/11.
- PR đang diverge/behind so với main và giữ Draft.
- **Quyết định:** không merge cho đến khi có backup, đồng bộ state mới nhất an toàn, kiểm tra quyền ghi không làm mất dữ liệu, cập nhật nhánh và có CI/review PASS.

### PR #106 và #110
- #106 đã cũ, cùng hướng sửa thứ tự deterministic exclusions với PR #111; chưa đóng vì #111 chưa được nghiệm thu.
- #110 còn Draft và đã behind main; cần cập nhật/review lại sau khi xử lý các PR nguồn Thái mới hơn.

## 4. Trạng thái main và local workspace
- Main được fetch xác nhận ở SHA `58797a4`.
- `state.json` vẫn còn trong cây main Public và lịch sử Git; PR #99 chưa được merge.
- Full local test suite trên baseline trước PR #114 (`fd5a922`): 263 passed.
- CI của PR #114 trên head mới chạy đầy đủ Ruff, Pyright, Pytest và PASS.
- Không sửa trực tiếp main ngoài thao tác merge PR #114 đã đủ điều kiện.
- Không chạy workflow NewsBot, không gửi tin thử Telegram, không đổi lịch, secrets, proxy hoặc triển khai production.

## 5. Ưu tiên tiếp theo
1. Hoàn tất migration state an toàn: xác định nguồn state có thẩm quyền, backup private state hiện có, đồng bộ public state mới nhất sang private, kiểm tra quyền ghi/push và cập nhật PR #99.
2. Với PR #111, lấy Gemini PASS đúng head và chạy EvalGolden/Holdout trước khi xét merge.
3. Review lại #108 và #112 trên đúng head; không merge khi Gemini còn INCONCLUSIVE.
4. Xác minh cooldown per-source của Apps Script proxy; hiện chỉ chứng minh được health/stat riêng trong bot.
5. Thu thập log Apps Script dispatcher/proxy và Cloudflare Worker trước khi kết luận vận hành ngoài repo.

## 6. Rollback
- PR #114: revert merge commit `58797a425a10d27a5cc7a64af809c22a96c576f1`; không cần rollback production vì chưa có deploy do kiểm toán thực hiện.
- Các PR còn lại chưa merge, nên rollback bằng cách đóng PR/giữ main nguyên trạng.
- Không rewrite Git history chứa state cho đến khi migration private state ổn định và có kế hoạch phối hợp tất cả refs/clones.

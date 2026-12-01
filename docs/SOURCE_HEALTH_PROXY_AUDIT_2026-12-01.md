# Source Health — kiểm toán và xử lý proxy endpoint

**Ngày:** 01/12/2026
**Baseline main sau khi rebase:** `e0632013064f43ea7d4e2b6cc0380261bdb18607`
**Nhánh làm việc:** `fix/source-health-proxy-contract-20261201`
**Phạm vi:** chỉ mã bot, kiểm thử offline và tài liệu; không thay đổi Apps Script/Worker, secrets, lịch, state production hoặc gửi Telegram.

## 1. Kết luận kiểm toán trên baseline

- **F-01 Robots — FIXED trong mã hiện tại.** `fetch_page()` ném `PermissionError` khi robots từ chối; `fetch_source()` bắt lỗi và ghi `mark_fail`, không còn trả danh sách rỗng để caller đánh dấu OK. Regression test: `tests/test_source_health.py::test_robots_block_is_not_recorded_as_success`.
- **F-02 RSS — FIXED trong mã hiện tại.** Health RSS endpoint được ghi riêng; `fetch_source()` kiểm tra lỗi endpoint trước khi đánh dấu homepage OK và giữ cache cũ khi endpoint lỗi. Có test endpoint HTTP lỗi, feed rỗng hợp lệ và HTTP 304: `tests/test_rss_endpoint_health.py`.
- **F-03 Telegram channel — FIXED trong mã hiện tại.** `fetch_channel()` ghi success/failure/cache vào session stats; danh sách kênh cấu hình vẫn được kiểm kê khi reader không khả dụng. Regression tests ở `tests/test_source_health.py` và `tests/test_source_health_monitoring.py`.
- **F-04 Apps Script proxy — PARTIALLY FIXED trên baseline.** Health cha/con đã tách, endpoint lỗi riêng được ghi nhận và health report đã kiểm kê nguồn proxy con. Tuy nhiên payload thiếu endpoint, payload rỗng hoặc payload sai cấu trúc vẫn có thể để lại health con cũ hoặc không biểu thị rõ endpoint không được báo cáo.

## 2. Sửa đổi trên nhánh này

- Thêm trạng thái `not_reported`: proxy có chu kỳ kiểm tra nhưng phản hồi không cung cấp kết quả riêng cho endpoint con. Trạng thái này không bị gộp thành OK hoặc lỗi endpoint.
- Khi proxy timeout/HTTP/JSON lỗi, đánh dấu các endpoint con là `not_reported`; không giữ nguyên trạng thái khỏe cũ như thể vừa được kiểm tra.
- Với payload dạng danh sách, chỉ ghi endpoint con thành công khi có ít nhất một bản ghi bài viết hợp lệ gắn đúng tên source đã cấu hình.
- Endpoint có bản ghi lỗi được ghi fail độc lập. Nếu cùng endpoint vừa có bài hợp lệ vừa có bản ghi lỗi, session ghi cả success và failure; health hiển thị degraded.
- Endpoint bị thiếu trong payload được ghi `not_reported`, không tự suy diễn thành endpoint lỗi.
- Payload không phải danh sách, có phần tử không phải object, thiếu source hoặc source sai kiểu (không phải chuỗi) được ghi là lỗi payload ở cấp proxy. Các endpoint không có kết quả tương ứng vẫn là `not_reported`.
- Health report và session summary bổ sung bộ đếm `not_reported`; thống kê proxy cha cũng được ghi vào session.
- Health status chuyển sang `stale` khi endpoint không có lần polling thực tế trong hơn 24 giờ; cache hit/cooldown không làm mới `last_attempt`. Health report không tính stale là nguồn hoạt động và hiển thị lần poll cuối.
- Ngưỡng 24h được chọn theo lịch vận hành hiện tại: workflow chạy phiên 55 phút, quét mỗi 300 giây; ngoài cửa sổ chạy hằng ngày không coi là lỗi tức thời, nhưng quá 24h không có lần poll thì phải đánh dấu stale.
- Snapshot danh sách endpoint proxy động được đọc dưới `state_lock`; cập nhật lịch sử link trong `STATE["pg"]` cũng được khóa để tránh tranh chấp giữa các luồng `fetch_many`.
- Khôi phục giới hạn lịch sử tối đa 800 link cho mỗi endpoint proxy; loại các link cũ nhất sau mỗi lượt xử lý, tránh state tăng không giới hạn.
- Nhiều bản ghi cùng một `source` trong một payload được gom vào cùng endpoint; health success được ghi một lần, `last_items` phản ánh tổng số bản ghi hợp lệ.

## 3. Giới hạn hợp đồng proxy cần lưu ý

Payload hiện có trong mã bot là danh sách bản ghi bài viết/lỗi theo trường `source`. Không có bằng chứng trong repo rằng Apps Script trả một bản ghi trạng thái riêng cho từng endpoint khi endpoint được gọi thành công nhưng không có bài.

Vì vậy, với một endpoint không xuất hiện trong payload, bot **không thể phân biệt chắc chắn**:
1. endpoint không được gọi;
2. endpoint được gọi nhưng không có bài và Apps Script bỏ qua kết quả rỗng;
3. kết quả endpoint bị mất khi tổng hợp payload.

Nhánh này ghi `not_reported` thay vì bịa ra kết quả thành công hay lỗi. Để phân biệt triệt để, Apps Script cần trả envelope theo từng endpoint (ví dụ source, status, item_count, error), kể cả khi item_count bằng 0. **Không thay đổi Apps Script hoặc giao thức production trong nhiệm vụ này.**

## 4. Kiểm thử

Bổ sung kiểm thử offline/mock cho:
- endpoint con bị thiếu trong payload;
- payload rỗng hợp lệ ở cấp proxy nhưng không có bằng chứng health endpoint con;
- payload sai kiểu;
- phần tử payload sai cấu trúc;
- nhiều endpoint cùng lỗi;
- một endpoint có cả dữ liệu thành công và lỗi;
- nhiều bản ghi cùng source được gom đúng và chỉ tăng health success một lần;
- lịch sử link proxy được khóa đồng bộ và giới hạn 800 mục/endpoint;
- Nguồn thành công nhưng không được polling quá 24 giờ và endpoint proxy `not_reported` quá 24 giờ đều được chuyển sang stale.
- proxy request lỗi sau khi endpoint con từng khỏe;
- session summary ghi riêng proxy cha và endpoint con thiếu báo cáo;
- Telegram channel hợp lệ nhưng không có bài mới.

Kiểm thử local trên nhánh đã sửa: Ruff PASS; Pyright 0 errors/0 warnings/0 informations; Pytest 606 passed, 1 deselected (test symlink bị Windows từ chối WinError 1314). CI exact head và independent review vẫn phải chạy lại sau commit này. Không dùng AI thật, không gọi Telegram thật, không polling nguồn thật.

## 5. Tương thích và rủi ro

- Không đổi schema payload phía Apps Script, không đổi URL, key, secrets hoặc lịch.
- Parser nghiêm ngặt với bản ghi thiếu source/phần tử sai kiểu, nhưng vẫn chấp nhận source hợp lệ ngoài `PX_NEED` để giữ tương thích; các source đã từng xuất hiện được kiểm kê động. Bộ lọc từ khóa chỉ áp dụng cho source có cấu hình trong `PX_NEED`.
- `not_reported` là trạng thái quan sát được, không phải lỗi endpoint. Báo cáo không tính nó là hoạt động khỏe hoặc lỗi nguồn.
- Dữ liệu bài viết hợp lệ từ các endpoint khác vẫn được giữ khi payload có một phần sai cấu trúc.

## 6. Rollback

- Đóng PR hoặc revert các commit trên nhánh này; không cần rollback dữ liệu production.
- Chỉ có `bot.py`, test offline và tài liệu trên nhánh riêng bị tác động.
- Không sửa state production, Apps Script, Cloudflare Worker, secrets, workflow production hoặc Telegram.

## 7. Trạng thái nghiệm thu

**CONDITIONAL PASS cho mã bot/test offline; chưa nghiệm thu Source Health production.** Ruff/Pyright/601 test local PASS (1 test symlink không chạy được trên Windows do thiếu quyền). CI và independent review cho exact head sau cùng còn chờ. F-04 vẫn còn giới hạn giao thức: success-empty của từng endpoint cần envelope từ Apps Script hoặc log Executions; không thể xác nhận chỉ bằng repo bot. PR giữ Draft, không merge.

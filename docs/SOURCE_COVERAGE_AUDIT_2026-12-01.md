# NEWSBOT — Bổ sung nguồn cơ quan chính thức (01/12/2026)

## Phạm vi
Đối chiếu danh mục cơ quan trên trang Bộ Nội vụ Campuchia, Press OCM và CIB với danh mục nguồn trong `sources.py`. Chỉ thêm website trực tiếp khi kiểm tra thực tế cho thấy trang có nội dung và bộ trích xuất liên kết của bot đọc được tối thiểu 3 liên kết cùng miền. Không thay đổi tiêu chí lọc tin hoặc định dạng Telegram.

## Website bổ sung để polling trực tiếp

| Cơ quan | Endpoint | Kiểm tra HTTP | Liên kết cùng miền đọc được bằng `_page_links` | Quyết định |
|---|---|---:|---:|---|
| Ministry of Women's Affairs (MOWA) | https://mowa.gov.kh/en/ | 200; 164,048 bytes | 10 | Thêm trực tiếp |
| Ministry of Inspection | https://inspection.gov.kh/ | 200; 229,667 bytes | 23 | Thêm trực tiếp |
| National Committee for Disaster Management (NCDM) | https://ncdm.gov.kh/public/news | 200; 158,777 bytes | 25 | Thêm trực tiếp |

Robots.txt của MOWA và Ministry of Inspection trả HTTP 200, chỉ chặn khu vực quản trị WordPress. NCDM robots.txt trả HTTP 200 với Disallow rỗng. Vì vậy các endpoint tin tức nêu trên không bị robots.txt chặn ở lần kiểm tra này.

## Nguồn chính thức chỉ dùng qua Google News/search fallback

| Cơ quan | Domain | Lý do không polling trực tiếp |
|---|---|---|
| Ministry of Social Affairs, Veterans and Youth Rehabilitation (MOSVY) | mosvy.gov.kh | Máy kiểm tra nhận HTTP 200 nhưng body chỉ là trang “Request Rejected”, không phải nội dung tin |
| Ministry of Civil Service (MCS) | mcs.gov.kh | Endpoint website không đọc được ổn định; kênh Telegram @mcsgovkh đã có trong danh mục |
| Thai Ministry of Interior | moi.go.th | Trang lưu trữ tổng hợp cũ; subsite Foreign Affairs Division không phân giải DNS ở lần kiểm tra |
| Thai Internal Security Operations Command (ISOC) | isoc.go.th | HTTP 403 |
| Royal Thai Army | rta.mi.th | Không phân giải DNS ở lần kiểm tra; domain chính thức đã có trong danh sách trusted |
| Department of Special Investigation (DSI) | dsi.go.th | HTTP 200 nhưng phản hồi chỉ 954 bytes, không có liên kết bài viết để parser sử dụng |

Các domain trên được bổ sung vào trusted/official provenance và truy vấn dự phòng có giới hạn theo đúng chủ đề Campuchia–Thái Lan, buôn người, người di dời và an ninh biên giới. Không biến trạng thái “search-only” thành “đã polling trực tiếp”.

## Các điểm đã có, không thêm trùng
- @ncdmcambodia đã có trong DEFAULT_CHANNELS; website NCDM mới bổ sung kênh trực tiếp thứ hai.
- @mcsgovkh đã có trong DEFAULT_CHANNELS; không thêm lại.
- @ncctcambodia, @gcnp_news và các kênh khác giữ nguyên.
- Cambodia National Mekong Committee (CNMC) hiện hiển thị trang “Coming Soon”; chưa thêm làm nguồn trực tiếp để tránh nguồn rỗng/không có tin.

## Kiểm thử
- Regression test xác nhận 3 website trực tiếp nằm trong OFFICIAL_SITES.
- Regression test xác nhận các domain search-only được tin cậy đúng nguồn gốc nhưng không bị ghi nhầm là direct polling.
- Kiểm tra Ruff, Pyright và test suite thực hiện trước khi mở PR.
- Không chạy workflow production, không gửi Telegram thật, không sửa state/secrets/lịch.

## Giới hạn
HTTP 200 không đồng nghĩa endpoint luôn có bài mới. Sau khi merge, trạng thái vận hành chỉ được xác nhận từ health của endpoint trong các phiên polling production; hiện chưa có quyền kết luận runtime của các nguồn mới.


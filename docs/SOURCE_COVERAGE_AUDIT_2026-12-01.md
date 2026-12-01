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


## Điều chỉnh theo log runtime phiên 46595113322

- MOWRAM: robots.txt chặn direct polling. Telegram preview trả HTTP 200 và hiển thị 20 bài nhưng parser thực tế của bot trích xuất 0 bài vì không có phần văn bản hỗ trợ; không thêm kênh này vào nguồn hoạt động. Chỉ giữ domain trong trusted/search fallback.
- NACD: robots.txt không cho polling trực tiếp; bỏ khỏi direct polling, giữ domain nacd.gov.kh trong trusted và tìm kiếm dự phòng cho tin buôn bán ma túy xuyên biên giới.
- Thailand NSC: robots.txt không cho polling trực tiếp tại /en/; bỏ URL khỏi OFFICIAL_SITES, giữ là nguồn search-only theo domain nsc.go.th.
- Phnom Penh Post: direct polling trả HTTP 403; bỏ feed trực tiếp, giữ tìm kiếm theo domain và thêm Telegram @thephnompenhpost. Kênh Telegram có dấu xác minh và khoảng 11.9K người đăng ký tại lần kiểm tra.
- AMLO: giữ direct source do là đầu mối chống rửa tiền quan trọng; thêm search fallback theo amlo.go.th vì runtime ghi nhận timeout.
- Không bỏ Kiripost hoặc The Nation Thailand khỏi hệ thống: chúng đã có direct sources riêng; lỗi/không có dữ liệu của proxy child được theo dõi độc lập, không được suy diễn thành direct source hỏng.
- Danh mục sau điều chỉnh: 59 direct website sources và 20 Telegram channels; kiểm tra không có URL/kênh trùng và không còn polling trực tiếp các endpoint MOWRAM, NACD, NSC đã bị robots chặn.
- Không bypass robots.txt, không scrape trang 403, không đổi phạm vi lọc tin và không đổi định dạng Telegram.

Kiểm thử nhánh sửa nguồn: Ruff PASS; Pyright 0 errors/0 warnings/0 informations; Pytest 599 passed, 1 deselected do Windows không cấp quyền tạo symlink (WinError 1314). CI/AI review của PR mới sẽ chạy sau khi push.

## Kiripost: thay direct/proxy lỗi bằng hai kênh Telegram đọc được

- Direct homepage https://kiripost.com/ được bot thử thực tế nhưng chỉ trích xuất 2 liên kết trang chủ, sau đó báo trang JavaScript/không đủ bài; proxy child px:Kiripost cũng trả 0 items trong runtime.
- Kênh tiếng Anh @kiripostmedia: bộ đọc t.me/s trích xuất 7 bài, fail=0. Kênh Khmer @kiripostkhmer: trích xuất 11 bài, fail=0. Hai kênh tự nhận diện là Kiripost/Kiripost Khmer và liên kết chéo tới website/kênh chính thức.
- Bỏ direct homepage khỏi TOPICS feeds; thêm hai kênh Telegram và migration cho state cũ. Giữ kiripost.com và kiripo.st trong trusted domains.
- Bộ đọc Telegram nay lấy link bài gốc từ nội dung post cho @kiripostmedia, @kiripostkhmer và @thephnompenhpost; nếu post không có link thuộc domain xuất bản đã xác minh, bot giữ link t.me của bài gốc. Không hiển thị tóm tắt hay nội dung ngoài tiêu đề + link.
- Bổ sung GNews site-search site:kiripost.com ở cả truy vấn tiếng Anh và tiếng Thái để có thêm đường dự phòng ngoài hai kênh Telegram.
- Kiểm thử link extraction xác nhận ưu tiên kiripo.st và phnompenhpost.com, không lấy link mạng xã hội theo dõi kênh.

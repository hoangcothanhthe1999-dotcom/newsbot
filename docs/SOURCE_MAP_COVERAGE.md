# Newsbot – Source Map & Coverage Gaps

**Scope:** nguồn phục vụ chủ đề Campuchia và các chủ đề an ninh khu vực liên quan. Đây là bản đồ cấu hình đọc từ `sources.py`, không phải xác nhận rằng mọi endpoint đang hoạt động tại thời điểm hiện tại.

## 1. Quy ước trạng thái

- **Direct/configured:** có trong `feeds`, `filtered_feeds`, `LANG_SOURCES` hoặc `OFFICIAL_SITES`; bot có thể polling trực tiếp nếu endpoint hợp lệ.
- **Search-only / fallback:** được tìm qua truy vấn Google News theo từ khóa hoặc `site:`; không đồng nghĩa website đã được polling trực tiếp.
- **Global discovery:** bài được phát hiện từ Google News/GDELT mà không cần publisher có sẵn trong registry.
- **Technical validation:** endpoint đã qua cơ chế resolve/fetch hiện có. Đây không phải chứng nhận độ tin cậy biên tập.
- **Editorial confidence:** đánh giá độ tin cậy nội dung cần được quản lý riêng; không suy ra từ khả năng truy cập.

## 2. Bản đồ nguồn hiện có

| Nhóm | Nguồn/đầu mối được cấu hình | Vai trò và khoảng trống |
|---|---|---|
| Chính phủ Campuchia | Press OCM, MFAIC, Bộ Quốc phòng, MEF, NBC, GDCE, Nội vụ, Thông tin, Thương mại, CDC, Quốc hội, Thượng viện, AKP | Nhóm ưu tiên cao; endpoint từng nguồn cần theo dõi riêng |
| Cơ quan Campuchia khác | Thuế, Hải quan, NEC, Công chính, Nông nghiệp, Lao động, Kế hoạch, Mỏ & Năng lượng, Bưu chính & Viễn thông, Đất đai, MISTI, Môi trường, Tư pháp, Kho bạc, NIS, SSCA, CMAA, CMAC, NCCT, MOWA, Thanh tra, NCDM, ACU | Tăng độ phủ chính sách, nhân sự, ngân sách, an ninh và tội phạm xuyên quốc gia; cần phân loại theo chủ đề cụ thể |
| Cơ quan Thái Lan | MFA, MOD, Customs, BOT, AMLO, Royal Thai Police, ONCB, Văn phòng Thủ tướng, PRD, NSC, DSI, RTA và các đầu mối chính phủ | Đặc biệt quan trọng với biên giới, an ninh, thương mại, lừa đảo và phối hợp thực thi pháp luật |
| Báo chí Khmer | Fresh News, AKP, DAP News, Kampuchea Thmey, Thmey Thmey, Koh Santepheap, Post Khmer, Sabay, CNC | Cần bổ sung truy vấn Khmer theo chủ đề và đo khả năng phát hiện bài không có trong feed |
| Báo chí Campuchia tiếng Anh | Khmer Times, Phnom Penh Post, Cambodianess, CamboJA News, Kiripost | Bổ sung góc nhìn tiếng Anh; một số website có hạn chế truy cập nên cần kiểm tra fallback riêng |
| Báo chí Hoa ngữ | Cambodia China Times, Jianhua Daily, Xinhua, Zaobao, People's Daily | Hỗ trợ quan sát quan hệ Campuchia–Trung Quốc và góc nhìn Hoa ngữ |
| Báo chí Thái | Thai Rath, Matichon, Thai PBS, Khaosod, MGR Online, Naewna, Bangkok Biz News, The Standard, Bangkok Post, The Nation | Cần tiếp tục mở rộng báo địa phương khu vực biên giới nhưng phải đánh giá độ tin cậy và tính độc lập |
| Báo chí quốc tế | Reuters, AP, BBC, VOA, RFA, Bloomberg, Financial Times, WSJ, NYT, Washington Post, Guardian, Al Jazeera, DW, France 24, Nikkei, SCMP, CNA, Straits Times, The Diplomat và các nguồn trong `TRUSTED_DOMAINS` | Nhiều tên miền hiện được dùng qua discovery hoặc truy vấn `site:`; không được hiểu là tất cả đều có feed trực tiếp |
| Tổ chức quốc tế | ASEAN, ADB, World Bank, IMF, OHCHR, UNODC, Interpol, FATF, EU và các cơ quan liên quan | Cần tăng truy vấn theo từng loại báo cáo, thông cáo, trừng phạt, viện trợ và khoản vay |

## 3. Các đường discovery đã có và vừa mở rộng

1. Google News đa ngôn ngữ: Anh, Thái, Trung, Hàn, Nhật, Pháp, Nga, Indonesia, Malay và Ả Rập.
2. GDELT DOC 2.0: truy vấn đa ngôn ngữ, giới hạn thời gian 24 giờ; timestamp `seendate` là thời điểm GDELT quan sát, không phải timestamp xuất bản do publisher xác nhận.
3. Publisher Discovery: chỉ quan sát publisher từ bài đã vượt qua relevance/event-dedupe; kiểm tra public DNS/IP, robots và khả năng resolve/fetch; có giới hạn số lần thăm dò và số publisher hoạt động.
4. Khmer Discovery mới: các nhóm truy vấn chữ Khmer về Chính phủ/ngoại giao, quốc phòng/biên giới, kinh tế/tài chính, lừa đảo/buôn người, văn bản pháp quy/nhân sự và hợp tác quốc tế. Do Google News không có edition Khmer trong cấu hình hiện tại, truy vấn Khmer được gửi dưới locale en-US; đây là cách vận chuyển truy vấn, không phải edition Khmer.

## 4. Khoảng trống cần xử lý

| Ưu tiên | Khoảng trống | Cách xử lý |
|---|---|---|
| P0 | Chưa có benchmark recall theo sự kiện | Tạo golden set sự kiện quan trọng, gán event_id cho bài baseline và discovery; so sánh độ phủ trước/sau |
| P0 | Chưa biết publisher mới có đem lại sự kiện mới hay chỉ bài trùng | Đo số event mới, publisher mới, bài trùng và nguồn độc lập |
| P1 | Nhiều cơ quan quốc tế đang được tìm bằng `site:`, chưa có endpoint trực tiếp | Lập danh sách theo từng cơ quan và chỉ thêm endpoint sau khi xác minh robots/parser |
| P1 | Báo Khmer địa phương và nguồn tỉnh/biên giới chưa có bản đồ riêng | Tìm theo địa danh, tỉnh, cửa khẩu và chủ đề; kiểm chứng độc lập trước khi thêm |
| P1 | Chưa có bảng theo dõi nguồn theo ngôn ngữ/chủ đề/độ tin cậy | Duy trì registry có provenance, loại nguồn, trạng thái kỹ thuật và đánh giá biên tập tách biệt |
| P2 | Chưa đánh giá kênh video/thông cáo đa phương thức | Thí điểm riêng sau khi có tiêu chí chất lượng, quyền truy cập và chi phí |

## 5. Nguyên tắc mở rộng

- Không dùng báo chí tiếng Việt làm nguồn cho bot.
- Không tự động đưa mọi domain tìm thấy vào danh sách tin cậy.
- Không coi số lượng bài hoặc số lượng domain là thước đo duy nhất.
- Giữ nguyên AI relevance, event dedupe và hợp đồng Telegram hiện hành.
- Tách lỗi endpoint khỏi trạng thái "không có bài mới".
- Mọi thay đổi production, lịch chạy, Secrets, proxy, Apps Script/Worker hoặc gửi Telegram thật vẫn nằm ngoài phạm vi PR này.

## 6. Nguồn cấu hình để đối chiếu

- `sources.py`: `TOPICS`, `LANG_SOURCES`, `OFFICIAL_SITES`, `OFFICIAL_DOMAINS`, `MAINSTREAM_KH`, `TRUSTED_DOMAINS`, `FOREIGN_OFFICIAL_DOMAINS`, `DEFAULT_CHANNELS`.
- `global_discovery.py`: Google News discovery, Khmer discovery và GDELT query.
- `bot.py`: `global_discovery_urls`, `topic_urls`, publisher registry và source-health pipeline.

**Giới hạn của tài liệu:** đây là source map cấu hình ban đầu. Cần đối chiếu log/runtime Source Health để xác nhận trạng thái hiện tại của từng endpoint; tài liệu không tuyên bố tất cả nguồn đang sống hoặc đã được kiểm chứng nội dung.


## 7. Cách chạy benchmark

Chuẩn bị ba tệp JSONL cùng một khoảng thời gian quan sát:

- `golden.jsonl`: sự kiện trọng yếu đã được người kiểm tra lập danh sách và gán `event_id`.
- `baseline.jsonl`: bài thu từ các nguồn cấu hình hiện hữu.
- `discovery.jsonl`: bài thu từ Google News/GDELT.

Mỗi bài được gán `event_id` chỉ sau khi người kiểm tra xác nhận nó thuộc sự kiện nào. Không gán ID theo suy đoán tự động. Có thể thêm `relevant: true/false` cho từng bài để tính precision; nếu thiếu nhãn ở bất kỳ bài nào, precision sẽ để `null`.

Chạy:

```powershell
python scripts/benchmark_global_discovery.py --golden golden.jsonl --baseline baseline.jsonl --discovery discovery.jsonl
```

So sánh phải dùng cùng khoảng thời gian, cùng phạm vi chủ đề và cùng quy tắc gán nhãn. Không so sánh số bài của hai nguồn khác cửa sổ thời gian rồi kết luận recall.


## 8. Nguồn bổ sung từ bộ sự kiện đối chứng (06/12/2026)

Đối chiếu 17 sự kiện tham chiếu cho thấy một số nguồn có giá trị chưa có endpoint trực tiếp. Đã bổ sung vào cấu hình các đầu mối sau:

| Nguồn | Endpoint | Giá trị | Kiểm soát truy cập |
|---|---|---|---|
| GDCE – Cổng thống kê thương mại quốc tế | `https://stats.customs.gov.kh/en` | Thống kê xuất nhập khẩu, cán cân thương mại theo đối tác và mặt hàng | `.gov.kh`; fetcher vẫn kiểm tra robots trước khi đọc |
| Phủ Tổng thống Pháp – Élysée | `https://www.elysee.fr/en` | Thăm cấp nhà nước, gặp gỡ lãnh đạo, tuyên bố và thỏa thuận Pháp–Campuchia | Đã kiểm tra robots.txt: chặn các đường dẫn tìm kiếm, không cấm trang tiếng Anh gốc |
| Tổ chức Quốc tế Pháp ngữ (OIF) | `https://www.francophonie.org/` | Hội nghị cấp cao, tuyên bố và văn kiện đa phương liên quan Campuchia | robots.txt chưa xác minh được qua nguồn tra cứu; fetcher phải tự kiểm tra và không được vượt chặn |
| Thủ tướng Canada | `https://pm.gc.ca/en/news.rss` | Thông cáo chính thức về quan hệ Canada–Campuchia và hoạt động cấp Thủ tướng | Website công bố RSS chính thức; fetcher vẫn kiểm tra robots trước khi đọc |

Ba domain `elysee.fr`, `francophonie.org` và `pm.gc.ca` được bổ sung vào danh mục domain cơ quan/chính thức quốc tế để phân loại nguồn đúng cấp. Các truy vấn `site:` tương ứng cũng được thêm vào nhóm Google News tiếng Anh.

**Chưa đưa vào polling trực tiếp:** `https://data.mef.gov.kh/`. Đây là cổng dữ liệu công khai có nhiều cơ quan khác nhau đứng tên quản lý từng bộ dữ liệu, không phải một feed tin thống nhất. Cần thiết kế bộ đọc theo dataset/API và tiêu chí chọn chủ đề trước khi tích hợp, tránh biến toàn bộ dữ liệu hành chính thành tin gửi.

**Giới hạn:** việc thêm endpoint vào cấu hình không chứng minh endpoint đã hoạt động hoặc robots cho phép. Khi chạy, trạng thái phải được xác nhận qua Source Health; endpoint bị robots chặn phải giữ trạng thái bị chặn, không tìm đường vòng.


## 9. Kênh Telegram trong luồng chủ đề Campuchia

Các kênh Telegram mặc định đã xác minh là nguồn của chủ đề Campuchia, không còn phụ thuộc việc người dùng có đăng ký thêm từ khóa riêng hay không.

- Kênh cơ quan chính thức được đưa qua AI relevance như các nguồn chính thức khác.
- Kênh báo chí không chính thức phải khớp bộ neo đa ngôn ngữ của chủ đề trước khi chuyển cho AI.
- Chỉ lấy các kênh thuộc `DEFAULT_CHANNELS` và chưa bị vô hiệu hóa; không tự động đưa mọi kênh tùy chỉnh vào luồng Campuchia.
- URL polling được khử trùng lặp trước khi fetch. Nếu cùng một bài xuất hiện ở luồng chủ đề và luồng từ khóa, `cand` hợp nhất theo item ID trước khi lọc/gửi.

Thay đổi này xuất phát từ kiểm tra decision artifact: một bài Kiripost Khmer về việc Hun Manet chỉ đạo can thiệp giải cứu công dân Campuchia bị ép tham gia chiến sự tại Ukraine đã bị loại ở nhánh từ khóa vì không khớp từ khóa riêng, dù đây là nội dung thuộc phạm vi Campuchia. Bài thử hồi quy dùng chính tiêu đề Khmer đó để bảo đảm kênh báo chí được xét trong chủ đề và lọc bằng neo Khmer `កម្ពុជា`.

Không thay đổi định dạng Telegram, lệnh `/bat`, `/tat`, quy tắc trùng sự kiện hoặc bộ lọc AI cuối.

# Newsbot – Hệ thống thu thập & phân tích tin tức Campuchia

Bot Telegram tự động thu thập, lọc nghiệp vụ đa tầng và phân tích tin tức về **Campuchia và an ninh – kinh tế khu vực** từ các nguồn chính thức (`.gov.kh`, cơ quan Thái Lan liên quan, ADB, World Bank, IMF, UN Comtrade, ASEAN), báo chí Khmer/Anh/Thái/Trung và kênh Telegram công khai, kèm **tóm tắt 2–3 câu tiếng Việt bằng AI**, phân loại lĩnh vực và cảnh báo tin nóng/biên giới.

## Kiến trúc hiện tại

1. **Source Intelligence (`source_intelligence.py`, `sources.py`, `collectors.py`):**
   - Danh mục nguồn phân cấp `P1–P4` (cơ quan chính thức, báo chí chính thống, bộ tổng hợp, kênh Telegram).
   - Giám sát 16 trường sức khỏe nguồn (`HEALTHY`, `DEGRADED`, `FAILED`, `STALE`, `BLOCKED`, `NOT_VERIFIED`) và thực thi chuỗi nguồn dự phòng (`Telegram` → `RSS/HTML/API` → `Google News site:...`) kèm telemetry `configured / attempted / succeeded`.
   - Tích hợp nguồn dữ liệu kinh tế có cấu trúc: **GDCE** (`gdce_stats.py`), **World Bank Cambodia News API** (`wb_news.py`), **UN Comtrade** (`comtrade_stats.py`, tách riêng dữ liệu năm, không bịa dữ liệu tháng).
2. **Bộ lọc đa tầng & Chống trùng 3 cấp (`filter_rules.py`, `ai_pipeline.py`, `economic_audit.py`):**
   - Hỗ trợ đa ngôn ngữ (Khmer, Thái, Trung, Anh, Việt) với cổng tiền xử lý xác định, bảo vệ tin kinh tế/biên giới/Mekong chiến lược và loại tin hành chính định kỳ.
   - Phân biệt **Sự kiện lớn**, **Diễn biến mới** và **Cập nhật** để không loại nhầm diễn biến mới thuộc cùng hội nghị/thỏa thuận/dự án.
   - Cache AI bền vững (TTL 48 giờ, gắn `AI_PROMPT_VERSION`).
3. **Cambodia Economic Intelligence (`economic_intelligence.py`, R&D-10):**
   - Theo dõi các chỉ số từ **MEF, GDCE, NBC, CDC, ADB, World Bank, IMF, UN Comtrade** với phân tách kỳ nghiêm ngặt (`monthly`, `ytd`, `quarterly`, `annual`, `event`).
   - Tự động phát hiện kỳ mới, điều chỉnh số liệu, chuyển giai đoạn khoản vay/FDI (`approved → signed → disbursed`) và cảnh báo thiếu dữ liệu.
   - Có luồng `is_structured_economic_fasttrack` độc lập với AI cho các công bố kinh tế chính thức đã xác minh.
4. **AI Resilience & Hàng đợi kiểm tra (`bot.py`):**
   - Chuỗi dự phòng đa nhà cung cấp: **Gemini → Groq → Cerebras → OpenRouter → Cloudflare Workers AI**.
   - Phân tầng ưu tiên **A / B / C** trước khi gọi AI và giữ tin chưa đánh giá trong hàng đợi `ai_review` (tối đa 1.500 mục, thử lại tối đa 1 lần/15 phút, TTL 24 giờ) kèm giám sát trạng thái provider và độ tuổi hàng đợi.
5. **Event Store Shadow Mode & Event Intelligence Replay (`event_store*.py`, `event_intelligence.py`):**
   - Ghi quan sát bất đồng bộ khi cấu hình `NEWSBOT_EVENT_STORE_SHADOW_DB`, tách biệt hoàn toàn khỏi luồng lọc/gửi production.
   - Hỗ trợ đọc chỉ-đọc từ shadow DB, tổng hợp timeline 4 giai đoạn sự kiện (`initial_detection` → `details_added` → `agreement_signed` → `completed`/`disrupted`) và chạy `event_shadow_replay_report()` đối chiếu với bộ lọc trùng hiện tại.
6. **Autonomous News Intelligence (`autonomous_intelligence.py`):**
   - Tự đánh giá giá trị nguồn dựa trên tỷ lệ giữ/loại và sức khỏe nguồn (`score_sources_by_value`), phát hiện lỗ hổng độ phủ, đề xuất nguồn mới đã kiểm chứng và xuất báo cáo tự kiểm định (`autonomous_quality_audit()`, tắt/bật an toàn qua `NEWSBOT_AUTONOMOUS_AUDIT`).
7. **Cambodia OSINT Intelligence Platform (GĐ 1–10, `intelligence_db.py`, `entity_graph.py`, `strategic_intelligence.py`, `early_warning.py`, `osint_assistant.py`):**
   - **Persistent Intelligence DB (`intelligence_db.py`):** SQLite WAL + FTS5 lưu dài hạn 9 bảng cốt lõi (`source`, `article`, `event`, `entity`, `entity_alias`, `claim`, `evidence`, `timeline`, `assessment`, `relation`) cùng chuỗi kinh tế & cảnh báo sớm, ghi bất đồng bộ qua `intelligence_ingest.py` khi bật `NEWSBOT_INTELLIGENCE_DB` (Actions lưu snapshot trên nhánh `intelligence-state` của `newsbot-ops`).
   - **Event, Entity Graph & Strategic Intelligence:** gộp sự kiện đa ngôn ngữ + phân loại 7 lớp diễn biến, đồ thị thực thể có bằng chứng bắt buộc (`evidence_id` + `article_id`), kiểm chứng chéo theo `independence_group` và phát hiện mâu thuẫn lập trường.
   - **Early Warning & OSINT Assistant:** cảnh báo sớm 4 cấp (`Theo dõi` → `Khẩn cấp`) và truy xuất hỏi-đáp có trích dẫn nguồn qua CLI (`scripts/osint_ask.py`) hoặc lệnh Telegram `/hoi`, `/sukien`, `/chuthe`, `/canhbao`, `/baocao`.

---

## Bước 1 – Tạo bot Telegram (2 phút)

1. Mở Telegram, tìm **@BotFather** → bấm **Start**.
2. Gõ `/newbot` → đặt tên (vd: `Tin Nóng Của Nghĩa`) → đặt username kết thúc bằng `bot` (vd: `ten_bot_cua_ban_bot`).
3. BotFather gửi lại một **token** dạng `123456789:AAH...` → lưu lại.

## Bước 2 – Lấy API key Gemini miễn phí (1 phút)

1. Vào **https://aistudio.google.com/apikey**, đăng nhập Gmail.
2. Bấm **Create API key** → sao chép key (dạng `AIza...`).

> Gói miễn phí đủ dùng vì bot tóm tắt 8 bài trong 1 lần gọi. Không có key thì bot vẫn chạy, chỉ hiện mô tả gốc của bài thay vì tóm tắt AI.

## Chạy 24/7 trên máy chủ riêng (VPS) – khuyên dùng

1. Thuê một **VPS Ubuntu 24.04** (bot cần Python 3.11 trở lên; Ubuntu 22.04 chỉ có 3.10), cấu hình 1 CPU / 1 GB RAM là đủ (nên chọn máy chủ đặt tại Việt Nam). Nhà cung cấp sẽ gửi **IP**, tài khoản **root** và **mật khẩu**.
2. **Đóng cửa sổ đen** của bot trên máy tính.
3. Nháy đúp **`DUA_LEN_MAY_CHU.bat`** → nhập IP → nhập mật khẩu máy chủ 2 lần (gõ mật khẩu sẽ không hiện chữ, cứ gõ rồi Enter).
4. Chờ 2–4 phút đến khi hiện **"HOAN TAT"**. Xong – tắt máy tính thoải mái, bot vẫn chạy và tự khởi động lại nếu lỗi.

Cập nhật bản mới: chép file mới vào thư mục rồi chạy lại `DUA_LEN_MAY_CHU.bat` (dữ liệu theo dõi trên máy chủ được giữ nguyên). Lệnh quản lý: xem `deploy/QUAN_LY_MAY_CHU.txt`.

## Bước 3 – Cho bot chạy 24/7

### Cách A (khuyên dùng): GitHub Actions – miễn phí, chạy cả khi tắt máy

1. Tạo tài khoản tại **https://github.com** (nếu chưa có).
2. Bấm **New repository** → đặt tên `newsbot` → chọn **Public** → **Create repository**.
   *(Repo Public được chạy GitHub Actions không giới hạn phút miễn phí; token và API key vẫn được giấu trong Secrets. Tuy vậy, với repo Public thì **ai cũng xem được log và tải được artifact** của các lần chạy: sổ quyết định `decisions.jsonl` và log có thể chứa ID chat/nhóm Telegram. Workflow đã che ID trong log và chỉ giữ artifact 3 ngày, nhưng **khuyên dùng repo Private** nếu hạn mức phút miễn phí của tài khoản đủ dùng — phiên chạy liên tục tốn rất nhiều phút.)*
3. Trong trang repo vừa tạo, bấm **uploading an existing file** → giải nén `NewsBot.zip` rồi **kéo toàn bộ nội dung** (gồm cả thư mục `.github`) vào → **Commit changes**.
4. Vào **Settings → Secrets and variables → Actions → New repository secret**, tạo các secret bắt buộc:
   - `TELEGRAM_BOT_TOKEN` = token ở Bước 1
   - `GEMINI_API_KEY` = key ở Bước 2
   - `NEWS_CHAT_ID` = ID nhóm Telegram nhận tin (workflow dừng nếu thiếu, để không gửi nhầm vào chat cá nhân)
   - `NEWSBOT_STATE_TOKEN` = token GitHub (fine-grained) chỉ cấp cho repo riêng tư `newsbot-ops`, quyền **Contents: Read and write** (xem lưu ý bên dưới)
   - Tuỳ chọn: `ALLOWED_USERS`, `GROQ_API_KEY`, `CEREBRAS_API_KEY`, `OPENROUTER_API_KEY`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `YOUTUBE_API_KEY`, `APPS_PROXY_URL`, `APPS_PROXY_KEY`
5. Vào tab **Actions** → bấm nút bật Actions nếu được hỏi → chọn **NewsBot** ở cột trái → **Run workflow**.
6. Mở Telegram, tìm bot của bạn → gõ `/start` → `/bat`. Xong!

Từ giờ GitHub cứ 5 phút xếp sẵn một phiên kế tiếp; mỗi phiên chạy tối đa 330 phút (chạy tay: 55 phút) nối tiếp nhau, chỉ một phiên chạy cùng lúc. Bot nghỉ từ 16:15 đến 20:00 giờ VN (trong khung này lịch không khởi động phiên), 20:00 mở lại phiên quét đêm. Lúc chuyển phiên có thể trễ vài phút; lệnh bạn gõ lúc đó sẽ được xử lý ngay khi phiên mới bắt đầu.

> Lưu ý: với GitHub Actions, trạng thái vận hành được lưu trong repository riêng tư `newsbot-ops`, không lưu trong repository mã nguồn công khai. Cần cấu hình Actions secret `NEWSBOT_STATE_TOKEN` có quyền Contents Read/Write trên repository riêng tư này trước khi bật workflow. Chỉ dùng **một** token Read/Write này cho mọi workflow: NewsBot cần ghi để lưu state; các workflow kiểm tra (Private state access check, Watchdog, DailyReport) dùng cùng secret nhưng chỉ đọc. Giới hạn token đúng một repo `newsbot-ops` và đặt hạn dùng. Với VPS, file state vẫn được lưu cục bộ trên máy chủ.

### Cách B: Chạy trên máy tính Windows

1. Cài Python tại **https://www.python.org/downloads/** (nhớ tick **Add python.exe to PATH**).
2. Nháy đúp **`run_windows.bat`** → lần đầu nó mở Notepad để bạn dán token và API key vào file `.env` → lưu lại → nháy đúp `run_windows.bat` lần nữa.
3. Muốn bot tự chạy khi mở máy: nhấn `Win + R` → gõ `shell:startup` → tạo **shortcut** của `run_windows.bat` vào thư mục đó.

⚠️ Chỉ chạy **một** nơi (GitHub **hoặc** máy tính). Chạy cả hai cùng lúc Telegram sẽ báo lỗi xung đột.

---

## Cách dùng trong Telegram

Bot không có bàn phím nút. Mọi thao tác bằng lệnh gõ trong **chat riêng** với bot (bot không trả lời trong nhóm). Tin Campuchia tự về nhóm `NEWS_CHAT_ID` và chat của chủ bot khi bot đang bật.

| Lệnh | Tác dụng |
|---|---|
| `/start` | Xem hướng dẫn ngắn |
| `/bat` · `/tat` | Bật / tắt việc gửi tin |
| `/theodoi <chủ đề>` | Theo dõi tạm thời một chủ đề (cũng gõ được `Theo dõi <chủ đề>`), tối đa 10 chủ đề, mỗi chủ đề tối đa 160 ký tự |
| `/ngungtheodoi <chủ đề>` | Bỏ theo dõi (cũng gõ được `Ngừng theo dõi <chủ đề>`) |
| `/dangtheodoi` | Xem các chủ đề đang theo dõi tạm thời |
| `/lich` | Lịch sự kiện 7 ngày tới |
| `/imlang` | Các nguồn im lặng quá 48 giờ |
| `/hoi <câu hỏi>` · `/sukien <từ khóa>` | Tra kho tin; không bật kho OSINT thì tra trong các tin bot đã gửi |
| `/chuthe` · `/canhbao` · `/baocao` · `/doichieu` | Tra kho tri thức OSINT; chỉ chạy khi phiên bật `NEWSBOT_INTELLIGENCE_DB` |

**Chấm tin bằng biểu tượng:** chủ bot thả 👎 lên một tin gửi lẻ để đánh dấu rác hoặc trùng, thả ❤ cho tin quan trọng. Bỏ thả thì xóa nhãn. Nhãn này dùng cho lần soát tin hằng ngày (`scripts/soat_prep.py`). Bấm vào nút Rác/Trùng cũ trên tin đã gửi trước đây chỉ gỡ nút đó đi.

**Hàng đợi sáng:** từ 16:00 đến trước 06:00 (giờ VN) bot chỉ thu thập và giữ tin trong hàng đợi; từ 06:00 phát hàng đợi rồi gửi tin mới ngay. Một lượt quá `MAX_PER_CYCLE` tin (mặc định 40) thì phần dư gửi thành một danh sách gọn.

**Lọc trước khi gửi:** cổng lọc theo luật → AI loại tin lạc đề → chống trùng (tiêu đề, AI, tin đã gửi trong 72 giờ) → gộp tin cùng sự kiện (nhiều báo đưa cùng một chuyện chỉ gửi một tin, trừ khi có diễn biến mới; tắt bằng `EVENT_MERGE=0`).

**🏛 Nguồn chính thức:** bài của cơ quan Campuchia (pressocm.gov.kh, mfaic.gov.kh, Bộ Quốc phòng, MEF, NBC, GDCE, CDC, Quốc hội, AKP…) và bài có chữ សេចក្តីថ្លែងការណ៍ / សេចក្តីប្រកាសព័ត៌មាន / statement được ưu tiên.

**📣 Kênh Telegram công khai** (danh sách trong `sources.py`) được đọc qua `t.me/s/<tên>`, không cần tài khoản phụ, chạy được cả trên GitHub Actions. Muốn đọc bằng tài khoản Telegram phụ thì chỉ làm được khi chạy trên máy/VPS, vì workflow GitHub Actions `newsbot.yml` không truyền `TG_API_ID`, `TG_API_HASH`, `TG_SESSION` cho bot:

1. Vào my.telegram.org (đăng nhập tài khoản phụ) → API development tools → tạo app → chép api_id, api_hash.
2. Thêm vào file `.env`: `TG_API_ID=...` và `TG_API_HASH=...`
3. Tắt bot → nháy đúp `DANG_NHAP_TELEGRAM.bat` → nhập số điện thoại tài khoản phụ + mã Telegram gửi về → chạy lại bot.

## Ai được dùng bot

Bot là bot riêng. Chủ bot là `TELEGRAM_OWNER_ID` nếu có đặt; trên GitHub Actions (workflow chỉ truyền `ALLOWED_USERS`) chủ bot là ID nhỏ nhất trong `ALLOWED_USERS`. Chạy trên máy/VPS mà không đặt cả hai thì người đầu tiên gõ `/start` trong chat riêng thành chủ bot, nên hãy đặt `TELEGRAM_OWNER_ID`. Muốn thêm người dùng, đặt ID Telegram của họ vào `ALLOWED_USERS`. Người lạ nhắn bot chỉ nhận câu "Bot riêng, chưa mở cho người ngoài."

## Đổi ảnh đại diện bot

Tên bot **3X – Săn tin nóng** được đặt tự động khi chạy. Ảnh đại diện thì Telegram chỉ cho đặt qua BotFather:

1. Mở **@BotFather** → gõ `/setuserpic` → chọn bot của bạn.
2. Gửi ảnh `assets/3X_avatar.png` (gửi dạng **ảnh**, không gửi dạng file).

---

## Khi báo chặn bot – bot xử lý thế nào?

Bot lấy tin qua **2 đường song song** nên một báo chặn không làm sót tin:

1. **RSS trực tiếp** của báo – kênh các báo mở sẵn cho phần mềm đọc tin, nhanh nhất.
2. **Google News** – Google đã thu thập sẵn tin từ hàng trăm báo (kể cả báo chặn bot hoặc không có RSS). Bot chỉ giữ bài của báo chính thống.

Khi một nguồn từ chối (lỗi 403/429, trả về trang xác minh "bạn có phải người không"…), bot tự động:

- **Lùi lại** không truy cập nguồn đó một thời gian (5 phút → 10 → 20 … tối đa 6 giờ) thay vì gõ cửa liên tục, tránh bị chặn nặng hơn.
- **Chuyển sang lấy tin báo đó qua Google News** (truy vấn `site:tenbao.vn`) cho đến khi RSS hoạt động lại.
- Nếu không đọc được toàn văn bài, AI **tóm tắt từ phần mô tả** – tin vẫn được gửi đầy đủ.
- Nguồn lỗi quá 3 giờ → **nhắn cảnh báo cho chủ bot**. Gõ `/imlang` để xem các nguồn im lặng quá 48 giờ.

Bot cũng "lịch sự" để ít bị chặn: tự giới thiệu là trình đọc RSS, tối đa 2 kết nối cùng lúc tới một báo, chỉ tải lại khi báo có tin mới, và tôn trọng file `robots.txt` khi đọc toàn văn.

> Bot **không** vượt captcha, tường phí hay cơ chế chống bot của báo – việc đó vi phạm điều khoản của báo và dễ gặp rắc rối pháp lý. Thay vào đó, bot có nhiều đường lấy tin hợp lệ nên vẫn đủ tin.
>
> Mẹo: một số báo Việt Nam hạn chế truy cập từ máy chủ nước ngoài. Khi làm cho khách, nên thuê **VPS đặt tại Việt Nam** (khoảng 100–200 nghìn/tháng) để RSS trực tiếp hoạt động tốt nhất.

---

## Tuỳ chỉnh (không bắt buộc)

- **Thêm/bớt báo, thêm chủ đề**: sửa `sources.py` (dán link RSS vào `feeds`, hoặc thêm `site:tenbao.vn` vào `gnews`).
- **Danh sách báo chính thống** cho kết quả Google News: `TRUSTED_DOMAINS` trong `sources.py`.
- **Các thông số khác** (đặt trong `.env` hoặc phần `env:` của file `.github/workflows/newsbot.yml`):
  - `CHECK_INTERVAL` – số giây giữa 2 lần quét (mặc định 60).
  - `MAX_AGE_HOURS` – chỉ gửi bài trong N giờ gần nhất (mặc định 12).
  - `INIT_COUNT` – số tin gửi ngay khi vừa theo dõi chủ đề mới (mặc định 5).
  - `MAX_PER_CYCLE` – quá số tin này trong 1 lượt thì gộp phần dư thành danh sách (mặc định 40).
  - `LINK_PREVIEW=1` – hiện ảnh xem trước của bài.
  - `ALLOWED_USERS` – ID Telegram được phép dùng bot (xem mục "Ai được dùng bot").

---

**Ghi chú cho nhà phát triển:**
- Hồ sơ kỹ thuật R&D-10 (Cambodia Economic Intelligence) và các nâng cấp P0 / AI Resilience: `docs/RND10_CAMBODIA_ECONOMIC_INTELLIGENCE_SPEC.md`.
- Kiến trúc mục tiêu, phân tích khoảng trống và kế hoạch phát triển 2026–2028+: `docs/NEWSBOT_TARGET_ARCHITECTURE.md`, `docs/NEWSBOT_CAPABILITY_GAP_ANALYSIS.md`, `docs/NEWSBOT_MASTER_DEVELOPMENT_PLAN.md`.
- Phần Event Store và A1 (nhánh PR219): `docs/archive/PR219_HANDOVER_2026-12-07.md`.
- Kiểm thử cục bộ: chạy `ruff check .`, `python scripts/eval_rnd108_live.py --dry-run`, `python scripts/osint_ask.py --eval-event-golden` và `python -m pytest -q`.

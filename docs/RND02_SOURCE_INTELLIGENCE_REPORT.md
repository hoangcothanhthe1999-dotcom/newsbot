# BÁO CÁO NGHIỆM THU R&D-02 – SOURCE INTELLIGENCE
**Hệ thống:** Telegram Newsbot (`hoangcothanhthe1999-dotcom/newsbot`)  
**Nhánh Staging:** `feat/rnd02-source-intelligence`  
**Đơn vị thực hiện:** Ge  
**Ngày thực hiện:** 2026-12-13 (UTC+7)  
**Nguyên tắc:** Ưu tiên miễn phí – Staging first – Production NO-GO nếu chưa được Boss phê duyệt.

---

## 1. R&D-02 Source Intelligence Report (Báo cáo tổng thể)

### 1.1. Đầu vào từ R&D-01 & Mục tiêu R&D-02
Kế thừa trực tiếp kết quả **R&D-01 – Detection Audit** (`RND01_DETECTION_AUDIT_REPORT.md`) và 3 commit vá nền tảng trên `fix/rnd01-audit-remediation` (`0afdcde`, `9a0f675`, `8aea518`), R&D-02 tập trung giải quyết 7 câu hỏi cốt lõi về nguồn tin:
1. Nguồn nào đang hoạt động (`HEALTHY`).
2. Nguồn nào đang gặp lỗi (`FAILED`) hoặc ngừng cập nhật bất thường (`STALE`).
3. Nguồn nào chỉ thu thập được một phần (`DEGRADED`).
4. Nguồn nào bị chặn (`BLOCKED`) hoặc thay đổi cấu trúc/cần kiểm chứng (`NOT_VERIFIED`).
5. Nguồn dự phòng thay thế khi nguồn chính gặp sự cố (`FALLBACK_CHAINS`).
6. Lĩnh vực nào còn thiếu nguồn quan trọng (`Coverage Matrix`).
7. Khả năng truy nguyên URL gốc, thời điểm công bố và phân biệt tin chính thức vs báo chí vs nhận định (`Provenance`).

### 1.2. Kết quả nổi bật
- **Xây dựng module `source_intelligence.py` (miễn phí 100%, không dùng API trả phí):** chuẩn hóa **Source Registry** (`131` nguồn cấu hình: `P1=75`, `P2=8`, `P3=3`, `P4=45`), **Health Monitoring** 16 trường với 6 trạng thái chuẩn (`HEALTHY`, `DEGRADED`, `FAILED`, `STALE`, `BLOCKED`, `NOT_VERIFIED`), **Fallback Chains** cho `21` nguồn trọng yếu, **Source Verification & Provenance**, và **Coverage Matrix** cho `9` nhóm chủ đề.
- **Khắc phục lỗ hổng kỹ thuật trong `bot.py`:**
  - `fetch_many()` được bọc cô lập lỗi từng luồng (`try/except`) để lỗi bất ngờ của một nguồn không làm sập toàn bộ vòng thu thập của các nguồn khác.
  - `mark_fail()` cập nhật trần cooldown cho `gdelt:cambodia` ở mức `3600s` (1 giờ) đối với lỗi tạm thời (timeout/5xx), giữ trần `6 giờ` cho `HTTP 429` / chặn chủ động.
  - `mark_ok()` hỗ trợ ghi nhận `last_published_item` phục vụ theo dõi tần suất cập nhật thực tế.
  - Bổ sung `bot.source_intelligence_report()` xuất báo cáo 16 trường / 6 trạng thái từ `STATE["health"]`.
- **Kiểm tra thực tế (Live Probe) `69` mục tiêu P1–P4** (tôn trọng `robots.txt`, không bypass 403/WAF): xác nhận các kênh Telegram chính thức (`@mefcambodia`, `@MFAICNEWS`, `@moi_news`, `@modgovkhm`, `@ncctcambodia`, `@TheAKP`, `@ministryofinformation`) và báo chí (`@freshnewsasia`, `@khmertimesbreakingnews`, `@thephnompenhpost`, `@kiripostmedia`, `@kiripostkhmer`, `@RFI_Km`) đang hoạt động tốt để bù cho các website bị `robots_http_403` / WAF.

---

## 2. Source Registry (Danh mục nguồn & phân loại)

Tổng số nguồn được kiểm kê từ `sources.py` + discovery/API: **131 nguồn**.

| Phân loại | Số lượng | Chi tiết |
|---|---:|---|
| **Theo mức ưu tiên** | **131** | `P1`: 75 \| `P2`: 8 \| `P3`: 3 \| `P4`: 45 |
| **Theo loại nguồn (`source_type`)** | **131** | `official`: 84 \| `press`: 43 \| `aggregator`: 3 (`ODC`, `GDELT`, `UN Comtrade`) \| `intermediary`: 1 (`px:docho`) |
| **Theo phương thức (`collection_method`)** | **131** | `html_page`: 92 \| `telegram_web`: 25 \| `rss`: 9 \| `json_api`: 3 \| `gdce_api`: 1 \| `proxy`: 1 |

---

## 3. Source Health Report (Kết quả kiểm tra thực tế Live Probe P1–P4)

Kiểm tra thực tế bằng `probe_rnd02.py` (ngày 2026-12-13, tôn trọng `robots.txt`, timeout `15s`, không gửi Telegram):

### 3.1. Nhóm P1 – Cơ quan chính thống Campuchia (38 mục tiêu kiểm tra)
| Nguồn | Phương thức | Trạng thái | HTTP / Chi tiết | Ghi chú / Dự phòng |
|---|---|---|---|---|
| `AKP_RSS` (`akp.gov.kh/rss.xml`) | `rss` | **HEALTHY** | `200` \| 50 entries | RSS hoạt động tốt dù run R&D-01 trên runner từng ghi 0/2 |
| `AKP_HOME` / `AKP_BIZ` / `@TheAKP` | `html_page` / `telegram_web` | **HEALTHY** | `200` \| 22 links / 16 links / 4 posts | Đa kênh đồng bộ |
| `GDCE` (`customs.gov.kh`) | `html_page` | **HEALTHY** | `200` \| 8 links | `stats.customs.gov.kh` bị `HTTP 403` từ IP cục bộ (cần theo dõi trên runner) |
| `MOC` (`moc.gov.kh`) | `html_page` | **HEALTHY** | `200` \| 19 links | Hoạt động bình thường |
| `MOD` (`mod.gov.kh`) & `@modgovkhm` | `html_page` / `telegram_web` | **HEALTHY** | `200` \| 72 links / 3 posts | Đã loại `/comments/feed/` từ R&D-01 |
| `NIS` (`nis.gov.kh`) | `html_page` | **HEALTHY** | `200` \| 39 links (2 RSS tags) | Hoạt động bình thường |
| `PressOCM` (`pressocm.gov.kh`) | `html_page` | **HEALTHY** | `200` \| 36 links (2 RSS tags) | Hoạt động bình thường |
| `InfoGov` (`info.gov.kh`) & `@ministryofinformation` | `html_page` / `telegram_web` | **HEALTHY** | `200` \| 18 links / 10 posts | Hoạt động bình thường |
| `MAFF`, `Tax`, `MOWA`, `Inspection`, `NAC`, `ODC_GOV` | `html_page` | **HEALTHY** | `200` \| 10–88 links | Đều đọc được trực tiếp |
| `NCDM` (`ncdm.gov.kh/public/news`) | `html_page` | **HEALTHY** | `200` \| 203 links | `@ncdmcambodia` `DEGRADED` (0 text posts — chủ yếu ảnh) |
| `@mme` (`mmecambodiaofficial`), `@mptc` (`mptcgovkh`), `@HunManet` | `telegram_web` | **HEALTHY** | `200` \| 1–10 posts | Hoạt động bình thường |
| `MEF` (`mef.gov.kh`) & `DataEF` (`data.mef.gov.kh`) | `html_page` / `json` | **BLOCKED** | `robots_http_403` | Dự phòng `@mefcambodia` (**HEALTHY**, 10 posts) + `ODC_GOV` + `gnews` |
| `MFAIC` (`mfaic.gov.kh`) | `html_page` | **BLOCKED** | `200` WAF Request Rejected | Dự phòng `@MFAICNEWS` (**HEALTHY**, 3 posts) + `gnews` |
| `Interior` (`interior.gov.kh/en`) | `html_page` | **BLOCKED** | `HTTP 403` | Dự phòng `@moi_news` (**HEALTHY**, 10 posts) + `gnews` |
| `NBC` (`nbc.gov.kh`) | `html_page` | **BLOCKED** | `robots_http_403` (IP cục bộ) | Dự phòng `gnews site:nbc.gov.kh` + `@TheAKP` |
| `CDC_HOME` & `CDC_NEWS` (`cdc.gov.kh`) | `html_page` | **BLOCKED** | `robots_http_520` (Cloudflare) | Dự phòng `gnews site:cdc.gov.kh` |
| `Senate` (`senate.gov.kh`) | `html_page` | **BLOCKED** | `200` WAF Request Rejected | Dự phòng `gnews site:senate.gov.kh` |
| `NCCT` (`ncct.gov.kh`) | `html_page` | **DEGRADED** | `200` \| 0 HTML links | Dự phòng `@ncctcambodia` (**HEALTHY**, 8 posts) |

### 3.2. Nhóm P2 – Tổ chức tài chính & quốc tế (8 mục tiêu kiểm tra)
| Nguồn | Phương thức | Trạng thái | HTTP / Chi tiết | Ghi chú |
|---|---|---|---|---|
| `ADB_RSS` (`feeds.feedburner.com/adb_news`) | `rss` | **HEALTHY** | `200` \| 20 entries | Bù cho `adb.org/where-we-work/cambodia` (`robots_http_403`) |
| `WB_KHM` (`worldbank.org/en/country/cambodia`) | `html_page` | **HEALTHY** | `200` \| 14 links | Hoạt động bình thường |
| `WB_API` (`search.worldbank.org/api/v2/news`) | `json_api` | **HEALTHY** | `200` \| 6 records | API JSON miễn phí, có timestamp & URL gốc |
| `IMF_KHM` (`imf.org/en/Countries/KHM`) | `html_page` | **HEALTHY** | `200` \| 6 links | `IMF_RSS` (`/en/News/RSS?Language=ENG`) trả `HTTP 404` (**FAILED**) |
| `AIIB_PROJ` (`aiib.org/en/projects/list/index.html`) | `html_page` | **HEALTHY** | `200` \| 110 links | `AIIB_NEWS` 0 links (**DEGRADED**, JS-rendered) |

### 3.3. Nhóm P3 – Cơ sở dữ liệu khu vực & quốc tế (4 mục tiêu kiểm tra)
| Nguồn | Phương thức | Trạng thái | HTTP / Chi tiết | Ghi chú |
|---|---|---|---|---|
| `ASEAN_RSS` (`asean.org/category/news/feed/`) | `rss` | **HEALTHY** | `200` \| 10 entries | Hoạt động bình thường |
| `UN_Comtrade_API` (`comtradeapi.un.org/public/v1/preview/...`) | `json_api` | **HEALTHY** | `200` \| 500 records | API preview công khai miễn phí cho dữ liệu thương mại Campuchia |
| `GDELT_API` (`api.gdeltproject.org/api/v2/doc/doc`) | `json_api` | **BLOCKED** | `HTTP 429` | Rate-limit; giải thích tình trạng cooldown ở R&D-01 |
| `ASEANstats` (`data.aseanstats.org`) | `html_page` | **BLOCKED** | `ConnectionError` | Không kết nối được tại thời điểm kiểm tra |

### 3.4. Nhóm P4 – Báo chí & Phát hiện bổ trợ (19 mục tiêu kiểm tra)
- **HEALTHY (16/19):** `BangkokPost_RSS` (10), `NationThailand` (16), `PhnomPenhPost` (118) & `@thephnompenhpost` (10), `Cambodianess` (56), `CamboJANews` (24), `KampucheaThmey` (72), `KohSantepheap` (63) & `@kohsantepheapdaily` (10), `CNC` (19), `@freshnewsasia` (10), `@freshnewsinternational` (10), `@khmertimesbreakingnews` (10), `@kiripostmedia` (8), `@kiripostkhmer` (10), `@RFI_Km` (10).
- **BLOCKED (3/19):** `FreshNews_KH` (`robots_http_403`), `KhmerTimes` (`robots_http_403`), `ThmeyThmey` (`HTTP 403`). Đều có Telegram/Google News fallback.

---

## 4. Source Coverage Matrix (Ma trận mức độ bao phủ)

Tính toán tự động từ `source_intelligence.build_coverage_matrix()`:

| Nhóm chủ đề | Tổng nguồn | Chính thống | Báo chí | Phương thức | Khoảng trống phát hiện (`missing_expected_domains`) | Rủi ro |
|---|---:|---:|---:|---|---|---|
| `macro_economy` | 9 | 8 | 0 | `html_page`, `json_api` | `adb.org` (đang dùng RSS FeedBurner) | MEDIUM |
| `trade_customs` | 6 | 5 | 0 | `gdce_api`, `html_page`, `json_api` | `asean.org` | MEDIUM |
| `fiscal_budget` | 5 | 4 | 0 | `html_page` | `data.mef.gov.kh` (`robots_http_403`), `imf.org` | MEDIUM |
| `investment_fdi` | 3 | 3 | 0 | `html_page` | `moc.gov.kh`, `aiib.org`, `adb.org` | MEDIUM |
| `development_finance` | 5 | 4 | 1 | `html_page`, `json_api`, `rss`, `telegram_web` | `adb.org`, `imf.org`, `aiib.org` | MEDIUM |
| `defense_border` | 10 | 10 | 0 | `html_page`, `rss` | `mfa.go.th`, `nsc.go.th` | MEDIUM |
| `diplomacy` | 9 | 9 | 0 | `html_page`, `rss`, `telegram_web` | *(không)* | LOW |
| `scam_trafficking` | 6 | 6 | 0 | `html_page`, `telegram_web` | `interior.gov.kh` (`403` -> bù `@moi_news`), `dsi.go.th` | MEDIUM |
| `legislation_personnel` | 10 | 9 | 1 | `html_page`, `telegram_web` | *(không)* | LOW |

**Nguy cơ bỏ lọt:**
- **CDC (`cdc.gov.kh`):** Nếu Cloudflare trả `520` kéo dài, tin phê duyệt QIP/FDI mới có nguy cơ chậm, phụ thuộc `gnews site:cdc.gov.kh` và báo chí.
- **DataEF (`data.mef.gov.kh`):** `robots_http_403` ngăn truy cập tự động; dữ liệu ngân sách/nợ công chi tiết phải dựa vào `@mefcambodia` và báo cáo IMF/WB.
- **AIIB (`aiib.org`):** Trang tin tức dùng JS (`0 links`), hiện chỉ có qua `gnews site:aiib.org` (chưa có nguồn trực tiếp cho riêng Campuchia).

---

## 5. Fallback Registry (Danh sách nguồn dự phòng)

Đã mã hóa trong `source_intelligence.FALLBACK_CHAINS` (`21` chuỗi dự phòng):
- **MEF (`mef.gov.kh`)** → `tgch:mefcambodia` (`official`) → `ODC` (`aggregator`) → `gnews:site:mef.gov.kh` (`official`)
- **MFAIC (`mfaic.gov.kh`)** → `tgch:MFAICNEWS` (`official`) → `gnews:site:mfaic.gov.kh` (`official`)
- **Interior (`interior.gov.kh/en`)** → `tgch:moi_news` (`official`) → `gnews:site:interior.gov.kh` (`official`)
- **MOD (`mod.gov.kh`)** → `tgch:modgovkhm` (`official`) → `gnews:site:mod.gov.kh` (`official`)
- **AKP (`akp.gov.kh`)** → `rss:akp.gov.kh/rss.xml` (`official`) → `tgch:TheAKP` (`official`)
- **NCCT (`ncct.gov.kh`)** → `tgch:ncctcambodia` (`official`) → `gnews:site:ncct.gov.kh` (`official`)
- **ADB (`adb.org/where-we-work/cambodia`)** → `feeds.feedburner.com/adb_news` (`official`) → `gnews:site:adb.org` (`official`)
- **World Bank (`worldbank.org/en/country/cambodia`)** → `api:worldbank_cambodia` (`official`) → `gnews:site:worldbank.org` (`official`)
- **Báo chí bị chặn (`Fresh News`, `Khmer Times`, `Phnom Penh Post`, `Kiripost`)** → Kênh Telegram chính thức tương ứng (`trust="press"`, không đánh đồng với `official`) → `gnews:site:<domain>`.

---

## 6. Technical Change Log

1. [source_intelligence.py](file:///C:/AI-Hub/worktrees/newsbot-project220-staging/source_intelligence.py) *(mới)*:
   - `build_source_registry()`, `classify_access_status()`, `evaluate_source_health()`, `build_health_report()`, `resolve_fallback_plan()`, `classify_content_nature()`, `build_provenance()`, `build_coverage_matrix()`, `redact_secret_text()`.
2. [bot.py](file:///C:/AI-Hub/worktrees/newsbot-project220-staging/bot.py):
   - `mark_ok()`: thêm tham số tùy chọn `last_published_item=None`.
   - `mark_fail()`: áp dụng trần cooldown `3600s` cho lỗi tạm thời của `gdelt:cambodia` (giữ `6h` cho `429`/chặn chủ động).
   - `fetch_many()`: bọc `try/except` trong `get(u)` để lỗi bất ngờ ở một nguồn không làm gián đoạn các nguồn còn lại.
   - `source_intelligence_report()`: xuất báo cáo sức khỏe 16 trường / 6 trạng thái.
3. [tests/test_rnd02_source_intelligence.py](file:///C:/AI-Hub/worktrees/newsbot-project220-staging/tests/test_rnd02_source_intelligence.py) *(mới)*:
   - 8 test unit & integration cho Registry, Health 6 trạng thái, Redaction, Fallback trust separation, Provenance, Coverage Matrix, `gdelt:cambodia` cooldown, và fault isolation trong `fetch_many()`.
4. **Không thay đổi:** `event_store*.py` (PR #219), định dạng tin gửi Telegram, `state.json` Production, Secrets, lịch chạy `.github/workflows/`.

---

## 7. Test Report & Evidence Package

| Loại kiểm thử | Phạm vi | Kết quả | Ghi chú |
|---|---|---|---|
| **Ruff (`ruff check .`)** | Toàn bộ repo Staging | **PASS** | 0 lỗi |
| **Unit & Integration (`pytest`)** | `test_rnd02_source_intelligence.py`, `test_source_health.py`, `test_source_health_monitoring.py`, `test_rnd01_remediation.py`, `test_project220_economic_upgrade.py` | **96 passed** | Chạy sau edit cuối cùng |
| **PR #219 Regression (`pytest -k event_store`)** | Toàn bộ test `event_store*` | **411 passed, 1 skipped** | Không sửa file `event_store*.py` (1637 deselected) |
| **Live Source Probe (`probe_rnd02.py`)** | 69 mục tiêu P1–P4 | **Hoàn tất** | Lưu tại [probe_rnd02_results.json](file:///C:/Users/ADMIN/.gemini/antigravity/brain/5e4e572c-6e55-4b9c-adcd-cc0dae3cf637/scratch/probe_rnd02_results.json) |
| **Production Runtime Verification** | Production run | **NOT RUN** | Tuân thủ quy định không chạm Production |

---

## 8. Ge Self-Review & Next R&D Proposal

### 8.1. Ge Self-Review
- **Đạt tiêu chí nghiệm thu R&D-02 trên Staging:** Có Source Registry (`131` nguồn), kiểm tra thực tế `69` mục tiêu P1–P4, cơ chế Health 16 trường / 6 trạng thái phân biệt rõ `HEALTHY`/`DEGRADED`/`FAILED`/`STALE`/`BLOCKED`/`NOT_VERIFIED` (không đánh đồng `no_new_items` với `FAILED`), Fallback Registry, Provenance, Coverage Matrix, và cô lập lỗi trong `fetch_many()`.
- **Trung thực về giới hạn:** Chưa chạy trên Production (NO-GO theo lệnh Boss); một số nguồn (`stats.customs.gov.kh`, `nbc.gov.kh`) bị `403` từ IP cục bộ nhưng có thể khác trên runner GitHub Actions; `GDELT` trả `429` khi gọi trực tiếp.

### 8.2. Next R&D Proposal (Đề xuất R&D-03)
- **R&D-03 – AI QUOTA & CLASSIFICATION RESILIENCE:** Giải quyết nút thắt P0 từ R&D-01 (3/4 provider AI đồng loạt cooldown 24h trong 3 phút đầu phiên), tích hợp bộ lọc trước AI và tích hợp trực tiếp `WB_API` (`search.worldbank.org/api/v2/news`) + `UN_Comtrade_API` vào luồng thu thập kinh tế sau khi Boss duyệt.

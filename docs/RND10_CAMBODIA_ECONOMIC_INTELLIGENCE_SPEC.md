# R&D-10: Cambodia Economic Intelligence — Hồ sơ kỹ thuật

Tài liệu này mô tả kiến trúc và hợp đồng kỹ thuật của phân hệ **Cambodia Economic Intelligence (`economic_intelligence.py`)** cùng các nâng cấp nền tảng P0 và **AI Resilience** được tích hợp vào `bot.py`.

## 1. Mục tiêu nghiệp vụ
- Theo dõi có cấu trúc 5 nhóm dữ liệu kinh tế Campuchia:
  1. **Kinh tế vĩ mô & tiền tệ** (GDP, lạm phát, tỷ giá, thanh khoản, dự trữ)
  2. **Xuất nhập khẩu & hải quan** (GDCE hàng tháng, UN Comtrade theo năm)
  3. **Thương mại & chính sách thuế quan** (MOC, FTA, EBA, thuế đối ứng)
  4. **Đầu tư nước ngoài (FDI / QIP / SEZ)** (CDC)
  5. **Tài chính phát triển & ngân sách – nợ công** (MEF, ADB, World Bank, IMF, AIIB)
- Tách biệt nghiêm ngặt các kỳ thống kê (`monthly`, `ytd`, `quarterly`, `annual`, `event`) — **tuyệt đối không lấy số liệu năm thay thế cho số liệu tháng bị thiếu** (ví dụ: UN Comtrade trả `monthly_status="NO_DATA"` được ghi nhận riêng ở bucket `annual` và gắn cờ `monthly_gap=True`, không trộn với chuỗi tháng của GDCE).
- Duy trì **luồng ưu tiên độc lập với AI (`is_structured_economic_fasttrack`)** để các bản công bố kinh tế chính thức có cấu trúc không bị mất độ phủ khi toàn bộ nhà cung cấp AI bị giới hạn hạn mức (`HTTP 429`).

## 2. Cơ quan và nguồn dữ liệu chính thức (`CORE_ECONOMIC_AGENCIES`)
| Cơ quan | Domain / Kênh | Chỉ số chính | Chu kỳ kỳ vọng |
|---|---|---|---|
| **MEF** | `mef.gov.kh`, `data.mef.gov.kh`, `@mefcambodia` | Ngân sách, nợ công, chính sách tài khóa/thuế | 14 ngày |
| **GDCE** | `stats.customs.gov.kh`, `customs.gov.kh` | Xuất khẩu, nhập khẩu, lũy kế YTD, % YoY | 45 ngày |
| **NBC** | `nbc.gov.kh` | Tỷ giá, lạm phát, chính sách tiền tệ, Bakong | 14 ngày |
| **CDC** | `cdc.gov.kh` | Dự án FDI/QIP phê duyệt, vốn đăng ký, SEZ | 14 ngày |
| **ADB** | `adb.org`, ADB RSS (`feedburner.com`) | Khoản vay, viện trợ, giải ngân, dự báo ADO | 30 ngày |
| **WB** | `worldbank.org`, `search.worldbank.org` API v2 | Cambodia Economic Update, dự báo GDP, tài trợ | 30 ngày |
| **IMF** | `imf.org` | Đánh giá kinh tế vĩ mô, nợ công, Article IV | 60 ngày |
| **UN Comtrade** | `comtradeapi.un.org`, `comtradeplus.un.org` | Thương mại tổng hợp `TOTAL` (năm, không cộng trùng) | 90 ngày |
| **AIIB / MOC / NIS** | `aiib.org`, `moc.gov.kh`, `nis.gov.kh` | Đồng tài trợ hạ tầng, thương mại, thống kê CPI/GDP | 21–60 ngày |

## 3. Phân tách kỳ thống kê & phát hiện biến động
- Hàm `parse_period_info(item)` chuẩn hóa chữ số Khmer và phân loại theo đúng 5 loại kỳ:
  - `monthly`: `YYYY-MM` (vd `tháng 11/2026` → `2026-11`)
  - `ytd`: `YYYY-YTD-MNN` (vd `11 months of 2026`, `lũy kế 11 tháng` → `2026-YTD-M11`)
  - `quarterly`: `YYYY-QN` (vd `Q3 2026`, `quý III/2026` → `2026-Q3`)
  - `annual`: `YYYY` (vd số liệu năm UN Comtrade hoặc dự báo cả năm)
  - `event`: sự kiện không gắn kỳ cố định (vd phê duyệt/giải ngân dự án)
- Hàm `detect_and_record_economic_change(store, item)` lưu theo khóa `(agency, indicator, period_type)` trong `STATE["econ_snapshots"]` (tối đa 200 bucket, mỗi bucket giữ 6 quan sát gần nhất, tự dọn sau 180 ngày trong `prune_state()`).
- Các loại thay đổi được phát hiện:
  - `new_baseline`: quan sát đầu tiên của chuỗi `(agency, indicator, period_type)`
  - `new_period`: bước sang kỳ thống kê mới (tính kèm chênh lệch tuyệt đối và `%` so với kỳ trước cùng `period_type`)
  - `value_updated`: cùng kỳ nhưng số liệu được điều chỉnh (vd dự báo GDP từ 5,5% xuống 4,8%, delta `-0,7` điểm %)
  - `milestone_progressed`: chuyển giai đoạn nghiệp vụ (`approved` → `signed` → `disbursed`)
  - `new_report` / `unchanged`

## 4. Tích hợp với P0 Hardening & AI Resilience
1. **Google News URL Decode (#126):** `resolve_link()` trong `bot.py` hỗ trợ cả khóa `success` (của `googlenewsdecoder>=0.2.2`) lẫn `status` (legacy), kiểm tra URL hợp lệ trước khi trả về link bài gốc.
2. **Thực thi chuỗi Fallback & Telemetry (`source_intelligence.py` + `bot.py`):** `_fetch_fallback_items()` thực thi cả nhánh `search_fallback` (`gnews:site:...` qua `fetch_feed(gnews_url(...))`) và ghi nhận `fallback_telemetry_report()` phân biệt rõ `configured` / `attempted` / `skipped` / `succeeded`.
3. **Chống trùng 3 cấp (#127):** `build_dedupe_prompt()` trong `ai_pipeline.py` và `has_substantive_stage_transition()` trong `economic_audit.py` phân biệt **Sự kiện lớn**, **Diễn biến mới** và **Cập nhật** để không nuốt tin diễn biến mới cùng hội nghị/chuyến thăm/thỏa thuận.
4. **Phạm vi loại trừ (#121):** `sources.py` và `filter_rules.py` (`has_strategic_env_or_resource_signal`) bảo vệ các tin chính sách tài nguyên/nguồn nước Mekong, năng lượng và viện trợ quốc tế chiến lược khỏi bị loại nhầm bởi danh sách loại trừ chung.
5. **AI Resilience (`bot.py`):**
   - `ai_provider_health_snapshot()`: theo dõi trạng thái sẵn sàng/cooldown của 5 nhà cung cấp (`gemini`, `groq`, `cerebras`, `openrouter`, `cloudflare`).
   - `item_priority_grade()`: phân cấp `A` (trực tiếp Campuchia/chính thức/kinh tế) → `B` (tác động khu vực) → `C` (ứng viên khác), sắp xếp trước khi gọi `ai_relevant()`.
   - `ai_review_queue_metrics()`: thống kê tổng tin chờ, thời gian chờ lâu nhất, số tin retry, số tin hết hạn TTL 24h và phân bổ theo lĩnh vực/cấp A-B-C, hiển thị trong `health_report()`.
   - `is_structured_economic_fasttrack()`: giữ xác định các bản công bố kinh tế chính thức đã kiểm chứng ngay cả khi mọi provider AI đều cạn hạn mức.
6. **Event Intelligence Replay (`event_intelligence.py`, Giai đoạn 2 – Shadow-only):**
   - `read_shadow_articles()`: truy vấn chỉ-đọc từ `NEWSBOT_EVENT_STORE_SHADOW_DB`.
   - `synthesize_event_timelines()` & `replay_against_production_dedupe()`: nhóm chuỗi sự kiện (`initial_detection` → `details_added` → `agreement_signed` → `completed` / `disrupted`) và đối chiếu với `same_event_rule` hiện tại mà không tác động luồng production.
7. **Autonomous News Intelligence (`autonomous_intelligence.py`, Giai đoạn 4):**
   - `score_sources_by_value()`, `detect_coverage_gaps_and_proposals()`, `run_autonomous_self_audit()`: tự chấm điểm nguồn, phát hiện lỗ hổng độ phủ, đề xuất nguồn mới và tự kiểm định chất lượng (có cờ rollback `NEWSBOT_AUTONOMOUS_AUDIT=0`).

## 5. Cổng kiểm định
- `ruff check .` — 0 lỗi lint.
- `python scripts/eval_rnd108_live.py --dry-run` — `108 cases | pre_false_drop=0 | fallback_keep_drop=0`.
- `pytest` trên các bộ test đơn vị và tích hợp: `test_hardening_p0_fixes.py`, `test_economic_intelligence.py`, `test_ai_resilience_upgrade.py`, `test_event_and_autonomous_intelligence.py`, `test_rnd_filter_suite_108.py`, `test_rnd02_source_intelligence.py`, `test_project220_economic_upgrade.py`, `test_cerebras_and_ci_quota.py`.

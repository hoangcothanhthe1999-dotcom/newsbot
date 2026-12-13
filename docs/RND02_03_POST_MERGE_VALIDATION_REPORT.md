# BÁO CÁO HẬU KIỂM & ĐÓNG KHOẢNG TRỐNG R&D-02/03 (POST-MERGE VALIDATION & GAP CLOSURE)
**Repository:** `hoangcothanhthe1999-dotcom/newsbot`  
**PR được hậu kiểm:** `#350` (Merge Commit: `83d8f15f8d698ff6eb0022411fabffed8809dc07`)  
**Nhánh Staging vá lỗi:** `fix/rnd02-03-gap-closure` (tách từ `origin/main` `cb87add60be092b3cd792d20c2040ef3860a2986`)  
**Đơn vị thực hiện:** Ge  
**Ngày thực hiện:** 2026-12-13 (UTC+7)

---

## 1. Post-Merge Validation Report (Xác minh trạng thái sau merge PR #350) — **FAIL / ANOMALY**

1. **PR #350 đã MERGED chưa?** **ĐÃ MERGED** lúc `2026-12-13T08:23:27Z`, `mergeCommit`: `83d8f15f8d698ff6eb0022411fabffed8809dc07` (CI push `49086795650` PASS).
2. **`main` hiện đang ở SHA nào?** `cb87add60be092b3cd792d20c2040ef3860a2986` (`fix(telegram): enable fulltext summary...`).
3. **`83d8f15f...` có là tổ tiên của `main` không?** **KHÔNG (`git merge-base --is-ancestor` trả exit code `1`).** `source_intelligence.py` và `wb_news.py` **không tồn tại trên `origin/main` hiện tại** (dấu hiệu `main` bị ghi đè/reset về `cb87add`).
4. **Phiên Actions / Production gần nhất:**
   - CI gần nhất trên `83d8f15f...`: `49086795650` (`success`).
   - Production (`newsbot.yml`) gần nhất: `49083703525` (`pending`, `cb87add`), `49083527836` (`in_progress`, `cb87add`), `49082626481` (`cancelled`, `ba5a4a4` — PR #348).
   - **Kết luận Production:** **NOT VERIFIED / CHƯA CHẠY PR #350** (không có phiên Production nào chạy `83d8f15f...`).

---

## 2. Source Fallback Verification — **PARTIAL ở PR #350 → ĐÃ VÁ THÀNH PASS TRÊN STAGING**

- **Hiện trạng tại PR #350 (`83d8f15f`):** `resolve_fallback_plan()` chỉ được định nghĩa trong `source_intelligence.py`, **chưa được gọi** trong luồng `fetch_source()` / `fetch_many()` của `bot.py`. Chỉ có `official_gnews_fallback_urls()` và `DEFAULT_CHANNELS` chạy song song.
- **Khắc phục trên Staging (`fix/rnd02-03-gap-closure`):** Bổ sung `_fetch_fallback_items()` trong `bot.py`, tự động gọi `source_intelligence.resolve_fallback_plan()` khi `fetch_source()` lỗi/bị chặn hoặc đang trong `cooldown_skip` không có cache; bỏ qua nguồn dự phòng đang `BLOCKED`/`FAILED`, ghi log `[FALLBACK] <primary> -> <fallback> (<reason>)`, chống trùng theo `link`/`id`, và tự quay lại nguồn chính khi nguồn chính hồi phục.

---

## 3. Source Health Verification — **PARTIAL ở PR #350 → ĐÃ VÁ THÀNH PASS TRÊN STAGING**

- **Hiện trạng tại PR #350 (`83d8f15f`):** `last_published_item` chỉ được truyền từ `wb_news`, chưa truyền từ `fetch_source()` (RSS/HTML/GDCE), `fetch_channel()`, `_fetch_feed()`; `source_intelligence_report()` chưa được gọi tự động trong `health_report()` và chưa lưu lịch sử.
- **Khắc phục trên Staging:** Bổ sung `_latest_published_ts(items)` truyền `last_published_item` vào mọi điểm `mark_ok()` thu thập tin; gọi `source_intelligence_report()` trong `health_report()` để tổng kết 6 trạng thái và lưu tối đa 30 snapshot lịch sử vào `STATE["si_history"]`.

---

## 4. Live Probe Evidence (69 mục tiêu) — **PASS**

- File dữ liệu gốc đã được lưu cố định trong repo tại [probe_rnd02_results.json](file:///C:/AI-Hub/worktrees/newsbot-project220-staging/docs/evidence/probe_rnd02_results.json) (bản sao nguyên vẹn từ `scratch/probe_rnd02_results.json`).
- Tổng số mục tiêu: **69** (`HEALTHY`: 49, `BLOCKED`: 16, `DEGRADED`: 3, `FAILED`: 1), ghi rõ từng `tier`, `target`, `robots`, `http_status`, `method`, `items`, `has_pub_time`, `has_orig_url`, `elapsed_ms`.

---

## 5. World Bank API Verification — **PASS**

- Endpoint: `https://search.worldbank.org/api/v2/news?format=json&count_exact=Cambodia&rows=10`.
- `fetch_source()` gọi trực tiếp `wb_news.fetch_items()` khi `wb_news.is_wb_api(home)` đúng; trích xuất `title`, `link` (`https://`), `published_at` (`lnchdt` UTC), `desc`; phân biệt `published_at` với `discovered_at`; kiểm chứng chống trùng với nguồn HTML World Bank qua `filter_new()`.

---

## 6. UN Comtrade Verification — **PARTIAL (Registry-only)**

- `api:un_comtrade_cambodia` mới chỉ được khai báo trong `source_intelligence.build_source_registry()`.
- **Chưa tích hợp** vào `bot.py` / `fetch_source()` và chưa có parser tổng hợp số liệu tháng/mặt hàng/đối tác (API preview trả dữ liệu thô nhiều dòng HS, cần thiết kế bộ tổng hợp `cmdCode=TOTAL` ở bước R&D-04/riêng biệt để tránh nhiễu tin).

---

## 7. AI Quota Resilience Report — **PASS (trên Staging simulation)**

- **Phân biệt hai hệ thống:** Lỗi `all_review_providers_unavailable_or_empty` ở PR #350 thuộc workflow **GitHub Actions `gemini-review.yml`** (soát PR), **tách biệt** với pipeline AI runtime trong `bot.py`.
- **Cơ chế `bot.py`:** `gemini()` thử tuần tự `Gemini` → `Groq` → `OpenRouter (:free)` → `Cloudflare`. Xử lý `HTTP 429` (`_rate_limit_cooldown`, tách quota ngày `86400s` vs `Retry-After`), timeout/mạng, `401/402/403/404`, và phản hồi rỗng.
- **Khi cả 4 AI lỗi:** `drop_irrelevant()` dùng `fallback_decision()` (`KEEP` / `REVIEW` / `DROP`), giữ tin Campuchia quan trọng vào `review_candidates` (`ai_unavailable_review_hold`), còn `ai_dedupe()` giữ hàng chờ an toàn (không gửi trùng, không làm mất tin).
- Đã kiểm thử đủ 6 tình huống mô phỏng trong `test_ai_cascade_six_scenarios_and_recovery()`.

---

## 8. Regression Test Report — **PASS (Staging offline/mocked)**

- `pytest` (8 file test: `test_rnd02_03_post_merge_validation.py`, `test_rnd02_source_intelligence.py`, `test_rnd03_wb_and_ai_resilience.py`, `test_source_health.py`, `test_source_health_monitoring.py`, `test_ai_fallback_fixes.py`, `test_project220_economic_upgrade.py`, `test_rnd01_remediation.py`): **144 passed**.
- `ruff check .`: **PASS** (0 lỗi).
- `event_store*.py` (PR #219): **không bị chỉnh sửa** (đã đạt `411 passed, 1 skipped` ở vòng kiểm tra trước).

---

## 9. Gap Closure Log

| Hạng mục | Mức độ | Trạng thái | File thay đổi |
|---|---|---|---|
| `origin/main` không chứa `83d8f15f` (PR #350) | **P0** | **Chờ Boss quyết định** (mở PR mới từ `fix/rnd02-03-gap-closure` vào `main`) | — |
| Tự động chuyển nguồn dự phòng (`_fetch_fallback_items`) | **P1** | **Đã vá trên Staging** | `bot.py` |
| Tự động ghi `last_published_item` & `si_history` | **P1** | **Đã vá trên Staging** | `bot.py` |
| Lưu bằng chứng gốc 69 Live Probes trong repo | **P2** | **Đã lưu** | `docs/evidence/probe_rnd02_results.json` |
| UN Comtrade chưa nối luồng thu thập | **P2** | **PARTIAL (giữ nguyên phạm vi)** | `source_intelligence.py` (registry) |

---

## 10. Ge Self-Review

- Báo cáo đã kiểm tra trực tiếp mã nguồn, git history, GitHub Actions runs, dữ liệu probe gốc và test mô phỏng trên Staging; không ngụy tạo trạng thái Production (`NOT VERIFIED`) và không tự nâng `PARTIAL` (UN Comtrade) thành `PASS`. Đây là tự rà soát của Ge, không phải kiểm toán độc lập bên thứ ba.

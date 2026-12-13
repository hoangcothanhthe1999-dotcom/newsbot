# NEWSBOT TARGET ARCHITECTURE
**Đích đến:** Cambodia OSINT Intelligence Platform  
**Đơn vị thực thi duy nhất:** Ge (Kiến trúc · Phát triển · Kiểm thử · CI/CD · Triển khai · Bảo trì)  
**Ngày lập:** 2026-12-13 · **Cơ sở tham chiếu:** Codebase hiện tại tại `scratch/newsbot` (sau PR #360) & Lộ trình 10 giai đoạn 2026–2028+

---

## 1. Tầm nhìn và Nguyên tắc Kiến trúc Bất biến

1. **Chuyển dịch trọng tâm giá trị:** Telegram chỉ là **một adapter đầu ra**. Giá trị cốt lõi của Newsbot nằm ở **Persistent Intelligence Database**, **Event Intelligence**, **Cambodia Entity Graph** và **Analytical Engines**.
2. **Truy nguyên 100% về nguồn gốc (Zero Unbacked Claims):** Mọi tóm tắt, nhận định chiến lược, mối quan hệ thực thể và cảnh báo sớm đều phải truy ngược được về chuỗi `Article → Evidence (có independence_group) → Claim → Assessment`. Tuyệt đối không suy diễn quan hệ chỉ vì hai chủ thể xuất hiện cùng một bài báo.
3. **Nhẹ, mở, kiểm soát chi phí:** Ưu tiên mã nguồn mở/miễn phí (`Python 3.12+`, `SQLite + WAL + FTS5`, `scikit-learn`/`rapidfuzz`/embedding nhẹ nếu được duyệt), vận hành được trên **VPS 1 CPU / 1 GB RAM** (`deploy/install_server.sh`) hoặc **GitHub Actions + kho state riêng tư (`newsbot-ops`)**. Không phát sinh dịch vụ trả phí khi chưa có phê duyệt của Boss.
4. **An toàn vận hành & Rollback tức thì:** Mọi năng lực mới đi qua cổng Shadow/Replay → Benchmark định lượng → Feature Flag bật có kiểm soát. Production không bao giờ bị mất ổn định hay gửi tin trùng/rác khi nâng cấp.
5. **Tách kỳ & Thời gian nghiêm ngặt:** Tách biệt tuyệt đối `published_at` vs `discovered_at` (`item_time.py`) và tách kỳ thống kê `monthly / ytd / quarterly / annual / event` (`economic_intelligence.py`), không bao giờ dùng số liệu năm để lấp chỗ trống số liệu tháng.

---

## 2. Sơ đồ Kiến trúc Tổng thể 6 Tầng

```mermaid
flowchart TD
    subgraph L1["Tầng 1: Global Discovery & Collection"]
        S1["Source Registry (P1-P4) & Endpoint Health"]
        S2["Multi-Path Collectors (TG / RSS / HTML / APIs)"]
        S3["Fallback Chain Executor (TG -> Web -> Search)"]
        S4["Global Discovery (GDELT + Multi-lang Search + Auto-Discovery)"]
        S1 --> S2 --> S3
        S4 --> S2
    end

    subgraph L2["Tầng 2: Normalization & Persistent Intelligence DB"]
        N1["Canonical Identity & Time Resolution (item_time / BCP-47)"]
        N2["EventStore Ledger (SQLite WAL + FTS5 + Append-Only Triggers)"]
        N3["Runtime Ephemeral State (state.json: chat prefs / offsets / cooldowns)"]
        N1 --> N2
    end

    subgraph L3["Tầng 3: Semantic Filtering & Event Intelligence"]
        F1["Deterministic Pre-Gate (Protected Signals / Noise Guard)"]
        F2["Multilingual Semantic & Importance Scorer + AI Review Queue"]
        F3["Event Intelligence Engine (Clustering / 5-Class Classifier / Timeline / Conflict)"]
        F1 --> F2 --> F3
    end

    subgraph L4["Tầng 4: Knowledge, Strategic & Economic Intelligence"]
        K1["Cambodia Entity Graph (Entities / Aliases / Evidenced Relations)"]
        K2["Strategic Intelligence (Cross-Source / Cross-Event / Actor Position / Contradiction)"]
        K3["Economic Intelligence Platform (Macro / Trade / FDI / Finance Lifecycle)"]
    end

    subgraph L5["Tầng 5: Early Warning & Intelligence Assistant"]
        W1["Early Warning Engine (4 Levels: Theo dõi -> Khẩn cấp + Evidence)"]
        A1["Autonomous OSINT Assistant (RAG over EventStore + Graph + FTS5)"]
    end

    subgraph L6["Tầng 6: Delivery, Ops & Verification"]
        D1["Telegram Output Adapter (Alerts / Digests / Interactive Q&A)"]
        D2["Report & Excel Exporter / Read-Only Query API"]
        O1["Observability (Latency / RUNSUM / Watchdog / Backup & Rollback)"]
    end

    L1 --> N1
    N2 --> F1
    F3 --> N2
    N2 --> K1
    N2 --> K2
    N2 --> K3
    K1 --> W1
    K2 --> W1
    K3 --> W1
    K1 --> A1
    K2 --> A1
    K3 --> A1
    W1 --> D1
    A1 --> D1
    K3 --> D2
    A1 --> D2
    L1 -.-> O1
    L3 -.-> O1
    L6 -.-> O1
```

---

## 3. Chi tiết Thiết kế Từng Tầng & Module Mục tiêu

### Tầng 1 – Global Discovery & Collection Layer
- **Mục tiêu:** Bản đồ thông tin Campuchia hoàn chỉnh, không bỏ sót nguồn chính thức/khu vực và tự phát hiện nguồn mới/nguồn chết.
- **Thành phần mục tiêu:**
  - `sources_registry` (nâng cấp từ `sources.py` + `source_intelligence.py`): chuẩn hóa metadata theo từng endpoint (`source_id`, `tier P1-P4`, `source_type` gồm *official / press / research / opinionated / aggregator*, `trust_score`, `independence_group`, `expected_cadence`).
  - `collectors_hub` (`collectors.py`, `tg_reader.py`, `web_reader.py`, `gdce_stats.py`, `wb_news.py`, `comtrade_stats.py` + mở rộng connector cho MEF/NBC/CDC/ADB/IMF/MOC/NIS/ASEAN/Think Tanks).
  - `fallback_orchestrator`: thực thi chuỗi dự phòng đa chặng có telemetry chuẩn (`configured / attempted / skipped / succeeded`) và phát hiện nguồn chết/nguồn stale theo từng endpoint.
  - `discovery_engine` (`global_discovery.py` + `autonomous_intelligence.py`): GDELT DOC 2.0, Google News đa ngôn ngữ (Khmer, Anh, Thái, Trung, Việt, khu vực), phát hiện nguồn mới qua ngưỡng chất lượng (`candidate → probation → active`), và phát hiện khoảng trống chủ đề/cơ quan (`coverage_gap_detector`).

### Tầng 2 – Normalization & Persistent Intelligence DB Layer
- **Mục tiêu:** Chuyển từ "bộ nhớ ngắn hạn trong `state.json`" (hiện cắt cụt sau 7–8 ngày trong `prune_state()`) sang **kho tri thức dài hạn bền vững**.
- **Phân tách dữ liệu rõ ràng:**
  - **`state.json` (Ephemeral Runtime State):** chỉ giữ cấu hình chat người dùng, Telegram `offset`, cooldown/backoff tạm thời, `ai_review` queue ngắn hạn.
  - **`EventStore SQLite` (Persistent Intelligence DB, nâng cấp từ `event_store*.py` v8):**
    - Kích hoạt `WAL` mode, `SQLiteWriteCoordinator` tuần tự, trigger chống ghi đè append-only (`<table>_no_replace`), **FTS5** cho tìm kiếm toàn văn đa ngôn ngữ.
    - **9 thực thể lõi theo lộ trình Giai đoạn 5:**
      1. `article` & `article_identity` (bài báo gốc, URL chuẩn hóa, `content_hash`, `text_fingerprint`, `published_at` vs `first_seen_at`).
      2. `source` (nguồn tin, endpoint, lịch sử độ tin cậy & `independence_group`).
      3. `event_identity` & `event` projection view (sự kiện, trạng thái, vùng địa lý, thời gian).
      4. `entity` & `entity_alias` (nhân vật, cơ quan, tổ chức, địa danh, dự án, văn bản; chuẩn BCP-47 + script Khmer/Thái/Trung/Latin).
      5. `claim` (tuyên bố có chủ thể, vị từ, đối tượng, thời điểm hiệu lực, người phát ngôn/`attribution`).
      6. `evidence` & `evidence_independence_decision` (bằng chứng gắn `claim`/`update`, tách bạch nguồn độc lập vs đồng xuất/syndication).
      7. `event_update` (dòng thời gian diễn biến, `effective_time` vs `reported_time`, `supersedes_update_id` — không xóa đính chính cũ).
      8. `assessment` & `assessment_input` (đánh giá phân tích gắn phiên bản phương pháp và danh sách đầu vào bất biến).
      9. `relation` (mở rộng từ schema v8 hiện tại để biểu diễn cạnh tri thức Entity–Entity, Event–Event, Actor–Position có bằng chứng và `valid_from/valid_to`).
- **Chiến lược đồng bộ trên hạ tầng miễn phí:** Nếu chạy GitHub Actions, dùng `snapshot + incremental wal/delta` nén (`shadow_snapshot_branch.py` tiến hóa thành `ops_db_sync`) với kiểm tra `audit()` và giới hạn dung lượng (hoặc chạy trực tiếp trên VPS Ubuntu 24/7 với backup định kỳ ra object/private repo).

### Tầng 3 – Semantic Filtering & Event Intelligence Layer
- **Mục tiêu:** Hiểu ngữ nghĩa thay vì lệ thuộc từ khóa; hiểu sự kiện thay vì từng bài báo rời rạc.
- **Semantic Filtering (`filter_rules.py` + `ai_pipeline.py` + `semantic_filter.py`):**
  - *Lớp 1 – Deterministic Pre-Gate:* giữ các bảo vệ cứng cho tin chính thức/kinh tế/biên giới/Mekong và loại nhiễu hành chính rõ ràng (`pre_decide`).
  - *Lớp 2 – Multilingual Semantic Representation:* kết hợp nhận diện ngữ nghĩa không cần từ khóa chính xác (vd: bài không chứa chữ "ADB" hay "Campuchia" ở tiêu đề nhưng nội dung nói về khoản vay phát triển cho Phnom Penh) qua prompt đa ngôn ngữ chuẩn hóa + tùy chọn embedding đa ngôn ngữ nhẹ (khi được đánh giá trên benchmark).
  - *Lớp 3 – Dual Scoring & Protection:* chấm `relevance_score` (Level A/B/C), `importance_score` (1–5), `critical_news_protection` (fast-track cho công bố chính thức/kinh tế/biên giới khẩn), và `uncertain_item_review` (hàng đợi `ai_review` phân tầng A > B > C có SLA).
- **Event Intelligence Engine (nâng cấp `event_intelligence.py` từ shadow heuristic sang production engine nối `EventStore`):**
  - *Event Detection & Clustering:* gộp bài báo vào `event_identity` bằng dấu hiệu thực thể + chủ đề + cửa sổ thời gian + đối chiếu ngữ nghĩa (thay thế `same_event_rule` jaccard thuần túy).
  - *5-Class Update Classifier:* `new_event` · `official_reaction` · `substantive_update` · `major_development` · `policy_change` · `correction` · `duplicate`.
  - *Event Lifecycle & Graph:* duy trì `Event Timeline`, `Event Status` (`emerging / active / escalated / de-escalated / resolved / disputed`), `Event Relationship` (nhân quả, nối tiếp, phản ứng qua lại), `Event Correction` (lưu lịch sử sửa đổi) và `Event Conflict Detection` (phát hiện nguồn đưa tin mâu thuẫn).
  - *A2 Operations:* hỗ trợ tách/gộp sự kiện (`merge` / `split` / `undo`) có dấu vết kiểm toán (`event_operation`).

### Tầng 4 – Knowledge, Strategic & Economic Intelligence Layer
- **Cambodia Entity Graph:**
  - Đồ thị tri thức trên SQLite (`entity`, `entity_alias`, `relation`, `evidence`) cho phép tra cứu một cơ quan/nhân vật/dự án và trả về: lãnh đạo công khai (đương nhiệm & tiền nhiệm theo `valid_from/valid_to`), cơ cấu/chức năng công khai, văn bản đã ban hành, sự kiện liên quan, đối tác hợp tác, tuyên bố đã ghi nhận — **mỗi cạnh bắt buộc trỏ về `evidence_id`**.
- **Strategic Intelligence Engine:**
  - *Cross-Source Verification:* kiểm chứng một claim có bao nhiêu `independence_group` độc lập xác nhận (không đếm lặp báo chép lại của AKP/Fresh News).
  - *Cross-Event & Actor Position Tracking:* liên kết các diễn biến cùng trục chiến lược (vd: Quyết định của Phnom Penh ↔ Phản ứng Thái Lan ↔ Tuyên bố Trung Quốc ↔ Động thái ASEAN ↔ Thực địa biên giới), theo dõi sự dịch chuyển lập trường theo thời gian và phát hiện mâu thuẫn giữa tuyên bố và hành động/tuyên bố trước đó.
- **Economic Intelligence Platform (`economic_intelligence.py` + `economic_audit.py`):**
  - 4 phân hệ chuyên sâu: *Kinh tế vĩ mô* (GDP, lạm phát, tỷ giá, nợ công, ngân sách), *Thương mại* (GDCE, Comtrade, MOC), *Đầu tư & Viện trợ* (CDC FDI/QIP/SEZ, ADB/WB/IMF/AIIB), *Tài chính* (NBC, tín dụng, thanh khoản, bất động sản).
  - Theo dõi vòng đời dự án/khoản vay (`proposed → approved → signed → implementing → disbursed → completed`) và tự động sinh bảng đối chiếu kỳ (`MoM`, `YoY`, `YTD`, `Forecast Revision Delta`).

### Tầng 5 – Early Warning & Autonomous Intelligence Assistant Layer
- **Early Warning System (4 cấp: `Theo dõi` → `Chú ý` → `Quan trọng` → `Khẩn cấp`):**
  - Các bộ dò tín hiệu (Signal Detectors):
    1. *Anomaly Spike:* mật độ tin về một địa bàn/chủ đề (vd: biên giới tỉnh Oddar Meanchey / Preah Vihear) vượt ngưỡng chuẩn lịch sử.
    2. *Coordinated Official Cadence:* nhiều cơ quan/kênh chính thức (MOD, MFAIC, OCM) phát thông cáo liên tiếp trong cửa sổ ngắn.
    3. *Policy/Forecast Drift:* thay đổi lập trường chủ thể hoặc điều chỉnh liên tiếp dự báo/chính sách kinh tế.
    4. *Cross-Event Convergence:* các sự kiện rời rạc bắt đầu chia sẻ chung thực thể/địa điểm/chuỗi phản ứng.
  - Hợp đồng đầu ra cảnh báo: `{alert_level, trigger_signals[], supporting_evidence_ids[], confidence_score, uncertainty_notes, recommended_watch}`.
- **Autonomous Intelligence Assistant:**
  - Giao diện truy vấn OSINT (Telegram command `/hoi` / `/baocao` + CLI/API nội bộ) sử dụng mô hình **Hybrid Retrieval (FTS5 + Entity Graph Traversal + Event Timeline Lookup) → Grounded Synthesis**:
  - Truy xuất dữ liệu trong `EventStore` trước, tuyệt đối không trả lời từ trí nhớ mô hình LLM nếu thiếu bằng chứng trong kho; mọi câu trả lời đều kèm danh sách nguồn gốc (`[1] Nguồn · Ngày · Link`).

### Tầng 6 – Delivery, Ops & Verification Layer
- **Kiến trúc mô-đun hóa (Giải thể Monolith `bot.py` 6,730 dòng):**
  - Tách `bot.py` thành các package rõ ràng: `newsbot/core/` (config, time, identity, state), `newsbot/ingestion/` (collectors, discovery, health), `newsbot/filtering/` (rules, semantic, dedupe, ai_router), `newsbot/store/` (`event_store*`, migrations), `newsbot/intelligence/` (event, entity_graph, strategic, economic, early_warning, assistant), `newsbot/delivery/` (telegram_bot, formatters, excel_export), `newsbot/ops/` (telemetry, latency, backup, watchdog).
- **Observability & SLOs:**
  - Đo end-to-end latency (`published_at → fetched_at → filtered_at → telegram_sent_at`) cho từng bản tin và báo cáo P50/P95 trong `RUNSUM`.
  - Đóng gói triển khai thống nhất cho cả **GitHub Actions** và **VPS Ubuntu** (sửa triệt để lỗi thiếu file của `deploy/install_server.sh`).

---

## 4. Bản đồ Ánh xạ 10 Giai đoạn Lộ trình vào Kiến trúc Mục tiêu

| Chặng | Giai đoạn | Trọng tâm Kiến trúc | Sản phẩm Bàn giao |
|---|---|---|---|
| **Chặng 1** (12/2026–03/2027) | GĐ 1: Foundation Excellence | Modular hóa `bot.py`, sửa deploy VPS, đo latency, chuẩn hóa backup/rollback, dọn test fail có sẵn | `Foundation v1.0` |
| | GĐ 2: Global Source Intelligence | Chuẩn hóa Registry 4 nhóm (official/press/research/opinionated), auto-discovery/dead-source, telemetry đầy đủ | `Cambodia Source Intelligence Network` |
| | GĐ 3: Advanced Filtering Intelligence | Semantic filtering đa ngôn ngữ, importance/relevance scoring, benchmark recall ≥ 95% / precision ≥ 90% | `Intelligent Filtering Engine` |
| **Chặng 2** (04/2027–09/2027) | GĐ 4: Event Intelligence Engine | Đưa Event Intelligence từ shadow vào lõi: 5-class update, clustering, timeline, conflict detection | `Event Intelligence Engine` |
| | GĐ 5: Persistent Intelligence DB | Chuyển `EventStore v8+` làm kho dữ liệu chính thức (9 bảng + FTS5 + migration + backup VPS/Actions) | `Cambodia Intelligence Database` |
| **Chặng 3** (10/2027–03/2028) | GĐ 6: Strategic Intelligence | Cross-source verification (`independence_group`), cross-event, actor position & contradiction detection | `Strategic Intelligence Engine` |
| | GĐ 7: Cambodia Entity Graph | Mở rộng schema `relation`, trích xuất thực thể có bằng chứng & `valid_from/valid_to` | `Cambodia Entity Graph` |
| | GĐ 8: Economic Intelligence Platform | Nâng cấp 4 trụ cột kinh tế, theo dõi vòng đời khoản vay/dự án và so sánh liên kỳ tự động | `Cambodia Economic Intelligence Platform` |
| **Chặng 4** (04/2028+) | GĐ 9: Early Warning System | 4 mức cảnh báo dựa trên anomaly/convergence/cadence, đo false alarm & missed alert | `Cambodia Early Warning Engine` |
| | GĐ 10: Autonomous Intelligence Assistant | Truy vấn OSINT có trí nhớ (RAG trên EventStore + Graph), tổng hợp báo cáo có trích dẫn 100% | `Autonomous Intelligence Assistant` |

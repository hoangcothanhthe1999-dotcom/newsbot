# NEWSBOT MASTER DEVELOPMENT PLAN (2026–2028+)
**Đơn vị thực thi duy nhất:** Ge · **Chủ sở hữu & Phê duyệt mốc:** Boss  
**Nguyên tắc điều hành:** Triển khai tuần tự, **không chuyển chặng khi chưa đạt tiêu chuẩn nghiệm thu thực tế**, không làm mất ổn định Production Telegram, mọi thay đổi đều có kiểm thử tự động + benchmark thực tế + cơ chế rollback.

---

## 1. Sơ đồ Phụ thuộc & Mốc Phát hành (4 Chặng · 10 Giai đoạn)

```mermaid
flowchart LR
    C0["Baseline (PR #360)"] --> G1["GĐ 1: Foundation v1.0"]
    G1 --> G2["GĐ 2: Source Network"]
    G2 --> G3["GĐ 3: Filtering Engine"]
    G3 --> G5["GĐ 5: Persistent DB (v9+)"]
    G5 --> G4["GĐ 4: Event Engine (Prod)"]
    G4 --> G7["GĐ 7: Entity Graph"]
    G4 --> G6["GĐ 6: Strategic Intelligence"]
    G7 --> G6
    G5 --> G8["GĐ 8: Economic Platform"]
    G6 --> G9["GĐ 9: Early Warning"]
    G7 --> G9
    G8 --> G9
    G6 --> G10["GĐ 10: OSINT Assistant"]
    G7 --> G10
    G8 --> G10
    G9 --> G10
```

> **Lưu ý phụ thuộc kỹ thuật quan trọng ở Chặng 2:** Trong lộ trình mục tiêu, GĐ 4 (Event Intelligence) và GĐ 5 (Persistent DB) đi cùng Chặng 2 (04/2027–09/2027). Về mặt kỹ thuật, **nền DB GĐ 5 (EventStore đọc/ghi cho Event & Update + FTS5) phải được kích hoạt trước hoặc song song ngay đầu Chặng 2**, để GĐ 4 ghi/truy vấn trực tiếp sự kiện thay vì viết tạm vào `state.json`.

---

## 2. Kế hoạch Chi tiết Theo Từng Chặng & Giai đoạn

### CHẶNG 1 – LÀM CHO NỀN TẢNG THẬT VỮNG (Mục tiêu: 12/2026 – 03/2027)

#### Giai đoạn 1 – Foundation Excellence (`v1.0-foundation`) · **Ưu tiên cao nhất**
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W1.1** | **Sửa khẩn cấp script deploy VPS (`deploy/install_server.sh`, `deploy/deploy_vps.ps1`):** đóng gói toàn bộ package/module Python, tests smoke sau cài đặt | Không | Deploy sạch trên Ubuntu 22.04/24.04 khởi động `3x-bot.service` thành công, không `ModuleNotFoundError` |
| **W1.2** | **Dọn sạch baseline kiểm thử:** xử lý 6 test fail có sẵn trên `main` (tách test mạng thật khỏi unit test offline hoặc sửa mock/điều kiện môi trường), cài đặt đủ `ruff` + `pyright` + `pytest` chuẩn CI | W1.1 | `ruff check .` = 0 lỗi; `pyright` = 0 lỗi; `pytest -q` **100% pass** (0 failed) trong môi trường offline chuẩn |
| **W1.3** | **Tách Monolith `bot.py` (6,730 dòng):** tách thành các module rõ ràng (`config/state`, `fetcher`, `ai_router`, `filtering`, `telegram_handlers`, `worker_runner`) giữ 100% hành vi tương thích | W1.2 | Diff hành vi = 0 trên toàn bộ test hồi quy & `eval_rnd108_live.py --dry-run`; `bot.py` giảm xuống lớp điều phối mỏng (<800 dòng) |
| **W1.4** | **Đo độ trễ End-to-End & Chuẩn hóa Logging:** ghi nhận `published_at → fetched_at → filtered_at → sent_at` vào `decisions.jsonl` và P50/P95 vào `RUNSUM`; kiểm tra toàn bộ luồng gửi Telegram (chunking, rate limit, retry, UTF-8, link) | W1.3 | 100% tin gửi có bản ghi độ trễ trong `RUNSUM` / `decisions.jsonl`; 0 lỗi format/cắt tin/gửi trùng trong chạy thử 48h |
| **W1.5** | **Diễn tập Backup & Rollback thực tế:** tự động hóa backup `state.json` + `shadow.db`, viết runbook & script kiểm thử phục hồi trên dữ liệu thật | W1.3 | Diễn tập rollback hoàn tất trong < 5 phút, SHA-256 khớp, 0 tin bị gửi lặp sau khôi phục |

* **Cổng chuyển GĐ 1 → GĐ 2:** `Foundation v1.0` đạt 0 lỗi nền tảng nghiêm trọng chưa kiểm soát; mọi phiên vận hành truy xuất được qua `RUNSUM` & `decisions.jsonl`; test suite 100% xanh.

---

#### Giai đoạn 2 – Global Source Intelligence (`v1.1-sources`)
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W2.1** | **Chuẩn hóa Source Registry & Phân loại Nguồn:** hợp nhất `sources.py` + `source_intelligence.py`; thêm loại `research` (think tanks, học thuật) và `opinionated` (nguồn có lập trường/quan điểm); gắn `independence_group` cho từng nguồn để tránh đếm chép lại | W1.3 | 100% nguồn có đủ 16 trường health + `source_type` + `independence_group` + `tier P1–P4` |
| **W2.2** | **Mở rộng Bản đồ Nguồn Campuchia:** rà soát phủ kín 8 nhóm theo lộ trình (Chính phủ OCM/Bộ ngành, Quốc phòng MOD/an ninh, Ngoại giao MFAIC/đại sứ quán, Kinh tế MEF/GDCE/NBC/CDC/MOC, Quốc tế ADB/WB/IMF/ASEAN/UN, Báo chí Khmer/Anh/Thái/Trung, Think tanks/Phân tích, Discovery) | W2.1 | Ma trận `build_coverage_matrix()` đạt rủi ro `HIGH = 0` trên các chủ đề trọng yếu |
| **W2.3** | **Tự phát hiện nguồn mới & Tự phát hiện nguồn chết:** nâng cấp `global_discovery.py` + `autonomous_intelligence.py` để dò RSS/Atom/endpoint khi phát hiện domain tiềm năng; tự gắn cờ `DEAD_CANDIDATE` khi nguồn fail liên tục vượt ngưỡng và kích hoạt `cross_check_source` tìm nguồn xác minh thay thế | W2.1 | Phát hiện đúng ≥ 90% nguồn chết giả lập theo từng endpoint; chuỗi fallback (`TG → Web → Search`) đạt tỷ lệ thành công ≥ 85% |
| **W2.4** | **Đo Recall Nguồn Thực tế (Live Capture Benchmark):** gắn dữ liệu thu thập thật trong cửa sổ cố định vào `golden/events_reference_2026.jsonl` qua `scripts/benchmark_global_discovery.py` | W2.2 | Xuất được báo cáo định lượng baseline vs discovery recall theo chủ đề & ngôn ngữ (thay thế trạng thái "chưa đo" hiện tại) |

---

#### Giai đoạn 3 – Advanced Filtering Intelligence (`v1.2-filtering`)
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W3.1** | **Mở rộng Semantic Retrieval & Đa ngôn ngữ:** tách `ai_relevant()` khỏi prompt nguyên khối; bổ sung bộ nhận diện ngữ nghĩa không phụ thuộc từ khóa (vd: bài vay vốn ADB/quyết định thương mại không nhắc chữ "ADB" hoặc "Campuchia" ở tiêu đề) qua trích xuất/chuẩn hóa ngữ cảnh + (tùy chọn) embedding nhẹ đa ngôn ngữ chạy local | W2.4 | Vượt qua bộ test ca ẩn danh/gián tiếp không chứa từ khóa (Khmer, Anh, Thái, Trung) |
| **W3.2** | **Tách biệt Importance Scoring & Relevance Scoring + Critical News Protection:** chuẩn hóa `relevance_score` (A/B/C), `importance_score` (1–5), `critical_news_protection` (bảo vệ tin khẩn biên giới/kinh tế), và `uncertain_item_review` (hàng đợi duyệt tin mập mờ) | W3.1 | 0 ca `Critical News` bị drop nhầm bởi pre-filter hoặc AI timeout |
| **W3.3** | **Kiểm chứng định lượng Recall & Precision trên dữ liệu thật:** mở rộng `golden_set.jsonl` và `rnd_filter_suite_108.jsonl` lên mẫu đại diện đa ngôn ngữ (≥ 300 ca thực tế + holdout độc lập), chạy benchmark định kỳ | W3.2 | **Recall tin trọng yếu ≥ 95%** và **Precision tin gửi ≥ 90%** trên tập kiểm định độc lập (đo thực tế có AI) |

* **Cổng chuyển Chặng 1 → Chặng 2:** Toàn bộ Chặng 1 ổn định trên Production tối thiểu 14 ngày liên tục, Recall ≥ 95%, Precision ≥ 90%, 0 lỗi nghiêm trọng.

---

### CHẶNG 2 – XÂY DỰNG TRÍ NHỚ VÀ TRÍ TUỆ SỰ KIỆN (Mục tiêu: 04/2027 – 09/2027)

#### Giai đoạn 5 (Phần Lõi) – Persistent Intelligence Database (`v2.0-store`)
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W5.1** | **Nâng cấp EventStore v8 → v9:** bổ sung bảng `source`, bảng `relation` (cho GĐ 7), chỉ mục **FTS5** đa ngôn ngữ cho `article`/`event`/`claim`, và bảng `econ_observation` (để chuyển `econ_snapshots` khỏi `state.json`). Giữ nguyên toàn bộ trigger append-only chống ghi đè | W3.3 | `event_store_audit.audit()` trả `[]`; migration v8 → v9 chạy an toàn trên bản sao DB thật với checksum verified |
| **W5.2** | **Cầu nối Production Read/Write & Đồng bộ Hạ tầng:** cho phép bot ghi **Article + Source + Ingestion metadata** trực tiếp vào EventStore (giữ `state.json` chỉ cho chat prefs/offset); hoàn thiện đồng bộ nén/snapshot cho GitHub Actions hoặc chạy trực tiếp SQLite WAL trên VPS | W5.1 | 100% bài viết xử lý được lưu vết nguồn gốc & thời gian; truy xuất lịch sử 100% dữ liệu đã lưu; độ trễ ghi không làm chậm vòng quét > 5% |

#### Giai đoạn 4 – Event Intelligence Engine (`v2.1-events`)
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W4.1** | **Event Detection & Multilingual Clustering:** thay thế `extract_event_thread_key` chỉ dùng regex tiếng Anh và `same_event_rule` trong `filter_new()` bằng bộ gộp sự kiện đa ngôn ngữ (Khmer/Thái/Trung/Anh/Việt) lưu kết quả vào `event_identity` & `event_article` | W5.2 | Có benchmark gộp/tách sự kiện riêng (≥ 100 cặp sự kiện thật đa ngôn ngữ) đạt F1 ≥ 90% |
| **W4.2** | **Event Update Classifier & Timeline Engine:** triển khai phân loại diễn biến (`new_event`, `official_reaction`, `substantive_update`, `major_development`, `policy_change`, `correction`, `duplicate`) ghi vào `event_update`; kiểm chứng đầy đủ bộ `Golden-16` và mở rộng lên ≥ 60 chuỗi diễn biến thật | W4.1 | `Golden-16` + bộ benchmark diễn biến mới đạt ≥ 90% độ chính xác phân loại; 0 diễn biến mới quan trọng bị nuốt nhầm là duplicate |
| **W4.3** | **Event Status, Relationship, Correction & Conflict Detection:** theo dõi trạng thái vòng đời sự kiện, liên kết sự kiện liên quan, ghi nhận đính chính không xóa bản cũ (`supersedes_update_id`), phát hiện xung đột thông tin giữa các nguồn và kích hoạt A2 Merge/Split/Undo | W4.2 | Mọi ca đính chính/xung đột đều giữ lịch sử phiên bản cũ và truy ngược 100% về `article_id` gốc |

* **Cổng chuyển Chặng 2 → Chặng 3:** `Cambodia Intelligence Database` & `Event Intelligence Engine` vận hành ổn định trong production (shadow → canary → cutover), 100% tin/sự kiện truy xuất được lịch sử, đạt benchmark gộp/tách & phát hiện diễn biến mới.

---

### CHẶNG 3 – NÂNG CẤP NĂNG LỰC PHÂN TÍCH (Mục tiêu: 10/2027 – 03/2028)

#### Giai đoạn 7 – Cambodia Entity Graph (`v3.0-graph`)
*(Đặt trước hoặc song song với GĐ 6 để Strategic Engine có thực thể chuẩn hóa làm đầu vào)*
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W7.1** | **Multilingual Entity Extraction & Alias Resolution:** trích xuất nhân vật, cơ quan, tổ chức, địa điểm, dự án, văn bản từ bài báo vào `entity` & `entity_alias` (hợp nhất tên Khmer / Thái / Trung / Anh / Việt theo chuẩn BCP-47) | W5.2, W4.1 | Precision/Recall nhận diện thực thể cốt lõi ≥ 90% trên tập test đa ngôn ngữ |
| **W7.2** | **Evidenced Relation Graph & Temporal Validity:** trích xuất quan hệ (lãnh đạo–cơ quan, cơ quan–văn bản, tổ chức–hợp tác, thực thể–sự kiện) vào bảng `relation` với ràng buộc bắt buộc `evidence_id`, `source_article_id`, `valid_from/valid_to` (cấm suy diễn đồng xuất hiện) | W7.1 | **100% cạnh trong Graph có `evidence_id` trỏ về bài gốc**; 0 quan hệ suy diễn không có bằng chứng |

#### Giai đoạn 6 – Strategic Intelligence (`v3.1-strategic`)
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W6.1** | **Claim & Evidence Extraction Pipeline:** tự động tách `claim` (chủ thể, hành động/tuyên bố, đối tượng, thời điểm) và `evidence` gắn `independence_group` (độc lập vs syndication/chép lại) | W5.2, W7.1 | **100% claim quan trọng có nguồn truy xuất**; phân biệt chính xác nguồn độc lập vs đồng xuất |
| **W6.2** | **Cross-Source Verification & Cross-Event Analysis:** tổng hợp mức độ xác thực đa nguồn (`verified / partially_verified / disputed`), liên kết cụm sự kiện đa chiều (Campuchia – Thái Lan – Trung Quốc – ASEAN – biên giới) | W6.1, W4.3 | Truy vấn 1 chủ đề chiến lược trả về đầy đủ ma trận phản ứng các bên kèm nguồn gốc |
| **W6.3** | **Policy Tracking, Actor Position & Contradiction Detection:** theo dõi lập trường theo thời gian của từng chủ thể/cơ quan và phát hiện mâu thuẫn giữa các tuyên bố hoặc giữa tuyên bố với diễn biến thực tế | W6.2, W7.2 | Phát hiện chính xác các ca đổi lập trường/mâu thuẫn trong tập kiểm thử lịch sử, kèm bằng chứng đối chiếu 2 vế |

#### Giai đoạn 8 – Economic Intelligence Platform (`v3.2-economic`)
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W8.1** | **Di trú Economic Store & Mở rộng Connectors Chính thức:** chuyển `econ_snapshots` từ `state.json` vào bảng dài hạn trong EventStore; bổ sung parser/connector chuyên biệt cho **MEF, NBC, CDC, ADB project portal, IMF, NIS, MOC** (giữ nguyên chuẩn tách kỳ `monthly/ytd/quarterly/annual/event`) | W5.1 | Dữ liệu kinh tế không còn bị cắt sau 180 ngày / 200 bucket; 0 lỗi trộn kỳ năm/tháng |
| **W8.2** | **Project/Loan Lifecycle Tracker & Multi-Period Comparator:** gắn `project_id`/`loan_id` xuyên suốt `proposed → approved → signed → implementing → disbursed`; tự động sinh đối chiếu MoM, YoY, YTD và so sánh các kỳ dự báo GDP/lạm phát | W8.1, W7.1 | Theo dõi xuyên suốt được vòng đời khoản vay ADB/WB và xuất bảng biến động tự động với 100% số liệu truy nguồn |

* **Cổng chuyển Chặng 3 → Chặng 4:** 100% claim & cạnh đồ thị truy xuất được nguồn gốc; 4 trụ cột kinh tế chạy ổn định trên DB dài hạn; các báo cáo đối chiếu đa nguồn/liên sự kiện qua kiểm định thủ công của Boss.

---

### CHẶNG 4 – TRỞ THÀNH NỀN TẢNG OSINT (Mục tiêu: 04/2028 trở đi)

#### Giai đoạn 9 – Early Warning System (`v4.0-warning`)
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W9.1** | **Signal Detectors (Anomaly, Cadence, Drift, Convergence):** phát hiện tăng đột biến mật độ tin theo địa bàn/chủ đề, chuỗi thông cáo liên tiếp nhiều cơ quan, thay đổi chính sách/dự báo bất thường, và hội tụ các sự kiện riêng lẻ | W6.3, W7.2, W8.2 | Tái hiện được các đợt biến động lịch sử trong tập backtest |
| **W9.2** | **4-Tier Alert Engine & Explainability:** xuất cảnh báo theo 4 cấp (`Theo dõi` / `Chú ý` / `Quan trọng` / `Khẩn cấp`) kèm bằng chứng, tín hiệu kích hoạt và mức độ chắc chắn; xây benchmark đo **False Alarm Rate** & **Missed Alert Rate** | W9.1 | 100% cảnh báo có giải thích truy nguyên; đo được False Alarm & Missed Alert đạt ngưỡng Boss phê duyệt |

#### Giai đoạn 10 – Autonomous Intelligence Assistant (`v4.1-assistant`)
| Mã việc | Nội dung công việc | Phụ thuộc | Tiêu chuẩn nghiệm thu (PASS/FAIL) |
|---|---|---|---|
| **W10.1** | **Hybrid OSINT Retrieval Layer:** kết hợp FTS5 (từ khóa/đa ngôn ngữ) + Event Timeline + Entity Graph traversal + Economic Series query thành ngữ cảnh có cấu trúc | W5.2, W7.2, W8.2, W9.2 | Độ trễ truy xuất ngữ cảnh < 2 giây trên SQLite cục bộ |
| **W10.2** | **Grounded Synthesis & Interactive Interfaces:** xây dựng lệnh Telegram (`/hoi`, `/sukien`, `/chuthe`, `/baocao`) và CLI/Report generator; áp dụng kiểm định trích dẫn bắt buộc (câu nào không có `article_id`/`evidence_id` trong kết quả truy xuất thì không được khẳng định) | W10.1 | Trả lời chính xác bộ câu hỏi OSINT chuẩn (biên giới 30 ngày, chính sách kinh tế, dự án ADB, tuyên bố mâu thuẫn, dấu hiệu bất thường) với **100% claim có nguồn trích dẫn** |

---

## 3. Quy trình Nghiệm thu & An toàn Triển khai cho Mọi PR/Mốc (Single-Executor: Ge)

Vì **Ge** là đơn vị thực thi duy nhất, chất lượng được bảo chứng bằng kỷ luật kỹ thuật cứng thay cho cơ chế nhiều AI chồng chéo:
1. **Cổng 1 – Code & Static Gate:** `ruff check .` (0 lỗi), `pyright` (0 lỗi), `diff_safety_check.py` (không lộ secret, không đụng cấu hình trái phép).
2. **Cổng 2 – Automated Regression & Adversarial Tests:** `pytest` 100% pass; mọi tính năng mới phải có test đối kháng chứng minh fail trên logic cũ và pass trên logic mới.
3. **Cổng 3 – Quantitative Benchmark Gate:** Không chấp nhận "CI xanh" làm bằng chứng chất lượng phân tích — phải có số đo thực tế từ `eval_rnd108_live.py`, `eval_golden.py`, `benchmark_global_discovery.py`, `event_shadow_replay_report()`, và benchmark False/Missed Alert ở GĐ 9.
4. **Cổng 4 – Shadow → Canary → Production & Rollback Plan:** Mọi thay đổi ảnh hưởng pipeline lọc/lưu trữ bắt buộc chạy Shadow/Dry-run trước, có cờ tắt tức thì (`ENV` flag) và bản sao lưu dữ liệu có SHA-256 trước khi cutover.

---

## 4. Việc Làm Ngay Tiếp Theo (Bước Khởi động Chặng 1 – GĐ 1)

Nếu Boss phê duyệt 3 tài liệu kiến trúc – phân tích – kế hoạch này, Ge sẽ lập tức thực thi theo đúng thứ tự:
1. Lưu/đưa 3 tài liệu chuẩn vào `docs/architecture/` trong repo `newsbot` (nếu Boss đồng ý).
2. Bắt tay vào **W1.1 & W1.2** (sửa script deploy VPS đang thiếu module + dọn 6 test fail baseline + kiểm tra đầy đủ `ruff`/`pyright`/`pytest`).
3. Tiếp nối bằng **W1.3 → W1.5** (đo độ trễ end-to-end, diễn tập backup/rollback và tách module `bot.py` an toàn từng bước).

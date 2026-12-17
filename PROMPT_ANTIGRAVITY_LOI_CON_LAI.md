# PROMPT GỬI ANTIGRAVITY — Xử lý TOÀN BỘ lỗi còn lại của Newsbot (kiểm toán 17/12/2026)

Bạn là kỹ sư Python làm việc trên repo `hoangcothanhthe1999-dotcom/newsbot` (bot tin tức Campuchia gửi Telegram, chạy trên GitHub Actions/VPS). Nhiệm vụ: sửa TẤT CẢ lỗi còn lại trong danh sách bên dưới, theo từng lô nhỏ, có test hồi quy, không phá hành vi đang chạy.

## 0. Bối cảnh và quy tắc bắt buộc

- Nhánh gốc: `main`. PR #410 (nhánh `claude/pensive-bell-nm3kzy`) đã sửa 8 nhóm lỗi; tạo nhánh mới từ nhánh đó (hoặc từ `main` sau khi #410 được merge): `fix/audit-20261217-batch-N`.
- Python >= 3.11 (mã dùng `from datetime import UTC`). Cài phụ thuộc: `pip install -r requirements.txt -c constraints.txt pytest`.
- Cổng chất lượng trước MỖI commit, tất cả phải xanh:
  - `ruff check .` (cấu hình `ruff.toml`, giữ nguyên `extend-ignore`)
  - `python -m pytest -q` (hiện 2422 + 10 test, tất cả pass; mất khoảng 3 phút)
- Tuyệt đối KHÔNG: bỏ/skip/làm yếu test hiện có để qua cổng; ghi khóa, token, URL có token vào mã, log, test hay tài liệu (dùng chuỗi giả như `"A" * 40`); đổi hành vi không liên quan lỗi; refactor lớn ngoài phạm vi.
- Mỗi lỗi: (1) tái hiện bằng test đỏ trước, (2) sửa tối thiểu, (3) test xanh, (4) ghi 1 dòng trong mô tả PR. Test mới đặt trong `tests/test_audit_20261217_batchN.py`.
- Phân loại độ chắc chắn của từng lỗi dưới đây: **[XM]** = đã tái hiện/đọc mã, sửa thẳng; **[SL]** = suy luận, PHẢI tự tái hiện trước khi sửa, nếu không tái hiện được thì ghi "không tái hiện, bỏ qua" trong PR thay vì sửa bừa; **[CXM]** = chưa xác minh, kiểm tra trước, chỉ sửa khi chứng minh được.
- Chia PR theo lô (mỗi lô 1 PR nháp, không gộp): Lô 1 `bot.py` luồng gửi/AI/retry, Lô 2 `bot.py` quét/state/log, Lô 3 lọc tin, Lô 4 intelligence, Lô 5 event_store, Lô 6 scripts/CI/deploy/phụ thuộc.
- Không merge, không đụng secret của repo, không thay đổi `.github/workflows` ngoài những mục nêu rõ.

## Lô 1 — bot.py: gửi Telegram, AI, retry

1. **bot.py ~5844-5885 (`send`)** [XM] Tin chia nhiều phần: phần đầu lỗi không-vĩnh-viễn (429 vượt `TG_RETRY_AFTER_CAP`, STOP, 5xx/lỗi mạng không timeout) mà vòng lặp vẫn gửi các phần sau, rồi hàm trả `None` làm bên gọi gửi lại cả tin, sinh trùng. Sửa: `break` khi một phần lỗi không-vĩnh-viễn và chưa có phần nào gửi được, hoặc ghi nhớ số phần đã gửi. Test: giả lập `tg()` trả `None` lần đầu, khẳng định không gọi tiếp các phần sau.
2. **bot.py ~5876** [XM] `elif any_sent: time.sleep(1); res = tg(...)` thử lại vô nghĩa với 429 vượt trần và lỗi 400 "message is too long". Bỏ retry khi `_is_last_tg_rate_limited()` hoặc có `_last_tg_error`.
3. **bot.py ~5785 (`tg`)** [XM] `time.sleep(2 + attempt*2)` không nhận STOP; dùng `_tg_wait`.
4. **bot.py ~5780-5810 (`tg`)** [SL] 502/504 không có JSON làm `r.json()` ném lỗi, `sendMessage` bị thử lại tối đa 5 lần dù Telegram có thể đã nhận (trùng tin); `data = r.json()` có thể là list làm `data.get` ném `AttributeError`; `{"ok":false,"error_code":5xx}` không `retry_after` thì `return None` ngay. Sửa theo hướng: kiểm kiểu `data`, coi 502/504 trên `sendMessage` là "có thể đã gửi" (không retry mù), có retry hạn chế cho 5xx có JSON.
5. **bot.py ~5821-5832 (`split_message`)** [XM] Dòng dài > 3800 ký tự bị giải mã thực thể rồi vẫn gửi với `parse_mode=HTML` (`<x>` thành thẻ lỗi). `html.escape` lại các đoạn plain hoặc gửi không kèm `parse_mode`.
6. **bot.py ~5889 (`edit`)** [XM] `text[:4096]` cắt HTML giữa thẻ/thực thể và `edit()` không có nhánh fallback "parse entities". Thêm fallback như `send`, hoặc cắt an toàn.
7. **bot.py ~6425-6426, 6521, 6526, 6551, 6568, 6591, 6597, 6600, 8321** [XM] Cắt `[:3800]` sau `html.escape`/thẻ `<b>` có thể cắt giữa `&amp;` hay thẻ. Tạo helper `safe_truncate_html(s, n)` (cắt trước khi escape hoặc lùi về ranh giới thực thể/thẻ) và dùng ở các chỗ này.
8. **bot.py ~4559-4580 (`summarize`)** [XM] `try` bọc cả vòng `for d in data`; một dòng AI `hot` không phải số hoặc `d` không phải dict làm bỏ cả lô và gọi AI lại. Đưa `try/except` vào trong từng dòng, kiểm `isinstance(d, dict)`, ép `hot` có kiểm tra.
9. **bot.py ~3088, 3210, 3297** [XM logic] JSON từ AI không kiểm kiểu: `d.get("vi", [])` trả `None`/chuỗi gây `TypeError` hoặc duyệt từng ký tự (từ khóa 1 ký tự). Dùng `x = d.get(k); x = x if isinstance(x, list) else []` cho mọi trường lấy từ AI; bọc lời gọi `ensure_expansions`/`ensure_lang_translations` ở ~7864-7867 bằng `try/except` + `log.exception` để một lỗi không hủy cả vòng.
10. **bot.py ~4377-4381** [XM] Mọi 401/403 tính là `key_errors`, vòng thử model dừng, key nghỉ 3600s, nhãn trạng thái ghi sai. Chỉ tính `key_errors` khi 401 hoặc thân lỗi có "API key not valid"; 403 thì thử model kế.
11. **bot.py ~4345-4348, 4216-4217** [XM] Phản hồi 200 nhưng rỗng (chặn an toàn) làm Gemini nghỉ 5 phút cho mọi lời gọi. Chỉ đặt cooldown cho lỗi mạng/5xx/429.
12. **bot.py ~3935-3940 (`_is_daily_quota_error`)** [SL] Có thể không nhận ra hết hạn mức ngày của Gemini (`quotaId` viết liền như `...PerDay...`). So khớp bỏ khoảng trắng/gạch, hoặc đọc `retryDelay`/`QuotaFailure`. Test bằng mẫu thân lỗi giả theo định dạng Gemini.
13. **bot.py ~4272, 4320-4321 (`discover_models`)** [XM] `_models["discovered"] = True` đặt trước khi gọi API; lỗi một lần thì không bao giờ thử lại. Chỉ đặt khi nhận danh sách, hoặc thêm hạn thử lại.
14. **bot.py ~3994-4001** [XM] Header `x-ratelimit-reset-*` dạng "200ms" bị bỏ do regex thiếu `ms`; lấy `max` giữa hai reset có thể nghỉ quá lâu. Thêm `ms` vào regex/bảng đơn vị.
15. **bot.py ~7822-7832, 7707-7718** [SL] Gặp 429 `retry_after` lớn vẫn `continue` gửi tiếp; dừng gửi chat đó trong vòng này khi `rate_limited` và đặt cooldown theo `retry_after`.
16. **bot.py ~7604-7699, 7807-7816** [SL] Claim `_in_flight` không nằm trong `try/finally`; ngoại lệ làm kẹt claim, tin bị `pop` khỏi `pending` mà không gửi. Bọc từ chỗ claim tới chỗ gửi trong `try/finally` để release/unclaim phần chưa xử lý.
17. **bot.py ~7863, 7430, 8008** [SL] `release_pending_queues`/`deliver_deferred` không có `try`; bản ghi `pending` hỏng làm `run_cycle` thoát trước `fetch_many`. Bọc từng chat bằng `try/except` + `log.exception`.
18. **bot.py ~7613-7632** [XM hành vi, ý đồ CXM] Hàng đợi sáng gửi tối đa 25 tin, phần dư bị ghi "sent" và bỏ vĩnh viễn không báo. Gửi phần dư dưới dạng tin danh sách (`send_batch_groups`) hoặc để lại trong `pending`. Hỏi chủ repo nếu thấy có chủ ý.
19. **bot.py ~7236 (`apply_hot_filter`)** [SL] `info.get("hot", 0) < 4` coi "chưa chấm" như hot thấp rồi ghi "sent" vĩnh viễn với chat `hot_only`. Chỉ loại khi `"hot" in info`.
20. **bot.py ~8258-8330 (`daily_briefing`)** [XM+SL] (a) lấy tin từ `STATE["items"]` toàn cục, không lọc theo `it["to"]`/`tags` của từng chat, nên chat khác chủ đề nhận tin của nhau; (b) mọi chat gửi lỗi thì mỗi phút gọi AI một lần trong 4 giờ. Lọc theo chat và ghi mốc thử (cooldown ~30 phút) trước khi gọi AI.
21. **bot.py ~6260-6261 (`claim_owner`)** [XM, rủi ro cấu hình] Khi không đặt `TELEGRAM_OWNER_ID` và `ALLOWED_USERS` rỗng, người lạ đầu tiên `/start` thành chủ bot. Từ chối `claim_owner` khi `ALLOWED_USERS` rỗng ngoài môi trường dev, và ghi cảnh báo khởi động rõ ràng.
22. **bot.py ~5719-5760** [XM] `alerts[cid_str] = now` ghi trước khi gửi nên gửi lỗi thì không nhắc lại 24h; `_scrub_tg(description)` chèn vào tin HTML không `html.escape`. Chỉ ghi mốc sau khi gửi được; escape.
23. **bot.py ~8050-8053, 8251-8255** [XM] `heartbeat` và `error_alert` ghi mốc "đã gửi" trước khi gửi. Chỉ ghi sau khi `send` trả khác `None`.
24. **bot.py ~8526-8532** [XM] Mã chết: thông báo "bot đã chạy" không bao giờ gửi, chat đang tắt bị nhắc mỗi lần khởi động không theo giới hạn 6h. Dựng lại `note` đúng ý định và kiểm `last_notice` cho cả nhánh paused.
25. **bot.py ~8415-8416** [XM] `WAKE.wait()` rồi `WAKE.clear()` làm mất tín hiệu đặt giữa hai lệnh. Clear trước khi bắt đầu chu kỳ hoặc dùng `if WAKE.wait(): WAKE.clear()` đặt đúng chỗ.
26. **bot.py ~6897-6913 (`event_key`)** [XM, một phần đã né] "exercise restraint/caution" vẫn bị coi là tập trận; đồng thời "us" khớp đại từ "us" và khóa `econ_financing` rơi về sector "general". Chỉ coi "exercise(s)" là tập trận khi đi cùng joint/military/naval/live-fire/war; chỉ dùng "u.s."/"united states" cho actor US; xử lý sector.
27. **bot.py ~5332 (`drop_irrelevant`)** [SL] `min(r for _, r in res.values())` chọn lý do theo thứ tự chữ cái. Chọn theo mức ưu tiên cố định.
28. **bot.py ~4464-4469, 6396-6410, 6574-6577, 5369/5508/7176/7510** [XM/CXM] Tin `ts` rỗng không bao giờ bị loại theo hạn 45 ngày; `float(it.get("ts"))` thiếu `try` ở `/hoi`; `/sukien` không escape `%`/`_` của LIKE; `_DEDUPE_UNAVAILABLE_IDS` là set toàn cục `.clear()` nếu `ai_dedupe` chạy đồng thời (CXM, kiểm trước).

## Lô 2 — bot.py: quét nguồn, state, log

1. **bot.py ~1053-1058 (`_is_deliberate_block`)** [XM] Khớp chuỗi con "403"/"401"/"429" trong URL/cổng (ví dụ `/feed/14031`) nên lỗi tạm bị coi là bị chặn, cooldown 6h thay vì 30 phút. Khớp `\bHTTP (401|403|429)\b` hoặc truyền cờ có kiểu.
2. **bot.py ~1439 so với 1399-1424 (`fetch_page`)** [XM mã] Ghi "đã thấy" mọi link nhưng chỉ trả 120 link đầu, bài mới ở vị trí >120 bị mất. Cắt xuống 120 trước khi ghi `seen`, hoặc chỉ ghi seen cho link trả ra.
3. **bot.py ~1010 (`_retry_after_seconds`)** [XM] `"²".isdigit()` True nhưng `int()` ném `ValueError`; dạng HTTP-date luôn `None`. Dùng `isascii() and isdecimal()` và tái dùng `_retry_after_header_seconds` (~3946).
4. **bot.py ~1368-1369** [XM mã] `fetch_page` bỏ `Retry-After` của 429. Gắn `retry_after` vào `ReaderBlocked`.
5. **bot.py ~837 (`detect_lang`)** [XM] Tiếng Pháp/Tây Ban Nha bị nhận là "vi"; một ký tự CJK/Khmer/Thái làm cả tiêu đề bị gán ngôn ngữ đó. Chỉ gán "vi" khi có ký tự đặc trưng Việt (ă ơ ư đ và dấu hỏi/nặng/ngã) hoặc ngưỡng tỷ lệ.
6. **bot.py ~586-605, 409** [SL] Ghi state không `flush`+`os.fsync`, tên `.tmp` cố định. Thêm fsync và `tempfile.mkstemp(dir=...)`.
7. **bot.py ~1746-1754** [SL] Gọi nguồn dự phòng lặp mỗi lần quét khi `skip_until` chưa hết. Ghi `_feed_cache[key]` cả khi rỗng.
8. **bot.py ~1299** [XM mã] Gửi nguyên URL (kể cả query) cho `r.jina.ai`. Bỏ query và loại URL có userinfo trước khi gửi.
9. **bot.py ~1721** [SL] `date_gmt or date`: nếu thiếu `date_gmt` thì lệch 7 giờ. Chỉ dùng `date_gmt`, thiếu thì dùng lúc phát hiện.
10. **bot.py ~156 (`_load_dotenv`)** [XM] Không bỏ chú thích cuối dòng ` # ...`. Tách ngoài dấu nháy.
11. **bot.py ~297, 1550, 1597-1598, 1841-1842** [XM] `except Exception: pass` nuốt lỗi quan trọng; thay bằng `log.warning` với tên ngoại lệ.
12. **bot.py ~2352-2355, 2988-2989** [SL] `_fetch_feed` duyệt `STATE["chats"]` không giữ `state_lock` (24 luồng); `run_dynamic_watchlist` ghi đè bằng bản chụp nông. Giữ khóa/duyệt snapshot `list(...)`, gộp theo khóa khi ghi.
13. **bot.py ~3715-3731, 2372, 2918-2921** [XM/SL] Không giới hạn dung lượng trước khi tải (kiểm `len(r.content)` sau khi tải xong), `_fetch_watchlist_html` đọc `r.text` không giới hạn. Dùng `stream=True` + trần byte + trần thời gian tổng.
14. **bot.py ~3620, 3655, 3659, 3707, 3738, 3578** [XM] Log domain/URL không che `user:pass@` (`p.netloc`). Dùng `p.hostname` hoặc bọc `_sk()`. Kèm: `trace_item.py:118` in nguyên link người dùng nhập.
15. **bot.py ~2711-2748, 3412-3413** [SL] Tập URL Google/Bing tính lại ở `collect_topic` khác lúc fetch nên tin vòng đó có thể mất. Chụp danh sách URL một lần ở `chat_urls` và dùng lại.
16. **bot.py ~3781-3784** [XM] `urgent_ai.__exit__` đặt `_tls.urgent = False` vô điều kiện nên lồng nhau mất cờ; lưu giá trị cũ rồi khôi phục.
17. **bot.py ~2498 / `_redact` ~2145** [CXM] `_redact` không che `?key=`; hiện an toàn chỉ vì `youtube_reader` chỉ log tên kiểu lỗi. Làm `_redact` che cả `key=`, `token=`, `access_token=`, `sig=`.

## Lô 3 — lọc tin và thời gian

1. **filter_rules.py ~1064-1089 (`is_clear_non_news_noise`)** [XM] `has_cambodia` chỉ xét `title`; xét cả `desc`.
2. **filter_rules.py ~756, 1163-1169 (`is_pure_international_news`)** [XM] "ream" khớp "mainstream/dream/stream"; `urlparse` không `try` (link dị dạng ném `ValueError`). Cùng kiểu ở `web_reader.py:43` và `bangkokbiznews_sitemap.py:38`. Ranh giới từ + `try/except ValueError`.
3. **filter_rules.py ~226-231 (`is_protected_timely_report`)** [SL] Chuỗi con "policy", "legislation" cộng `link` vào `text` nâng hạn tuổi lên 72h. Dùng cụm cụ thể, bỏ `link`.
4. **filter_rules.py ~802-809 và semantic_filter.py ~80-83** [XM hành vi] Regex backtracking bậc hai (40.000 ký tự "1,1,1,..." mất ~32 giây). Giới hạn độ dài đầu vào (cắt `text` ở khoảng 2000 ký tự trong `has_protected_news_signal`) và/hoặc `\d{1,15}`.
5. **semantic_filter.py ~76** [XM] "concert" khớp "concerted"; ~204 và ~259-260: token `[a-z0-9]{2,}` cắt tiếng Việt có dấu thành mảnh (Jaccard thổi phồng) và `int(ai_result.get("s"))` ném `ValueError` với "4/5". Dùng `\w`/NFKD và bọc `int()` trong `try`. (Các hàm này hiện chỉ gọi từ test nên ưu tiên thấp.)
6. **ai_pipeline.py ~148-153 và telegram_delivery.py ~41-42** [XM] `_vietnamese_title_level` trả 0 nếu có bất kỳ ký tự Khmer/Thái/CJK, kể cả trong ngoặc, nên bản dịch hợp lệ có tên gốc trong ngoặc bị từ chối và tin hết hạn mà không gửi. Chỉ xét ký tự ngoại ngữ ngoài ngoặc. Thêm `try` theo từng tin trong `batch_telegram_items` (dòng ~96-97) để một tin lỗi không hủy cả lô.
7. **ai_pipeline.py ~21-30 (`ai_json`)** [XM] Chỉ thử `raw_decode` từ dấu `[`/`{` đầu tiên. Lặp qua mọi vị trí tới khi decode được list/dict hợp lệ.
8. **item_time.py ~51-77, 129-130** [XM hành vi, tác động SL] Chuỗi không múi giờ hoặc "ICT/WIB" bị coi là UTC (lệch +7h). Thêm bảng ánh xạ ICT/WIB/+07 và cấu hình múi giờ theo nguồn khi biết.
9. **web_reader.py ~23 (`_TEXT`)** [SL] Lấy div đầu tiên, bài trả lời t.me/s mang nội dung bài được trả lời. Loại div có `reply_text`, hoặc chọn `js-message_text`.
10. **event_time.py ~28-32 và check_run.py ~101-102** [XM] `[^\w]+` biến dấu Khmer/Thái thành khoảng trắng, `find_dup_sent` mù với Khmer. Dùng tokenizer kiểu `title_tokens` của bot.py.
11. **telegram_delivery.py ~84-110 và ~20-23** [XM] Tin đơn dài hơn `limit` không bị cắt (title/link); "thái" khớp "thái độ/sinh thái". Cắt title/link; khớp "thái" theo ranh giới từ hoặc cụm "Thái Lan".
12. **comtrade_stats.py ~18-20, 81, 118; wb_news.py ~65** [CXM/SL] `period` không cố định và giờ luôn là lúc quét; `lnchdt or upd_dt`. Kiểm bằng dữ liệu mẫu trong `tests/fixtures` trước khi sửa.
13. **tg_reader.py ~42-43, 127-129** [SL] Kết nối lại tạo client mới không `disconnect` client cũ; `get_reader` giữ `_lock` khi `connect()` tới 60 giây. Disconnect client cũ, hủy future khi hết thời gian.
14. **daily_alert.py ~73, 92; watchdog.py ~159; check_run.py ~243-244; daily_table.py ~202-203; silence_monitor.py ~48-51** [XM] `subprocess.run(timeout=600)` không bắt `TimeoutExpired`; gửi Telegram không retry/429; `except Exception: pass` khi tải log làm báo cáo thành "0 phiên"; `float()/int()` không `try`; `load_owner` không kiểm ID dương. Bắt `TimeoutExpired` và gửi "báo cáo lỗi", retry 2-3 lần theo `retry_after`, đếm và hiển thị số log không tải được, bọc ép kiểu bằng `try`. Ngoài ra `check_run.py:57` `s['sent']` ném `KeyError` khi thiếu khóa.

## Lô 4 — module intelligence

1. **early_warning.py ~95 và strategic_intelligence.py ~255-300** [XM, mức cao] `detect_contradictions` quét toàn bộ lịch sử không cửa sổ thời gian, mâu thuẫn cũ cộng điểm mãi mãi; một cặp bị đếm hai lần. Thêm tham số `since`/`now`, lọc theo `reported_at`, khử trùng lặp theo cặp.
2. **early_warning.py ~145, 176-191** [XM mã] `alert_id` nhúng số đếm nên mỗi lần đổi sinh cảnh báo mới; `INSERT OR REPLACE ... resolved_at NULL` mở lại cảnh báo đã đóng. Dùng id theo (topic, cửa sổ ngày).
3. **early_warning.py ~98-107 và economic_intelligence.py ~219-237** [SL] So `pct_value` giữa 2 quan sát cùng bucket `macro_general` trộn nhiều đại lượng; `json.loads`/`abs` không `try`. Chỉ so cùng `data_period`/chỉ số, bọc `try`.
4. **economic_intelligence.py ~210** [XM] Regex `pct_value` cho "-0.8%" ra 8.0 và "+6.1%" ra 1.0. Dùng `(?<![\d.,])([+\-]?\d+(?:[.,]\d+)?)\s*%` rồi parse có dấu.
5. **event_intelligence.py ~273, 277, 428-460, 357-361, 380-388** [XM] Các marker khác vẫn khớp chuỗi con ("mod" trong "model", "met" trong "method"); gộp sự kiện quá rộng chỉ vì chung actor "cambodia"; Jaccard vô nghĩa với chữ Hán/Thái/Khmer; `detect_event_conflict` gắn "disputed" chỉ vì có "reports"/"did not". Dùng ranh giới từ cho mọi marker, yêu cầu chung ít nhất một khái niệm không phải actor, tokenizer n-gram ký tự cho chữ không có khoảng trắng.
6. **dynamic_watchlist.py ~689, 765-767, 774, 806-808** [XM, mức cao] `is_initial` dựa trên `last_checked_at` nên sau một lần lỗi/bị chặn, lần thăm dò thành công đầu tiên phát mọi link thay vì tối đa 3 (trang 500 link thì 500 tin). Dùng cờ riêng `baseline_done` (hoặc `not seen_links`).
7. **dynamic_watchlist.py ~562-563, 253-263, 470/483/764/769** [XM] `break` khi watchlist đầy làm URL cũ không được gia hạn TTL (đổi thành `continue`/gia hạn trước); `canonicalize_url` không bắt `ValueError` (cổng sai, IPv6 hỏng); `search_fn`/`public_check`/`robots_check` nằm ngoài `try`. Bọc từng mục trong `try` và tăng `consecutive_errors`.
8. **replay_dec.py ~75** [XM mã] So `tid` với tuple `(id, kw)` từ `ai_relevant`; dùng `{u[0] for u in unknown}`.
9. **source_intelligence.py ~79-80, 247-253, 604** [XM] `redact_secret_text` bỏ sót `https://TOKEN@host`, `?access_token=`, `?auth=`, `&sig=`, `/bot<id>:<token>/`, mật khẩu chứa `@`; `classify_content_nature` dùng `_domain_of(link or domain)` nên tin chỉ có `domain` bị gắn `press_report`. Mở rộng regex và dùng `domain or _domain_of(link)`.
10. **economic_audit.py ~349-411, 380-382** [XM] `yield_rate` đếm cả bản ghi `source_stats`, tên nguồn cắt 40 ký tự không khớp, đếm theo bước thay vì theo tin; `rec.get` ném `AttributeError` khi dòng JSON là số/list. Loại `stage=="source_stats"`, so khớp theo `[:40]`, đếm theo `tid` duy nhất, `isinstance(rec, dict)`.
11. **osint_assistant.py ~115, 148, 157, 177** [XM mã] `search_articles_fts` không lọc `days`; so alias chuỗi con ("mod"); mâu thuẫn và cảnh báo không lọc theo truy vấn/ngày. Truyền cutoff, lọc theo truy vấn.
12. **pdf_intelligence.py ~95-110, 23** [XM mã] `max_items` chỉ đếm lần thành công nên PDF lỗi không bị giới hạn lần thử; `urlparse` không `try`. Giới hạn số lần thử, bọc `try`.
13. **trace_item.py ~61, 118, 121** [XM mã] `domain_of` dùng `netloc` (kèm port/userinfo); in nguyên link ra stdout. Dùng `.hostname`, che query/userinfo.
14. **intelligence_db.py ~465, 479, 386; event_intelligence.py ~161** [XM/SL] URI `file:{path}?mode=ro` không `quote`; `url.split("/")[2]` lấy domain kèm port/userinfo; `ON CONFLICT(source_id) DO NOTHING` làm `source_type` không bao giờ nâng lên `official`. Dùng `urllib.parse.quote`, `urlsplit().hostname`, `DO UPDATE` khi `excluded.source_type='official'`.
15. **forward_calendar.py ~19; gdce_stats.py ~25, 60-64; global_discovery.py ~198; userinfo_scrub.py; eval_golden.py ~78-79; investigate.py ~38, 78** [XM mã/SL/CXM] Mốc GDCE bị bỏ khi đang giữa cửa sổ; ô trống làm lệch chỉ số cột, `HOST in url` so chuỗi con; `response.json()` không `try`; `strip_userinfo_text("Reuters:abc@x.com tells")` cắt nhầm; `argv.index` không kiểm; `KeyError` với bản ghi thiếu trường. Sửa từng mục, mục [CXM] kiểm trước.

## Lô 5 — event_store

1. **event_store.py ~619-623, 698, 727-732** [XM] Race khi hai tiến trình cùng mở DB trống: `existing_objects` đọc trước `BEGIN IMMEDIATE`. Đọc lại sau khi giữ khóa hoặc dùng chèn có kiểm tra.
2. **event_store_shadow_ingest.py ~337-363** [XM] Một item lỗi ở bước ghi hủy cả lô và lặp lại mỗi chu kỳ. Bắt lỗi theo từng item (IntegrityError tính duplicate), kiểm `lang` bằng `validate_language_tag` ngay ở `build_rows`.
3. **event_store_t06.py ~486, 1113; event_store.py ~941-1015; event_store_a1.py ~268-270, 93/136/148/164** [XM] `reported_time`, `ingested_at`, `valid_from/valid_to` không bắt buộc ISO-8601 có múi giờ. Bắt buộc aware và chuẩn hóa UTC "Z" khi ghi (như đã làm cho `effective_time` instant). Cần migration/tương thích dữ liệu cũ: kiểm tra cẩn thận.
4. **event_store_a1_schema.py ~274-283, 298-316** [XM] View `event` bậc hai do thiếu index `decision_record(revokes_decision_id)`. Thêm `CREATE INDEX ... WHERE revokes_decision_id IS NOT NULL` vào `LEDGER_SCHEMA` (kèm bản kiểm schema/inventory tests).
5. **event_store_a1_schema.py ~306-311 và event_store_a1.py ~49-56** [XM] `julianday()` không parse định dạng mà Python chấp nhận. Chuẩn hóa UTC "Z" khi ghi hoặc kiểm bằng regex.
6. **event_store_t06.py ~144-147, 165-180, 341-354, 132-143** [XM] Khóa thời gian day/hour không chuẩn hóa chuỗi ("20261216" khác "2026-12-16") nên trùng update; DST không tồn tại/mơ hồ làm từ chối cả ngày. Lưu `local_date.isoformat()` sau khi parse; dùng khoảng [00:00 fold=0, 00:00 ngày kế] theo UTC.
7. **event_store_shadow_ingest.py ~154-168, 198-205** [XM] `canonical_url` bỏ `params` (`/x;id=1` = `/x;id=2`), không chuẩn hóa percent-encoding, không loại tham số phiên xoay vòng (PHPSESSID); query nhạy cảm (`token=`) được lưu nguyên. Giữ `params`, `unquote` có chọn lọc, loại thêm khóa phiên/nhạy cảm.
8. **event_store_t06.py ~361-366, 448-452** [XM mã] Đọc toàn bộ `event_update_t06_identity` rồi lọc bằng Python (O(N²)). Thêm `WHERE ... IN (...)`.
9. **event_store.py ~268-283, event_store_text.py ~42-50, 145-148** [XM] `UNIQUE(entity_id, alias, language, script)` dùng alias gốc thay vì `alias_normalized`; `validate_script("Abcd")` lọt. Đổi UNIQUE (cần migration) và kiểm script bằng tập SCRIPT trong `event_store_bcp47_data`.
10. **event_store_a1.py ~177; event_store_transition.py ~77-82, 152-156; event_store_write.py ~568-633; event_store_audit.py ~62-87** [SL/CXM/XM] `input_id` ghép bằng ":" không escape; `state_key` khác nhau cho `1` và `1.0`; coordinator kẹt nếu SQLite tự rollback (CXM); `audit()` chạy PRAGMA lặp trong vòng. Kiểm trước, sửa khi tái hiện được.

## Lô 6 — scripts, CI, triển khai, phụ thuộc

1. **scripts/backup_and_rollback.py ~170-177, 163, 174** [XM, mức cao] Restore bằng `os.replace` không xử lý `-wal`/`-shm` ở đích (SQLite phát lại WAL cũ lên DB vừa khôi phục); `.pre-rollback.bak` tên cố định bị ghi đè ở lần restore thứ hai; không audit lại sau restore. Xóa/checkpoint `dest-wal`/`dest-shm` trước khi replace, từ chối nếu tiến trình khác còn mở DB, đặt tên `.pre-rollback.bak` theo sha/timestamp với `O_EXCL`, chạy `_audit_sqlite(dest)` và so khớp SHA sau restore.
2. **scripts/validate_telegram_group.py ~20-23, 44-47** [XM] Token trong URL; `InvalidURL` chứa cả đường dẫn có token, `main()` in `{exc}` ra log CI; `replace("\\n"," ")` là no-op. In `type(exc).__name__`, từ chối token chứa ký tự ngoài `[0-9A-Za-z:_-]`.
3. **scripts/build_review_diff.py ~204-223** [XM] `base`/`head` chỉ kiểm độ dài 40 nên `--output=...` bị git hiểu là tùy chọn. `re.fullmatch(r"[0-9a-f]{40}")` và thêm `--end-of-options`/`--`.
4. **scripts/{groq,openrouter,cloudflare}_review.py** [XM] Chỉ bắt `URLError`/`TimeoutError`, để lọt `ConnectionResetError`/`RemoteDisconnected`/`IncompleteRead`; `openrouter_review.py:371` không `isinstance(result, dict)`; `urllib` giữ `Authorization` khi redirect. Bắt `(OSError, http.client.HTTPException)`, kiểm kiểu, dùng opener không theo redirect.
5. **scripts/shadow_snapshot_branch.py, intelligence_snapshot_branch.py** [SL] 3 lần thử lại không backoff, "stale info" báo sai khi push đã thành công; `restore()` không bắt `EOFError`/`zlib.error`/`sqlite3.DatabaseError`/`KeyError`, `tmp_db` sót. Backoff ngắn, kiểm `ls-remote`, mở rộng `except`, dọn trong `finally`.
6. **scripts/groq_review.py ~183, 200, 661, 679; openrouter_review.py ~223** [XM/SL] `splitlines()` cắt cả tại `\x0c`/`\u2028` làm `split_review_diff` trả `None`; `sleep(65)` mỗi chunk vượt giới hạn workflow 13 phút khi diff >~10 chunk. Dùng `split("\n")`, đặt trần số chunk.
7. **scripts/diff_safety_check.py ~32 so với openrouter_review.py ~86, groq_review.py ~389** [XM] Danh sách đường dẫn cấm không thống nhất (cổng 0-token không chặn `golden/`). Gom một danh sách dùng chung.
8. **scripts/scrub_decisions_jsonl.py ~164, 345-348; source_probe.py ~27; osint_ask.py ~38; eval_rnd108_live.py ~77-80** [XM/SL] Bỏ qua dòng mã hóa `@` thành `\u0040`; `restore` không kiểm backup thuộc đích; `is_global` True cho `64:ff9b::/96` và `fec0::/10`, timeout theo thao tác không phải tổng; `IntelligenceDB(args.db)` tạo thư mục/DB mới khi gõ sai; `setdefault` cho `STATE_FILE` có thể ghi vào đường dẫn thật. Parse JSON trước khi lọc, chặn thêm hai dải IPv6 và đặt deadline tổng, kiểm `Path(db).is_file()` / mở `mode=ro`, gán cứng đường dẫn tạm.
9. **.github/workflows/gemini-review.yml ~293-299** [CXM] Artifact trong thư mục ẩn `.gemini-review/` có thể bị `upload-artifact` ≥ v4.4 loại. Thêm `include-hidden-files: true` và `if-no-files-found: error`. Kiểm bằng một lần chạy thử trên PR nháp trước khi coi là xong.
10. **gemini-review.yml ~138 và GEMINI.md ~82; GEMINI.md ~72 so với gemini-review.yml ~143** [XM] `golden/golden_holdout.jsonl` nằm trong workspace Gemini CLI đọc được (chỉ cấm bằng prompt); GEMINI.md và prompt mâu thuẫn định dạng đầu ra. Xóa tệp khỏi workspace trước bước Gemini hoặc dùng `.geminiignore`; thống nhất một định dạng.
11. **telegram-staging-e2e.yml ~11-12, 39, 48** [XM] Tên nhánh cứng đã có thể bị xóa; bước checkout thừa. Bỏ hoặc thành input được kiểm chứng.
12. **ci.yml ~22** [XM] Push vào `main` chỉ chạy CI khi đổi `*.py`/requirements/...; thêm `golden/**` và `tests/**`.
13. **newsbot.yml ~125-126, 142-144, 301-302, 359-360, 380-381; state-migration.yml ~105-106** [SL] `add-mask` chỉ che chuỗi header đầy đủ; thêm `::add-mask::` cho phần base64 riêng.
14. **cloudflare-free-smoke.yml dòng 1; deploy_vps.ps1 dòng 1** [CXM] BOM UTF-8. Giữ BOM ở `.ps1` (cần cho PowerShell 5.1), bỏ ở YAML nếu GitHub không chấp nhận.
15. **deploy/deploy_vps.ps1 ~55-67 và install_server.sh ~11, 41; install_server.sh ~79** [SL/XM] Gói chứa `.env` và phiên Telegram tải lên `/tmp/3x_upload.tgz` tên cố định (umask mặc định); `StrictHostKeyChecking=accept-new`; `Restart=always` kèm `sys.exit(2)` gây vòng restart. Upload vào thư mục riêng với `umask 077`/`chmod 600`, khuyến nghị khóa SSH, thêm `RestartPreventExitStatus=2`.
16. **run_windows.bat ~17-18, 25, 130, 137; DANG_NHAP_TELEGRAM.bat:6; LAY_CHUOI_PHIEN.bat:3** [XM] `pip install` không có `-c constraints.txt`, kiểm import thiếu `pypdf`/`googlenewsdecoder`, `pip install telethon` không ghim. Thêm `-c constraints.txt`, kiểm đủ gói, ghim `telethon==1.46.0`.
17. **requirements/constraints/ci.yml/dependabot.yml** [XM/CXM] Chỉ ghim gói trực tiếp, gói gián tiếp (`lxml`, `urllib3`, `idna`...) trôi; `urllib3`/`idna` được import trực tiếp nhưng không khai báo; công cụ (`ruff`, `pyright`, `pytest`) ghim lặp ở nhiều workflow; Dependabot có thể không đọc `constraints.txt`. Khai báo `urllib3`/`idna`, gom công cụ vào một tệp (`dev-requirements.txt`) cho Dependabot, cân nhắc `pip-compile`. `openpyxl` là phụ thuộc thừa (không có `import openpyxl`): gỡ và sửa README, hoặc xác nhận với chủ repo trước.
18. **README.md** [XM] `CHECK_INTERVAL` mặc định ghi 180 nhưng mã là 60; mục kênh Telegram công khai cần `TG_API_ID/TG_API_HASH/TG_SESSION` nhưng `newsbot.yml` không truyền; nút "Xuất Excel" đã chết. Sửa tài liệu cho khớp.
19. **.gitignore** [XM] Thiếu `.env.*` (giữ `!.env.example`), `*.session` tổng quát, `venv/`, `.pytest_cache/`, `.pr-head/`.
20. **tests/test_audit_20261216_ci.py ~228, 235, 242, 297** [XM] Pyright: `list[str | None]` truyền vào `subprocess.run`. Lọc/ép kiểu để Pyright sạch.

## Hoàn tất

- Chạy lại toàn bộ cổng (`ruff check .`, `python -m pytest -q`) và, nếu có, `pyright` sau mỗi lô; ghi kết quả vào mô tả PR.
- Mỗi PR liệt kê: lỗi đã sửa (kèm số mục ở trên), lỗi [SL]/[CXM] không tái hiện được (bỏ qua có lý do), rủi ro tương thích (migration DB, đổi hành vi workflow).
- Nếu một mục cần quyết định sản phẩm (ví dụ hàng đợi sáng gửi tối đa 25 tin, gỡ `openpyxl`, đổi UNIQUE của `entity_alias`), KHÔNG tự quyết: ghi câu hỏi vào PR và để nguyên mã.

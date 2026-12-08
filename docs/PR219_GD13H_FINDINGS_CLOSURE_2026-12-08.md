# PR219 – Technical Findings Closure Report (GD11–GD13) – 2026-12-08

Branch `rnd/pr219-integration-20261208` (draft CI-only PR #273, do not merge). Status words: CLOSED = fixed and proven by test; MITIGATED; OPEN-DECISION (Boss); DEFERRED; OPEN.

| ID | Sev | Cause | Fix | Proof test | Status |
|---|---|---|---|---|---|
| F1 (GD11) password in shadow `original_url` | High | Shadow hook stored raw link | GD13-A `strip_userinfo` at ingest | `test_gd13g_integration_userinfo` (fails without GD13-A) | CLOSED on integration branch only (GD13-A has no PR yet) |
| GD13-F E1 userinfo detection gaps | High | Host parsing fail-open on odd hosts | RFC 3986 authority fail-closed fallback | `test_gd13f_e1_reproducers` (57) | CLOSED, 4 malformed URL forms accepted risk |
| GD13-F E2 state conflict merge | Med | Key collision after scrub lost data | Deterministic merge + capped `scrub_conflicts`, per-call report | `test_gd13f_e2_conflicts` (42) | CLOSED |
| GD13-F E3 migration/restore | High | Non-atomic, TOCTOU, loose modes | Dry-run default, SHA-256, O_EXCL 0600 backup, atomic replace, held inode, restore guards | `test_gd13f_e3_backup_restore` (15) | CLOSED on POSIX; Windows cannot reconcile after replace -> run with bot stopped |
| F2 (GD11) fd leak on repeated failure | Low | Evicted session close unclear | `_evict` closes connection; documented | `test_evict_closes_the_connection_so_the_fd_is_released` | CLOSED |
| F3 (GD11) no success visibility | Low | Only failures logged | One INFO line per completed call, counts only | `test_completed_call_logs_one_info_summary...`, `...no_summary...`, `...cannot_change_the_result` | CLOSED |
| F4 (GD11) title merging | Low | Out of scope | Not implemented | - | DEFERRED |
| F5 (GD11) filesystem hang blocks bot | Med | Hook ran inline in bot thread | GD15: hook only enqueues (`submit`, never blocks); one daemon writer thread; bounded queue (64) with counted drops; bounded `shadow_shutdown` at exit | `test_gd15_f5_shadow_worker` (8; fail on pre-GD15 code, `run_cycle` waited the full 30 s hang) | CLOSED (GD15) |
| F6 (GD11) stale docs | Low | Docs predate hook | 4 docs corrected | `git diff` | CLOSED |
| F7 | - | - | - | - | RESOLVED earlier |
| R1/R2 shadow-url-v2, fragment stripping from original_url | Med | Identity/provenance design choice | - | - | DECIDED by C under Boss's delegation (2026-12-08): keep `shadow-url-v1`, keep `original_url` as observed (userinfo already scrubbed). Reason: shadow is OFF and holds no data, v2 can be introduced later with a new `normalization_version` without migrating v1 rows; stripping fragments loses provenance for no proven gain. Revisit if Golden Event evaluation shows fragment-driven duplicates |
| R3 no durable shadow DB across Actions runs | Med | Runner is ephemeral | Phase 4 | - | OPEN |
| X1 GD13-A missing from #269 and GD13-F | High | Branch split | Merged in integration branch | integration test | CLOSED on integration branch; decide merge order |

Test status at 8881fb8 (sandbox): 1586 passed, 6 failed. The 6 failures (`test_audit_fixes::empty_rss_feed`, `test_reader_fallback_policy[401,403,429,451,503]`) fail only because the sandbox has no DNS; they pass on CI and on Boss's Windows laptop. ruff and pyright clean. Real CI on #273 at `ed1fa61`: CI success (ruff, pyright, pytest on Python 3.12).

Safety: no production file, workflow, Telegram config or data touched; shadow hook stays OFF by default.

# A1 Acceptance Evidence Matrix — PR219 GĐ3–4 (2026-12-07)

Branch `claude/pr219-a1-integration`, base `ade9317`. Evidence tier of every row below: **synthetic local SQLite (pytest)**.
No production database, Telegram, workflow or `bot.py` was touched. Status ≠ acceptance: **independent review of the exact SHA (G Chrome / C) is NOT done; Boss decides acceptance.**

Legend: PASS = test exists and passes; PARTIAL = implemented, covered with stated limits; N/V = not verified; N/A = out of A1 scope.

| # | Criterion | Status | Evidence (tests) |
|---|---|---|---|
| 1 | Database-wide ledger, one batch = one `ledger_seq`, atomic | PASS | `test_event_store_ledger*`, `test_event_store_write*` (kernel, 72 tests); `test_event_store_a1_recovery::test_failure_injection_*` (18 boundaries: rollback, clock unchanged, counts unchanged) |
| 2 | Single write path; no connection or `executescript` outside coordinator/bootstrap | PASS | `test_event_store_a1_contract::test_only_the_store_bootstrap_and_the_coordinator_ever_open_a_sqlite_connection`, `…never_commit_or_roll_back…`, `…cannot_write_outside_a_ledger_batch` |
| 3 | Append-only A1 tables (no UPDATE/DELETE/REPLACE) | PASS | `…contract::test_every_a1_table_has_no_update_and_no_delete_triggers[*]`, `…populated_a1_tables_are_rejected_by_triggers`. REPLACE on any connection, including raw connections with `recursive_triggers=OFF`: `tests/test_event_store_replace_guard.py` (`<table>_no_replace` BEFORE INSERT guards on all append-only tables; coordinator also refuses `UPDATE OR REPLACE` / `ON CONFLICT REPLACE`). Limit: triggers do not stop someone who drops them with direct file access (see ops doc) |
| 4 | Decision chains: root/supersede/revoke, repeated revoke rejected, re-assert only after full revoke | PASS | `…contract::test_a_decision_cannot_be_revoked_twice…`, `test_event_store_a1` chain tests |
| 5 | Human-only decisions with capability; no delegation | PASS | `…contract::test_decisions_need_current_capability_and_a_human_actor`, `test_event_store_a1::test_*one_decision_per_subject*` |
| 6 | As-of projection by `ledger_seq` (`current_assessment`, attributes, eligibility, verification) | PASS | `test_event_store_a1` (attribute chain/as-of, assessment by ledger_seq, assessment inputs closed in one batch) |
| 7 | Verification policy `a1-verification-policy-v1` fail-closed; stale `verified` downgraded | PASS | `test_event_store_a1` (verification fails closed; eligibility revoke/reinstate; independence/lineage; update verification & syndication roots) |
| 8 | H3 correction ordering (target precedes correction; target required & must exist) | PASS | `…contract::test_correction_target_precedes_the_correction…` |
| 9 | H5 article identity + syndication parent guard (no cycles) | PASS | `test_event_store_a1` H5 tests |
| 10 | H6-MVP aliases: original preserved, NFC key, BCP-47 structure, ISO 15924, km≠khm | PARTIAL | `test_event_store_a1` (3 alias tests). Structural validation only; no full IANA registry check |
| 11 | `event` is a read-only view over `event_identity` + decisions | PASS | `test_event_store_a1` (read-only view), `test_a1_schema_inventory` |
| 12 | A2 (merge/split/undo/redirect/canonical relation) rejected / absent | PASS | `test_event_store_a1::test_a2_rejection`, `test_a1_schema_inventory` (A2 tables absent) |
| 13 | Integrity audit tool (sequence, manifest, payload_hash, decision/extension 1-1, chains, FK/integrity) | PASS | `test_event_store_a1_recovery` (clean after restart; tamper detection; forged branch) |
| 14 | Recovery after restart / interrupted process | PASS | `…recovery` (restart, failure injection, connection reusable) |
| 15 | Concurrency: distinct subjects, same-subject race, 2-process serialization, busy-timeout | PASS | `…recovery` (4-thread, 2-writer race, 2-process chain length 40, blocked writer) |
| 16 | Write-path mapping doc matches code | PASS | `test_a1_schema_inventory::test_a1_write_path_mapping_covers_all_direct_sql_mutations` (regenerated) |
| 17 | Regression: existing suite | PASS* | 1019 passed / 6 failed (1007 + 12 phase-5 tests). The 6 failures (`test_audit_fixes::…empty_rss_feed`, `test_reader_fallback_policy::…[401,403,429,451,503]`) fail identically at base `ade9317` (6 failed, 20 passed) → pre-existing, outside PR219 |
| 18 | Ruff / Pyright | PASS | ruff: all checks passed; pyright: 0 errors |
| 19 | Deterministic replay of Golden-16 | N/V | No offline classifier exists, so replay cannot run. Only a capability check exists (all 16 expected classifications are accepted `event_article` classes); it is NOT classifier evidence |
| 20 | Integration with live pipeline / production data | PARTIAL | Phase 5 isolated shadow run (real `bot.pre_decide`/`norm`/`detect_lang` on 40 real golden titles with synthetic links, plus 1500 synthetic items, into temp SQLite v8): rerun idempotent, identical input gives identical state, SIGKILL mid-run then resume converges, backup→restore→resume converges, legacy DB rejected unmodified, bot/store import isolation. NOT run: live feed, production data, `bot.py` wiring. See `docs/A1_PHASE5_SHADOW_INTEGRATION_2026-12-07.md` |
| 21 | Migration from schema v7 | N/A | v8 only; v7 is rejected, no migration written |

## Known deviations / gaps
- `evidence` keeps legacy `source_family` / `independence_group` columns (present at base `ade9317`, required by the `EventStore` evidence API) as a creation-time snapshot. Authoritative independence = `evidence_independence_decision`; no decision = `unclear`. Pinned by `tests/test_event_store_evidence_snapshot.py`: the columns appear only in schema definitions, and decisions override the snapshot in both directions. Not removed: dropping them changes the base evidence API and every caller. Limit: a consumer outside the store that reads these columns directly would get the snapshot, not the decision.
- `event_article` is the physical EVENT_ARTICLE_RELATION table (logical-to-physical map in the inventory test).
- A2 tables intentionally absent.
- All tests are synthetic; none is production or real-feed evidence.

## Status ladder (not to be conflated)
Code written: yes. Tests run & passing: yes (local, synthetic). Shadow-integrated in isolation (phase 5, golden/synthetic only): yes. Wired into the Newsbot pipeline or run on production data: **no**. Deployed: **no**. Accepted: **no — pending G Chrome / C review and Boss.**

# PR219 GD16 – Phase 5 integration check – 2026-12-08

Branch `rnd/pr219-integration-20261208` (draft CI-only PR #273, do not merge). Isolated checks only.

| Item | Result | Evidence tier |
|---|---|---|
| Bot output identical with shadow OFF/ON (filter, deliver, sent-state, sends), incl. second cycle | PASS | real `run_cycle`, synthetic items (`test_event_store_shadow_run_cycle`) |
| Broken / locked / hung DB never stalls or changes delivery | PASS | real cycle; hang simulated (`test_gd15_f5_shadow_worker`) |
| Userinfo credentials absent from shadow DB, state, decisions, log across a full cycle | PASS | `test_gd13g_integration_userinfo` |
| Dedup / filters untouched; bot does not import the store except the lazy hook | PASS | `test_event_store_shadow_integration` |
| **NEW** 3 consecutive simulated Actions runs: restore snapshot (real CLI) -> cycle -> flush -> snapshot; history accumulates 3 -> 5 -> 6 articles, 12 identities, no duplicates, integrity_check ok | PASS | `test_gd16_multirun_persistence` (fails if the restore step is skipped) |
| **NEW** Corrupt snapshot: restore exits non-zero, target untouched, bot still runs with the flag unset | PASS | same file |
| Full suite (sandbox, Py 3.13) | 1606 passed, 6 failed (the known DNS-only 6) | real |
| ruff 0.16.9, pyright 1.1.414, `git diff --check` | clean | real |
| CI on GitHub at `fe90f1e` | CI success, 1610 passed | real |

## Finding: "Pull request target startup probe" = startup_failure
Pre-existing, not PR219: workflow `pull-request-target-probe.yml` came in with an old main commit (`a8838ab`) and has
ended in `startup_failure` on every branch since 2026-12-06 (19 branches, unrelated to this work). The workflow only
checks a PR number; the failure is at runner startup, so the cause is repo/Actions settings, not code. Out of scope, not
touched; suggested separate check by Boss (Settings > Actions). It does not gate CI.

## Not verified (limits)
- Real GitHub Actions run with the workflow change (the change is NOT applied; production workflow, needs Boss).
- Real hung disk; Windows restore path; real news data; Golden replay (no offline classifier; NOT TESTED).
- Repo growth of `newsbot-ops` from binary snapshots: rotation rule still to decide.
- Independent review of C's own fixes: not done.

## Rollback
Everything is on the R&D branch; `git revert` per commit. Production, workflows, Telegram, data untouched; shadow OFF.

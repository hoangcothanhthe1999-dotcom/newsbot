# PR219 rollout step 3 – shadow DB snapshot wired into `newsbot.yml` (OFF) – 2026-12-08

Rollout steps approved by Boss on 2026-12-08: (1) merge #273 with shadow OFF – done; (2) `decisions.jsonl` migration – not needed on Actions; **(3) wire the snapshot – this change**; (4) enable shadow.

## What changes
- `scripts/shadow_snapshot_branch.py` (new): `restore` before the bot, `save` after it. Uses `scripts/shadow_db_snapshot.py` (GD14) for the snapshot itself.
- `.github/workflows/newsbot.yml`: job env `NEWSBOT_SHADOW_ENABLED: "0"`; step "Khôi phục shadow DB" (only when the flag is `"1"`); `NEWSBOT_EVENT_STORE_SHADOW_DB` in "Chạy bot" = the restore step's `db` output (empty = OFF); step "Lưu snapshot shadow DB" after the existing state save. Both new steps are `continue-on-error`. The existing steps, including "Lưu trạng thái vào kho riêng tư", are unchanged.
- With the flag at `"0"` (this PR) both new steps are skipped and the env var is empty: the run is functionally identical to today.

## Design (differs from the GD14 proposal, on purpose)
GD14 proposed committing the snapshot to `runtime-state/shadow/` on `main` of `newsbot-ops`. Rejected: every run would add a binary blob to the history of the production state branch, and the snapshot push would share the retry/conflict loop of the state save. Instead:

- Snapshots live on branch **`shadow-state`** of `newsbot-ops`, never on `main`.
- Each save replaces the branch with **one parentless commit** holding `shadow/shadow.db.gz` (+ manifest) and `shadow/prev/` = the snapshot that run started from. **Rotation rule: two generations, history depth one.** Old commits become unreachable; GitHub garbage-collects them later (until then they still count in the repo's storage).
- Written with git plumbing and a temporary index: the `.newsbot-state` working tree, index, HEAD and `main` are not touched.
- Pushed with `--force-with-lease` against the commit seen at restore (or "must not exist" on the first run): a branch that changed in between is never overwritten.
- Size: uncompressed cap 200 MB (GD14 tool), compressed cap 45 MB (GitHub warns at 50 MB, rejects 100 MB). Over the cap: snapshot skipped, warning, previous snapshot kept.

## Failure behaviour (fail-open for the bot, fail-safe for the data)
| Situation | Result |
|---|---|
| Flag `"0"` | Both steps skipped, shadow OFF |
| Branch does not exist (first run) | Fresh DB, shadow ON |
| Repo unreachable / fetch fails | Shadow OFF for this run (never "fresh", so history is not overwritten) |
| Current snapshot corrupt | Restore `prev/`, warning |
| Both corrupt | Shadow OFF, branch left as is (needs a look) |
| Bot wrote no DB | Save is a no-op |
| Branch changed since restore | Save refused, branch kept |
| Any save error | Step warns; bot result and state save unaffected |

## Tests
`tests/test_shadow_snapshot_branch.py`: 12 tests, real git (local bare origin + shallow clones) and real SQLite Event Store files; covers first run, continuation across runs with duplicates recognised, rotation, fallback, OFF on unreachable repo, lease protection, size cap, CLI outputs, and the workflow wiring (order, flag default, `continue-on-error`, no `${{ }}` inside `run`, state save untouched). Not covered here: GitHub auth, GitHub size limits and GC, Windows.

## Step 4 (separate PR, after this one has run one green production session)
Change `NEWSBOT_SHADOW_ENABLED` to `"1"`. First session: fresh DB, snapshot pushed to `shadow-state`. Second session: must log `restored N articles`. Check both before calling step 4 done.

## Rollback
Set `NEWSBOT_SHADOW_ENABLED` back to `"0"` (or revert this PR). Optional cleanup: delete branch `shadow-state` in `newsbot-ops`. Production state on `main` of `newsbot-ops` is never written by this code.

## Step 4 applied (PR "PR219 step 4")
`NEWSBOT_SHADOW_ENABLED` is `"1"`. Acceptance: the first session after merge logs "no shadow-state branch yet" and pushes branch `shadow-state`; the next session logs `restored N articles from shadow/shadow.db.gz`; bot steps and state save stay green in both. Rollback: set the flag to `"0"`.

# PR219 GD14 – Shadow DB persistence across GitHub Actions runs (R3) – 2026-12-08

## Problem
The bot runs on ephemeral runners (`newsbot.yml`, sessions up to 350 min, one at a time via `concurrency`). A shadow DB written to the runner disappears, so every run would start empty and the Event Store could never accumulate history.

## Chosen design
Keep the production pattern: durable files live in the private repo `newsbot-ops` (already checked out as `.newsbot-state` and committed with a retry loop). Store the shadow DB as a gzip snapshot under `runtime-state/shadow/`, produced and verified by `scripts/shadow_db_snapshot.py` (this PR, tested, **not wired anywhere**).

Why not alternatives: `actions/cache` can be evicted (7 days idle, 10 GB shared) and is not an auditable record; run artifacts are kept 1 day in this repo; committing a raw SQLite file is not byte-stable and is not integrity-checked.

Guarantees (tests: `tests/test_gd14_shadow_snapshot.py`, 10 real-SQLite tests): consistent copy via the SQLite backup API even with a writer session open; integrity_check, foreign_key_check and schema version 8 checked before write and before restore; SHA-256 manifest for snapshot and DB; restore never overwrites an existing file or symlink; atomic 0600 writes; size cap and decompression cap; corrupt/tampered input exits non-zero and leaves the target untouched; round trip proves a restored DB continues with duplicates recognised.

## Proposed workflow change (NOT applied; production workflow, needs Boss approval)
1. After "Kiểm tra state trước khi chạy": if `runtime-state/shadow/shadow.db.gz` exists, `python scripts/shadow_db_snapshot.py restore --snapshot ... --db "$RUNNER_TEMP/shadow.db"`; on failure do not enable the shadow env var for this run (bot still runs; shadow is observation only).
2. In "Chạy bot" add env `NEWSBOT_EVENT_STORE_SHADOW_DB: ${{ runner.temp }}/shadow.db` (default OFF stays the safe state: unset = off).
3. In the `if: always()` save step: `snapshot` to a temp file, `verify`, then copy into `.newsbot-state/runtime-state/shadow/` and add it to the same commit/push loop. Snapshot failure must not fail the state save.

## Risks and limits
- Repo growth: every changed snapshot is a new binary blob in git history; estimate and a retention/rotation rule are needed before enabling (cap 200 MB per file enforced by the tool; recommend rotating history in `newsbot-ops` if snapshots exceed a few MB).
- Windows: restore/atomic replace tested on POSIX only.
- Data in the snapshot is article metadata and canonical URLs (userinfo scrubbed); repo is private.
- Rollback: unset the env var / revert the workflow step; delete `runtime-state/shadow/`. No production data is read or changed by this tool.

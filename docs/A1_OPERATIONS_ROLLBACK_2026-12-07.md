# A1 / Event Store v8 — Backup, Rollback, Operations (2026-12-07)

Scope: PR219 branch `claude/pr219-a1-integration` (draft PR #265 into `feat/offline-event-store-v0.1-20261204`). Nothing here has been executed against production.

## Schema
- Schema **v8 only**. A v7 database is rejected at open; **no migration is provided or run**. Production DB must not be opened by this code until Boss approves a migration plan.
- New: `event_identity` (+ read-only `event` view), 9 `*_decision` tables with typed extensions, `article_identity`, `relation_identity`, `event_evidence_eligibility`, `claim_evidence_link`, `assessment_input`, `event_object_assignment`, `decision_effective` view.

## Backup (before any future adoption)
1. Stop writers. 2. `sqlite3 <db> ".backup '<db>.pre-pr219.bak'"` (online-safe) and record `sha256sum`. 3. Keep the file outside the repo; never commit it.

## Rollback
- Code: `git revert` the PR #265 merge (or do not merge). The only production touch point is the shadow hook in `bot.py` (GD11), which is inert unless `NEWSBOT_EVENT_STORE_SHADOW_DB` is set; unsetting it is the instant off-switch.
- Data: restore the `.bak` file taken in Backup step 2. v8 databases created by this code are not readable by pre-v8 code.

## Health check
`from event_store_audit import audit; audit(sqlite3.connect(path))` returns `[]` when the ledger sequence is contiguous, manifests match stamped rows, payload hashes recompute, decision/extension rows correspond 1-1, chains are intact, and `integrity_check` / `foreign_key_check` pass. Read-only.

## Operating constraints
- All domain writes must go through `EventStore` / `A1Ledger` (coordinator batches). Do not open the DB with a raw connection for writes.
- REPLACE guard: every append-only table carries a `<table>_no_replace` BEFORE INSERT trigger, so `INSERT OR REPLACE` / `REPLACE` cannot delete or rewrite a row even on a connection without `PRAGMA recursive_triggers=ON` (sqlite3 CLI, ad-hoc scripts). `ledger_clock` and `event_update_review_evidence` skip a conflicting insert instead of aborting, because their own write paths use `INSERT OR IGNORE`. Opening a v8 file created before the guard existed adds the triggers (additive DDL, no data change); `audit()` reports any table without one.
- Limit: triggers protect against mistakes, not against someone with write access to the file, who can still drop triggers or edit the schema. File permissions and backups remain the control for that.
- Language tags (`article.language`, `entity_alias.language`) must be valid BCP-47 against the vendored IANA registry snapshot (`event_store_bcp47_data.REGISTRY_FILE_DATE`). Deprecated subtags and extlang forms are refused with the preferred code (e.g. `iw` → `he`, `zh-yue` → `yue`); `khm` is refused (use `km`). Tags are stored as given and never mapped to each other. To refresh: `npm pack language-subtag-registry`, then `python -m scripts.generate_bcp47_data <package>/data/json`, run the tests, commit the regenerated module.
- Evidence independence: read it only through `Projector.independence()` (decision chain; no decision = `unclear`). `evidence.source_family` / `evidence.independence_group` are creation-time snapshots kept for API compatibility and are never updated; do not use them for verification or reporting.
- One decision per subject per batch; decisions require a registered human actor holding the `decision:<type>` capability.
- SQLite connections are thread-bound: one store per thread/process; writers serialize via `BEGIN IMMEDIATE` and the busy timeout.

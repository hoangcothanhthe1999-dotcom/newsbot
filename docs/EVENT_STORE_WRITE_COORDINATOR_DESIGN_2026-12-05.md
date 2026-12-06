# EventStore A1 integration — write coordinator design and migration map
**Date:** 2026-12-05  
**Status:** implementation contract; NOT an acceptance record  
**Target:** PR #219 offline EventStore prototype; A1 only

## 1. Verified GitHub topology and baseline

Repository: `hoangcothanhthe1999-dotcom/newsbot`.

- Current `main`: `d2c857b24854afd163f4905fa96dd2f608b23e90`.
- PR #219 head: `8f5e6a7e7400ec1cd25fd810c9266007f7d72222`, based on `6a28ed5650aacaa32c17fd4d2be14a985cde69c5`; comparison says 72 commits ahead and 1 behind current main. The single main-side commit is the pull_request_target startup probe. Do not assume #219 is current with main.
- PR #230 is a sibling of #231, not an ancestor: it is based directly on #219 and changes `docs/EVENT_STORE_V1_AUDIT_MATRIX.md`, `event_store.py`, `tests/test_a1_schema_inventory.py`, `tests/test_event_store.py`.
- PR #231 is based on #219 and changes `docs/A1_DATABASE_WIDE_LEDGER_IMPLEMENTATION_PLAN.md`, `event_store_ledger.py`, `tests/test_event_store_ledger.py`.
- PR #232 is based on #231 and changes `docs/T06_TIME_IDENTITY_REVIEW_2026-12-05.md`, `event_store.py`, `event_store_t06.py`, `tests/test_event_store.py`.
- PR #233 is based on #232 and changes `docs/T06_TIME_IDENTITY_REVIEW_2026-12-05.md`, `event_store.py`, `tests/test_event_store.py`.

All four repair PRs are open Drafts and unmerged. #230 is NOT included in #233's ancestry. This branch starts from #233 head only as a working integration base; #230 must be integrated explicitly before an acceptance candidate is declared. Do not merge #230–#233 independently.

## 2. Exact current connection ownership findings

At #233 head:

1. `event_store.py`
   - `EventStore.__init__` assigns a writable `sqlite3.Connection` to public `self.connection` (around line 493).
   - Schema bootstrap, actor registration, append/append_batch, query helpers, integrity checks and transaction handling all use this object.
2. `event_store_t06.py`
   - `T06Ledger.__init__` stores `store.connection` as `self.db` (around line 21).
   - T06 reads, writes, transaction boundaries, commit and rollback use the retained raw connection.
3. `event_store_transition.py`
   - `TransitionRegistry.__init__` stores `store.connection` as `self.db` (around line 23).
   - Registry writes and commits bypass a single EventStore-owned transaction coordinator.
4. `event_store_ledger.py`
   - `initialize_ledger`, `register_actor` and `append_batch` accept caller-supplied raw SQLite connections.
   - `_WriteConnection` restricts callback SQL, but the caller retains the raw connection before and after the callback; authorizer protection is not a durable ownership boundary.

Tests currently depend on raw connection access: approximately 112 references in `tests/test_event_store.py`, 4 in `tests/test_event_store_transition.py`, and 3 in `tests/test_a1_schema_inventory.py`. These counts are a migration estimate from the current branch, not a substitute for a fresh grep after edits. Standalone raw connections in `tests/test_event_store_ledger.py` may remain for isolated hostile-kernel tests until the kernel is integrated; they must not be mistaken for production API coverage.

## 3. Required target architecture

`EventStore` is the only owner of the writable SQLite connection. No public property, child object, callback, cursor or context manager may return that connection or a writable cursor.

### 3.1 Public read surface

Expose narrow methods such as:

- `fetch_one(sql, params)` and `fetch_all(sql, params)`: SELECT-only; return detached immutable/mapping rows, never a cursor.
- `table_columns(table)`, `integrity_check()`, `foreign_key_check()`: validated schema/integrity reads.
- `close()` and context-manager methods.

Do not expose a generic public `execute` method. A SQL prefix check alone is not a security boundary: use SQLite authorizer plus a strict query contract and tests against CTEs, PRAGMA writes, comments, multiple statements, ATTACH and transaction control.

### 3.2 Internal write capability

Use one private coordinator owned by EventStore. Internal T06 and transition services receive a capability object, not a connection. The capability should provide only:

- `run_batch(actor, entry_type, objects, callback)`: starts `BEGIN IMMEDIATE`, allocates one database-wide sequence, validates actor and object declarations, installs transaction-scoped guards, runs the trusted operation, validates actual writes against the manifest, appends immutable ledger metadata, and commits atomically.
- `query_one/query_all`: read-only access while inside a transaction.
- `insert/update` operations through a narrowly scoped writer; no raw cursor or connection escape.

The capability must not be obtainable through a public attribute or serializable. Python privacy is not a sandbox against arbitrary code executing in-process; document the trust model accurately.

### 3.3 Transaction and SQL restrictions

For the full transaction lifetime, including exceptional exits:

- Keep authorizer and trigger guards active until commit/rollback completes.
- Deny DDL, ATTACH/DETACH, transaction-control SQL, unsafe PRAGMA mutation, extension loading and unapproved tables/columns.
- Deny `INSERT OR REPLACE` / `REPLACE`; preserve append-only semantics.
- Prevent direct mutation of `ledger_clock`, `ledger_entry` and `ledger_entry_object` except coordinator-owned statements.
- Every mapped fact/decision/assignment row must have `ledger_seq` equal to the allocated batch sequence and an FK to `ledger_entry`.
- Compare the actual set of inserted objects with the declared manifest; reject extra, missing, duplicated or mismatched objects.
- Recompute and seal the batch payload hash only after all writes and manifest checks pass.
- On any exception, rollback, restore authorizer/guards in `finally`, verify no transaction remains open, and prove a subsequent writer can proceed.

A raw connection deliberately opened by a hostile external process is outside the in-process API boundary. File permissions and single-writer deployment controls are separate operational protections; do not claim this coordinator protects against an attacker who can freely open and modify the database file.

## 4. Refactor sequence

1. Introduce a coordinator abstraction with unit tests independent of EventStore integration. Keep it private and do not expose the connection.
2. Move schema initialization and actor registration under EventStore ownership; ledger bootstrap must use the same owner and validate schema before any stamping/DDL.
3. Convert `EventStore.append` and `append_batch` to coordinator batches; reject caller-supplied `ledger_seq`.
4. Convert `T06Ledger` to hold only an internal capability. Remove `self.db` raw connection retention; every mutation, review, evidence link, status change and projection dependency must run inside coordinator transactions.
5. Convert `TransitionRegistry` similarly; no independent BEGIN/COMMIT.
6. Integrate the ledger kernel into EventStore ownership. Remove public raw-connection parameters from application-facing APIs. Keep low-level standalone kernel tests only as explicitly isolated adversarial tests.
7. Migrate tests/fixtures from direct writable `.connection` usage to public read APIs or purpose-built test helpers. Tests that intentionally simulate an attacker must obtain a separate external SQLite connection and demonstrate the documented boundary.
8. Add the complete A1 fact/decision/assignment `ledger_seq` coverage and FK constraints.
9. Implement explicit `as_of_ledger_seq` projections for every projection listed in the A1 contract. Filter every contributing table before resolving append-only chains.
10. Add ACTOR authentication boundary. A registered/asserted `actor_id` is not authenticated identity. Offline tests may use a test identity provider; production authentication remains NOT VERIFIED.
11. Reconcile #230 C1/H4 changes and the #231–#233 ledger/T06/schema hardening into one schema definition and one version. **Completed in integration slice 2:** combined schema v7, with v4/v5/v6 rejected without automatic migration.

## 5. PR integration map

| Source | Required content | Integration rule |
|---|---|---|
| #230 | Cross-article claim/evidence link; verified claim requires eligible evidence; associated tests/schema inventory | Logical changes manually ported into this branch; combined with #231–#233 as schema v7. Source PR #230 remains open/unmerged |
| #231 | Ledger manifest and schema validation hardening; ledger schema v3; tests | Retain, then integrate into EventStore coordinator rather than leaving a standalone kernel |
| #232 | T06 source_timezone in identity and dedup/review logic; tests | Retain; check every T06 identity read/write path |
| #233 | schema_meta append-only triggers and EventStore v6 validation/tests | Retain; reconcile with #230's independent EventStore v5 change |

Current branch history includes #231 → #232 → #233 but excludes #230. #219 also needs the current main-side startup-probe commit reconciled before final PR checks. No repair PR should be merged independently as a shortcut.

## 6. Required tests before the coordinator slice can pass

### API/ownership
- No public attribute exposes `sqlite3.Connection`, writable cursor, or an object that can issue arbitrary SQL.
- T06Ledger and TransitionRegistry retain no raw connection.
- Child service references cannot commit, rollback, close, attach databases, alter PRAGMAs or issue DDL.
- A read result cannot be used to mutate the underlying database.

### Authorizer and transaction
- Deny DDL, ATTACH/DETACH, transaction control, unsafe PRAGMA, REPLACE, ledger clock/entry writes from caller context.
- Attempt bypass using comments, CTEs, case changes, quoted identifiers, trigger paths, nested callbacks and malformed SQL.
- Inject exceptions before sequence allocation, after sequence allocation, after each domain write, during manifest validation, during hash sealing and during commit.
- Each failure leaves no partial fact, decision, ledger entry or clock advance; connection remains usable.
- A second writer proceeds after bounded busy timeout; concurrent subject decisions resolve deterministically.

### Ledger integrity
- Exactly one sequence per logical batch; all batch rows share it.
- Missing/extra/forged manifest objects fail.
- Every fact, decision and assignment has a valid ledger FK and correct sequence.
- Direct sequence backfill, old-sequence insert, forged decision record, ledger clock advance and payload hash mismatch fail.
- Decision root/branch/cycle/revoke/supersede cases are covered for every decision stream.

### A1 projection and semantics
- Every projection requires explicit `as_of_ledger_seq`.
- Future facts, decisions, assignments, evidence links and revocations never leak into earlier snapshots.
- C1 cross-article corroboration and H4 no-evidence verified rejection pass.
- H1/H3/H5/H6-MVP/H7, T05, full T06 and P1-R7 acceptance matrix pass.
- A2 operations (merge/split/undo/redirect/canonical relation) reject before allocating sequence or writing any row.

## 7. Acceptance and stop conditions

This design is not implementation evidence. A1 remains NOT PASSED until all required schema, transaction, ledger, projection, T06, actor-boundary and regression tests pass on the exact final SHA, and an independent review returns PASS on that same SHA.

Keep all work Draft/unmerged. No production data, Telegram sends, bot import, scheduler, network/AI integration, deployment, secret changes or production DB migration. Do not change the existing Newsbot business rules.

## 8. Rollback

- The integration work is isolated on its own branch.
- Revert the integration commit(s) or close the draft PR; preserve #219 and all source repair PRs unchanged.
- Never point `main` or production at this branch until the acceptance gates are satisfied.
- Existing v4/v5/v6 prototype database compatibility is not assumed. Any migration plan must be separately reviewed and tested against a copy before it is considered.


## 9. Implementation slice 1 — coordinator primitive (2026-12-05)

Implemented on this branch:
- Added `event_store_write.py` with a coordinator-created SQLite connection, no public raw connection attribute, detached cursor facade, read-only query methods, and a scoped `write_batch` capability.
- The batch authorizer denies DDL, ATTACH/DETACH, transaction control, PRAGMA mutation, extension loading, writes outside the configured table allowlist, and writes to protected schema/ledger tables.
- A conservative SQL scanner rejects `INSERT OR REPLACE` and `REPLACE INTO`, including forms split by SQL comments.
- The authorizer is removed only after commit/rollback; exceptions roll back and the connection remains usable.
- Added `tests/test_event_store_write.py` for ownership surface, allowlist, prohibited statements, replacement bypass, rollback, read-only behavior and nested batches.

**CI evidence on current branch HEAD `91d057afbe2350a029721f324b9140dcf4acbdcb`:**
- Ruff: PASS.
- Pyright: PASS (0 errors, 0 warnings, 0 informations).
- Full pytest: PASS (899 passed, 1 warning).
- Workflow run: `47504936707`.

**Limitations — do not overstate this slice:**
- EventStore, T06Ledger and TransitionRegistry have NOT yet been migrated to this coordinator.
- Existing public/raw connection references remain in the application code.
- The primitive does not allocate or append database-wide ledger entries, validate object manifests, authenticate ACTOR identities, or provide A1 as-of projections.
- It is not a production security boundary against another process or hostile code with arbitrary access to the database file/process.
- Therefore this slice is a tested foundation only; application ownership boundary and A1 remain NOT PASSED.


## 10. Implementation slice 2 — port C1/H4 and unify schema (2026-12-05)

Implemented:
- Ported #230's cross-article C1 schema change and regression test. Evidence now has its own `event_id`/article membership; composite foreign keys ensure the claim and evidence resolve to the same event while allowing different source articles.
- Ported H4 fail-closed append checks and SQLite insert triggers for both `claim` and `event_update` with `verified` or `partially_verified` status.
- Combined the #230 DDL with #232 timezone identity and #233 schema_meta immutability into EventStore schema v7. Expected trigger inventory includes the new C1/H4 guards and derives schema_meta immutability trigger names from `IMMUTABLE_TABLES`.
- Added direct SQL trigger tests, cross-article corroboration test, unrelated-event rejection test, and unsupported schema version checks for v4/v5/v6.
- Updated direct T06 duplicate-identity test to use `unverified` so H4 does not mask the T06 assertion being tested.

**CI evidence on code HEAD `d4673d89a4da0d022046d0a54197da907bdf1730`:**
- Ruff: PASS.
- Pyright: PASS (0 errors, 0 warnings, 0 informations).
- Full pytest: PASS (906 passed, 1 warning).
- Workflow run: `47505410402`.

**Limitations:** this ports the C1/H4 repair slice, not complete C1 evidence eligibility/history or H4 verification workflow. No verification scope, effective evidence-eligibility/revocation projection, or database-wide ledger integration is supplied yet. A1 remains NOT PASSED. PR #230 remains open/unmerged as a source repair; this branch contains its logical changes in the combined schema.

## 11. Implementation slice 3 — reject externally opened transactions (2026-12-05)

At integration HEAD `b0f124d470986dc9b80fa2ba1d649ac965280a2c`, GitHub Actions run `47506733189` passed Ruff and Pyright but failed one coordinator ownership regression. A caller-opened transaction reached a public read path and was reported as a generic active transaction, instead of being identified as an external transaction.

The public read guard now distinguishes coordinator-owned batches from any transaction opened outside the coordinator and rejects the latter with the explicit external-transaction error. The existing EventStore/T06 regression and coordinator tests then passed locally: **19 passed**; Ruff passed; `git diff --check` passed. Pyright is not installed in the Windows workspace. The full Windows suite reported **900 passed, 8 failed, 1 warning**: one WinError 1314 while creating a symlink; five `test_reader_fallback_policy` cases and one `test_audit_fixes` case fail in existing bot reader behavior; and one `test_review_base_resolution` case cannot push to a temporary local Git remote in this sandbox. These failures were not modified or skipped. The five bot-reader failures and the sandbox push failure were not covered by the prior Linux CI summary and remain unresolved pending reproduction in the CI environment.

This patch addresses the one failure in run `47506733189`; the exact updated SHA must receive a fresh GitHub Actions run. This is a narrow defect repair only. EventStore still retains its private raw SQLite handle, T06Ledger/TransitionRegistry still receive the coordinator object, and the coordinator does not allocate database-wide ledger entries. A1 remains NOT PASSED.

## 12. Implementation slice 4 — scoped child writers (2026-12-05)

On integration branch commit `81bb666c2d7a4cab41c6e208e5e1d21c2a6b294f`, EventStore transferred its bootstrap connection to the coordinator and no longer keeps a `_connection` attribute. Follow-up commit `5238dcd` further narrows child-service access:

- T06Ledger receives a scoped writer limited to the T06 decision/evidence tables and no longer retains the EventStore object.
- TransitionRegistry receives a separate writer limited to its three registry tables and no longer retains the EventStore object.
- Scoped service transactions are bound to an unforgeable in-process token. A different capability or the owner cannot commit or roll back them, and scoped writers cannot write outside their table set or update/delete rows.
- A scoped service may perform read-only queries while another scoped capability owns the active transaction. The SQLite authorizer remains read-only for that query and is restored to the batch guard immediately afterward.
- Regression tests cover table-scope denial, append-only behavior, cross-capability transaction control and service hand-off.

Validation for the current uncommitted slice:
- Focused EventStore, T06, transition and schema-inventory tests: **116 passed**.
- Ruff: **PASS**; `git diff --check`: **PASS**.
- Full local Windows suite: **902 passed, 8 failed, 1 warning**. The same failures remain: one RSS/robots expectation, five reader-fallback cases, Windows symlink privilege, and temporary Git remote push. This suite is not green.
- Local Pyright is unavailable; the next exact-SHA CI run must supply type-check evidence.

**Follow-up:** TransitionRegistry now executes registration/derivation through `ScopedWriteCapability.run_batch()` and receives a SQL-only `WriteSession` callback. T06 write operations enter the same coordinator-owned batch wrapper; legacy `_begin`/`_finish` helpers cannot commit or roll back while that wrapper owns the batch. The tested path still uses table-scoped SQL capabilities rather than per-operation insert methods.

**Limitations:** This does not allocate ledger sequences, validate object manifests, reconcile the ACTOR identity/eligibility contract, or provide as-of projections. The local Windows full suite remains 903 passed, 8 baseline failures, 1 warning; those eight cases were reproduced unchanged at original PR #219 HEAD. The latest code SHA must receive new exact-head CI after push. L1 and A1 remain NOT PASSED.


## 13. Implementation slice 5 - authorizer remains active through transaction finalization (2026-12-06)

- `SQLiteWriteCoordinator` now keeps the SQLite authorizer installed during `Connection.commit()` and `Connection.rollback()`. Two owner-only state flags permit only the matching SQLite transaction action (`COMMIT` or `ROLLBACK`) during the corresponding coordinator call; SQL transaction-control statements issued by a writer remain denied.
- Added a deferred foreign-key commit-failure regression: the failed commit is rolled back, no partial row remains, the authorizer is restored, and the same coordinator can successfully commit a subsequent batch.
- This is the latest local validation checkpoint and supersedes the earlier Windows full-suite count in section 12. Full pytest: **912 passed, 1 failed**. The sole failure is `test_collect_changed_context_rejects_symlinked_changed_file`, blocked by Windows `WinError 1314` (symlink privilege unavailable); it is not counted as PASS or waived. Ruff **PASS**; `git diff --check` **PASS**. Pyright was **NOT RUN** locally because the executable is unavailable in this Windows environment.
- No exact-SHA GitHub CI result exists for this unpushed local commit. PR #219 remains Draft/open/unmerged.

**Limitations unchanged:** this slice does not integrate the database-wide ledger into EventStore/T06 writes, add `ledger_seq` to domain facts/decisions, complete actual-row object manifests or `as_of_ledger_seq` projections, resolve the ACTOR trust boundary, or complete the A1 acceptance matrix. A1 remains **NOT PASSED**. No Telegram, bot, workflow, secret, runtime-state or production database changes.


## 14. Implementation slice 6 - close virtual-table DDL and extension-loading gaps (2026-12-06)

- The coordinator batch authorizer now denies SQLite SQLITE_CREATE_VTABLE and SQLITE_DROP_VTABLE actions, in addition to ordinary/temp table, index, trigger and view DDL.
- The isolated ledger-kernel writer authorizer applies the same virtual-table DDL denial and explicitly denies the load_extension SQL function.
- Regression tests cover virtual-table creation through both write boundaries, virtual-table drop through the coordinator, and extension loading through the ledger writer. Failed ledger writes leave the sequence and ledger_entry unchanged.
- Focused local validation on the affected schema/coordinator/ledger tests: **74 passed**; Ruff **PASS**; git diff --check **PASS**.
- GitHub CI on exact HEAD 2126fd85ac51782d79186e93c3b31de5c0a27c5a: **SUCCESS** for Ruff, Pyright and Pytest.
- A previous CI run on the intermediate virtual-table patch failed two assertions: the AST inventory had become stale after line shifts, and SQLite's virtual-table drop denial surfaced a platform-specific error message. The inventory was synchronized and the drop test now asserts SQLITE_AUTH plus table preservation. The corrected exact HEAD CI is green.

**Limitations unchanged:** this is write-boundary hardening only. It does not integrate the ledger kernel with EventStore/T06, resolve ACTOR eligibility/authentication, add database-wide ledger_seq to domain rows, or implement as-of projections. A1 remains **NOT PASSED**. No Telegram, bot, workflow, secret, runtime-state or production database changes.


## 15. Implementation slice 7 - coordinator-owned ledger batch API (2026-12-06)

- Added SQLiteWriteCoordinator.run_ledger_batch(). The coordinator starts BEGIN IMMEDIATE, retains ownership of the same connection, commits on success and rolls back on any exception/commit failure.
- The ledger kernel receives the coordinator-owned connection only through this internal call. The caller-supplied write callback receives the restricted ledger SQL facade, not sqlite3.Connection; transaction controls remain unavailable to the callback.
- The coordinator materializes object/decision iterables and rejects mapped domain or decision tables outside its own write allowlist before starting the transaction. Ordinary scoped writers cannot be granted ledger_schema_meta, ledger_clock, ledger_entry, ledger_entry_object, decision_record or decision_subject_seq.
- Regression tests cover a successful coordinated ledger append, rollback of domain row/ledger entry/clock with sequence reuse, nested-batch rejection and owner-allowlist rejection.
- Focused local EventStore write/ledger tests: **78 passed**; Ruff **PASS**; git diff --check **PASS**.
- GitHub CI run ID 47655270515 on exact HEAD 9e349bbdfd52fcd170437db528e6e701ac695b9c: **SUCCESS** for Ruff, Pyright and Pytest.

**Integration boundary:** this is now a coordinator-owned ledger batch API prototype, but EventStore.append/append_batch and T06Ledger operations have not yet been routed through it. EventStore v7 domain tables still lack database-wide ledger_seq/FKs; the ledger kernel still has the ACTOR.active contract conflict; H5/H6/P1-R7 and as-of projections remain outstanding. A1 remains **NOT PASSED**. No Telegram, bot, workflow, secret, runtime-state or production database changes.

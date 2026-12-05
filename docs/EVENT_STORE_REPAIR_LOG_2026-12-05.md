# Event Store T06/A1 repair log — 2026-12-05

## Scope and provenance

- Repair branch: `fix/event-store-t06-a1-20261205`
- Isolated worktree: `C:\\AI-Hub\\worktrees\\newsbot-event-store-repair-20261205`
- Base commit: `fd3a72a9d2c73d4fba5c7ec349ecfd07ea545ba7`
- PR #219 remains Draft and unmerged. Its branch `feat/offline-event-store-v0.1-20261204` contains repair commit `9777cf41eb054160852f21e7bcb46d83a0d3b73a` and documentation commit `36ddbeb0c0cd54c4d8b715b479e57f62782bd9d5`. On 2026-12-05, G synchronized merged `main` commit `4d0251f0408a6a87e37f21ee58c62dd0bf293f86` and later AI-review permission fix `1be82feb5fff283c992022ca64513bb100ae8c98` into the isolated repair branch without conflicts; local sync commit was `cb17385` before this log update. No production or Telegram action occurred.
- The pre-existing uncommitted `event_store_ledger.py` from the original checkout was copied, together with its binary diff and base commit, to `C:\\AI-Hub\\backups\\event-store-pr219-pre-repair-20261205`. It was not overwritten or discarded.
- All tests use disposable SQLite databases and synthetic fixtures. No production/runtime database, Telegram bot, workflow, secret, or `bot.py` was changed.

## T06 changes

1. `normalized_fact_delta_hash` is now derived inside T06 from canonical JSON (`ensure_ascii=False`, sorted keys, compact separators, NaN rejected) with the explicit version prefix `canonical-json-v1`. Caller-supplied hashes cannot alias different fact deltas.
2. A caller-supplied `transition_instance_id` can no longer create a new recurrence. It must resolve to one existing occurrence and match that occurrence's complete logical identity (event, type, effective time, precision, fact hash, target, transition family/state). This still permits later evidence to attach to an already human-approved recurrence. A voided occurrence can only enter the replacement-review path; it cannot receive evidence directly.
3. Local `hour` and `day` times are resolved against the IANA source timezone. Ambiguous or nonexistent local wall times are rejected rather than silently assigned an offset. Hour intervals are compared on the UTC timeline.
4. Reaction creation cannot self-assert `verification_status=verified`; it must start `unverified`. A contextual reaction parent is checked through the full relationship chain for missing, voided, or cyclic dependencies. Reaction fact hashes use the same canonical normalization version as other T06 updates.

## A1 kernel changes

1. `DecisionIdentity` no longer manufactures actor/time/rationale/method/payload/decision-type placeholders. Those fields are required; known placeholder values are rejected. Decision and batch timestamps must be timezone-aware ISO-8601 values; payload JSON must be an object; a decision actor must match the append-batch actor. The isolated ledger kernel now has an immutable ACTOR registry, actor FKs, active-actor checks, human-only decision-type policy, and rejects unversioned legacy ledger schemas before DDL.
2. `append_batch` now requires an explicit `object_table_map`. Each manifest item must resolve to exactly one row in a mapped table; the key must be unique, the table must carry a `ledger_seq` FK, and the row's sequence cannot be in the future.
3. The ledger payload hash now includes the actual mapped domain-row snapshots, batch metadata, object manifest, declared decision contract, and actual decision extension rows. The hash is finalized once after domain writes; the ledger row is immutable after finalization.
4. T06 decision extensions now persist `decided_by_actor_id` with ACTOR foreign keys. `T06Ledger` requires an explicitly registered action actor and system actor; review/relationship/void decisions require a registered human actor, while automatic publication-withheld decisions are attributed to the registered system actor. Caller-provided actor-type labels are checked against the registry and cannot establish identity by themselves.
4. The callback receives a restricted SQL/cursor facade. An SQLite authorizer blocks transaction/savepoint control, PRAGMA changes, DDL, attach/detach, UPDATE/DELETE, writes outside the declared object/decision tables, and direct writes to kernel-owned ledger tables while the callback runs. The facade also rejects SQLite `REPLACE` conflict actions, which the SQLite authorizer alone does not reliably identify. A callback cannot commit a partial domain write and then raise; the kernel retains rollback ownership.
5. The kernel verifies that the canonical decision rows at the allocated sequence exactly match the decisions declared by the batch. Domain decision extension rows must have the common-decision FK and ledger-sequence FK, match the declared subject/sequence, and are included in the payload hash. New domain rows at the allocated sequence must exactly match the manifest; unmanifested inserts fail closed. The callback cursor facade does not expose the underlying SQLite connection.
6. Generic `EventStore.append` / `append_batch` reject T06-managed write tables and `event_operation`. A1 merge/split/undo operations therefore fail closed before generic writes.

## Verification

- Focused suite (`tests/test_event_store.py`, `tests/test_event_store_ledger.py`, `tests/test_a1_schema_inventory.py`): **103 passed**.
- Full suite on Windows before syncing latest `main`: **858 passed, 1 failed, 1 warning** in 49.18s. After syncing `main` commit `4d0251f`, full suite: **861 passed, 1 failed, 1 warning** in 50.69s. The sole failure is `tests/test_openrouter_review.py::test_collect_changed_context_rejects_symlinked_changed_file`; Windows raises `WinError 1314` while creating the symlink before application code runs. The failure reproduced consistently in clean and repaired worktrees.
- Ruff on all changed Python files: **PASS**.
- Pyright: unavailable on the laptop, but **PASS in GitHub CI**.
- GitHub Actions CI run `47486239860` for repair commit `9777cf41eb054160852f21e7bcb46d83a0d3b73a` on Ubuntu: **Ruff PASS, Pyright PASS, Pytest PASS**; job completed successfully in 38 seconds.
- `git diff --check`: **PASS** before the repair commit.
- Independent AI review: **PENDING RETEST** after merging PR #224, which added read-only Actions metadata permission to the workflow. Earlier runs `47486236639`, `47486626707`, `47487772183`, `47489105436`, `47489486410` ended `startup_failure` with no jobs and no logs; none produced a review verdict. The next synchronize event on PR #219 must prove the workflow now starts before review can be considered available.

The Windows symlink failure is an environment limitation, not a code PASS. Linux CI is the authoritative full-suite confirmation for the exact pushed commit after the main sync.
## Remaining gaps — do not claim T06/A1 acceptance

- The database-wide ledger kernel remains an isolated prototype. It is not yet initialized by EventStore v4 and is not wired into all EventStore/T06 domain write paths. The common `decision_record`/extension FK contract and database-wide `ledger_seq` coverage remain incomplete. The A1 inventory still shows the full required physical schema is incomplete.
- The complete A1 physical inventory, ACTOR registry/FK, every domain object mapping, every decision stream's §4 chain semantics, as-of projections, and all A1 C1–H7/T05/T06/P1–R7 acceptance requirements are not complete.
- The offline store records an asserted human actor identity; it cannot authenticate the human or prove an approval. T06 review rows still use a caller-asserted `actor_type="human"` and are not tied to an ACTOR registry/FK. An external identity/authentication boundary is required before production.
- T06 transition family/state keys are now checked against the versioned canonical fact-path registry and derived by `TransitionRegistry`; the `normalization_version` is stored on path/family/state registry rows. Non-transition classification remains an upstream assertion that requires an explicit trusted classification boundary.
- ACTOR records are immutable and decision rows are FK-bound, but this offline registry does not authenticate the real person behind an actor ID. A trusted identity/authentication boundary must provision human actors before production.
- Direct access to the raw SQLite connection remains available to offline test/internal code; generic public append APIs are gated, but this is not a production security boundary.
- The A1 payload-hash approach and common decision-row design still require independent review against the governing proposal.
- PR #219 remains Draft and unmerged. No production deployment, runtime integration, Telegram send, or production workflow dispatch was performed.

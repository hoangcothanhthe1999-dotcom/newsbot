# A1 database-wide ledger implementation plan
**Status:** design checkpoint only â€” not implemented, not accepted.
**Baseline update (2026-12-05):** current `main` is `1be82feb5fff283c992022ca64513bb100ae8c98` (includes PR #224 AI-review permission repair); PR #219 was synchronized with this main commit in isolated worktree commit `cb17385`. Current EventStore constructor declares `SCHEMA_VERSION = 3`; its v3 schema remains a partial Event Store/T06 schema, not A1-complete.
**Current integration baseline (2026-12-05, supersedes the historical line above):** `main` is `d2c857b24854afd163f4905fa96dd2f608b23e90`; PR #219 HEAD is `8f5e6a7e7400ec1cd25fd810c9266007f7d72222`, and integration PR #234 HEAD is `11f365af5147b5602b5521de6e0b4c3a93e9b812`. PR #219 is one main-side probe commit behind; §9 records the current integration branch details. This document is still a design checkpoint, not acceptance evidence.
**Scope:** offline SQLite prototype only. No bot.py, Telegram, workflows, secrets, runtime-state or production DB changes.

## 1. Governing invariants
Based on EVENT_STORE_V2_SCHEMA_PROPOSAL.md Â§Â§3.0, 3.1â€“3.10, 4, 8, 9, 10.1 and 11.
1. Allocate one ledger_seq per logical append batch under BEGIN IMMEDIATE; all objects in that batch share it.
2. LEDGER_ENTRY is the immutable batch registry. LEDGER_ENTRY_OBJECT maps the batch to every affected object and role. DECISION_SUBJECT_SEQ enforces at most one decision per subject in a batch.
3. Every fact and decision row stores an FK to LEDGER_ENTRY; ledger_seq is not unique on child tables.
4. An as_of_ledger_seq=N projection includes only rows with ledger_seq <= N.
5. Preserve append-only history. Revoke, supersede, publication status and record validity are distinct streams.
6. A1 disables merge, split, undo, redirect and canonical-relation operations. Reject before sequence allocation or writes.
7. Existing v2 databases are not silently migrated; unsupported versions fail before DDL.

## 2. Physical inventory
Live inventory was queried from a newly initialized temporary SQLite database: 17 domain tables plus schema_meta.
- Base: article, event, event_article, event_update, claim, entity, entity_alias, evidence, assessment, event_operation.
- T06: event_update_t06_identity, event_update_review, event_update_review_decision, update_decision, update_record_status_decision, update_relationship_decision, update_evidence.
- Metadata: schema_meta.
update_evidence currently has composite PK (update_id, article_id). event is a writable table, not the specified read-only projection. event_operation must not be writable for A1 operations.

## 3. A1 table reconciliation
Legend: PARTIAL = similar physical table exists but does not meet the required contract; MISSING = no equivalent table.
| A1 dependency | Baseline | Required action |
|---|---|---|
| ARTICLE | PARTIAL article | Reconcile fields; add ledger_seq; retain provenance and URL/version semantics. |
| ARTICLE_IDENTITY | MISSING | Add immutable identity/provenance table with ledger sequence. |
| EVENT_IDENTITY | PARTIAL event | Make immutable creation snapshot; add ledger_seq; FKs target identity. |
| EVENT read-only projection | PARTIAL writable event | Convert to read-only as-of view. |
| EVENT_CANDIDATE_DECISION | MISSING | Add candidate retrieval audit, including rejected candidates. |
| RELATION_IDENTITY | PARTIAL event_article | Separate stable relation identity from decisions. |
| EVENT_ARTICLE_RELATION | PARTIAL event_article | Reconcile as immutable origin membership fact. |
| EVENT_ARTICLE_DECISION | MISSING | Add common decision chain, subject relation_id. |
| CLAIM | PARTIAL claim | Reconcile identity, provenance and ledger contract. |
| EVIDENCE | PARTIAL evidence | Reconcile identity, provenance and ledger contract. |
| CLAIM_EVIDENCE_LINK | MISSING | Add stable link identity, separate from decision state. |
| CLAIM_EVIDENCE_LINK_DECISION | MISSING | Add common decision chain, subject link_id. |
| CLAIM_VERIFICATION_DECISION | MISSING | Add common decision chain, subject (claim_id, verification_scope). |
| EVENT_EVIDENCE_ELIGIBILITY | MISSING | Add root eligibility fact keyed by unique relation_id. |
| EVENT_EVIDENCE_ELIGIBILITY_DECISION | MISSING | Add common decision chain, subject eligibility_id. |
| EVIDENCE_INDEPENDENCE_DECISION | MISSING | Add common decision chain, subject evidence_id. |
| EVENT_UPDATE | PARTIAL event_update | Reconcile origin_event_id, time precision, normalized hash, transition keys, target and ledger fields. |
| EVENT_UPDATE_REVIEW | PARTIAL event_update_review | Reconcile candidate/evidence/time fields and ledger sequence. |
| EVENT_UPDATE_REVIEW_DECISION | PARTIAL event_update_review_decision | Add common chain and actor-ID contract; retain T06 outcomes. |
| UPDATE_EVIDENCE | PARTIAL update_evidence | Replace article-only composite association with stable identity plus evidence_id; add ledger sequence. |
| UPDATE_EVIDENCE_DECISION | MISSING | Add common decision chain for evidence stance/eligibility. |
| EVENT_UPDATE_VERIFICATION_DECISION | MISSING | Add common decision chain and evidence-qualified scope. |
| UPDATE_DECISION | PARTIAL update_decision | Reconcile common chain, publication/interpretation, actor FK and ledger sequence. |
| UPDATE_RECORD_STATUS_DECISION | PARTIAL update_record_status_decision | Reconcile irreversible void root, actor and ledger contract. |
| UPDATE_RELATIONSHIP_DECISION | PARTIAL update_relationship_decision | Reconcile common chain, actor FK, effective relation and ledger sequence. |
| ENTITY | PARTIAL entity | Add ledger/provenance contract. |
| ENTITY_ALIAS | PARTIAL entity_alias | Preserve original alias, NFC key, BCP-47 language, script, provenance and history. |
| ENTITY_ALIAS_DECISION | MISSING | Add human-reviewed alias decision chain. |
| ASSESSMENT | PARTIAL assessment | Add ledger sequence and provenance; never overwrite facts. |
| ASSESSMENT_INPUT | MISSING | Add immutable input membership and ledger sequence. |
| ACTOR | PARTIAL actor | EventStore v7 has an immutable identity registry, but it lacks the ledger FK/sequence contract. The isolated ledger kernel expects a different `active` column; resolve identity versus eligibility/revocation before integration. |
| LEDGER_CLOCK | MISSING | Singleton clock row (clock_id=1, last_ledger_seq). |
| LEDGER_ENTRY | MISSING | Immutable batch registry: sequence PK, unique batch ID, type, time, actor, payload hash. |
| LEDGER_ENTRY_OBJECT | MISSING | Map batch sequence to every affected object and role. |
| DECISION_SUBJECT_SEQ | MISSING | PK (ledger_seq, subject_type, subject_id); unique decision FK. |
| EVENT_OBJECT_ASSIGNMENT | MISSING | A1 initial assignments only; reassignment disabled. |

Similar names do not establish equivalence. Every PARTIAL item requires a field/constraint/FK/trigger/API diff. The current schema is not A1-complete.

## 4. Sequence and write-path design
### 4.1 One transaction coordinator
Introduce one internal batch coordinator shared by EventStore and EventUpdateEngine. It validates, begins BEGIN IMMEDIATE, uses SAVEPOINT only for nested operations, increments the clock once, inserts one LEDGER_ENTRY, maps every object in LEDGER_ENTRY_OBJECT, inserts decision guards in DECISION_SUBJECT_SEQ, runs FK/integrity checks and commits. Any exception rolls back domain rows, mappings, guards, clock and ledger entry together.
Never allocate one sequence per row; never let modules independently increment it; never substitute rowid, insertion order or timestamps.
### 4.2 Write API boundary
Public append APIs must not accept caller-supplied ledger_seq. The coordinator injects it. All direct T06 INSERTs must use the same coordinator; partial conversion creates unledgered facts. No public writable connection. Enable foreign_keys=ON, recursive_triggers=ON and bounded busy_timeout on every connection. Prohibit INSERT OR REPLACE and REPLACE.
### 4.3 Decision invariants
Every decision stream uses the common Â§4 columns and chain semantics: one root, at most one child per previous head, same subject, no self-link/cycle, monotonic sequence, valid current revoke target, and one decision per subject per batch via DECISION_SUBJECT_SEQ. Revoke is itself the new head.
### 4.4 As-of reads
Every historical projection accepts explicit as_of_ledger_seq and filters every contributing fact, decision, assignment and evidence link. APIs without this support must not claim historical correctness.

## 5. Implementation order and gates
1. Schema contract tests for all A1 tables/columns/PKs/FKs/indexes/triggers; prove unsupported-version and malformed-schema rejection before mutation. The existing schema v2 is the current partial baseline, not an unsupported version; it must remain unmodified until an explicit schema-v3 migration plan is approved. No automatic migration.
2. Ledger kernel: clock, entry, object map and decision guard; test one sequence per multi-object batch, rollback, immutable ledger rows, FK and sequence continuity.
3. Base write path: convert article/event identity/relation/claim/evidence/entity/assessment writes; reject unledgered direct writes.
4. T06 write path: route every T06 fact and decision through the same coordinator. Reaction and root relationship decision share one batch.
5. Decision contract: normalize columns and test root/linear chain/revoke across every A1 stream.
6. As-of projections: test every required projection; future rows invisible at earlier sequence.
7. Failure/concurrency: inject failure after each write boundary; prove rollback and connection reuse; two connections serialize without duplicate sequence, partial batches or decision-subject collisions.
8. Full A1 acceptance: run C1â€“H7/T05/T06/P1-R7 and golden scenarios; report PASS/FAIL/NOT VERIFIED with exact evidence.
No focused green test alone accepts a phase. No A1 PASS until all required tables, APIs, projections, invariants and acceptance cases are covered.

## 9. Refreshed integration snapshot — PR #234 HEAD `24a7c534`

This section supersedes the original physical inventory as the description of the current integration branch. It records implementation status only; it does not change the governing A1 proposal or constitute acceptance.

### 9.1 Current physical schema and write boundary

EventStore schema version is 7. Its 22 application tables are: `actor`, `transition_fact_path_registry`, `transition_family_registry`, `transition_state_registry`, `article`, `event`, `event_article`, `event_update`, `entity`, `entity_alias`, `claim`, `evidence`, `assessment`, `event_operation`, `event_update_t06_identity`, `event_update_review`, `event_update_review_decision`, `update_decision`, `update_record_status_decision`, `update_relationship_decision`, `event_update_review_evidence`, and `update_evidence`; `schema_meta` is the schema metadata table.

None of these EventStore tables currently declares the required `ledger_seq` column. The separate `event_store_ledger.py` prototype declares ledger tables and common decisions, but it is not initialized or invoked by EventStore and still accepts caller-owned raw `sqlite3.Connection` arguments. Its schema requires `actor.active`, while EventStore v7's immutable `actor` identity row has no `active` field. The prototype's immutable actor trigger also means `active` cannot itself represent later revocation. This contract conflict must be resolved before kernel integration.

The connection ownership slice is partly implemented: EventStore transfers its bootstrap connection to `SQLiteWriteCoordinator` and has no `_connection` attribute. T06Ledger and TransitionRegistry receive distinct table-scoped capabilities, with insert-only authority and transaction ownership tokens. Scoped capabilities expose `run_batch()` only; they do not expose begin/commit/rollback controls. T06 operations and transition mutations execute in coordinator-owned batches. No operation-level batch API allocates a shared ledger sequence or validates the declared manifest yet.

### 9.2 Current gate evidence

- Exact HEAD: `24a7c534e458e8d469a485fff860dd956ec496c5` on `feat/event-store-a1-integration-20261205`.
- GitHub Actions run #908 on that exact head passed Ruff, Pyright and Pytest.
- Focused local EventStore/T06/transition/schema tests: 117 passed; Ruff and `git diff --check` passed.
- Full local Windows suite: 903 passed, 8 failed, 1 warning. Re-ran the same eight cases at the original PR #219 HEAD `8f5e6a7e7400ec1cd25fd810c9266007f7d72222`; all eight fail there with the same outcomes. They are pre-existing relative to the integration changes: one RSS/robots test contract, five reader-policy cases, Windows symlink privilege (WinError 1314), and a temporary Git remote push. The RSS/reader cases are not labeled environment failures. CI #908 on the current exact head passed the full configured Ruff/Pyright/Pytest gate on Linux.
- PR #219 and PR #234 remain open Drafts. No independent review has accepted A1 on this head.

### 9.3 A1 remains NOT PASSED

The missing A1 tables/fields from §3 remain missing or partial. In particular, there is no database-wide sequence/FK on every fact, decision and assignment; no enforced actual-write object manifest; no complete common decision-chain contract; no explicit `as_of_ledger_seq` projections; no actor identity/eligibility/authentication boundary; and no complete evidence eligibility, verification-scope or source-independence history. The T05/T06/H1–H7/P1–R7 acceptance matrix and final independent exact-SHA review are also outstanding.

## 6. Non-goals and safety
- No merge/split/undo/redirect/canonical relation operation in A1.
- No migration of existing v2 DB in this PR.
- No bot.py, Telegram, workflow, secret, runtime-state, network or production DB changes.
- A ledger schema alone does not complete as-of projections or A1.
- PR #219 remains Draft and unmerged until independent review and all gates are evidenced.
## 7. Ledger kernel prototype checkpoint (2026-12-04)

Implemented in isolated event_store_ledger.py; not connected to EventStore v2, T06, bot.py or production. The module creates ledger_clock, ledger_entry, ledger_entry_object, decision_identity and decision_subject_seq atomically. append_batch uses BEGIN IMMEDIATE, increments the clock once, creates one immutable ledger entry, calls the batch writer with the allocated sequence, records object mappings and decision guards, checks foreign keys, and commits or rolls back the entire unit. It rejects nested transactions, missing clock singleton, empty object batches and duplicate object/decision IDs. Ledger registry/mapping/guard rows have update/delete blockers.

Decision FK resolution ? proposed implementation detail, not yet accepted as a source-spec amendment: SQLite cannot declare a foreign key from one column to the decision_id primary keys of multiple independent decision tables. The prototype therefore introduces decision_identity as a common identity registry. It records the owning decision table, subject and sequence; decision_subject_seq has a composite FK to this registry. Before registry insertion, the coordinator verifies that the corresponding domain decision row exists in the named table. This provides a real FK to the registry plus transactional existence validation, but is not literally a direct FK to every domain decision row. The proposal ?3.0 wording and A1 physical inventory must be reconciled before acceptance; do not claim exact source-spec compliance yet.

Focused validation: pytest tests/test_event_store_ledger.py tests/test_a1_schema_inventory.py tests/test_event_store.py -q ? 53 passed; Ruff PASS; Pyright 0 errors/warnings/informations; git diff --check PASS. Tests cover shared sequence across multi-object batch, atomic rollback and sequence reuse after failure, duplicate decision-subject guard, immutable ledger rows, FK enforcement, and 8 concurrent writers receiving unique monotonic sequences. These are kernel prototype tests only, not A1 acceptance.
### Decision guard FK correction — prototype follow-up

The first prototype's decision_identity registry plus Python-only lookup did not satisfy §3.0 and was rejected. The follow-up replaces it with decision_record, the common authoritative decision row carrying decision ID, owning decision table, subject identity and ledger sequence. decision_subject_seq.decision_id now has a real composite FK to this row. An SQLite AFTER INSERT trigger on decision_record inserts exactly one guard row automatically; the guard primary key rejects a second decision for the same subject and sequence without application-only guard enforcement. Domain-specific decision tables are extension rows and are required by the coordinator to declare an FK from their decision_id to decision_record.decision_id; the coordinator fails closed if this schema contract is absent or if the extension row was not inserted. The domain row's FK prevents an extension row from existing without its authoritative decision record.

This is a prototype-level reconciliation of the FK issue, not yet a full implementation of every §4 decision-chain invariant. Direct SQL can still create a common decision record without a domain extension row; the append coordinator validates that extension before commit. SQLite has no general deferred reverse-FK facility, so whether to keep domain payload in the common decision row or accept coordinator-validated extension rows remains an explicit design choice before productionizing the kernel. A1 remains NOT PASSED.

### Canonical decision row — prototype follow-up 2

decision_record is now the authoritative decision row, not merely an ID registry. It stores the full common §4 contract: decision_id, subject_type, subject_id, decision_action, previous_decision_id, revokes_decision_id, ledger_seq, decided_by_actor_id, decided_at, rationale, and method_version, plus decision_type and validated payload_json for decision-specific content. Thus a direct SQL insert into decision_record is a complete common decision, not an incomplete registry awaiting an extension row. A domain-specific decision table, when used, is a typed extension and must FK to the canonical row. The guard is created by an SQLite trigger on canonical row insertion and its composite FK ties it to the exact subject and sequence.

The kernel now rejects duplicate roots, non-root decisions without a predecessor, cross-subject predecessors, non-head predecessors, non-increasing sequence, and malformed revoke references; unique indexes prevent multiple roots and multiple children. This remains partial §4 enforcement: complete effective-assertion/revoke-target validation, actor FK, same-batch multi-decision chain semantics, and every stream's specific payload constraints are not yet implemented. No claim of A1 acceptance.

### Ledger clock and decision-chain hardening — prototype follow-up 3

The clock singleton is now checked during initialization and guarded in SQLite: it cannot be deleted, cannot jump, and can advance only by one to a ledger entry that already exists. Batch append therefore inserts the ledger entry before advancing the clock, within the same transaction. Tests cover direct clock tampering, idempotent initialization, duplicate batch IDs and rollback.

Decision-chain checks now require a revoke to target the current chain head (the same decision referenced by previous_decision_id), preventing revocation of a historical assertion after a later superseding decision. Chain progression across separate batches is tested. The DECISION_SUBJECT_SEQ primary key permits only one decision for a given subject and ledger sequence; accordingly, multiple decisions for the same subject in a single batch are intentionally rejected rather than bypassing the guard. Different subjects can still have decisions in one batch.

Open kernel gap: ledger_entry_object still trusts the caller's object manifest. Before integration, each mapping must be validated against the actual domain object row, using explicit per-object-type key mappings or a mandatory verifier callback. Actor identity also remains without an FK to the eventual A1 ACTOR table. These gaps are not accepted or hidden.

### Common decision-chain conformance correction — 2026-12-04

Rechecked the kernel against §4 of EVENT_STORE_V2_SCHEMA_PROPOSAL.md and found that the earlier prototype incorrectly required revokes_decision_id to equal previous_decision_id. §4 explicitly distinguishes these fields: previous_decision_id points to the immediately preceding chain head, while revokes_decision_id points to the currently effective assertion. After D1 assert A; D2 supersede D1 with B; D3 revoke D2, the effective value returns to D1. D4 must therefore be allowed to point previous_decision_id=D3 and revokes_decision_id=D1. The kernel now reconstructs the linear subject chain, calculates the currently effective assertion (nearest assertion not already revoked), and accepts a revoke only when its target is exactly that assertion. This also prevents a second revoke of an already withdrawn assertion.

The batch payload hash now includes every field carried by the current DecisionIdentity record, including actor, timestamp, rationale, method version, domain decision type/table and payload JSON. Focused regression tests cover the D1/D2/D3/D4 sequence and hash sensitivity to decision contract fields.

Focused ledger + A1 inventory + EventStore tests: 63 passed; Ruff PASS; Pyright clean. This correction is prototype conformance evidence only, not A1 acceptance. Remaining gaps include object-manifest verification against actual domain rows, ACTOR foreign key integration, required-field defaults that can still manufacture placeholder decision metadata, and complete decision projection/as-of behavior.


## 2026-12-05 ledger-kernel v3 hardening checkpoint — prototype only

- The batch writer now receives temporary per-table insert guards. Every inserted row in a mapped domain or decision table must carry the current batch ledger_seq; this closes the reproduced bypass where a writer inserted an unmanifested extra row with an older sequence and escaped the current-sequence manifest check.
- Existing ledger schema validation now checks all required ledger tables/columns, primary-key shapes, required foreign keys (including the composite decision-subject FK), required unique indexes, and required triggers before DDL. A malformed ledger_entry_object table is rejected without schema mutation.
- ledger_schema_meta is append-only. Because the schema contract changed, LEDGER_SCHEMA_VERSION is now 3; v2 is rejected before DDL and is not migrated automatically.
- Regression coverage includes older-sequence manifest injection, malformed schema rejection, schema metadata immutability and explicit v2 rejection.
- This hardening does not integrate the kernel with EventStore or T06, does not add database-wide ledger_seq to domain facts, and does not implement as-of projections. A1 remains NOT ACCEPTED. Actor IDs remain asserted identities pending an external authentication boundary.

## 10. Integration checkpoint — schema v8 (2026-12-07, branch `claude/pr219-a1-integration`)

Implemented (WP1–WP3 of the GĐ2 plan; offline only):

- **Schema v8.** EventStore embeds the ledger kernel schema. Every domain, registry, review, evidence and decision table (21 tables) carries `ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq)`. Version 7 and every other version are rejected before DDL; no migration.
- **One ledger batch per logical write.** `SQLiteWriteCoordinator` with a `LedgerBinding` allocates exactly one sequence at `BEGIN IMMEDIATE` for every owner or scoped batch (`EventStore.append/append_batch`, every `T06Ledger` operation, `TransitionRegistry`, actor registration and eligibility changes). Temporary per-batch triggers reject any inserted row whose `ledger_seq` is missing or not the current sequence (this also caught an `INSERT OR IGNORE` that would have silently dropped review evidence). At commit the manifest is **derived from the rows actually written** (stable PK or canonical JSON of a composite PK), canonical decisions are matched one-to-one with typed extension rows, the payload hash is bound and the FK check runs; any failure rolls back sequence, entry, manifest, decisions and domain rows together. A batch that writes nothing releases its sequence. The former caller-owned `run_ledger_batch(objects=…)` API is removed.
- **Canonical decisions (D3).** `update_decision`, `update_record_status_decision`, `update_relationship_decision` and `event_update_review_decision` rows FK to `decision_record`; a trigger per table requires the extension row to equal its canonical record (type, table, subject, action, previous/revoke pointers, actor, time, rationale). The kernel validates the §4 chain (one root, current head, effective revoke target) before inserting the canonical row.
- **ACTOR v0.1 (approved by Boss 2026-12-07).** `actor` has no `active` column and is append-only; authorization is the `actor_eligibility` decision stream (assert/supersede only, revoke rejected) keyed by (actor, capability) with capabilities `ledger.append`, `actor.register`, `decision:<type>`, `transition.registry.manage`. Eligibility is checked inside the write transaction in Python and again by triggers on `ledger_entry`, `actor` and `decision_record`. Batch actor = decision actor (no delegation), enforced by trigger. Writes require a host-supplied `TrustedActorContext`; without it the store is read-only. Bootstrap is allowed only for the context identity on an empty registry (sequence 1). `is_eligible_as_of(actor, capability, N)` reads eligibility at a past sequence.
- **Behavior change to note.** The initial "publication withheld" decision of a new update is now attributed to the batch actor instead of a separate system actor (no delegation in v0.1), so a `model` actor cannot record T06 candidates until a delegation model is approved.

Evidence (local synthetic SQLite, Python 3.13, this branch): Ruff pass; Pyright 0 errors; full pytest 941 passed, 6 failed — the same 6 network/robots cases that fail on `main` in this sandbox. New tests: `tests/test_event_store_actor_eligibility.py` (contract §6.4 incl. concurrent revocation vs protected write), coordinator ledger tests in `tests/test_event_store_write.py`, and schema-inventory tests asserting `ledger_seq` + FK on every present domain table.

Still open (A1 remains NOT PASSED): missing A1 tables (ARTICLE_IDENTITY, EVENT_IDENTITY/read-only EVENT view, EVENT_CANDIDATE_DECISION, RELATION_IDENTITY/EVENT_ARTICLE_DECISION, CLAIM_EVIDENCE_LINK(+decision), CLAIM/UPDATE verification decisions, evidence eligibility/independence decisions, UPDATE_EVIDENCE_DECISION, ENTITY_ALIAS_DECISION, ASSESSMENT_INPUT, EVENT_OBJECT_ASSIGNMENT), `as_of_ledger_seq` projections for domain state, H5/H6-MVP/C1/T05/P1-R7 behavior, and the full acceptance matrix with independent review.

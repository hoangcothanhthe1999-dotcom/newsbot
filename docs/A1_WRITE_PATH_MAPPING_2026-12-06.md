# A1 Write-Path Mapping ? 2026-12-06

Version: 0.1
Status: DRAFT - static source mapping, not runtime coverage or A1 acceptance
Base: PR #219 exact HEAD 2f38eaf0487e321323c00a5a8e263266b708a0ba
Scope: INSERT, UPDATE, DELETE and REPLACE mutation call sites in EventStore, T06, TransitionRegistry and the isolated ledger kernel. No production behavior changes.

## Method and limitations

Parsed Python AST for direct execute/executemany calls whose first argument is a literal SQL string or f-string; the guard also detects DELETE and REPLACE if introduced later. The enclosing function and syntactic transaction wrapper are recorded. This does not prove runtime reachability, include dynamically assembled SQL outside these patterns, or establish actual object identity. Re-check after code changes.

## Call-site mapping

| File:line | Enclosing API | Table | Current PK / object key | Class | Batch boundary (static) |
|---|---|---|---|---|---|
| event_store.py:599 | __init__ | schema_meta | UNRESOLVED | SCHEMA METADATA | not inferred from local AST |
| event_store.py:692 | register_actor | actor | actor_id | REGISTRY / IDENTITY | manual batch API |
| event_store.py:786 | append | dynamic (append(table, record)) | UNRESOLVED | FACT / IDENTITY | manual batch API |
| event_store_ledger.py:310 | initialize_ledger | ledger_schema_meta | key | LEDGER INTERNAL | not inferred from local AST |
| event_store_ledger.py:348 | register_actor | actor | actor_id | REGISTRY / IDENTITY | not inferred from local AST |
| event_store_ledger.py:570 | append_batch | ledger_entry | ledger_seq | LEDGER INTERNAL | not inferred from local AST |
| event_store_ledger.py:574 | append_batch | ledger_clock | clock_id | LEDGER INTERNAL | kernel sequence advancement |
| event_store_ledger.py:642 | append_batch | decision_record | decision_id | DECISION | not inferred from local AST |
| event_store_ledger.py:757 | append_batch | ledger_entry_object | (ledger_seq, object_type, object_id, entry_role) | LEDGER INTERNAL | not inferred from local AST |
| event_store_ledger.py:776 | append_batch | ledger_entry | ledger_seq | LEDGER INTERNAL | one-time payload-hash finalization |
| event_store_t06.py:343 | record_candidate | update_evidence | (update_id, article_id) | EVIDENCE LINK (schema partial) | decorated: _coordinated_batch |
| event_store_t06.py:419 | record_candidate | event_update | update_id | FACT / IDENTITY | decorated: _coordinated_batch |
| event_store_t06.py:428 | record_candidate | event_update_t06_identity | update_id | FACT / IDENTITY | decorated: _coordinated_batch |
| event_store_t06.py:438 | record_candidate | update_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_t06.py:446 | record_candidate | update_evidence | (update_id, article_id) | EVIDENCE LINK (schema partial) | decorated: _coordinated_batch |
| event_store_t06.py:556 | submit_review | event_update_review_evidence | (review_id, article_id) | REVIEW / EVIDENCE | decorated: _coordinated_batch |
| event_store_t06.py:569 | submit_review | event_update_review | review_id | REVIEW / EVIDENCE | decorated: _coordinated_batch |
| event_store_t06.py:583 | submit_review | event_update_review_evidence | (review_id, article_id) | REVIEW / EVIDENCE | decorated: _coordinated_batch |
| event_store_t06.py:772 | decide_review | event_update | update_id | FACT / IDENTITY | decorated: _coordinated_batch |
| event_store_t06.py:782 | decide_review | event_update_t06_identity | update_id | FACT / IDENTITY | decorated: _coordinated_batch |
| event_store_t06.py:797 | decide_review | update_relationship_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_t06.py:812 | decide_review | update_evidence | (update_id, article_id) | EVIDENCE LINK (schema partial) | decorated: _coordinated_batch |
| event_store_t06.py:829 | decide_review | update_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_t06.py:907 | decide_review | update_evidence | (update_id, article_id) | EVIDENCE LINK (schema partial) | decorated: _coordinated_batch |
| event_store_t06.py:912 | decide_review | event_update_review_evidence | (review_id, article_id) | REVIEW / EVIDENCE | decorated: _coordinated_batch |
| event_store_t06.py:916 | decide_review | event_update_review_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_t06.py:1029 | create_reaction | event_update | update_id | FACT / IDENTITY | decorated: _coordinated_batch |
| event_store_t06.py:1039 | create_reaction | event_update_t06_identity | update_id | FACT / IDENTITY | decorated: _coordinated_batch |
| event_store_t06.py:1048 | create_reaction | update_evidence | (update_id, article_id) | EVIDENCE LINK (schema partial) | decorated: _coordinated_batch |
| event_store_t06.py:1054 | create_reaction | update_relationship_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_t06.py:1163 | decide_relationship | update_relationship_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_t06.py:1271 | revoke_publication | update_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_t06.py:1303 | publish | update_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_t06.py:1350 | void_update | update_record_status_decision | decision_id | DECISION | decorated: _coordinated_batch |
| event_store_transition.py:111 | register | transition_fact_path_registry | path_id | REGISTRY / IDENTITY | not inferred from local AST |
| event_store_transition.py:155 | derive | transition_family_registry | family_key | REGISTRY / IDENTITY | not inferred from local AST |
| event_store_transition.py:165 | derive | transition_state_registry | state_key | REGISTRY / IDENTITY | not inferred from local AST |

## Integration decisions required before coding

1. One ledger batch per logical API operation, not one sequence per SQL row. EventStore append_batch already groups its member rows transactionally; T06 public methods must preserve their existing coordinated atomicity, including nested review/evidence/decision writes. Transition registry writes must either join the same parent batch or be explicitly separate logical batches with their own actor and manifest.
2. Actor identity is not authorization. EventStore actor is immutable identity (actor_id, actor_type, label, created metadata); the ledger prototype active column conflicts with that contract. Do not add or mutate active on ACTOR. Eligibility/revocation must be a separate append-only decision stream; trusted caller authentication remains an explicit external boundary. Until those are integrated, ledger writes must fail closed rather than infer authorization from ACTOR registration.
3. Manifest is per stable object identity. Facts, decisions, review records, and evidence links need stable IDs. Current update_evidence and event_update_review_evidence use composite keys and do not yet meet the proposed stable association identity. Do not manufacture identity from row order or timestamps.
4. Canonical decisions. update_decision, update_record_status_decision, update_relationship_decision, and event_update_review_decision must each be represented by one canonical decision record plus a typed domain extension, with the common chain and ledger_seq FK enforced transactionally.
5. No generic operation ledgering for disabled operations. event_operation is currently a controlled/disabled A1 operation surface; it must not become writable merely because a ledger mapping exists.
6. No schema-v7 mutation. PR #219 must define a fresh integrated schema version and reject unsupported existing versions before DDL. No automatic migration of an existing v7 database.

## Immediate implementation order

- A1-1: reconcile ACTOR identity versus eligibility/authentication and define the trusted write capability contract.
- A1-2: introduce a single coordinator-owned ledger batch API on the same SQLite connection; remove raw-connection ownership from the ledger kernel.
- A1-3: create fresh integrated schema with ledger tables and ledger_seq FKs on every required fact/decision/assignment row; keep v7 unsupported unless an explicit offline migration is separately designed and approved.
- A1-4: route each call-site group above through one logical batch, inject sequence centrally, validate declared manifest against actual inserted rows, and reject any unmanifested write.
- A1-5: implement as-of projections and the full acceptance matrix; no PASS based on schema presence or focused tests alone.

## Current result

- Direct INSERT call sites identified by the AST pass: **35**. The prior inventory's **37 mutation sites** is reconciled by adding the two UPDATE operations in the ledger kernel: sequence advancement on ledger_clock and one-time payload-hash finalization on ledger_entry. Total: **37 mutation sites**. These two UPDATEs are kernel-internal and must remain coordinator-controlled.
- No code path was changed by generating this mapping. A1 remains NOT PASSED.

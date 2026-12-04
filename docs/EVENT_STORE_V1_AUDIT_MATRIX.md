# Event Store v1 — reduced A1/A2 audit matrix

**Decision:** Gate A is split into A1 (MVP) and A2 (later operations).
**Status at this commit:** A1 NOT PASSED; A2 NOT PASSED.
**Purpose:** compact handoff/acceptance matrix only. This file is not the complete 27-case audit matrix and contains no test scripts.

## A1 — MVP acceptance

| ID | Scope | Minimum expected result | Gate |
|---|---|---|---|
| C1 | Claim/evidence across articles | A claim originating in one article can link independent evidence from another article; preserve contradiction, source family and independence history; revoked/ineligible evidence no longer supports current verification | A1 |
| C2 | Decision history | Append a new review decision without rewriting history; repeated revoke is valid only against the currently effective assertion; rebuild current state deterministically | A1 |
| H1 | Append-only integrity | Reject UPDATE/DELETE, REPLACE/conflict bypass, duplicate IDs and schema-metadata mutation through supported API; document that SQLite triggers are not a security boundary against direct file/schema access | A1 |
| H2 | Event operations | **Deferred.** A1 merge/split/undo/redirect API and transaction entry points fail closed before allocating `ledger_seq` or writing any operation, target, alias decision or reassignment | A1 guard; A2 feature |
| H3 | Correction/retraction | Require a valid target; reaction cannot substitute for correction; correction revoke/replacement and publisher retraction remain distinct; enforce ledger ordering | A1 |
| H4 | Verification | Reject `verified` or `partially_verified` without qualifying, currently eligible evidence for the declared verification scope; syndicated copies are not independent corroboration | A1 |
| H5 | Article identity | Prevent duplicate identity rows; preserve changed live-blog versions; validate syndication parent FK and prevent cycles | A1 |
| H6-MVP | Alias/language baseline | Preserve original alias text and provenance; store NFC normalized lookup key, BCP-47 language and script where known; retain alias history and require manual review for alias changes | A1 |
| H7 | Atomicity/concurrency | Roll back each injected failure without partial rows; connection remains usable; bounded second writer gets one deterministic success/conflict | A1 |
| T05 | Partial verification | `partially_verified` requires qualifying evidence linked to the claim/update and eligible for its event and verification scope; confidence alone is insufficient | A1 |
| T06 | Duplicate update/idempotency | Source idempotency key `(event_id, update_type, normalized_fact_delta_hash, source_article_id)` prevents repeat ingestion; cross-source content key `(event_id, update_type, normalized_fact_delta_hash)` links another article as evidence to the existing update; both checks/appends are atomic under concurrent writers | A1 |
| P1-R7 | Event attribute and assessment projection | §4.1 attribute chain is explicit; revoke only current effective attribute assertion; `current_assessment_id` and `last_updated_at` are deterministic projections at `as_of_ledger_seq` | A1 |

### H6 explicitly deferred beyond A1

Automated cross-language entity resolution, automatic Khmer/Thai/English/Chinese alias equivalence, transliteration-driven matching and inferred alias merging are deferred. A1 stores language/script/provenance and supports human-reviewed aliases; it does not claim multilingual entity-resolution capability.

## A2 — deferred operation acceptance

| ID | Scope | Minimum expected result | Gate |
|---|---|---|---|
| T11 | Self-merge | Reject self-merge before any persistent write | A2 |
| T12 | Merge/split mapping | Enumerate all source event identities and all result targets; preserve origin IDs, assignments and canonical relation provenance; split operation payload and child snapshots are complete and auditable | A2 |
| T13 | Cycles | Reject redirect/operation cycles transactionally; no partial ledger, alias or assignment rows | A2 |
| T14 | Post-merge updates | Reject an update addressed to an obsolete source event or explicitly redirect it to the current event with provenance; never silently attach or lose origin | A2 |

A2 also requires versioned canonical relations, fresh unresolved/ineligible eligibility for each new canonical version, complete object reassignment, post-merge object enumeration, dependency-aware undo, human approval/audit metadata and atomic rollback.

## Global invariants retained across both gates

- `ledger_seq` is database-wide, append-only and used for every as-of projection.
- `origin_event_id` is immutable provenance; it is not current membership.
- `EVENT_OBJECT_ASSIGNMENT` remains part of the model. A1 permits initial/root assignments only; reassignment is A2-only.
- A1 passing never implies A2 passing.
- No test result, implementation status or production readiness is asserted by this matrix.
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
| T06 | Update identity/idempotency | Separate `record_status` (`valid, voided`) from publication status. Default/no-decision, withheld, published and publication-revoked but still-valid updates block duplicates; only explicitly human-reviewed `voided` system-error records stop blocking. Key uses `(event_id, update_type, effective_time_at_stored_precision, time_precision, normalized_fact_delta_hash)` plus `target_update_id` for correction/retraction; never source_article_id. `instant/hour/day` precision and source IANA timezone are retained; date-only is valid. Same event/type/hash with overlapping intervals or gap ≤15 minutes routes to EVENT_UPDATE_REVIEW; same-day multiple state transitions without enough time precision also route to review. Same fact from another article adds UPDATE_EVIDENCE. Review approval creates EVENT_UPDATE + evidence + withheld/valid UPDATE_DECISION; reject/needs-evidence creates no update. Atomic check/append | A1 |
| P1-R7 | Event attribute and assessment projection | Valid §4.1 table; composite subject `(event_id, attribute_name)`; revoke only current effective assertion; full-chain revoke falls back to EVENT_IDENTITY; current_assessment_id by ledger_seq only; last_updated_at uses one decided_at timestamp, with updates counted at publication time | A1 |

### H6 explicitly deferred beyond A1

A1 stores original aliases/claims, provenance, BCP-47 language and script, NFC lookup keys, append-only alias history and human-reviewed alias changes only. Deferred beyond A1 (not implicitly assigned to A2): machine translation/pivot-language matching; stable cross-language entity-cluster IDs; normalized cross-language CLAIM representations; automated transliteration/equivalence; and entity merge/consolidation. Reasons: semantic drift/attribution loss in translation, lack of a reviewed multilingual ontology for stable cluster/claim equivalence, and high false-merge risk requiring explicit audited human approval.



T06 regression distinction: publisher retraction is a separate `EVENT_UPDATE(update_type=retraction, target_update_id=...)`; system revoke is `UPDATE_DECISION(decision_action=revoke)` on the mistaken update's publication chain. Test both independently, as well as close → open → close with distinct effective times.

T06 regression cases also distinguish publication revoke from record voiding: withheld → published → publication revoke remains `record_status=valid` and continues blocking; only a subsequent human-reviewed `record_status=voided` stops blocking. A committed update with no UPDATE_DECISION yet defaults to valid and blocks. Time cases: day/day same-content; day/hour overlapping; two hour-precision times 5 minutes apart; and multiple close/open transitions on one date without sufficient precision all enter EVENT_UPDATE_REVIEW. The near-time review threshold is a gap of 15 minutes or less; it is a conservative review trigger, not an automatic duplicate decision.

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
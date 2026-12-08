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
| T06 | Update identity/idempotency | Define transition family/state explicitly with `transition_family_key` (event + canonical subject/fact path, excluding state) and `transition_state_key` (normalized asserted state). Close → open → close with `day` precision MUST route the final close to human review before exact-key dedup; reviewer may merge evidence into the first close or approve a distinct recurrence with unique `transition_instance_id`—not forced to `approved_new`. Publication revoke/supersede must be rejected if post-operation projection would make a voided record published. Review terminal outcomes remain immutable. Void is rejected while effective non-voided correction/retraction/reaction dependencies exist; reaction detach/repoint is an append-only human-reviewed `UPDATE_RELATIONSHIP_DECISION`, preserving immutable EVENT_UPDATE and original provenance; no cascade void. | A1 |
| P1-R7 | Event attribute and assessment projection | Valid §4.1 table; composite subject `(event_id, attribute_name)`; revoke only current effective assertion; full-chain revoke falls back to EVENT_IDENTITY; current_assessment_id by ledger_seq only; last_updated_at uses one decided_at timestamp, with updates counted at publication time | A1 |

### H6 explicitly deferred beyond A1

A1 stores original aliases/claims, provenance, BCP-47 language and script, NFC lookup keys, append-only alias history and human-reviewed alias changes only. Deferred beyond A1 (not implicitly assigned to A2): machine translation/pivot-language matching; stable cross-language entity-cluster IDs; normalized cross-language CLAIM representations; automated transliteration/equivalence; and entity merge/consolidation. Reasons: semantic drift/attribution loss in translation, lack of a reviewed multilingual ontology for stable cluster/claim equivalence, and high false-merge risk requiring explicit audited human approval.



T06 regression distinction: publisher retraction is a separate `EVENT_UPDATE(update_type=retraction, target_update_id=...)`; publication revoke is `UPDATE_DECISION(decision_action=revoke)` and only withdraws publication; system-recording-error void is a separate irreversible `UPDATE_RECORD_STATUS_DECISION(status=voided)` after publication withdrawal. Test all three independently, as well as close → open → close with distinct effective times.

T06 transition-family regression: same event + canonical subject + fact path share a `transition_family_key`; state values have distinct `transition_state_key`s. Close → open → close at day precision enters review before exact-key dedup. Test both human outcomes: merge the final evidence into the first close when it describes the same occurrence; or approve a distinct recurrence with a unique `transition_instance_id` when evidence establishes a new occurrence. Verify ordinary repeated close with no intervening open still deduplicates to evidence.

T06 unmappable-transition regression: an update classified as a state transition but lacking an unambiguous canonical subject/fact path MUST enter review and MUST NOT exact-key auto-merge. A genuinely non-transition fact may keep both transition keys NULL and use ordinary exact-key dedup. Verify the two cases are distinguishable in stored/review data.

T06 recurrence-identity regression: after close → open → close is approved as a distinct recurrence, its effective key includes the unique `transition_instance_id`; later evidence matching that recurrence attaches to it. If a later candidate cannot be attributed to the first close versus the recurrence, route it to review rather than auto-attach.
T06 relationship regression: a reaction's original `related_update_id` remains immutable. Test root `assert/retain` created by the same human actor in the reaction commit batch; `supersede/detach`, `supersede/repoint`, and `revoke` of the current relationship assertion. Verify common §4 columns, chain integrity and as-of projection. Attempt revoke of detach after its former parent is voided and require rejection (no resurrection); also test revoke/supersede that would restore any voided/invalid/missing target, cycle rejection, and valid detach/repoint. After detach, former parent is no longer blocked; after repoint, only effective parent is blocked. Verify no EVENT_UPDATE UPDATE/DELETE occurs.

T06 regression cases: exact-key duplicates add evidence only absent an intervening contradictory transition; day-precision close → open → close routes the third transition to review before exact-key dedup; approve as a distinct recurrence requires unique `transition_instance_id`; D1 published → D2 withheld → void D2 → revoke D2 is rejected because it would restore `published+voided`; approved_new/merged_into_existing/rejected review outcomes cannot be superseded or revoked; needs_more_evidence may be superseded only after new evidence; void is rejected while a valid correction/retraction or reaction with `related_update_id` points to the update; void dependencies leaf-first with no automatic cascade.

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

## 2026-12-05 implementation checkpoint — combined schema v7 (review-only)

- C1 structural repair: claim-linked evidence now records its event and article membership independently from the claim's originating article. Composite foreign keys require both the claim and evidence article to resolve to the same event; evidence from an unrelated event is rejected.
- H4 fail-closed guard: verified and partially_verified claims/updates are rejected by both the append path and SQLite insert triggers. The current schema still lacks declared verification scope, evidence-eligibility decisions and effective independence/revocation projections; therefore this guard prevents unsupported positive verification but does not implement the complete verification workflow.
- This branch combines the C1/H4 changes with the prior T06 timezone and schema_meta immutability changes. The combined EventStore schema version is v7; versions 4, 5 and 6 are rejected without automatic migration.
- This checkpoint is not A1 acceptance. C1 eligibility/history and complete H4 verification remain NOT VERIFIED until the database-wide ledger and decision/projection model is implemented and tested.

# Event Store v2 — schema redesign proposal

**Status:** DESIGN PROPOSAL — NOT IMPLEMENTED / NOT APPROVED  
**Target:** PR #219, offline R&D branch  
**Runtime integration:** none  
**Migration:** none; v1 prototype databases remain test artifacts until a separate migration is designed and verified.

## 1. Decision and scope

The independent audit reported 27 reproduced scenarios. The v1 physical schema is not approved as a stable foundation. This document defines a logical/physical design direction; it does not claim that the repository maintainer independently reran all 27 scenarios.

Hard constraints:
- Offline SQLite only. No network, AI provider, Telegram, secrets, scheduler, workflow, production state or production integration.
- No change to Telegram output, /bat, /tat, border labels, source policy, topic scope or schedule.
- Existing topic relevance filtering remains upstream; event matching must not rescue off-topic material.
- Keep original article, claim, evidence, decision and update history. Corrections are additive.
- No AI-only authority to merge events or overwrite facts.
- Ambiguous matches abstain to review; false merges are more costly than temporary false splits.
- Republishing one official statement is not independent corroboration.

## 2. Core principles

1. Separate source records, attributed claims and evidence. An article is a publication record; a claim is an attributed assertion; evidence is a source excerpt or locator that may support, contradict or contextualize a claim.
2. Use many-to-many provenance. A claim may be supported or challenged by multiple articles; an article may provide evidence for multiple claims.
3. Keep decisions append-only. A new decision supersedes or revokes an earlier decision; it never updates it.
4. Derive current state from immutable records. Current review state, claim status, event membership and event identity are rebuildable projections, not the source of truth.
5. Merge/split must record object-level reassignment and resolve deterministically without cycles.
6. SQLite triggers are integrity controls, not a security boundary. A process/user able to alter the database file or schema can bypass them.
7. Every failed append or multi-row operation must roll back atomically.
8. Preserve original multilingual strings; store normalized forms separately.

## 3. Proposed logical model

### ARTICLE
Immutable publication metadata:
- article_id primary key; canonical_url; original_url.
- title_original; title_normalized.
- source_id; source_name; source_family.
- language_tag using BCP-47, e.g. km, th, en, zh-Hans, zh-Hant.
- published_at; first_seen_at; ingested_at as timezone-aware UTC ISO-8601.
- content_hash; text_fingerprint.
- syndication_parent_article_id nullable self-FK.
- provenance; raw_metadata_json.

Do not make canonical_url globally unique: live blogs and evolving pages may legitimately publish multiple versions.

### EVENT
Stable identity and initial metadata. Do not store mutable current_status as authoritative state. Derive status from append-only updates/decisions.

### EVENT_ARTICLE_DECISION
Append-only classification/review decisions:
Candidate retrieval audit: add `EVENT_CANDIDATE_DECISION` with input_article_id, candidate_event_id, retrieval_method/version, matching_dimensions, score (not probability unless calibrated), rationale, created_at and ledger_seq. Preserve all retrieved candidate event IDs, including rejected and uncertain candidates, so event matching is auditable.

### EVENT_ARTICLE_DECISION
Append-only classification/review decisions:
- decision_id; event_id FK; article_id FK.
- classification: new_event, duplicate, substantive_update, correction, reaction.
- match_confidence: high, medium, low, uncertain.
- review_status: unreviewed, needs_review, reviewed, rejected.
- decision_rationale; rule_or_model_version; decided_at.
- supersedes_decision_id nullable self-FK; decision_action: assert, supersede, revoke.
- membership_status: candidate, accepted, rejected, unresolved (distinct from match_confidence).
- previous_decision_id; decision_action; revokes_decision_id; ledger_seq.
- `new_event` may be accepted as founding membership after event creation/review; this provides source attribution eligibility, not independent corroboration.

Remove UNIQUE(event_id, article_id). Later decisions must be able to correct earlier decisions. Enforce same event/article pair in a supersession chain, no self-reference, no cycles and at most one active successor per decision. Current decision is a deterministic projection. Revoked decisions remain in history. An article may link to multiple events when it genuinely covers multiple distinct events.

### CLAIM
An immutable attributed proposition:
- claim_id; event_id; origin_article_id.
- subject_entity_id; predicate; structured object_value_json.
- valid_time; reported_time; attribution.
- language_tag; created_at; extraction_method_version.

origin_article_id records where the assertion came from; it is not the only permissible evidence source. Verification status does not mutate the claim row.

### EVIDENCE and CLAIM_EVIDENCE
EVIDENCE is an immutable source excerpt/locator:
- evidence_id; article_id; evidence_type; source_family; independence_group.
- excerpt_or_locator; captured_at; language_tag.
- Optional underlying_statement_id / lineage reference.

CLAIM_EVIDENCE is a many-to-many append-only association:
- claim_evidence_id; claim_id; evidence_id.
- stance: supports, contradicts, contextualizes, mentions.
- rationale; linked_at; linker_version.
- Optional supersedes_link_id to correct an erroneous association without deletion.

Evidence article must be eligible for the claim's event through an accepted event-article decision or explicit evidence-eligibility record. It must NOT be required that evidence.article_id equals claim.origin_article_id. The same article cannot count twice as independent evidence for one claim. Independence is evaluated by independence_group, not distinct domains alone.

### CLAIM_VERIFICATION_DECISION
Append-only verification decisions:
- verification_decision_id; claim_id.
- status: unverified, partially_verified, verified, disputed, retracted.
- rationale; method_version; decided_at.
- supersedes_decision_id; decision_action: assert, supersede, revoke.

A verified decision requires at least one linked supporting evidence item. Policy must distinguish proof that a statement was made from proof that the underlying statement is true. An official statement can verify that the official made the statement; it does not independently prove the underlying allegation. Stronger corroboration rules must be defined by claim type and source independence before automatic verification.

### EVENT_UPDATE, UPDATE_EVIDENCE and UPDATE_REVISION
EVENT_UPDATE:
- update_id; event_id.
- update_type: substantive_update, correction, reaction, retraction.
- effective_time; reported_time; recorded_at.
- fact_delta_json; confidence_band; method_version.
- target_update_id nullable; required for correction/retraction and forbidden for reaction/substantive_update.
- Reaction fields required by v0.1 §4.7: actor_id, actor_role_snapshot, stance, target_claim_id and/or target_event_id, statement_time, policy_or_operational_change (yes/no/unknown), and exact evidence links.
- Use origin_event_id as immutable provenance; current membership is resolved through EVENT_OBJECT_ASSIGNMENT.

UPDATE_EVIDENCE links updates to evidence records, including stance and rationale. A verified update requires at least one qualifying supporting evidence item. A duplicate article classification does not itself qualify as corroboration.

UPDATE_REVISION records correction/retraction:
- correction/retraction must target an earlier update in the same event;
- reaction cannot supersede or replace an update;
- a target cannot have two competing active correction/retraction successors;
- retraction is a distinct type, not an overloaded correction;
- compare parsed UTC timestamps, with stable IDs as tie-breakers.

A correction changes the current interpretation while retaining the superseded update and evidence. Source disagreement is a conflict, not automatically a correction.

### EVENT_OPERATION, EVENT_OBJECT_ASSIGNMENT and EVENT_ALIAS
EVENT_OPERATION is an immutable audit header:
- operation_id; operation_type: merge, split, undo.
- rationale; actor_type; method_version; created_at.
- supersedes_operation_id nullable for explicit undo/reversal.
- reviewer_actor_id, reviewer_role, approved_at, approval_evidence_ids, operation_payload_hash, depends_on_operation_ids.
- EVENT_OPERATION_TARGET stores one row per source/result event and role; a split has at least two result rows and does not use a scalar nullable target.
- AI/model actors may propose but cannot approve or commit. Offline SQLite records the asserted reviewer identity; it cannot authenticate that identity or prove approval.

EVENT_OBJECT_ASSIGNMENT is the authoritative append-only mapping:
- assignment_id; object_type (article_relation, claim, event_update, assessment).
- object_id; event_id; operation_id; supersedes_assignment_id; assigned_at.

A merge explicitly assigns every affected object from source events to the surviving/result event. A split explicitly assigns each affected object to exactly one resulting event or marks it unresolved for manual review. Never infer split membership from JSON arrays.

Enforce one active assignment per object, no self-assignment and no cycles. resolve_current_event(event_id) follows active event aliases/merge lineage and fails closed on cycles or ambiguous mappings. Original event IDs and assignments remain queryable. Undo appends inverse assignments; it never deletes the original operation.

### ENTITY and ENTITY_ALIAS
- Preserve alias_original exactly; store alias_normalized separately.### ACTOR
- actor_id, actor_type (human/model/system), display_label and role. Audit attribution only; offline SQLite cannot authenticate a person or provide non-repudiation.

### ENTITY and ENTITY_ALIAS
- alias_id, entity_id, alias_original, alias_normalized, language_tag, script, source_article_id and/or source_evidence_id, valid_from, valid_to, recorded_at, ledger_seq.
- Alias additions, corrections and retirement are append-only decisions; retain provenance and validity intervals.
- Normalize search keys using Unicode NFC and a documented function.
- Remove/map invisible formatting characters only in normalized search keys, never destroy originals.
- Store BCP-47 language tags and explicit script where known (Khmr, Thai, Latn, Hans, Hant).
- Alias retirement/correction is append-only with supersession history.
- Entity merges require explicit audited operations; do not silently rewrite foreign keys.

### ASSESSMENT and ASSESSMENT_INPUT
ASSESSMENT is append-only: assessment_id; event_id; known-facts summary; uncertainties; conflicts; confidence band; assessed_at; method_version.
ASSESSMENT_INPUT links the exact claim IDs, update IDs and evidence IDs used, enabling reconstruction of what was known at time X.

## 4. Idempotency and syndication

Do not impose a unique constraint on URL alone. Add ARTICLE_IDENTITY:
- identity_id; article_id.
- identity_type: canonical_url_version, content_hash, text_fingerprint, publisher_item_id.
- identity_value; normalization_version; observed_at.

Use uniqueness only where the identity semantics guarantee uniqueness. Content-based near-duplicates remain candidate relations for review, not silently rejected records. Live-blog versions with changed content hashes remain separate article versions linked by canonical URL and publisher lineage. Syndication parent is a self-FK; prohibit cycles.

## 5. SQLite integrity and transaction contract

- Enable PRAGMA foreign_keys=ON and PRAGMA recursive_triggers=ON on every connection.
- Add BEFORE INSERT guards for duplicate primary keys/conflict modes that could invoke SQLite REPLACE. Supported API must never use INSERT OR REPLACE or REPLACE.
- Add BEFORE UPDATE and BEFORE DELETE triggers to immutable ledger tables.
- Protect schema metadata through a narrow migration API; do not expose a public writable connection.
- Run foreign_key_check and integrity_check at defined validation boundaries.
- Document the limit: triggers are not tamper-proof against a process/user able to alter the database file or schema.
- Each public append is atomic. Failed append rolls back its savepoint and leaves the connection usable.
- Multi-row operations (merge, split, correction plus evidence links) execute in one explicit transaction; any validation failure rolls back all rows.
- Context manager commits only on success and rolls back on exception. Do not commit halfway through a caller's multi-row operation.
- Test two concurrent writers, bounded lock timeout/retry and injected failure at each insertion step.

## 6. Schema versioning and migrations

- Inspect schema_meta and validate version BEFORE any DDL.
- Empty DB: create schema in one transaction; set version only after DDL and integrity checks succeed.
- Existing supported version: verify required tables, columns, indexes, triggers and foreign keys before accepting.
- Unsupported version: fail before modifying the DB.
- Migrations are explicit, ordered and recorded in an append-only migration ledger.
- No automatic migration in this PR. V1-to-v2 requires a separate plan, fixture DBs, backup/restore test, row-count/provenance reconciliation and rollback evidence.

## 7. Validation rules

- IDs and required strings must be non-empty after whitespace normalization.
- Timestamps must parse as timezone-aware ISO-8601 and normalize to UTC. Reject impossible dates and ambiguous local times.
- JSON fields must have expected type/schema and size limits.
- Verify foreign keys on every connection.
- Validate and preserve language tags; km and khm are not interchangeable without an explicit mapping policy.
- All public row/list APIs use deterministic ORDER BY.
- Add indexes for canonical URL, content hash, text fingerprint, normalized aliases, event timeline and join foreign keys.

## 8. Golden evaluation

The existing Golden 16 is a scenario specification, not classifier performance evidence.

Before a classifier exists:
- separate expected_classification, expected_action (send, record_only, manual_review, hold), expected_event_relation and must_preserve;
- include prior state and evidence provenance;
- add Khmer, Thai, English and Chinese cases, including zh-Hans and zh-Hant where appropriate;
- cover false merge/split, contradictory claims, syndication, correction, retraction and multi-event articles;
- keep synthetic fixtures separate from real-world evaluation records.

When an offline classifier exists, run deterministic replay with pinned model/rule version and input order. Report per-label and per-language metrics, false merge rate, material-update recall, correction preservation, abstention and manual-review load. A small synthetic set is a gate, not proof of production readiness.

## 9. Required regression tests from the independent audit

- C1: claim from article A1 linked to independent evidence from A2; contradictory evidence; source-family/independence handling.
- C2: append a new review decision superseding an earlier decision; revoke and rebuild current state.
- H1: REPLACE attempt, duplicate-key insert, recursive trigger behavior, schema metadata mutation attempt; document external-connection limits.
- H2: merge, self-merge rejection, cycle rejection, split object mapping, current-event resolution and undo.
- H3: correction requires target; reaction cannot supersede; duplicate correction target rejected; retraction semantics; earlier-time validation.
- H4: verified update without qualifying evidence rejected; syndicated copy not counted as independent corroboration.
- H5: exact duplicate identity, changed live-blog version, syndication parent FK and cycle prevention.
- H6: Unicode NFC, zero-width/invisible character normalization, BCP-47 preservation, alias supersession, Khmer/Thai/English/Chinese fixtures.
- H7: rollback at each failure point, connection usable after exception, second writer proceeds after bounded wait.
- M1: unsupported version rejected before DDL; malformed/missing schema not silently stamped; migration ledger.
- M2: empty IDs, invalid dates, timezone-less timestamps and Buddhist-calendar text rejected or explicitly parsed upstream.
- M3: reconstruct assessment inputs and event state as of a fixed timestamp.
- M4: classification/action labels separated; Golden tests verify semantics and replay outputs, not only JSON shape.
- L1-L3: deterministic ordering and query-plan/index coverage.

## 10. Acceptance gates

**Gate A — Design review**
- Independent reviewer agrees every C1/C2/H1-H7 finding has an explicit model response.
- No unresolved ambiguity in evidence stance, correction, merge/split mapping or current-state projection.
- No conflict with the original Event Update Engine v0.1 specification.

**Gate B — Implementation**
- Schema/API implemented without runtime imports.
- Every audit reproduction has regression coverage.
- Tests cover rollback, two-connection behavior, fail-closed versioning and migration fixtures.
- Ruff, Pyright and Pytest pass on supported Python versions.

**Gate C — Golden**
- Separate classification/action expectations and multilingual coverage.
- Deterministic replay output and per-language/per-topic metrics saved.
- No synthetic case represented as real evidence.

**Gate D — Integration proposal**
- Compare with existing title dedupe and narrow same_event_rule(); do not duplicate or bypass relevance logic.
- Shadow evaluation against historical records is separate from schema acceptance.
- Prepare backup, migration, rollback and feature-flag design.
- Obtain separate authorization for production, workflow, scheduler, state, secrets, Telegram, Apps Script or Worker changes.

## 11. Explicit non-approval

This proposal does not approve schema v2, implementation, migration, merge or production use. PR #219 remains Draft until Gates A-C are evidenced. V1 must not be treated as stable or used to load real Newsbot data.


## 12. Integrated decision, eligibility, verification and event-history rules

This section is integrated into the primary model; it is not an override addendum. It remains a documentation-only proposal.

### 12.1 Accepted event–article membership and evidence eligibility (C1)

An event–article relation is **accepted** only when its current projected decision has:
- `decision_action = assert` or a non-revoked successor in the single decision chain;
- `review_status = reviewed`;
- `membership_status = accepted`; (membership_status is a declared field, distinct from match_confidence)
- `classification` in `duplicate, substantive_update, correction, reaction` (or an explicitly reviewed multi-event relation); and
- no active revoke/reject decision.

A reviewed `new_event` may be accepted as the founding article membership after its event identity is created. It is eligible as provenance for what that source reported, not as independent corroboration or proof of underlying truth. `uncertain` is a match_confidence, not a membership status; unreviewed, needs_review, rejected and revoked memberships are ineligible.

Add append-only `EVENT_EVIDENCE_ELIGIBILITY_DECISION`:
- `eligibility_decision_id`, `event_id`, `article_id`;
- `status`: `eligible, ineligible, revoke`;
- `reason_code`, `rationale`, `decided_by_actor_id`, `decided_at`;
- `supersedes_eligibility_decision_id` (nullable).
Eligibility is projected per (event_id, article_id), and must be backed by a current accepted event–article membership or an explicit human-reviewed exception. The exception must state why the article is relevant to the event despite lacking ordinary membership. An eligibility decision never silently creates event membership.

A CLAIM_EVIDENCE link is effective only if, at projection time, its evidence article has current eligibility for the claim's resolved event. If eligibility is revoked or the membership decision becomes rejected/revoked, the historical link remains stored but projects as `inactive_ineligible`; it is not deleted and cannot support a current verified status. Reinstatement requires a new eligibility decision; historical link identity and prior decisions remain visible.

### 12.2 Source independence is a decision, not an immutable evidence attribute (C1)

Keep immutable EVIDENCE limited to publication/excerpt facts. Move source family and independence assessment into append-only `EVIDENCE_INDEPENDENCE_DECISION`:
- `independence_decision_id`, `evidence_id`;
- `source_family_asserted`, `independence_group`, `lineage_parent_evidence_id` (nullable);
- `relationship`: `independent, same_origin, syndicated, translated, unclear`;
- `rationale`, `decided_by_actor_id`, `method_version`, `decided_at`;
- `supersedes_independence_decision_id` (nullable).
The current decision is a projection; late discovery of syndication appends a new decision and does not rewrite EVIDENCE. Unknown lineage is `unclear`, never presumed independent. Evidence independence for a claim is computed from current decisions at the assessment cutoff; preserve the historical as-of decision set.

### 12.3 Verification scope (C1)

Every CLAIM_VERIFICATION_DECISION must include `verification_scope`:
- `attribution`: verifies that the named actor/source made the statement;
- `underlying_truth`: assesses whether the proposition itself is true;
- `existence_only`: verifies existence of a document/event/record without validating all its contents.
A decision applies to exactly one scope. The same claim may have separate decisions per scope. A government or spokesperson publication may support `attribution=verified` while the underlying claim remains `unverified` or `disputed`. A `verified` decision for `underlying_truth` requires qualifying evidence and the claim-type policy; attribution evidence alone cannot satisfy it.

### 12.4 Shared append-only decision-chain contract
Undo dependency rule: an operation may be undone only if no later non-undone operation depends on its resulting event IDs or object assignments. If dependents exist, first undo/reconcile them in reverse dependency order within explicit human-approved operations; otherwise reject undo. New post-merge objects must be enumerated and explicitly assigned or marked unresolved; creation time alone never determines their destination.



Apply one chain protocol to event-article, eligibility, independence, evidence-link, claim/update verification, alias and update-correction decisions. For every logical subject, decisions form exactly one linear chain:
- The first assertion has no predecessor.
- Every later decision references the immediately preceding current chain head via `previous_decision_id`; a separate `revokes_decision_id` identifies the decision being withdrawn.
- A predecessor may have at most one direct successor; enforce with a partial UNIQUE index on non-NULL `supersedes_decision_id` plus transaction-time validation of pair identity.
- A decision cannot supersede itself, a decision from another pair, or a descendant; reject cycles.
- A revoke is a new immutable row: `previous_decision_id` points to the current head and `revokes_decision_id` identifies the exact assertion withdrawn. The revoke row becomes the new head; projection excludes the withdrawn assertion and restores the nearest earlier non-revoked value. Further decisions point to the revoke row, preserving a linear chain.
- If the restored predecessor is itself revoked, continue walking backward. If no valid predecessor remains, the pair has no current accepted decision.
- Reinstatement is a new assertion appended after the revoke, referencing the latest chain head/revocation record; it does not edit history.

The projection must return `current_decision_id`, `current_membership_status`, `current_review_status`, `is_active`, and `projection_reason`. Multiple roots, branches, cycles, cross-pair links, or ambiguous timestamps are integrity errors and fail closed.

### 12.5 Update verification and correction/retraction projection (C2, H3)

Add append-only `EVENT_UPDATE_VERIFICATION_DECISION`, parallel to claim verification:
- `update_verification_decision_id`, `update_id`, `verification_scope`;
- `status`: `unverified, partially_verified, verified, disputed, retracted`;
- `rationale`, `method_version`, `decided_at`, `supersedes_verification_decision_id`, `decision_action`.
A current `verified` update requires at least one current, eligible, supporting UPDATE_EVIDENCE link. Verification must be recalculated when evidence eligibility or independence decisions change. `verified` in a stale historical decision is not sufficient.

Use **one source of truth** for correction targeting: `EVENT_UPDATE.target_update_id`. Remove the overlapping `UPDATE_REVISION` target field; if a revision audit table is retained, it references the correction/retraction update ID and records the decision only, never a second target. A correction/retraction must target exactly one earlier update; reaction and substantive_update must have NULL target. A target may have at most one active correction/retraction successor; the uniqueness rule applies only to active successors, so a replacement correction is permitted after the prior correction is explicitly revoked. A correction can itself be corrected or retracted by a later correction/retraction, forming a linear chain. Add an append-only UPDATE_DECISION revoke record for a mistaken system correction; it restores the nearest valid prior interpretation and is distinct from publisher retraction. Retraction is an explicit update type and maps to the existing five-label vocabulary as follows: the article-level classification remains `correction`; the update subtype is `retraction`; the default action is preserve history and send only if material under existing policy. Retraction is not a sixth classifier label.

"Earlier" is determined by `recorded_at` (server ingestion/ledger time) for ordering and concurrency safety; `reported_time` and `effective_time` are factual metadata and may be later/earlier without changing append order. Require target `recorded_at < correction.recorded_at`. Store all times as parsed UTC instants.

### 12.6 Event identity, aliases, split and undo (H2, H3)

Define `EVENT_ALIAS_DECISION` as append-only:
- `alias_decision_id`, `source_event_id`, `target_event_id` (nullable for split fan-out);
- `operation_id`, `decision_type`: `merge_redirect, split_fanout, revoke_redirect`;
- `decided_at`, `decided_by_actor_id`, `rationale`, `supersedes_alias_decision_id`.
A merge redirects one or more source event IDs to exactly one surviving target. A split maps the historical source event ID to an explicit set of resulting event IDs stored in child rows `EVENT_OPERATION_TARGET(operation_id, target_event_id, target_role, ledger_seq)`, not a nullable scalar target.

Replace singular `resolve_current_event(event_id)` with:
- `resolve_event_targets(event_id, as_of)` → ordered set of current event IDs plus resolution status `single, split, unresolved, cycle_error`;
- `resolve_object_event(object_type, object_id, as_of)` → exactly one event ID for an assigned object, or explicit `unassigned/ambiguous`.
All CLAIM, EVENT_UPDATE, ASSESSMENT and article-event reads resolve through the object assignment projection. Their stored `event_id` is the immutable origin event, not authoritative current membership. No query may use origin `event_id` as current event membership without resolving the assignment.

For merge/split, EVENT_OPERATION must reference an explicit `EVENT_OPERATION_MEMBER` set containing each source event, result event and operation role (`source, result`). The operation also records reviewer actor ID, reviewer role, approval timestamp, rationale, evidence IDs and operation payload hash. AI/model actors may propose but cannot approve or commit merge/split. A merge/split is rejected unless an authorized human reviewer is recorded; a rationale string alone is insufficient.

Split assigns every affected object to exactly one result event or `unresolved`; a multi-event article may have separate article-event relation objects for each event. If an old event ID fans out to multiple results, event-level resolution returns the set and never guesses. Whether a correction/update remains same-event is evaluated against the current object/event assignment at the requested `as_of` projection, not frozen at the correction's recorded_at. If a split places them in different events, the correction is projected as `cross_split_conflict` and requires human review; do not auto-reattach or silently move either object.

Undo is a new audited operation with inverse assignments. Objects created after a merge remain attached to the merged event unless the human-approved undo operation explicitly assigns each such object to a restored event or marks it unresolved. Undo cannot infer destination from creation time alone. The operation must enumerate all affected post-merge objects at its transaction snapshot and include them in the inverse assignment set; otherwise undo is rejected as incomplete.

### 12.7 Correction of a bad evidence link; extraction error vs source retraction (P1)

A mistaken CLAIM_EVIDENCE association is corrected by an append-only link decision with `decision_action = revoke` referencing the erroneous link, followed by a replacement link if justified. Enforce one successor per link and no cycles. Revoking a link makes it inactive in current projections but preserves its audit history.

Distinguish:
- `extraction_error`: our system attached the wrong excerpt/claim; revoke the association and record the extraction defect;
- `source_retraction`: the publisher/source withdrew or corrected its own statement; preserve the original evidence and append a source-status decision plus correction/retraction claim/update.
Never treat a system extraction correction as proof that the source itself retracted its statement.

### 12.8 Concurrency and transaction isolation (H7, P1)

Every write transaction that validates a single active successor, cycle absence, one active target, or object assignment must begin with `BEGIN IMMEDIATE` before reading the current projection; allocate strictly increasing ledger_seq in that same transaction. This obtains the SQLite reserved write lock before validation, preventing two writers from both passing the same check. Back it with partial UNIQUE indexes wherever expressible; application checks alone are insufficient.

Connection contract:
- `isolation_level = None` (explicit transaction control);
- `busy_timeout` is configured and bounded;
- write sequence: `BEGIN IMMEDIATE` → validate projection/constraints → append all rows → run required integrity checks → COMMIT; on any exception, ROLLBACK;
- nested operations use SAVEPOINT / RELEASE / ROLLBACK TO SAVEPOINT and never issue nested BEGIN;
- retry is allowed only for SQLITE_BUSY/locked, with a stable caller-supplied idempotency key and bounded retry count; re-check the idempotency record after acquiring the lock;
- do not use `executescript()` inside a transaction that is expected to remain atomic, because Python sqlite3 may implicitly commit before executing it. Schema DDL must be executed as individually controlled statements or by a separately verified migration runner.
- concurrent writer tests must prove one winner and one deterministic conflict, with no partial rows.

### 12.9 Assessment invalidation and original five-label contract (P1)

An assessment whose inputs are split across different resulting events becomes `invalidated_by_split`; do not copy or assign it to either child event. A new assessment must be created for each child from explicitly selected inputs.

The five classifier labels remain exactly `new_event, duplicate, substantive_update, correction, reaction`. `retraction`, `hold_unverified`, `needs_review`, `no_update`, `send`, `record_only`, `manual_review` and `hold` are update subtypes, states or policy actions—not classifier labels. Classification, verification status and policy action are separate projections. Preserve the existing five-label semantics/default actions in the source specification; no schema enum may silently add or substitute a sixth label.

### 12.10 Required current-state projection contract and executable examples

The design is not Gate A complete until implementation-independent projection tables/views are specified and testable. At minimum define deterministic inputs and outputs for:

| Projection | Inputs | Required output |
|---|---|---|
| Current event–article decision | All decisions for one pair | One current decision or none; status/reason; branch/cycle error |
| Current evidence eligibility | Membership + eligibility decisions | Eligible/ineligible with reason and as-of time |
| Current evidence independence | All independence decisions | Current lineage/group/relationship and as-of history |
| Current claim verification | Claim + verification decisions + eligible evidence links | Status per verification_scope, qualifying evidence IDs |
| Current update state | Updates + target chain + verification decisions + evidence | Active interpretation, correction/retraction chain, verification scope/status |
| Current event identity | Event operations + members + alias decisions | Single/split/unresolved target set; no guessed split resolution |
| Current object assignment | Object origin + assignment decisions | Exactly one current event or unresolved/ambiguous |
| Current assessment validity | Assessment inputs + event assignment + later split/merge | Valid / invalidated_by_split / needs_reassessment |

All projections accept explicit `as_of_ledger_seq` and deterministic ordering. They must fail closed on broken chains, duplicate active successors, cycles, missing human approval or incomplete split/undo mappings.



#### P0 decision-chain examples and expected projections

| Finding | Append-only input sequence | Expected state |
|---|---|---|
| P0-1 revoke | D1 assert; D2 supersede D1; D3 previous=D2, revokes=D2 | Head D3; D2 inactive; D1 restored current |
| P0-1 repeated revoke | D1 assert; D2 revoke D1; D3 previous=D2, revokes=D1 | Linear chain; no dangling head |
| P0-2 founding article | A1 new_event, reviewed, membership accepted; create E1 and claim C1 | A1 eligible as provenance for E1; not independent corroboration |
| P0-2 uncertain article | A2 match_confidence=uncertain, membership=candidate | Ineligible until reviewed and accepted |
| P0-3 merge | E1/A1 and E2/A2 eligible; merge to E3 with object assignments | Claims resolve to E3; eligibility projected through assignment, no duplicate decision roots |
| P0-3 split | E3→E4,E5; O1→E4, O2→E5 | Eligibility follows each relation/object; no blind copy to both children |
| P0-3 undo | Merge; create O3 after merge; undo explicitly assigns O3 or unresolved | Incomplete undo rejected; no inferred destination |
| P0-4 revoke eligibility | EL1 eligible; EL2 previous=EL1 revokes=EL1 | EL2 is head; EL1 inactive |
| P0-4 late syndication | I1 independent; I2 supersedes I1 as syndicated | Current syndicated; earlier as-of projection retains prior value |
| P0-4 revoke verification | V1 verified; V2 revokes V1 | Current verification no longer verified |
| P0-5 revoke wrong correction | U1 fact; U2 correction targets U1; UPDATE_DECISION revokes U2 | U1 interpretation restored; U2 retained as revoked system correction |
| P0-5 replacement correction | U1; U2 correction; revoke U2; U3 replacement targets U1 | U3 only active correction successor |
| P0-5 publisher retraction | U1; U2 publisher retraction targets U1 | U1 retained; current interpretation retracted; article label remains correction |
| P0-6 later split | seq10 U1/U2 same event and correction valid; seq20 split U1→E2, U2→E3 | as_of 10 valid; as_of 20 cross_split_conflict/manual review |

The shared chain contract must be tested for every decision ledger, not only event-article decisions.## 13. Remaining Gate A evidence requirements
### Source-specification provenance
The repository copy `docs/EVENT_UPDATE_ENGINE_SPEC_V0.1.md` is intended to reproduce §4 of the R&D source document. Exact byte-for-byte equivalence has not yet been independently established; C must compare it against the source artifact before treating provenance as verified.


The integrated design addresses the six P0 findings at proposal level only; it is not evidence of acceptance. Gate A remains **NOT PASSED** until C independently confirms the changed sections and the original v0.1 source specification is available in the repository for direct comparison. No DDL, schema code, migration, data loading, merge or production use is authorized by this document.

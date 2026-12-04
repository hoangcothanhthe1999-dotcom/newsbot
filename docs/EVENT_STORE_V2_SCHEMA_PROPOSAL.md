# Event Store v2 — clean schema design proposal

**Status:** DESIGN PROPOSAL — NOT IMPLEMENTED / NOT APPROVED  
**Target:** PR #219, offline R&D branch  
**Runtime integration:** none  
**Migration:** none. V1 databases remain test artifacts pending a separate migration design and verification.

## 1. Scope and non-negotiable constraints

- Offline SQLite only. No network, AI provider, Telegram, secrets, scheduler, workflow, production state or production integration.
- No change to Telegram output, `/bat`, `/tat`, border labels, source policy, topic scope or schedule.
- Relevance filtering remains upstream; event matching must not rescue off-topic material.
- Preserve original articles, claims, evidence, decisions, updates and corrections.
- AI may propose but may not approve or commit event merge/split operations.
- Ambiguous matches abstain to review. False merges are more costly than temporary false splits.
- Republishing one official statement is not independent corroboration.
- This proposal does not claim the maintainer independently reran the 27 audit scenarios.

## 2. Core model and invariants

1. ARTICLE is a publication record; CLAIM is an attributed proposition; EVIDENCE is a source excerpt/locator. These are separate objects.
2. Provenance is many-to-many: one claim may have multiple evidence items; one article may support multiple claims.
3. All mutable judgments are append-only decisions. Current state is a deterministic projection.
4. A decision chain has one root, one head, no branches and no cycles. Every decision ledger uses the same column contract in §4.
5. Event identity and object membership are separate. An object's origin event is immutable; current event membership comes only from the assignment projection.
6. Merge/split/undo must enumerate affected objects and preserve their history.
7. SQLite triggers are integrity controls, not a security boundary against a process that can alter the database file or schema.
8. Every failed append or multi-row operation rolls back atomically.

## 3. Entity and fact tables — each defined once

### 3.1 ARTICLE

Immutable publication metadata:
- `article_id` primary key; canonical_url; original_url.
- title_original; title_normalized; source_id; source_name.
- language_tag (BCP-47); published_at; first_seen_at; ingested_at (timezone-aware UTC ISO-8601).
- content_hash; text_fingerprint; syndication_parent_article_id nullable self-FK.
- provenance; raw_metadata_json.

Do not make canonical_url globally unique: live blogs and evolving pages may publish multiple versions.

### 3.2 ARTICLE_IDENTITY

- identity_id; article_id; identity_type (`canonical_url_version, content_hash, text_fingerprint, publisher_item_id`).
- identity_value; normalization_version; observed_at.
- Add uniqueness only where the identity semantics guarantee uniqueness. Content-based near-duplicates remain candidate relations for review, not silently rejected records. Syndication parent is a self-FK; prohibit cycles.

### 3.3 EVENT

Stable event identity and creation metadata. Do not store mutable current_status as authoritative state; derive status from updates and decisions.

### 3.4 EVENT_CANDIDATE_DECISION

Audits candidate retrieval, including rejected candidates:
- candidate_record_id; input_article_id; candidate_event_id.
- retrieval_method; retrieval_version; matching_dimensions; score (not probability unless calibrated).
- rationale; created_at; ledger_seq.
Preserve every candidate event ID considered so event matching is auditable. This is a retrieval log, not an accepted membership decision.

### 3.5 EVENT_ARTICLE_RELATION

Stable identity for one proposed article-to-event membership:
- relation_id; origin_event_id; article_id; created_at.
- A multi-event article has a distinct relation row for each event.
- Decisions refer to relation_id; the event_id/article_id pair is not itself the decision-chain identity.

### 3.6 CLAIM

Immutable attributed proposition:
- claim_id; origin_event_id; origin_article_id.
- subject_entity_id; predicate; structured object_value_json.
- valid_time; reported_time; attribution; language_tag; created_at; extraction_method_version.

origin_article_id records where the assertion came from; it is not the only permissible evidence source.

### 3.7 EVIDENCE

Immutable source excerpt/locator:
- evidence_id; article_id; evidence_type.
- excerpt_or_locator; captured_at; language_tag.
- Optional underlying_statement_id / lineage reference.

Do not store mutable source-family or independence judgments here.

### 3.8 CLAIM_EVIDENCE_LINK

Stable association identity:
- link_id; claim_id; evidence_id; created_at; linker_version.
- Stance and current validity are recorded in CLAIM_EVIDENCE_LINK_DECISION, not mutated on this row.

### 3.9 EVENT_UPDATE

- update_id; origin_event_id; update_type (`substantive_update, correction, reaction, retraction`).
- effective_time; reported_time; recorded_at; fact_delta_json; confidence_band; method_version.
- target_update_id nullable; required for correction/retraction and forbidden for reaction/substantive_update.
- Reaction fields required by v0.1 §4.7: actor_id, actor_role_snapshot, stance, target_claim_id and/or target_event_id, statement_time, policy_or_operational_change (`yes, no, unknown`), and exact evidence links.
- origin_event_id is immutable provenance, not authoritative current membership.

### 3.10 UPDATE_EVIDENCE

Stable association identity:
- update_evidence_id; update_id; evidence_id; created_at.
- Stance and current validity are recorded in UPDATE_EVIDENCE_DECISION.

### 3.11 EVENT_OPERATION

Immutable operation header:
- operation_id; operation_type (`merge, split, undo`); rationale; actor_type; method_version; created_at; ledger_seq.
- reviewer_actor_id; reviewer_role; approved_at; approval_evidence_ids; operation_payload_hash.
- depends_on_operation_ids records operation dependencies.
- AI/model actors may propose but cannot approve or commit merge/split. Offline SQLite records an asserted reviewer identity; it cannot authenticate that identity or prove approval.

### 3.12 EVENT_OPERATION_MEMBER and EVENT_OPERATION_TARGET

These tables have distinct purposes; they are not interchangeable.

EVENT_OPERATION_MEMBER lists the event identities participating in an operation:
- operation_member_id; operation_id; event_id; member_role (`source, result`).

EVENT_OPERATION_TARGET lists the result event identities of a split:
- operation_target_id; operation_id; target_event_id; target_role; ledger_seq.
- A split must have at least two result rows. It does not use a nullable scalar target or an opaque JSON array.
- For a merge, each source and the single surviving result are represented in EVENT_OPERATION_MEMBER.

### 3.13 EVENT_OBJECT_ASSIGNMENT

Append-only assignment history:
- assignment_id; object_type; object_id; origin_event_id; assigned_event_id.
- operation_id nullable for initial assignment; previous_assignment_id; assigned_at; ledger_seq.
- object_type includes `event_article_relation, claim, evidence_eligibility, event_update, assessment`.
- Each object has at most one current assigned event or an explicit unresolved state. Never infer split membership from JSON arrays or timestamps.

### 3.14 ENTITY and ENTITY_ALIAS

ENTITY stores stable entity identity.

ENTITY_ALIAS stores alias facts and provenance:
- alias_id; entity_id; alias_original; alias_normalized; language_tag; script.
- source_article_id and/or source_evidence_id; valid_from; valid_to; recorded_at; created_at.
- Alias changes, corrections and retirement are decisions under the common decision contract. Preserve the original alias.
- Normalize search keys using Unicode NFC and a documented function. Remove/map invisible formatting characters only in normalized keys, never destroy originals.
- Store BCP-47 language tags and explicit script where known (Khmr, Thai, Latn, Hans, Hant). Do not silently treat km and khm as interchangeable.

### 3.15 ACTOR

- actor_id; actor_type (`human, model, system`); display_label; role; optional opaque identity_reference.
- Audit attribution only. Offline SQLite cannot authenticate a person or provide non-repudiation. Never store credentials.

### 3.16 ASSESSMENT and ASSESSMENT_INPUT

ASSESSMENT is append-only: assessment_id; origin_event_id; known_facts_summary; uncertainties; conflicts; confidence_band; assessed_at; method_version.

ASSESSMENT_INPUT records exact claim IDs, update IDs and evidence IDs used. An assessment spanning objects later split across events becomes `invalidated_by_split`; do not copy it to either child. Create new assessments from explicitly selected inputs.

## 4. One decision-ledger contract for every mutable judgment

Every decision table below MUST contain the following common columns. No decision table may substitute a different chain field or omit the revoke target.

- `decision_id` primary key.
- `subject_type`, `subject_id`: stable logical subject identity.
- `decision_action`: `assert, supersede, revoke`.
- `previous_decision_id`: nullable only for the sole root; otherwise points to the immediately previous chain head.
- `revokes_decision_id`: nullable except for revoke; identifies the exact active assertion withdrawn.
- `ledger_seq`: strictly increasing database-wide integer allocated inside the write transaction.
- `decided_by_actor_id`; `decided_at`; `rationale`; `method_version`.

A first assertion is the sole root for a subject. Each later row points to the immediately previous head. A revoke is itself the new head: its previous_decision_id points to the former head, while revokes_decision_id points to the assertion being withdrawn. The projection walks the chain and returns the nearest earlier non-revoked value. A further revoke may withdraw that restored value; it must point to the current revoke row as previous_decision_id. The history remains linear.

For every subject:
- Enforce one root and at most one child per previous_decision_id with UNIQUE/partial UNIQUE constraints.
- Enforce same subject, no self-reference, no cycles, monotonic ledger_seq and valid revoke targets inside BEGIN IMMEDIATE.
- Revoke targets must be active assertions in that subject's current projected state; a decision cannot be revoked twice.
- Projection returns current value/status, chain_head_id, revoked_decision_ids and integrity_status.
- Multiple roots, branches, cycles, cross-subject links, invalid revoke targets or non-monotonic sequence are integrity errors and fail closed.

### 4.1 Decision tables and their subject keys

All tables below include every common column in §4 exactly once, plus the stated domain fields.

| Decision table | Stable subject key | Domain fields |
|---|---|---|
| EVENT_ARTICLE_DECISION | relation_id | classification (`new_event, duplicate, substantive_update, correction, reaction`); match_confidence (`high, medium, low, uncertain`); review_status (`unreviewed, needs_review, reviewed, rejected`); membership_status (`candidate, accepted, rejected, unresolved`) |
| EVENT_EVIDENCE_ELIGIBILITY_DECISION | eligibility_id | relation_id; article_id; event assignment context; status (`eligible, ineligible`); exception_reason |
| EVIDENCE_INDEPENDENCE_DECISION | evidence_id | source_family_asserted; independence_group; lineage_parent_evidence_id; relationship (`independent, same_origin, syndicated, translated, unclear`) |
| CLAIM_EVIDENCE_LINK_DECISION | link_id | stance (`supports, contradicts, contextualizes, mentions`); link_status (`active, inactive`); error_type (`extraction_error, source_retraction, none`) |
| CLAIM_VERIFICATION_DECISION | claim_id + verification_scope | status (`unverified, partially_verified, verified, disputed, retracted`); verification_scope (`attribution, underlying_truth, existence_only`); qualifying_evidence_ids |
| EVENT_UPDATE_VERIFICATION_DECISION | update_id + verification_scope | status (`unverified, partially_verified, verified, disputed, retracted`); verification_scope; qualifying_evidence_ids |
| UPDATE_DECISION | update_id | decision_type (`publish, system_correction_revoke, publisher_retraction`); interpretation_status; target_update_id |
| UPDATE_EVIDENCE_DECISION | update_evidence_id | stance; link_status; error_type |
| ENTITY_ALIAS_DECISION | alias_id | alias_status (`active, retired, corrected`); valid_from; valid_to; provenance |
| EVENT_ALIAS_DECISION | source_event_id + operation_id | decision_type (`merge_redirect, split_fanout, revoke_redirect`); target set is in EVENT_OPERATION_TARGET |

No table may introduce a second chain field. In particular, do not create table-specific predecessor names. The common previous_decision_id is the only chain pointer; revokes_decision_id is the only decision-revocation target.

### 4.2 Revoke semantics and examples

| Input sequence | Expected projection |
|---|---|
| D1 assert(value A); D2 supersede(previous D1, value B); D3 revoke(previous D2, revokes D2) | Head D3; B inactive; A restored current |
| D1 assert(A); D2 supersede(D1, B); D3 revoke(previous D2, revokes D2); D4 revoke(previous D3, revokes D1) | Head D4; no active decision value |
| D1 assert(eligible); D2 revoke(previous D1, revokes D1) | D2 is head; eligibility inactive |
| D1 assert(independent); D2 supersede(D1, syndicated) | Current is syndicated; earlier as-of projection remains independent |

## 5. Evidence eligibility, independence and verification

### 5.1 Accepted membership and founding article

An event-article relation is accepted only when its current EVENT_ARTICLE_DECISION projection has:
- review_status = reviewed;
- membership_status = accepted;
- classification is one of the five labels; and
- no active revoke/reject.

A reviewed `new_event` decision may be accepted as the founding article membership after its event identity is created. It is eligible as provenance for what that source reported, not as independent corroboration or proof of underlying truth. `uncertain` is match_confidence, not membership_status.

EVENT_EVIDENCE_ELIGIBILITY_DECISION is an explicit decision about whether an article relation may supply evidence for an event. Its stable subject is eligibility_id; it references relation_id and the article/event assignment context. Eligibility must be supported by an accepted membership or an explicit human-reviewed exception with rationale. It never silently creates event membership.

A CLAIM_EVIDENCE link is effective only if its evidence article has current eligibility for the claim's resolved event. If eligibility is revoked or membership becomes rejected/revoked, the historical link remains stored but projects inactive_ineligible and cannot support current verification. Reinstatement requires a new eligibility decision.

### 5.2 Source independence

Source family and independence are mutable assessments in EVIDENCE_INDEPENDENCE_DECISION, not immutable EVIDENCE columns. Late discovery of syndication appends a new decision. Unknown lineage is unclear, never presumed independent. Calculate independence at the requested as-of ledger sequence; preserve prior projections.

### 5.3 Verification scope

Every claim/update verification decision has one scope:
- attribution: verifies that the named actor/source made the statement;
- underlying_truth: assesses whether the proposition itself is true;
- existence_only: verifies existence of a document/event/record without validating all contents.

An official publication may support attribution=verified while underlying_truth remains unverified or disputed. Attribution evidence alone cannot satisfy underlying_truth verification. A verified claim/update requires at least one current, eligible, supporting evidence link and the relevant claim-type policy. Recompute current verification if eligibility, link status or independence changes. A stale historical verified decision is not sufficient.

## 6. Correction, reaction and retraction

EVENT_UPDATE.target_update_id is the sole correction target. Do not create UPDATE_REVISION with a second target field.

- correction and publisher retraction require exactly one target; reaction and substantive_update must have NULL target.
- A correction must be earlier than its target by ledger order: target ledger_seq < correction ledger_seq. recorded_at, reported_time and effective_time are factual/audit metadata, not ordering keys.
- A target may have only one active correction/retraction successor. Enforce by BEGIN IMMEDIATE transaction-time validation against the current UPDATE_DECISION projection; a partial UNIQUE index alone is insufficient because a revoke is recorded in a separate decision row.
- Revoking a mistaken system correction appends UPDATE_DECISION with decision_type=system_correction_revoke, targeting the correction update. This restores the prior interpretation; it is not a publisher retraction.
- A replacement correction may target the same original update after the former correction has been explicitly revoked.
- Publisher retraction is a distinct update subtype. Article-level classification remains correction; retraction is not a sixth classifier label.
- A correction may itself be corrected/retracted; preserve the full chain and fail closed on cycles or ambiguous active successors.
- Reactions record actor/role, stance, target claim/event, statement time, policy/operational change and exact evidence. A reaction cannot replace or supersede a substantive update.

Whether a correction remains in the same event is evaluated against current object/event assignments at the requested as-of ledger sequence. A later split may turn a previously valid correction into cross_split_conflict; a later merge may resolve it. Require human review; never auto-reattach.

## 7. Event identity, assignments, merge, split and undo

### 7.1 Assignment is authoritative

CLAIM, EVENT_UPDATE, ASSESSMENT, EVENT_ARTICLE_RELATION and eligibility subjects store immutable origin references. Every current-event query MUST resolve through EVENT_OBJECT_ASSIGNMENT. No query may treat origin_event_id as current membership without this projection.

The assignment object_type includes event_article_relation, claim, evidence_eligibility, event_update and assessment. An eligibility record is assigned with its relation/article provenance as an explicit object; eligibility does not float outside the assignment model.

### 7.2 Merge collision: same article attached to both source events

After E1 and E2 merge into E3, relation rows (E1,A1) and (E2,A1) may collapse onto the same logical (E3,A1) pair. Do not choose the eligible or ineligible chain automatically and do not create two roots for the collapsed pair.

Create a canonical merged-relation identity that references both origin relation IDs. Project both histories as inputs to a collision state. The merged pair remains unresolved/ineligible until a human-reviewed EVENT_ARTICLE_DECISION is appended for the canonical relation, explicitly recording which source memberships/provenance are retained, rejected or combined. Preserve both original chains. The new canonical decision chain has one root and one head. If two independent roots are discovered for one canonical subject, fail closed; do not auto-union their states.

Eligibility follows the canonical relation and object assignment. On merge, project the source eligibility histories as provenance inputs, but require an explicit human-reviewed eligibility decision on the canonical relation before evidence becomes eligible. This handles the same-article collision and prevents a stale eligible source chain from silently overriding an ineligible one.

### 7.3 Merge/split operations

A merge redirects one or more source event IDs to exactly one surviving result event. A split maps one historical event ID to an explicit set of resulting event IDs stored in EVENT_OPERATION_TARGET child rows. A split must have at least two result targets.

For every merge/split:
- EVENT_OPERATION_MEMBER enumerates every source and result event.
- EVENT_OBJECT_ASSIGNMENT enumerates every affected object and its assigned result, or unresolved.
- The operation records reviewer actor, role, approval time, rationale, evidence IDs and payload hash.
- AI/model actors may propose but cannot approve or commit.
- Event-level resolution returns an ordered set of targets: single, split, unresolved or cycle_error. Object-level resolution returns exactly one event or explicit unassigned/ambiguous.

### 7.4 Undo and later operations

Undo is a new audited operation with inverse assignments; it never deletes history. An undo is allowed only when no later non-undone operation depends on its resulting event IDs or assignments. Otherwise dependent operations must first be undone/reconciled in reverse dependency order with human approval.

Objects created after a merge must be enumerated at the undo transaction snapshot and explicitly assigned to a restored event or marked unresolved. Creation time alone never determines destination. If the undo omits any post-merge object, reject it as incomplete.

A split that places correction and target into different events produces cross_split_conflict at that as-of ledger sequence. An assessment whose inputs are divided by a split becomes invalidated_by_split; do not copy it to either child.

## 8. SQLite integrity and transaction contract

- Enable PRAGMA foreign_keys=ON and PRAGMA recursive_triggers=ON on every connection.
- Use BEFORE INSERT guards for duplicate primary keys/conflict modes that could invoke SQLite REPLACE. Supported API must never use INSERT OR REPLACE or REPLACE.
- Add BEFORE UPDATE and BEFORE DELETE triggers to immutable ledger tables.
- Protect schema metadata through a narrow migration API; do not expose a public writable connection.
- Run foreign_key_check and integrity_check at defined validation boundaries.
- Document that triggers cannot protect against a process/user able to alter the database file or schema.
- Every public append is atomic. Failed append rolls back its savepoint and leaves the connection usable.
- Multi-row operations run in one explicit transaction; any validation failure rolls back all rows.

Connection contract:
- isolation_level=None (explicit transaction control);
- configure bounded busy_timeout;
- write sequence: BEGIN IMMEDIATE → validate current projection and constraints → allocate ledger_seq → append all rows → integrity checks → COMMIT; on exception ROLLBACK;
- nested operations use SAVEPOINT / RELEASE / ROLLBACK TO SAVEPOINT and never issue nested BEGIN;
- retry only SQLITE_BUSY/locked, with stable caller-supplied idempotency key, bounded retries and re-check after acquiring lock;
- do not use executescript() inside an expected atomic transaction; Python sqlite3 may implicitly commit before executing it. Use individually controlled DDL statements or a separately verified migration runner;
- concurrent-writer tests must prove one winner and one deterministic conflict, with no partial rows.

## 9. Schema versioning and migration

- Inspect schema_meta and validate version BEFORE any DDL.
- Empty DB: create schema in one transaction; set version only after DDL and integrity checks succeed.
- Existing supported version: verify required tables, columns, indexes, triggers and foreign keys before accepting.
- Unsupported version: fail before modifying DB.
- Migrations are explicit, ordered and recorded in an append-only migration ledger.
- No automatic migration in this PR. V1-to-v2 requires a separate plan, fixture DBs, backup/restore test, provenance reconciliation and rollback evidence.

## 10. Validation and Golden evaluation

Validation:
- IDs and required strings non-empty after whitespace normalization.
- Timestamps parse as timezone-aware ISO-8601 and normalize to UTC. Reject impossible dates and ambiguous local times.
- JSON fields have expected type/schema and size limits.
- Verify foreign keys on every connection.
- Preserve language tags; km and khm are not interchangeable without explicit mapping.
- Public row/list APIs use deterministic ORDER BY.
- Index canonical URL, content hash, text fingerprint, normalized aliases, event timeline and join foreign keys.

Golden evaluation:
- Existing Golden 16 is a scenario specification, not classifier performance evidence.
- Separate expected_classification, expected_action (send, record_only, manual_review, hold), expected_event_relation and must_preserve.
- Include prior state and evidence provenance; add Khmer, Thai, English and Chinese cases (zh-Hans, zh-Hant).
- Cover false merge/split, contradictory claims, syndication, correction, retraction and multi-event articles.
- Keep synthetic fixtures separate from real-world evaluation records.
- When an offline classifier exists, run deterministic replay with pinned model/rule version and input order. Report per-label/per-language metrics, false merge rate, material-update recall, correction preservation, abstention and manual-review load. Synthetic cases are a gate, not proof of production readiness.

## 11. Required regression tests

- C1: A1 claim linked to independent A2 evidence; contradictory evidence; source-family/independence changes; eligibility revoke/reinstate.
- C2: new review decision; repeated revoke; rebuild current state.
- H1: REPLACE attempt, duplicate-key insert, recursive triggers, schema metadata mutation; document external-connection limits.
- H2: merge, self-merge rejection, cycle rejection, split object mapping, current-event resolution and undo dependencies.
- H3: correction target required; reaction cannot replace; correction revoke/replacement; publisher retraction; ledger ordering.
- H4: verified update without qualifying evidence rejected; syndicated copy not independent corroboration.
- H5: duplicate identity, changed live-blog version, syndication parent FK and cycle prevention.
- H6: Unicode NFC, invisible characters, BCP-47, alias history, Khmer/Thai/English/Chinese fixtures.
- H7: rollback at each failure point, connection usable after exception, second writer proceeds after bounded wait.
- M1: unsupported version rejected before DDL; malformed schema not silently stamped; migration ledger.
- M2: empty IDs, invalid dates, timezone-less timestamps and Buddhist-calendar text.
- M3: reconstruct assessment inputs and event state at a fixed as-of ledger sequence.
- M4: classification/action labels separated; Golden tests validate semantics and replay outputs.
- L1-L3: deterministic ordering and query-plan/index coverage.

## 12. Required projection contract and example sequences

Every projection accepts explicit `as_of_ledger_seq`; ledger_seq is the sole ordering key for decision history. recorded_at, reported_time, effective_time and decided_at are descriptive time fields only. Never mix an as-of timestamp with an as-of sequence.

| Projection | Inputs | Required output |
|---|---|---|
| Event-article decision | All decisions for canonical relation | One current decision or none; status/reason; chain integrity |
| Evidence eligibility | Membership + eligibility decisions + assignment | Eligible/ineligible with reason and as-of sequence |
| Evidence independence | All independence decisions | Current lineage/group/relationship and historical as-of value |
| Claim verification | Claim + decisions + eligible evidence links | Status per verification_scope and qualifying evidence IDs |
| Update state | Updates + target chain + decisions + evidence | Active interpretation, correction/retraction chain, verification |
| Event identity | Operations + members + targets + alias decisions | Single/split/unresolved target set; no guessed split |
| Object assignment | Origin + assignment history | Exactly one current event or unresolved/ambiguous |
| Assessment validity | Inputs + assignments + later operations | Valid / invalidated_by_split / needs_reassessment |

Required P0 examples:

| Finding | Append-only input sequence | Expected state |
|---|---|---|
| P0-1 repeated revoke | D1 assert A; D2 supersede D1 with B; D3 revoke D2; D4 revoke D1 | D4 is head; no current decision value |
| P0-2 founding item | A1 new_event, reviewed, membership accepted; create E1 | A1 eligible as provenance for E1, not independent corroboration |
| P0-2 uncertain | A2 match_confidence uncertain, membership candidate | Ineligible until reviewed/accepted |
| P0-3 same article merge | E1/A1 eligible; E2/A1 ineligible; merge E1,E2→E3 | Canonical relation collision; unresolved/ineligible until human-reviewed canonical decision |
| P0-3 split | E3→E4,E5; O1→E4, O2→E5 | Each object assigned once; eligibility follows relation assignment; no copying to both |
| P0-3 undo | Merge; create O3 after merge; undo omits O3 | Undo rejected as incomplete |
| P0-4 late syndication | I1 independent; I2 supersedes I1 as syndicated | Current syndicated; earlier as-of sequence remains independent |
| P0-4 link revoke | L1 active; L2 revokes L1 | L2 head; link inactive |
| P0-4 verification revoke | V1 verified; V2 revokes V1 | Current verification not verified |
| P0-5 wrong correction | U1 fact; U2 correction targets U1; decision revokes U2 | U1 interpretation restored; U2 retained as revoked system correction |
| P0-5 replacement | U1; U2 correction; revoke U2; U3 replacement targets U1 | U3 only active correction successor |
| P0-5 publisher retraction | U1; U2 publisher retraction targets U1 | U1 retained; interpretation retracted; article label remains correction |
| P0-6 later split | seq10 target/correction same event; seq20 split assigns them to E2/E3 | as_of 10 valid; as_of 20 cross_split_conflict/manual review |

For all decision tables, run the same root/branch/cycle/revoke tests. For concurrent successor creation, prove one writer succeeds and the other deterministically conflicts.

## 13. Gate status and provenance

**Gate A: NOT PASSED.** This is a clean design proposal, not evidence of acceptance. C must independently review the entire rewritten file and confirm the six P0 findings. No DDL, schema code, migration, data loading, merge or production use is authorized.

The repository's `docs/EVENT_UPDATE_ENGINE_SPEC_V0.1.md` is the proposed copy of the original v0.1 source specification. Exact provenance must be verified against the original source artifact before claiming equivalence. The five classifier labels remain exactly `new_event, duplicate, substantive_update, correction, reaction`; classification, verification and policy action are separate.

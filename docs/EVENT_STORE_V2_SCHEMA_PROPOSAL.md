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

### 3.0 Database-wide ledger sequence

`LEDGER_CLOCK` is a singleton row (`clock_id=1`, `last_ledger_seq`). `LEDGER_ENTRY` is the immutable append-batch registry (`ledger_seq` PRIMARY KEY, `batch_id` UNIQUE, `entry_type`, `recorded_at`, `actor_id`, `payload_hash`). Because one logical batch may append multiple objects, `LEDGER_ENTRY_OBJECT` maps that sequence to every affected row: (`ledger_seq` FK, `object_type`, `object_id`, `entry_role`), primary key (`ledger_seq`, `object_type`, `object_id`, `entry_role`). Every fact and decision row stores `ledger_seq` as a foreign key only; no child table declares UNIQUE on that column. The sequence is allocated once per batch under `BEGIN IMMEDIATE`; all batch objects share it. No table-local counter is permitted. To enforce at most one decision for a given subject in a batch, define `DECISION_SUBJECT_SEQ` with columns (`ledger_seq` FK to LEDGER_ENTRY, `subject_type`, `subject_id`, `decision_id` UNIQUE/FK to the decision row), PRIMARY KEY (`ledger_seq`, `subject_type`, `subject_id`). Every decision insert MUST insert exactly one matching guard row in the same transaction; the primary key is the sole enforcement mechanism and rejects a second decision for the same subject and sequence. No alternative/application-only enforcement is permitted. Sequence allocation, guard rows and all dependent inserts commit or roll back together. `as_of_ledger_seq=N` includes only rows with `ledger_seq <= N`; later corrections, assignments, decisions and operations are invisible to that projection.

### 3.1 ARTICLE

Immutable publication metadata:
- `article_id` primary key; canonical_url; original_url; `ledger_seq` FK to LEDGER_ENTRY.
- title_original; title_normalized; source_id; source_name; source_family.
- language_tag (BCP-47); published_at; first_seen_at; ingested_at (timezone-aware UTC ISO-8601).
- content_hash; text_fingerprint; syndication_parent_article_id nullable self-FK.
- provenance; raw_metadata_json.

Do not make canonical_url globally unique: live blogs and evolving pages may publish multiple versions.

### 3.2 ARTICLE_IDENTITY

- identity_id; article_id; identity_type (`canonical_url_version, content_hash, text_fingerprint, publisher_item_id`); `ledger_seq` FK to LEDGER_ENTRY.
- identity_value; normalization_version; observed_at.
- Add uniqueness only where the identity semantics guarantee uniqueness. Content-based near-duplicates remain candidate relations for review, not silently rejected records. Syndication parent is a self-FK; prohibit cycles.

### 3.3 EVENT identity and EVENT projection

`EVENT_IDENTITY` stores the immutable creation snapshot and identity: `event_id` primary key; `canonical_title`; `topic`; `event_type`; `primary_actor_ids_json`; `location_ids_json`; `first_seen_at`; `initial_status` (always `candidate` for a newly created event); `created_at`; `ledger_seq` FK to LEDGER_ENTRY. These are real stored values, not inferred placeholders. The initial attribute values never change in this row. All foreign keys that refer to event identity target `EVENT_IDENTITY.event_id`.

The logical v0.1 §4.8 `EVENT` record is exposed as the `EVENT` read-only view: `event_id`; `canonical_title`; `topic`; `event_type`; `status` (`candidate, ongoing, paused, concluded, disputed`); `first_seen_at`; `last_updated_at`; `primary_actor_ids_json`; `location_ids_json`; `current_assessment_id`. The view starts with the stored EVENT_IDENTITY snapshot and applies EVENT_ATTRIBUTE_DECISION and other explicitly specified projections as of the requested ledger sequence. It is not directly writable.

### 3.4 EVENT_CANDIDATE_DECISION

Audits candidate retrieval, including rejected candidates:
- candidate_record_id; input_article_id; candidate_event_id; `ledger_seq` FK to LEDGER_ENTRY.
- retrieval_method; retrieval_version; matching_dimensions; score (not probability unless calibrated).
- rationale; created_at.

Preserve every candidate event ID considered so event matching is auditable. This is a retrieval log, not an accepted membership decision.

### 3.5 EVENT_ARTICLE_RELATION

Stable identity for one proposed article-to-event membership:
- relation_id; origin_event_id; article_id; created_at; `ledger_seq` FK to LEDGER_ENTRY.
- `RELATION_IDENTITY` is the common identity registry (`relation_id` PK, `relation_kind` = `origin` or `canonical`, `created_at`, `ledger_seq` FK to LEDGER_ENTRY). Both origin and canonical relation tables use this registry so a single eligibility root can FK to either relation kind.
- `EVENT_EVIDENCE_ELIGIBILITY` is a root fact table defined here: `eligibility_id` PK; `relation_id` UNIQUE/FK to RELATION_IDENTITY; `created_at`; `ledger_seq` FK to LEDGER_ENTRY. Exactly one eligibility subject exists per relation identity. Re-evaluation appends decisions against that eligibility_id; it never creates a second eligibility root for the same relation.
- Enforce `UNIQUE(origin_event_id, article_id)`. A multi-event article has a distinct relation row for each event.
- Decisions refer to relation_id; the event_id/article_id pair is not itself the decision-chain identity.

### 3.6 CLAIM

Immutable attributed proposition:
- claim_id; origin_event_id; origin_article_id; `ledger_seq` FK to LEDGER_ENTRY.
- subject_entity_id; predicate; structured object_value_json.
- valid_time; reported_time; attribution; language_tag; created_at; extraction_method_version.

origin_article_id records where the assertion came from; it is not the only permissible evidence source.

### 3.7 EVIDENCE

Immutable source excerpt/locator:
- evidence_id; article_id; evidence_type; `ledger_seq` FK to LEDGER_ENTRY.
- excerpt_or_locator; captured_at; language_tag.
- Optional underlying_statement_id / lineage reference.

Do not store mutable source-family or independence judgments here.

### 3.8 CLAIM_EVIDENCE_LINK

Stable association identity:
- link_id; claim_id; evidence_id; created_at; linker_version; `ledger_seq` FK to LEDGER_ENTRY.
- Stance and current validity are recorded in CLAIM_EVIDENCE_LINK_DECISION, not mutated on this row.

### 3.9 EVENT_UPDATE

- update_id; origin_event_id; update_type (`substantive_update, correction, reaction, retraction`); `ledger_seq` FK to LEDGER_ENTRY.
- effective_time (required for a committed update; precision-preserving source-local value: `YYYY-MM-DD` for `day`, `YYYY-MM-DDTHH` for `hour`, or an exact timezone-aware timestamp for `instant`); `time_precision` (`instant, hour, day`); `source_timezone` (IANA timezone identifier, required for `hour`/`day` and retained for `instant` when known); reported_time; recorded_at; fact_delta_json; normalized_fact_delta_hash (canonical JSON + documented normalization version); nullable `transition_family_key` and `transition_state_key` (both required together for a state-transition fact, both NULL for facts that are not state transitions); nullable `transition_instance_id` (required and unique within the ordinary logical-key collision family only when a human approves a distinct recurrence that otherwise collides; otherwise NULL); confidence_band; method_version. A date-only report is valid with `time_precision=day`; do not fabricate a clock time. `source_article_id` is provenance/evidence, never part of the update deduplication key.
- Transition-family contract: `transition_family_key` is a deterministic, versioned key derived from `origin_event_id` plus the canonical subject/entity and fact-path/attribute being changed, excluding the asserted state/value and source article; `transition_state_key` is the canonical normalized state/value asserted for that family. The exact canonicalization version is stored with `method_version` and the normalization version used for the key. Example: `(event E1, checkpoint X, access_status)` is one family; `closed` and `open` are distinct states in that family. Do not infer a family from title text or from `normalized_fact_delta_hash` alone. If the candidate is a state-transition fact but its subject or fact path cannot be mapped unambiguously, it MUST enter EVENT_UPDATE_REVIEW with `time_issue=insufficient_time_to_distinguish_transitions` or `other` plus an explicit `transition_mapping_unresolved` review reason; it MUST NOT be committed or auto-merged by ordinary exact-key deduplication until a human resolves the mapping or explicitly classifies it as not a state-transition fact with rationale. Only facts affirmatively classified as non-transition facts may have both keys NULL and use ordinary exact-key/near-match rules. The two NULLs therefore mean `not a transition`, never `transition but unmappable`.
- target_update_id nullable; required for correction/retraction and forbidden for reaction/substantive_update. It is included in the T06 logical key only for correction/retraction. `replaces_voided_update_id` is nullable provenance, permitted only when this new update replaces an irreversibly voided system-error record; it is not part of the logical key and must reference that voided update. A reaction may additionally carry nullable `related_update_id` as contextual provenance (not a correction target); if present, it is a live dependency for void validation.
- Reaction fields required by v0.1 §4.7: actor_id, actor_role_snapshot, stance, target_claim_id and/or target_event_id, statement_time, policy_or_operational_change (`yes, no, unknown`), exact evidence links, and optional `related_update_id` when the reaction explicitly relies on a particular update; this is contextual provenance, not `target_update_id`.
- origin_event_id is immutable provenance, not authoritative current membership.

### 3.9a EVENT_UPDATE_REVIEW — unresolved effective time queue

An update candidate MUST be placed in this queue when its time is missing, conflicting, has no resolvable source timezone where needed, or cannot be represented honestly as `instant`, `hour` or `day`; it MUST NOT create an EVENT_UPDATE or reserve a T06 deduplication key yet. `day` precision is sufficient when the source reports only a calendar date; lack of hour/minute is not itself a defect.
- `review_id` primary key; `origin_event_id`; proposed `update_type`; proposed `fact_delta_json`; proposed normalized hash; proposed `effective_time`; proposed `time_precision`; proposed `source_timezone`; `reported_time`; `source_article_id`; evidence references; `time_issue` (`missing, conflicting, precision_unrepresentable, timezone_uncertain, near_or_overlapping_candidate, insufficient_time_to_distinguish_transitions, other`); `created_at`; `ledger_seq`.
- `EVENT_UPDATE_REVIEW_DECISION` uses the common decision columns in §4, with subject key `review_id`; domain fields `outcome` (`approved_new, merged_into_existing, rejected, needs_more_evidence`), `resolved_effective_time`, `resolved_time_precision`, `resolved_source_timezone` (required for approved_new; retain supported precision), `existing_update_id` (required for merged_into_existing), and `transition_instance_id` (required only when approved_new creates a distinct recurrence that otherwise collides with an exact day/hour key). For a same-family return to a prior state after an intervening contradictory state, the human reviewer may choose `merged_into_existing` when the candidate is additional evidence for that same earlier occurrence, or `approved_new` with a unique `transition_instance_id` when evidence establishes a distinct recurrence. The transition conflict forces human review, not a predetermined outcome. `merged_into_existing` appends review evidence to the referenced valid update through UPDATE_EVIDENCE and creates no new EVENT_UPDATE.
- Only a human `ACTOR` may approve, merge, or reject; `decided_by_actor_id` must resolve to `actor_type=human`. AI may propose and populate the queue but cannot approve it.
- `approved_new` must cite evidence, resolve `effective_time` + `time_precision` (`instant, hour, day`) + source timezone, and pass a fresh atomic duplicate/near-match check; it creates one EVENT_UPDATE, UPDATE_EVIDENCE links and an initial UPDATE_DECISION with `publication_status=withheld`. If the final check finds an exact key and no intervening contradictory transition, the outcome MUST be `merged_into_existing`. If a same-family contradictory transition exists in the represented interval, the candidate MUST enter human review before exact-key deduplication; the reviewer may merge it into the earlier matching occurrence or approve a distinct recurrence with a unique `transition_instance_id`, based on evidence and recorded rationale. For different-key overlap/near matches, the reviewer likewise decides merge versus distinct occurrence. `merged_into_existing` requires a valid `existing_update_id`, verifies that evidence supports that same update, appends UPDATE_EVIDENCE and creates no EVENT_UPDATE. Rejection/needs_more_evidence creates no EVENT_UPDATE. A date-only resolution is valid as `day`; never upgrade precision without evidence. The ordinary publication gate remains separate.
- A review decision does not silently infer a time from `reported_time`, `published_at` or `recorded_at`; those timestamps remain distinct. `source_timezone` preserves the source's stated/known IANA zone; if it cannot be resolved and materially affects interpretation, route to review rather than assume UTC.

### 3.9b UPDATE_RECORD_STATUS_DECISION — independent record validity

Record validity is a separate append-only decision stream

Voiding is allowed only after the update

Decision fields: `decision_id`, `update_id` (unique root subject), `decision_action=assert`, `status=voided`, `previous_decision_id=NULL`, `revokes_decision_id=NULL`, `ledger_seq`, `decided_by_actor_id` (human only), `decided_at`, `rationale`, `method_version`. The common decision-chain contract applies to attribution/ledger fields, but this stream deliberately permits only this single irreversible root assertion.

Before accepting a void, the transaction MUST check all valid, non-voided EVENT_UPDATE rows that currently depend on this update: corrections/retractions whose effective `target_update_id` points to it, and reactions whose effective contextual relationship points to it under UPDATE_RELATIONSHIP_DECISION. If any such dependent exists, reject the void. A dependent must first be unpublished and independently voided, or (for a reaction that remains factually useful) detached/repointed by appending a human-reviewed UPDATE_RELATIONSHIP_DECISION; never mutate or delete the immutable EVENT_UPDATE row or its original `related_update_id`. Process a dependency chain from leaves toward the root; never cascade-void automatically. A voided update cannot be a target or effective contextual parent of a newly committed correction, retraction or reaction.

### 3.9c UPDATE_RELATIONSHIP_DECISION — reaction contextual dependency

This append-only decision stream changes only the effective contextual dependency of a reaction; it never edits EVENT_UPDATE or overwrites the original `related_update_id` provenance.
- One root subject per reaction `reaction_update_id`; common decision columns from §4; domain fields `action` (`retain, detach, repoint`), `related_update_id` (required for retain/repoint; NULL for detach), `rationale`, `evidence_ids`, and `method_version`. The root `assert/retain` is created atomically by the same human ACTOR who commits the reaction EVENT_UPDATE; it is not a background/system action. The reaction commit requires a human actor, and its root decision is recorded in the same ledger batch.
- Later `supersede/detach` or `supersede/repoint` decisions are human-only and must reference the immediately previous chain head. `revoke` is permitted only against the current effective relationship assertion and follows §4 revoke semantics; it does not erase history. `assert` is root-only; `supersede` creates a new effective relationship assertion; `revoke` withdraws the current assertion and computes the resulting projection from the remaining chain.
- Before accepting any supersede or revoke, calculate the post-operation effective relationship. Reject the operation if that projection would point to an update that is voided, invalid, missing, or would create a dependency cycle. In particular, revoking a detach/repoint decision MUST be rejected if restoring the prior relationship would reconnect the reaction to an already-voided update. A replacement repoint must be explicitly appended as a new human-reviewed supersede; never restore a voided target by rollback.
- `repoint` target must exist, be valid and non-voided, and must not create a dependency cycle. `detach`/`repoint` preserve the original `related_update_id` as historical provenance; the projection exposes both original and effective relationship. A detached reaction no longer blocks voiding its former contextual parent; a repointed reaction blocks voiding only its effective target. The reaction itself remains a valid update unless independently unpublished/voided.
- Void validation and all update projections MUST use the effective relationship at the requested `as_of_ledger_seq`, not the immutable raw `related_update_id` alone. A new reaction cannot initially relate to a voided update.


### 3.10 UPDATE_EVIDENCE

Stable association identity:
- update_evidence_id; update_id; evidence_id; created_at; `ledger_seq` FK to LEDGER_ENTRY.
- Stance and current validity are recorded in UPDATE_EVIDENCE_DECISION.

### 3.11 EVENT_OPERATION

Immutable operation header:
- operation_id; operation_type (`merge, split, undo`); rationale; actor_type; method_version; created_at; `ledger_seq` FK to LEDGER_ENTRY.
- reviewer_actor_id; reviewer_role; approved_at; approval_evidence_ids; operation_payload_hash.
- depends_on_operation_ids records operation dependencies.
- AI/model actors may propose but cannot approve or commit merge/split. Offline SQLite records an asserted reviewer identity; it cannot authenticate that identity or prove approval.

### 3.12 EVENT_OPERATION_MEMBER and EVENT_OPERATION_TARGET

These tables have distinct purposes; they are not interchangeable and must not duplicate the same result set.

EVENT_OPERATION_MEMBER lists source event identities only:
- operation_member_id; operation_id; event_id; `ledger_seq` FK to LEDGER_ENTRY.
- Enforce `UNIQUE(operation_id, event_id)`; no `member_role=result` is allowed.

EVENT_OPERATION_TARGET lists result event identities for both merge and split:
- operation_target_id; operation_id; target_event_id; target_role; `ledger_seq` FK to LEDGER_ENTRY.
- Enforce `UNIQUE(operation_id, target_event_id)`. A merge has exactly one result target; a split has at least two result targets. The target set is stored only here, never duplicated as `member_role=result`.

### 3.13 EVENT_OBJECT_ASSIGNMENT

Append-only assignment history:
- assignment_id; object_type; object_id; origin_event_id; assigned_event_id.
- operation_id nullable for initial assignment; `previous_assignment_id`; assigned_at; `ledger_seq` FK to LEDGER_ENTRY.
- For each `(object_type, object_id)`, exactly one root assignment has `previous_assignment_id IS NULL`; enforce a partial UNIQUE root index and `UNIQUE(previous_assignment_id)` for one child per predecessor. Validate same object identity, no self-reference, no cycles, monotonic ledger_seq and one current head in `BEGIN IMMEDIATE`.
- object_type includes `event_article_relation, claim, evidence_eligibility, event_update, assessment`.
- Each object has at most one current assigned event or an explicit unresolved state. Never infer split membership from JSON arrays or timestamps.

### 3.14 ENTITY and ENTITY_ALIAS

ENTITY stores stable identity and v0.1 §4.8 logical fields:
- `entity_id` primary key; `entity_type`; `canonical_name`; `valid_from`; `valid_to`; `created_at`; `ledger_seq` FK to LEDGER_ENTRY.
- Aliases are normalized into ENTITY_ALIAS rows with language/script and source evidence; do not keep a mutable aliases array on ENTITY.

ENTITY_ALIAS stores alias facts and provenance:
- alias_id; entity_id; alias_original; alias_normalized; language_tag; script; `ledger_seq` FK to LEDGER_ENTRY.
- source_article_id and/or source_evidence_id; valid_from; valid_to; recorded_at; created_at.
- Alias changes, corrections and retirement are decisions under the common decision contract. Preserve the original alias.
- Normalize search keys using Unicode NFC and a documented function. Remove/map invisible formatting characters only in normalized keys, never destroy originals.
- Store BCP-47 language tags and explicit script where known (Khmr, Thai, Latn, Hans, Hant). Do not silently treat km and khm as interchangeable.

### 3.15 ACTOR

- actor_id; actor_type (`human, model, system`); display_label; role; optional opaque identity_reference; `ledger_seq` FK to LEDGER_ENTRY.
- Audit attribution only. Offline SQLite cannot authenticate a person or provide non-repudiation. Never store credentials.

### 3.16 ASSESSMENT and ASSESSMENT_INPUT

ASSESSMENT is append-only: assessment_id; origin_event_id; known_facts_summary; uncertainties; conflicts; confidence_band; assessed_at; method_version; `ledger_seq` FK to LEDGER_ENTRY.

ASSESSMENT_INPUT records exact claim IDs, update IDs and evidence IDs used; each input row carries `ledger_seq` FK to LEDGER_ENTRY. An assessment spanning objects later split across events becomes `invalidated_by_split`; do not copy it to either child. Create new assessments from explicitly selected inputs.

## 4. One decision-ledger contract for every mutable judgment

Every decision table below MUST contain the following common columns. No decision table may substitute a different chain field or omit the revoke target.

- `decision_id` primary key.
- `subject_type`, `subject_id`: stable logical subject identity.
- `decision_action`: `assert, supersede, revoke`.
- `previous_decision_id`: nullable only for the sole root; otherwise points to the immediately previous chain head.
- `revokes_decision_id`: nullable except for revoke; identifies the exact active assertion withdrawn.
- `ledger_seq`: strictly increasing database-wide integer allocated inside the write transaction.
- `decided_by_actor_id`; `decided_at`; `rationale`; `method_version`.

A first assertion is the sole root for a subject. For EVENT_ATTRIBUTE_DECISION the chain subject is the composite (`event_id`, `attribute_name`), serialized canonically as subject_id=`event_id:attribute_name` with escaping defined by the schema; all other tables use their declared stable subject key. Each later row points to the immediately previous head. A revoke is itself the new head: its previous_decision_id points to the former head, while revokes_decision_id points to the assertion being withdrawn. The projection walks the chain and returns the nearest earlier non-revoked value. A further revoke may withdraw that restored value; it must point to the current revoke row as previous_decision_id. The history remains linear.

For every subject:
- Enforce one root and at most one child per previous_decision_id with UNIQUE/partial UNIQUE constraints.
- Enforce same subject, no self-reference, no cycles, monotonic ledger_seq and valid revoke targets inside BEGIN IMMEDIATE.
- Revoke targets must be the currently effective assertion in that subject's current projected state, not an assertion already superseded, already revoked or merely historical; a decision cannot be revoked twice. Validate under `BEGIN IMMEDIATE`.
- Projection returns current value/status, chain_head_id, revoked_decision_ids and integrity_status.
- Multiple roots, branches, cycles, cross-subject links, invalid revoke targets or non-monotonic sequence are integrity errors and fail closed.

### 4.1 Decision tables and their subject keys

All tables below include every common column in §4 exactly once, plus the stated domain fields.

| Decision table | Stable subject key | Domain fields |
|---|---|---|
| EVENT_ATTRIBUTE_DECISION | (`event_id`, `attribute_name`) | `attribute_name` (`canonical_title, topic, event_type, primary_actor_ids_json, location_ids_json, status`); `attribute_value_json`; optional `source_operation_id`. Exactly one chain per `event_id + attribute_name`. The initial projection value comes from EVENT_IDENTITY. An active assert/supersede decision overrides that value. If every decision in the chain is revoked and no effective assertion remains, the projection falls back to the corresponding immutable EVENT_IDENTITY creation-snapshot value (including `initial_status` for status); it must not become NULL or invent a new value. No status transition is inferred from an update, assessment, merge or split. Title/topic/type/actor/location/status changes require an explicit decision; the original identity snapshot remains unchanged. Revoke may target only the currently effective attribute assertion for this composite subject, never a superseded or historical value. |
| EVENT_ARTICLE_DECISION | relation_id | classification (`new_event, duplicate, substantive_update, correction, reaction`); match_confidence (`high, medium, low, uncertain`); review_status (`unreviewed, needs_review, reviewed, rejected`); membership_status (`candidate, accepted, rejected, unresolved`) |
| EVENT_EVIDENCE_ELIGIBILITY_DECISION | eligibility_id | The root `EVENT_EVIDENCE_ELIGIBILITY` fact table in §3.5 provides one `eligibility_id` per unique `relation_id`; `status` (`eligible, ineligible`); `exception_reason` |
| EVIDENCE_INDEPENDENCE_DECISION | evidence_id | source_family_asserted; independence_group; lineage_parent_evidence_id; relationship (`independent, same_origin, syndicated, translated, unclear`) |
| CLAIM_EVIDENCE_LINK_DECISION | link_id | stance (`supports, contradicts, contextualizes, mentions`); link_status (`active, inactive`); error_type (`extraction_error, source_retraction, none`) |
| CLAIM_VERIFICATION_DECISION | claim_id + verification_scope | status (`unverified, partially_verified, verified, disputed, retracted`); verification_scope (`attribution, underlying_truth, existence_only`); qualifying_evidence_ids |
| EVENT_UPDATE_VERIFICATION_DECISION | update_id + verification_scope | status (`unverified, partially_verified, verified, disputed, retracted`); verification_scope; qualifying_evidence_ids |
| UPDATE_DECISION | update_id | Publication only: `publication_status` (`published, withheld`) and optional `interpretation_status`. Uses common decision-chain fields; `decision_action` controls publication assertions only. It MUST NOT contain, carry, inherit, set or restore `record_status`. A revoke withdraws the currently effective publication assertion and restores the prior publication projection; before accepting any revoke/supersede, the transaction MUST compute the resulting publication projection and reject the operation if the record is voided and the result would be `published`. A publication assertion/supersede to `published` is rejected if record_status is `voided`. |
| EVENT_UPDATE_REVIEW_DECISION | review_id | `outcome` (`approved_new, merged_into_existing, rejected, needs_more_evidence`); `resolved_effective_time`, `resolved_time_precision`, `resolved_source_timezone` (required for approved_new); `existing_update_id` (required for merged_into_existing); `transition_instance_id` (required for an approved_new same-key recurrence); human approver and evidence mandatory. `approved_new`, `merged_into_existing` and `rejected` are terminal outcomes: no supersede or revoke is permitted after their effects are committed. `needs_more_evidence` is non-terminal and may be superseded only by a new human decision after new evidence is appended; it cannot be revoked to silently erase the review history.
| UPDATE_RECORD_STATUS_DECISION | update_id | Separate one-root stream; default projection `valid`; only permitted assertion is irreversible `status=voided` for a human-reviewed system recording error. No un-void/revoke/supersede; publication decisions cannot mutate this stream. Voiding requires publication not currently published and no valid, non-voided dependent correction/retraction/reaction. |
| UPDATE_RELATIONSHIP_DECISION | reaction_update_id | `action` (`retain, detach, repoint`); `related_update_id`; `rationale`; `evidence_ids`. Root `assert/retain` is created in the same human-committed reaction batch; successors use `supersede` for detach/repoint; `revoke` withdraws only the current effective relationship assertion. Before supersede/revoke, compute post-operation projection and reject if it reconnects to a voided/invalid/missing target or creates a cycle. |
| UPDATE_EVIDENCE_DECISION | update_evidence_id | stance; link_status; error_type |
| ENTITY_ALIAS_DECISION | alias_id | alias_status (`active, retired, corrected`); valid_from; valid_to; provenance |
| EVENT_ALIAS_DECISION | source_event_id | Domain fields: `operation_id` (required audit field, not part of the subject key); `decision_type` (`merge_redirect, split_fanout`); target set in EVENT_OPERATION_TARGET. Undo appends `decision_action=revoke` against the active redirect decision in the same source_event_id chain; the undo operation_id is recorded on the revoke row. This ensures a source event cannot have two active redirects. |

No table may introduce a second chain field. In particular, do not create table-specific predecessor names. The common previous_decision_id is the only chain pointer; revokes_decision_id is the only decision-revocation target.

### 4.2 Revoke semantics and examples

| Input sequence | Expected projection |
|---|---|
| D1 assert(value A); D2 supersede(previous D1, value B); D3 revoke(previous D2, revokes D2) | Head D3; B inactive; A restored current |
| D1 assert(A); D2 supersede(D1, B); D3 revoke(previous D2, revokes D2); D4 revoke(previous D3, revokes D1) | Head D4; no effective decision remains; projection falls back to the immutable EVENT_IDENTITY snapshot value |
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
- The target must exist before the correction: `target_update.ledger_seq < correction.ledger_seq`. `recorded_at`, `reported_time` and `effective_time` are factual/audit metadata, not ordering keys.
- A target may have only one active correction/retraction successor. Enforce by BEGIN IMMEDIATE transaction-time validation against the current UPDATE_DECISION projection; a partial UNIQUE index alone is insufficient because a revoke is recorded in a separate decision row.
- Revoking a mistaken system correction withdraws publication only; it does NOT free the correction-successor slot and does NOT make the correction record invalid. To replace a correction recorded in error: first revoke its publication, then append a separate human-reviewed UPDATE_RECORD_STATUS_DECISION marking that correction `voided` (system recording error only). The void is irreversible and is rejected unless publication is no longer currently published. Only after the void may a replacement correction target the same original update, and only if no other valid active correction/retraction successor exists. A publisher retraction or ordinary editorial disagreement is not grounds for voiding.
- A replacement correction may target the same original update only after the prior correction is unpublished and irreversibly voided under §3.9b, and no other valid active correction/retraction successor remains. The replacement receives a new update_id and publication chain; it never reactivates or inherits the voided record.
- Publisher retraction is represented once, as an `EVENT_UPDATE(update_type=retraction)` fact with its `target_update_id`; its publication/effect is decided through the same UPDATE_DECISION chain. Article-level classification remains `correction`; retraction is not a sixth classifier label.
- A correction may itself be corrected/retracted; preserve the full chain and fail closed on cycles or ambiguous active successors.
- Reactions record actor/role, stance, target claim/event, statement time, policy/operational change and exact evidence. A reaction cannot replace or supersede a substantive update.

Whether a correction remains in the same event is evaluated against object/event assignments at the requested as-of ledger sequence. A later split may turn a previously valid correction into cross_split_conflict; a later merge may resolve it. Require human review; never auto-reattach.

## 7. Event identity, assignments, merge, split and undo

### 7.1 Assignment is authoritative

CLAIM, EVENT_UPDATE, ASSESSMENT, EVENT_ARTICLE_RELATION and eligibility subjects store immutable origin references. Every current-event query MUST resolve through EVENT_OBJECT_ASSIGNMENT. No query may treat origin_event_id as current membership without this projection.

The assignment object_type includes event_article_relation, claim, evidence_eligibility, event_update and assessment. An eligibility record is assigned with its relation/article provenance as an explicit object; eligibility does not float outside the assignment model.

### 7.2 Merge collision: same article attached to both source events

After E1 and E2 merge into E3, relation rows (E1,A1) and (E2,A1) may map to the same logical (E3,A1) pair. Do not choose either eligibility chain automatically.

Define `CANONICAL_EVENT_ARTICLE_RELATION` as a versioned subtype of RELATION_IDENTITY: `relation_id` PK/FK; `canonical_event_id` FK; `article_id` FK; `canonical_version` (positive integer per canonical_event_id/article_id); `origin_set_hash`; `created_by_operation_id` FK; `created_at`; `ledger_seq` FK to LEDGER_ENTRY. Enforce `UNIQUE(canonical_event_id, article_id, canonical_version)` and `UNIQUE(canonical_event_id, article_id, origin_set_hash, created_by_operation_id)`, not a lifetime UNIQUE on `(canonical_event_id, article_id)`. Define `CANONICAL_RELATION_ORIGIN` as a mapping table: `canonical_relation_id` FK to the canonical relation's `relation_id`; `origin_relation_id` FK to RELATION_IDENTITY; `introduced_by_operation_id` FK; `ledger_seq` FK to LEDGER_ENTRY; PK (`canonical_relation_id`, `origin_relation_id`). The exact origin set is immutable for a canonical version. Every canonical version has a separate relation/eligibility decision chain; never merge or copy decisions from a previous version.

The canonical relation is a versioned snapshot of an exact origin set. **Never add a new origin to an existing canonical version.** If the merge input changes (for example, a later E4/A1 relation joins an already merged E3/A1), create a new canonical_version and a new relation_id with the complete new origin set. Its EVENT_ARTICLE_DECISION and EVENT_EVIDENCE_ELIGIBILITY_DECISION start unresolved/ineligible, regardless of accepted/eligible decisions on the earlier version. The previous version and its decisions remain historical and are not inherited. The current canonical projection selects only the version created by the latest non-undone merge operation for that event/article pair; an older accepted version cannot authorize a newly added origin.

The merged pair remains unresolved/ineligible until a human-reviewed canonical relation decision explicitly records which origin memberships/provenance are retained, rejected or combined. The canonical relation is created by the merge operation and points to both origin relation IDs. Its current-event assignment is derived from EVENT_OBJECT_ASSIGNMENT. The `EVENT_EVIDENCE_ELIGIBILITY` root uses that same canonical relation_id, so the unique eligibility root and its decision history remain addressable through the common relation identity registry. On undo of that merge, append an undo operation and mark that canonical version `inactive_due_to_undo` at the undo ledger sequence. This lifecycle state is an overriding operation projection, not a decision value that can be reversed by revoking an eligibility decision. Even if decision-chain replay would restore an older eligible assertion, `inactive_due_to_undo` always wins and the version remains unusable. Preserve canonical rows and origin mappings; restore each origin relation's pre-merge assignment/projection. If a later operation depends on the canonical relation, undo must first reconcile that dependency in reverse order. Never delete the canonical relation or rewrite its origin mapping.

Eligibility for each canonical version has its own `eligibility_id` root fact and decision chain. For merge -> undo -> merge again, create a new canonical_version and relation_id; never reuse the inactive version. The new version starts unresolved/ineligible and requires fresh human review. Historical versions remain queryable as-of earlier ledger sequences.

### 7.3 Merge/split operations

A merge redirects one or more source event IDs to exactly one surviving result event. A split maps one historical event ID to an explicit set of resulting event IDs stored in EVENT_OPERATION_TARGET child rows. A split must have at least two result targets.

Event attribute lifecycle rules:
- A merge into an existing surviving event does not overwrite that event's identity snapshot or attribute decisions. Conflicting title/topic/type/actor/location values from source events are retained as provenance and require explicit EVENT_ATTRIBUTE_DECISION review on the survivor; no source value is silently copied over an existing survivor.
- If a merge operation creates a genuinely new result event identity, its EVENT_IDENTITY creation snapshot is populated from the operation's explicitly reviewed result attributes; initial_status is `candidate`. No decision history is copied from source events.
- A2 only: each split child is a new EVENT_IDENTITY. Its immutable creation snapshot is populated from the split operation's explicitly reviewed child attributes. If the reviewer does not explicitly provide a child attribute, copy the parent's as-of-split value as a starting snapshot and record that inheritance in the operation payload; it is not a live link. Child initial_status is `candidate`; status/attribute decisions are not copied from the parent. The historical parent remains intact and its status is not implicitly changed by the split. The split operation payload and this child-snapshot procedure are deferred in full to A2; A1 must reject split before any write.

For every merge/split:
- EVENT_OPERATION_MEMBER enumerates source event identities only; EVENT_OPERATION_TARGET stores the result event identities for both merge and split, so the result set is never duplicated.
- EVENT_OBJECT_ASSIGNMENT enumerates every affected object and its assigned result, or unresolved.
- The operation records reviewer actor, role, approval time, rationale, evidence IDs and payload hash.
- AI/model actors may propose but cannot approve or commit.
- Event-level resolution returns an ordered set of targets: single, split, unresolved or cycle_error. Object-level resolution returns exactly one event or explicit unassigned/ambiguous.

### 7.4 Undo and later operations

Undo is a new audited operation with inverse assignments; it never deletes history. An undo is allowed only when no later non-undone operation depends on its resulting event IDs or assignments. Otherwise dependent operations must first be undone/reconciled in reverse dependency order with human approval.

Objects created after a merge must be enumerated at the undo transaction snapshot and explicitly assigned to a restored event or marked unresolved. Creation time alone never determines destination. If the undo omits any post-merge object, reject it as incomplete.

`last_updated_at` in the EVENT view is derived from one timestamp field only: the greatest `decided_at` among effective EVENT_ATTRIBUTE_DECISION assertions and currently published UPDATE_DECISION assertions for EVENT_UPDATE rows assigned to the event at that as-of ledger sequence. For an update, `decided_at` is its publication time; do not use `effective_time`, `reported_time`, `recorded_at` or `published_at` as substitutes. If no qualifying decision exists, use EVENT_IDENTITY.created_at as the baseline. Merge/split operation timestamps alone do not update it. `first_seen_at` remains the immutable creation snapshot. `current_assessment_id` is the non-invalidated ASSESSMENT assigned to the event with greatest `ledger_seq` at that as-of sequence; do not order by `assessed_at`. If none exists, NULL. A later split can invalidate an assessment under §7.4; the view selects the remaining valid assessment with greatest ledger_seq or NULL.

A split that places correction and target into different events produces cross_split_conflict at that as-of ledger sequence. An assessment whose inputs are divided by a split becomes invalidated_by_split; do not copy it to either child.

## 8. SQLite integrity and transaction contract

- Every fact row and decision row must reference one database-wide LEDGER_ENTRY row; allocation is centralized through LEDGER_CLOCK under `BEGIN IMMEDIATE` as defined in §3.0.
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

## 10. Separate acceptance gates: A1 MVP and A2 operations

A1 and A2 are independent gates. **A1 passing MUST NOT be reported as A2 passing.** The proposal may describe the complete target model, but the first implementation/acceptance slice is restricted to A1.

### 10.1 A1 — MVP scope and acceptance

A1 contains only C1, C2, H1, H3, H4, H5, the explicitly limited MVP subset of H6, H7, T05 and T06.

A1's minimum physical table/dependency set is:
- Article/provenance: `ARTICLE`, `ARTICLE_IDENTITY`.
- Event identity and candidate audit: `EVENT_IDENTITY`, read-only `EVENT` projection, `EVENT_CANDIDATE_DECISION`.
- Origin membership only: `RELATION_IDENTITY` (origin relations only), `EVENT_ARTICLE_RELATION`, `EVENT_ARTICLE_DECISION`.
- Claim/evidence chain: `CLAIM`, `EVIDENCE`, `CLAIM_EVIDENCE_LINK`, `CLAIM_EVIDENCE_LINK_DECISION`, `CLAIM_VERIFICATION_DECISION`, `EVENT_EVIDENCE_ELIGIBILITY`, `EVENT_EVIDENCE_ELIGIBILITY_DECISION`, `EVIDENCE_INDEPENDENCE_DECISION`.
- Updates: `EVENT_UPDATE`, `EVENT_UPDATE_REVIEW`, `EVENT_UPDATE_REVIEW_DECISION`, `UPDATE_EVIDENCE`, `UPDATE_EVIDENCE_DECISION`, `EVENT_UPDATE_VERIFICATION_DECISION`, `UPDATE_DECISION`, `UPDATE_RECORD_STATUS_DECISION`, `UPDATE_RELATIONSHIP_DECISION`.
- Entity minimum: `ENTITY`, `ENTITY_ALIAS`, `ENTITY_ALIAS_DECISION` with original alias text, normalized key, language/script and provenance.
- Assessment: `ASSESSMENT`, `ASSESSMENT_INPUT`; `current_assessment_id` is derived, never overwritten in an immutable fact row.
- Audit/decision/assignment dependencies: `ACTOR`, `LEDGER_CLOCK`, `LEDGER_ENTRY`, `LEDGER_ENTRY_OBJECT`, `DECISION_SUBJECT_SEQ`, and `EVENT_OBJECT_ASSIGNMENT`. In A1, assignments are initial/root assignments only; reassignment is disabled. Every relevant object retains immutable `origin_event_id` and every fact/decision/assignment uses the database-wide `ledger_seq`.

A1 MUST preserve append-only history, evidence eligibility and revocation, decision-chain integrity, claim/update verification, duplicate protection, assessment reconstruction and atomic local writes. It MUST NOT create or execute merge, split, undo, redirect or canonical-relation operations.

**H2 is deferred.** Any A1 API or transaction request to create `merge`, `split` or `undo` MUST fail closed before allocating a ledger sequence or writing an operation, target, alias decision or reassignment. No note-only/partial operation is permitted. The same prohibition applies to redirect and canonical relation creation.

H6 MVP is deliberately limited to preserving original alias text and provenance, storing a normalized Unicode NFC lookup key, BCP-47 language tag and script where known, and retaining append-only alias history with human review. The following remain deferred beyond A1 (and are not implicitly approved as A2 scope): machine translation and pivot-language translation for matching; stable cross-language entity-cluster IDs; normalized/canonical cross-language CLAIM representations; automated transliteration/equivalence resolution; and entity merge/consolidation. Reasons: translation/pivot can introduce semantic drift and lose attribution/negation; cluster IDs and normalized claims require a reviewed multilingual ontology and stable equivalence rules; entity merging has a high false-merge cost and requires explicit audited human approval. A1 must preserve original-language text and claims, provenance, aliases, language/script metadata and uncertainty; it must not infer cross-language identity or rewrite claims.

### 10.2 A2 — deferred operation scope and acceptance

A2 is a separate later gate for merge, split, undo, redirect and canonical relation lifecycle. It includes T11–T14, explicit source/target enumeration, operation payloads (including split payload), object reassignment, dependency ordering, post-merge object handling, canonical relation versioning/eligibility and undo history. T11/T13 must reject self-merge and cycles transactionally. T14 must reject or explicitly redirect post-merge updates with provenance; it must never silently attach them to an obsolete source event. A2 also requires human approval/audit metadata and complete atomic rollback for each multi-row operation.

A2 is NOT included in A1 acceptance, and no A1 API may emulate A2 by writing partial operation records.

### 10.3 T05, T06 and P1 round 7

- **T05 — partial verification:** `partially_verified` is valid only when at least one qualifying evidence item is linked to the claim/update for the declared verification scope. Missing, ineligible, revoked or non-qualifying evidence must fail closed; the status cannot be inferred from a confidence score alone.
- **T06 — update identity and idempotency:** base logical key is `(event_id, update_type, effective_time_at_stored_precision, time_precision, normalized_fact_delta_hash)`; for `correction` and `retraction`, extend with `target_update_id`. For a human-approved distinct recurrence that collides with an earlier occurrence's base key, the effective identity key is `(base logical key, transition_instance_id)`; `transition_instance_id` is non-NULL, stable, unique within that base-key collision family, and assigned in the review decision and copied to the new EVENT_UPDATE. It is NULL for ordinary updates and for evidence merged into an existing occurrence. `source_article_id` is never part of either key. A fact-transition family is identified only by the explicit `transition_family_key`/`transition_state_key` contract in §3.9. In one serialized transaction, detect same-interval transition conflicts before ordinary exact-key evidence deduplication. If a same-family transition changes state (e.g. closed → open) and a later candidate returns to an earlier state (open → closed) within the represented `day`/`hour` interval, it MUST enter EVENT_UPDATE_REVIEW even when its base key matches the first close. Human review may merge it into that earlier occurrence or approve a distinct recurrence with a unique `transition_instance_id`; the conflict does not force either outcome. After a recurrence is approved, later candidate evidence with the same effective identity key (including that `transition_instance_id`) attaches to that recurrence. If evidence cannot distinguish whether it belongs to the first occurrence or a recurrence, it MUST enter review and MUST NOT be auto-attached to either occurrence. Ordinary exact-key duplicates with no intervening contradictory transition append UPDATE_EVIDENCE to the sole matching occurrence. A different-key candidate in the same family with overlapping represented half-open intervals or non-overlapping gap ≤15 minutes enters EVENT_UPDATE_REVIEW; otherwise create a new update. Compare intervals on UTC timeline using source-local precision/IANA timezone. `day` is the full local calendar-day interval, `hour` the full local hour interval, and `instant` an exact timezone-aware point. Day/day same-date duplicates add evidence only if no intervening contradictory transition exists; consecutive dates (gap 0) review; day/hour overlap reviews; two exact instants 5 minutes apart review. The atomic transaction rechecks family/state transitions, effective identity key, intervals, record validity, effective dependencies, inserts and evidence links.
- **T06 — precision and unresolved effective time:** `instant`, `hour` and `day` are valid stored precisions; `day` is not inherently uncertain. Missing, conflicting, timezone-ambiguous or unrepresentable time creates EVENT_UPDATE_REVIEW and no EVENT_UPDATE/key reservation. A human reviewer records outcome and rationale. Outcomes are `approved_new`, `merged_into_existing`, `rejected` or `needs_more_evidence`; approved_new stores resolved time/precision/timezone and creates an update with publication withheld; merged_into_existing stores existing_update_id and appends evidence without a new update. Exact-key collision normally merges evidence; a same-interval contradictory state transition first requires human review, after which evidence may be merged into the earlier matching occurrence or approved as a distinct recurrence with a unique `transition_instance_id`. Final transaction rechecks all candidates. Never substitute reported_time, published_at or recorded_at for effective_time.
- **T06 — publication revoke versus record voiding:** publication and record validity are separate streams. Withheld → published → publication revoke leaves valid and duplicate-blocking. Before any publication revoke/supersede, calculate the post-operation projection; reject it if a voided record would become `published` (including revoking a later withheld assertion that would restore an earlier published assertion). A void is allowed only after publication is no longer current and no valid non-voided correction/retraction or reaction with an effective contextual dependency depends on the record. Reaction dependencies are evaluated through UPDATE_RELATIONSHIP_DECISION at the requested as-of sequence; detach/repoint appends a human-reviewed decision and never mutates EVENT_UPDATE or erases original provenance. Voiding is irreversible; publication decisions cannot un-void or revalidate. A voided row is immutable, cannot be published, and does not block a replacement. Ordinary editorial disagreement and publisher retraction do not qualify for voiding.
- **P1 round 7:** §4.1 must be a valid three-column table with subject key (`event_id`, `attribute_name`). Revoke only the currently effective assertion. If the whole chain is revoked, fall back to the corresponding EVENT_IDENTITY snapshot value. `current_assessment_id` is the non-invalidated assessment with greatest `ledger_seq` at the requested as-of sequence (no `assessed_at` tie-break). `last_updated_at` uses only `decided_at`: accepted attribute decisions and currently published update decisions contribute; for an update it is the publication decision's `decided_at`, not effective/reported/recorded time. Split operation payload remains A2-only.

### 10.4 Validation and Golden evaluation
Validation:
- IDs and required strings non-empty after whitespace normalization.
- Exact instants parse as timezone-aware ISO-8601 and normalize to UTC; `hour` and `day` retain their source-local precision and IANA `source_timezone`. Reject impossible dates and unresolved timezone ambiguity; do not require a clock time for day precision.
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

## 11. Required regression tests by gate

**A1 — MVP (required before A1 can pass)**
- C1: A1 claim linked to independent A2 evidence; contradictory evidence; source-family/independence changes; eligibility revoke/reinstate.
- C2: new review decision; repeated revoke; rebuild current state.
- H1: REPLACE attempt, duplicate-key insert, recursive triggers, schema metadata mutation; document external-connection limits.
- H3: correction target required; reaction cannot replace; correction revoke/replacement; publisher retraction; ledger ordering.
- H4: verified update without qualifying evidence rejected; syndicated copy not independent corroboration.
- H5: duplicate identity, changed live-blog version, syndication parent FK and cycle prevention.
- H6-MVP: preserve original alias/text, original-language claims and provenance; NFC lookup key; BCP-47/script; append-only alias history and human review. Translation/pivot matching, cross-language cluster IDs, normalized cross-language claims, automated transliteration and entity merge are deferred for semantic-drift/false-merge and ontology-governance reasons.
- H7: rollback at each failure point, connection usable after exception, second writer proceeds after bounded wait.
- T05: partially_verified requires qualifying, currently eligible evidence for the declared verification scope.
- T06: record validity is separate and irreversible; publication revoke/supersede is rejected if its resulting projection would make a voided row published; explicit transition-family/state keys detect close → open → close before exact-key dedup; the final close enters human review and may merge into the first close or be approved as a distinct recurrence with a unique transition_instance_id; review approved_new/merged_into_existing/rejected outcomes are terminal; needs_more_evidence may only be superseded after new evidence; void is rejected while effective non-voided correction/retraction/reaction dependencies exist; reaction detach/repoint uses append-only UPDATE_RELATIONSHIP_DECISION without mutating EVENT_UPDATE; test dependency-leaf-first voiding without cascade.
- P1-R7: valid §4.1 table and composite subject; full-chain revoke falls back to EVENT_IDENTITY; current_assessment_id ordered by ledger_seq only; last_updated_at uses one `decided_at` timestamp and published updates count at publication time.

**A2 — deferred (not part of A1 pass)**
- H2: merge/split/undo transaction and API behavior; all A1 calls for these operations must reject before writes.
- T11: reject self-merge.
- T12: merge/split source and target enumeration, canonical relation and complete split operation payload.
- T13: reject operation cycles transactionally.
- T14: post-merge update is rejected or explicitly redirected with provenance; no silent attachment to an obsolete source event.

**Other later validation (outside these two acceptance slices unless separately scheduled)**
- M1: unsupported version rejected before DDL; malformed schema not silently stamped; migration ledger.
- M2: empty IDs, invalid dates, timezone-less timestamps and Buddhist-calendar text.
- M3: reconstruct assessment inputs and event state at a fixed as-of ledger sequence.
- M4: classification/action labels separated; Golden tests validate semantics and replay outputs.
- L1-L3: deterministic ordering and query-plan/index coverage.

## 12. Required projection contract and example sequences

Every projection accepts explicit `as_of_ledger_seq`; all fact rows, operations, assignments and decisions carry the database-wide `ledger_seq` allocated through LEDGER_CLOCK/LEDGER_ENTRY in §3.0. This includes RELATION_IDENTITY, EVENT_EVIDENCE_ELIGIBILITY, CANONICAL_RELATION_ORIGIN, EVENT_OPERATION_MEMBER and EVENT_OPERATION_TARGET. The projection first filters every participating table to `ledger_seq <= N`, then resolves its append-only chains; no later fact or decision may leak into an earlier snapshot. `ledger_seq` is the sole ordering key for decision history. recorded_at, reported_time, effective_time and decided_at are descriptive time fields only. Never mix an as-of timestamp with an as-of sequence.

| Projection | Inputs | Required output |
|---|---|---|
| Event-article decision | All decisions for canonical relation | One current decision or none; status/reason; chain integrity |
| Evidence eligibility | Membership + eligibility decisions + assignment | Eligible/ineligible with reason and as-of sequence |
| Evidence independence | All independence decisions | Current lineage/group/relationship and historical as-of value |
| Claim verification | Claim + decisions + eligible evidence links | Status per verification_scope and qualifying evidence IDs |
| Update state | Updates + target chain + UPDATE_DECISION + UPDATE_RELATIONSHIP_DECISION + evidence | Active interpretation, correction/retraction chain, effective reaction context, verification |
| Event identity | Operations + members + targets + alias decisions | Single/split/unresolved target set; no guessed split |
| Object assignment | Origin + assignment history | Exactly one current event or unresolved/ambiguous |
| Assessment validity | Inputs + assignments + later operations | Valid / invalidated_by_split / needs_reassessment |

Required P0 examples:

| Finding | Append-only input sequence | Expected state |
|---|---|---|
| P0-1 repeated revoke | D1 assert A; D2 supersede D1 with B; D3 revoke D2; D4 revoke D1 | D4 is head; no current decision value |
| P0-2 founding item | A1 new_event, reviewed, membership accepted; create E1 | A1 eligible as provenance for E1, not independent corroboration |
| P0-2 uncertain | A2 match_confidence uncertain, membership candidate | Ineligible until reviewed/accepted |
| P0-3 same article merge | E1/A1 eligible; E2/A1 ineligible; merge E1,E2→E3 | Create canonical relation CR3 and map CR3→{R1,R2}; unresolved/ineligible until human-reviewed canonical decision |
| P0-3 undo merge with canonical relation | Merge E1,E2→E3 creates CR3(v1) from R1,R2; create post-merge object O3; undo after dependencies reconciled | CR3(v1) remains immutable and projects inactive_due_to_undo at undo seq; this lifecycle state overrides any eligibility value restored by decision-chain revoke; R1 and R2 regain prior assignments |
| P0-3a later origin joins existing canonical pair | E1/A1 + E2/A1 merge to E3 and CR3(v1) is reviewed accepted/eligible; later E4/A1 merges into E3 | Create CR3(v2) with complete origin set {R1,R2,R4}; v2 starts unresolved/ineligible and requires fresh human review; v1 decision chain is not inherited |
| P0-3b merge, undo, re-merge | Merge E1,E2→E3 creates CR3(v1); undo at seq20; later merge operation joins the same event/article origin set again | Create CR3(v2) with a new relation_id and fresh eligibility root; v1 remains inactive_due_to_undo and cannot be reused; v2 starts unresolved/ineligible |
| P1 undo merge then add R4 | CR3(v1) from {R1,R2} is accepted/eligible; merge is undone; a later new merge combines restored origins with R4 | CR3(v1) stays inactive_due_to_undo permanently with its old decisions historical only; create CR3(v2) from the complete new set {R1,R2,R4}, unresolved/ineligible. Undoing the undo operation also requires a new merge/version; v1 is never reactivated. |
| P0-3 split | E3→E4,E5; O1→E4, O2→E5 | Each object assigned once; eligibility follows relation assignment; no copying to both |
| P0-3 undo redirect | E1→E3 redirect asserted at seq10; undo operation at seq20 | EVENT_ALIAS_DECISION chain subject remains E1; append revoke with previous_decision_id=head(seq10), revokes_decision_id=redirect assertion; E1 no longer redirects after seq20; as_of 10 still resolves to E3 |
| P0-3 undo | Merge; create O3 after merge; undo omits O3 | Undo rejected as incomplete |
| P0-4 late syndication | I1 independent; I2 supersedes I1 as syndicated | Current syndicated; earlier as-of sequence remains independent |
| P0-4 link revoke | L1 active; L2 revokes L1 | L2 head; link inactive |
| P0-4 verification revoke | V1 verified; V2 revokes V1 | Current verification not verified |
| P0-5 wrong correction | U1 substantive_update at seq10 and published at seq11; U2 correction targets U1 at seq20 and published at seq21; revoke U2 publication at seq30; human voids U2 in the separate record-status stream at seq31 | U1 interpretation restored; U2 remains immutable, unpublished and voided; U2 no longer blocks a valid replacement |
| P0-5 replacement | U1 substantive_update published at seq11; U2 correction targets U1 and is published at seq21; revoke U2 publication at seq30; void U2 through UPDATE_RECORD_STATUS_DECISION at seq31; U3 correction targets U1 at seq40 and is published at seq41 | U3 is the only valid active published correction successor; U2 remains voided and cannot be un-voided or republished |
| P0-5 publisher retraction | U1 substantive_update published at seq11; U2 publisher retraction targets U1 at seq20; U2 UPDATE_DECISION published at seq21 | U1 retained; interpretation retracted; article label remains correction |
| P0-6 later split | U1 substantive_update published at seq11; U2 correction targets U1 at seq20 and is published at seq21; seq30 split assigns target/correction to E2/E3 | as_of 25 valid; as_of 30 cross_split_conflict/manual review |
| P0-1 rebuild update as-of | U1 substantive_update fact at seq10 and published at seq11; U2 correction at seq20 and published at seq21; revoke U2 publication at seq30; human voids U2 in the separate record-status stream at seq31 | `as_of_ledger_seq=15` returns published U1 only; `as_of_ledger_seq=25` returns U1 plus published U2 correction; `as_of_ledger_seq=35` returns U1 with U2 retained historically, unpublished and voided; the old interpretation is restored and U2 no longer blocks a replacement |
| P0-1 event attribute as-of | Create E1 at seq10 with title T1/topic border/event_type incident/initial_status candidate; append EVENT_ATTRIBUTE_DECISION title=T2 at seq20 | `as_of_ledger_seq=15` shows T1 and candidate; `as_of_ledger_seq=25` shows T2 and candidate; all other initial snapshot fields remain unchanged |

For all decision tables, run the same root/branch/cycle/revoke tests. For concurrent successor creation, prove one writer succeeds and the other deterministically conflicts.

## 13. Gate status and provenance

**Gate A1 (MVP): CHƯA ĐẠT / NOT PASSED.** The scope and criteria are now separated, but no independent acceptance evidence is recorded by this documentation commit. C must review the complete A1 specification and its required evidence before A1 can pass.

**Gate A2 (merge/split/undo/redirect/canonical relation): CHƯA ĐẠT / NOT PASSED.** A2 is explicitly deferred; T11–T14 and operation payloads are not accepted as implemented or tested. A1 passing, if achieved later, does not imply A2 passing.

This remains a design proposal, not evidence of acceptance. No DDL, schema implementation, migration, data loading, merge/split/undo/redirect API use or production integration is authorized by this document. H2 operation APIs must fail closed in A1.

The reduced acceptance matrix is `docs/EVENT_STORE_V1_AUDIT_MATRIX.md`; it records only the A1/A2 cases and deferrals relevant to this decision, not the full 27-case audit set. The repository's `docs/EVENT_UPDATE_ENGINE_SPEC_V0.1.md` is the proposed copy of the original v0.1 source specification. Exact provenance must be verified against the original source artifact before claiming equivalence. The five classifier labels remain exactly `new_event, duplicate, substantive_update, correction, reaction`; classification, verification and policy action are separate.


## 14. Conditional offline implementation authorization — T06 only

**Status:** APPROVED FOR OFFLINE IMPLEMENTATION ONLY (Boss authorization, 2026-12-04). This status supersedes the proposal-status wording in the header solely for the scope below. It is not approval of Gate A1, A2, production readiness, merge, or runtime integration.

**Authorized scope:** implement and test the T06 update-identity/idempotency, review, publication/record-validity separation, and reaction relationship behavior on PR #219's feature branch using newly created disposable SQLite test databases and synthetic fixtures only. The PR must remain Draft and unmerged. Do not modify main, bot.py, workflows, secrets, production configuration, or production/runtime databases. No real data may be opened, copied, migrated, or transformed.

### 14.1 Mandatory clarifications that supersede conflicting text

1. **Reaction with no contextual parent:** a reaction whose immutable related_update_id is NULL MUST NOT create an UPDATE_RELATIONSHIP_DECISION root. The reaction remains a valid update with no effective contextual relationship. A later first human decision may establish a relationship only through a separately audited, explicit human action; it is not an automatic retain and does not rewrite the original NULL provenance.
2. **Revoke of a root relationship:** revoking the sole root assertion makes the relationship projection none (no effective relationship). It MUST NOT restore a prior value because no prior assertion exists. The revoke row remains the chain head. Revoke of a later detach/repoint is evaluated by projecting the remaining chain; reject it if that would reconnect to a voided, invalid, missing target or create a cycle. Root revoke is allowed only when it withdraws the current root and the resulting projection is safe.
3. **Unmappable transition review:** EVENT_UPDATE_REVIEW MUST store review_reason separately from time_issue. For transition_mapping_unresolved, review_reason is mandatory and records why subject/fact-path mapping is ambiguous. The candidate must not be committed or exact-key auto-merged until a human decision resolves the mapping.
4. **Resolved transition classification:** review resolution MUST persist either the resolved transition_family_key and transition_state_key (both non-NULL for a transition) or an explicit transition_classification=non_transition with a human rationale (both keys NULL). NULL keys alone MUST never distinguish non-transition from unmappable transition. A resolved recurrence also stores its transition_instance_id where required.

### 14.2 Versioning and legacy database policy

The offline implementation increments SCHEMA_VERSION when the T06 v2 schema is introduced. The constructor MUST inspect an existing database's schema_meta and schema signature BEFORE executing any DDL. A database marked with an unsupported/older version, or a non-empty database missing valid version metadata, MUST be rejected clearly without creating tables, triggers, indexes, or modifying metadata. No v1-to-v2 migration is authorized in this milestone. Only a genuinely empty database may receive the v2 schema; version metadata is written only after all DDL and integrity checks succeed in a controlled transaction. Migration is a separate future task requiring its own design and tests.

### 14.3 Implementation deviations and acceptance evidence

Any deviation from this proposal or the A1/T06 audit matrix must be recorded in the PR with: requirement, exact deviation, reason, impact, test evidence, and unresolved risk. No deviation may silently weaken a requirement. T06 remains NOT PASSED until every applicable regression in EVENT_STORE_V1_AUDIT_MATRIX.md is implemented and independently reviewed. A successful offline implementation does not authorize merge or production use.

[Authorization recorded by G under Boss's explicit delegation; scope is limited to offline T06 implementation and synthetic DB tests.]


### 14.4 First implementation slice — deviations and remaining work (2026-12-04)

**Implemented offline on the PR branch, not yet accepted:**
- Schema version 2 with pre-DDL rejection of unsupported, unversioned and malformed databases; no migration is performed.
- T06 review queue stores review_reason separately from time_issue and distinguishes transition, non_transition and unresolved classification.
- Human review outcomes support approved_new, merged_into_existing, rejected and needs_more_evidence; terminal outcomes are blocked from supersede/revoke; needs_more_evidence requires newly supplied evidence.
- Approved new updates begin with publication_status=withheld.
- Reaction with NULL related_update_id creates no relationship root; a later explicit human assertion is allowed. Root revoke projects to none. Detach/repoint/revoke preserve append-only decision history; a revoke that would reconnect a voided target is rejected.
- Publication revoke projection and void checks cover publication restoration and known correction/retraction and reaction dependencies in the implemented API.

**Recorded deviation:** T06 identity attributes are stored in the one-to-one append-only EVENT_UPDATE_T06_IDENTITY extension table keyed by update_id, rather than adding all T06 identity columns directly to EVENT_UPDATE. This isolates the v0.1 immutable fact shape and keeps the T06 extension explicit. The extension contains precision, timezone, normalized hash, transition family/state/instance, classification, correction target and reaction context. This is a schema-layout deviation only; it requires independent reviewer confirmation before acceptance.

**Not implemented / not passed:** full temporal interval overlap and close→open→close conflict detection; exact-key idempotent evidence attachment across all candidate paths; recurrence-instance collision family enforcement; complete update/evidence eligibility and verification contracts; full correction/retraction successor-slot and dependency lifecycle; full common decision-chain integrity/as-of projection across every decision table; concurrent-writer/idempotency tests; and all remaining A1 cases. These are not represented as PASS. Gate A1 and T06 remain NOT PASSED.


### 14.5 T06 candidate identity and recurrence behavior — implementation status (2026-12-04)

The offline candidate API now applies these rules:
1. A transition without both a mapped transition_family_key and transition_state_key is routed to review with transition_classification=unresolved, time_issue=transition_mapping_unresolved, and mandatory review_reason; it is not exact-key merged.
2. An explicit non_transition candidate must carry NULL family/state keys and may use the ordinary exact-key path.
3. Exact-key matching includes event, update type, effective time, precision, normalized fact-delta hash, target, recurrence instance and transition classification/family/state. A match appends only missing evidence rows; it does not create a second update.
4. A contradictory state that overlaps or is near in time is routed to review. A same-state candidate after an intervening contradictory state is also routed to review, including day-precision close → open → close when the day intervals are distinct.
5. A human may resolve the review as merged_into_existing (append evidence to an update in the same event) or approved_new. If the approved transition repeats an existing state in the same family, it requires a new unique transition_instance_id; subsequent evidence explicitly attributed to that instance attaches to that recurrence.
6. needs_more_evidence can be superseded only when new linked evidence is supplied. approved_new, merged_into_existing, and rejected remain terminal.
7. Publisher retraction is stored as EVENT_UPDATE(update_type=retraction) with its target; it is not a publication revoke and is not a system-recording-error void.

Current test coverage added: close → open → close review routing; ordinary exact transition duplicate evidence attachment; approved recurrence identity and later evidence attachment; unmappable transition review; explicit non-transition exact match; needs_more_evidence with new evidence; same-event merge evidence; and separate publisher retraction target.

Known A1 gaps — NOT PASSED: no database-wide LEDGER_CLOCK / LEDGER_ENTRY / ledger_seq yet, so all cross-table as-of projections and strict ledger-sequence ordering remain unimplemented; row insertion order must not be treated as a substitute for the proposal's database-wide ledger sequence. Correction/retraction successor-slot uniqueness and full void/replacement lifecycle are incomplete. Complete C1–H7/T05/P1-R7 acceptance, common §4 decision-chain contract across all decision streams, transaction failure injection at every write, concurrent-writer determinism, and exhaustive dependency leaf-first tests remain outstanding. Do not infer A1 acceptance from these focused tests or green CI.


### 14.6 Schema initialization transaction hardening (2026-12-04)

The constructor no longer calls sqlite3.executescript for schema creation. It begins an explicit BEGIN IMMEDIATE transaction, executes complete SQL statements individually using sqlite3.complete_statement (including trigger bodies), installs immutable-table triggers, runs integrity and foreign-key checks, writes schema_meta only after successful checks, and commits. Any failure rolls back the DDL and metadata together. A regression test forces the integrity check to fail and verifies that the new database contains no partially created schema objects.

This change hardens schema initialization only. It does not implement the database-wide LEDGER_CLOCK / LEDGER_ENTRY / ledger_seq contract; that remains a blocking A1 gap.


### 14.7 T06 lifecycle and review hardening — implementation status (2026-12-05)

**Implemented on the offline PR #222 worktree; not independently accepted:**

- Schema version 3 adds an explicit transition_instance_id to immutable review candidates, a canonical event_update_review_evidence relation, a one-successor replacement guard, and a database trigger that rejects duplicate active non-reaction logical identities. Unsupported v2 databases are rejected before schema DDL; no migration is performed.
- Candidate reads and state/family/duplicate/void/dependency checks are performed under BEGIN IMMEDIATE. Routing a candidate to review keeps that write lock until the review row and all evidence links are committed. The public review API rejects joining an externally opened transaction.
- Review deduplication now distinguishes source timezone, transition classification, recurrence instance, time issue and review reason; repeated scans with the same complete fingerprint accumulate unique evidence on one review.
- Review approval preserves the candidate recurrence identity, validates exact active identity again under the write lock, requires explicit human transition resolution, and prevents a merge into a different update type, correction target, reaction parent, or transition family/state.
- Reaction creation requires non-empty unique evidence and writes canonical UPDATE_EVIDENCE rows in the same transaction. A NULL contextual parent still creates no relationship root. Relationship decisions require human rationale and linked evidence.
- Correction/retraction replacement after a system void is a human-review path. The replacement must preserve event, update type and original target; one successor per voided row is enforced, and stale replacement reviews are rejected.
- Tests cover 200 concurrent candidate calls across eight workers, concurrent review approvals in threads and separate processes, write-lock retention while routing to review, replacement-chain tails, SQL guards, reaction evidence, review-fingerprint separation and external-transaction rejection.

**Local verification on LAPTOP-EA29T66P (Windows, Python 3.12.10; SQLite runtime supplied by Python):**
- Focused tests: tests/test_event_store.py and tests/test_a1_schema_inventory.py — 72 passed.
- Ruff: PASS.
- Pyright: 0 errors, 0 warnings, 0 informations.
- git diff --check: PASS.
- Full suite: 842 passed, 1 failed, 1 warning. The sole failure is tests/test_openrouter_review.py::test_collect_changed_context_rejects_symlinked_changed_file, blocked by Windows WinError 1314 when creating a symlink. The test was not skipped or modified. Linux CI remains required to verify this environment-specific case.

**Still NOT PASSED / NOT VERIFIED:**
- T06 requires independent review of the exact pushed head and the full applicable acceptance matrix. The local results above are not an independent acceptance.
- Callback commit-then-raise atomicity (CR2) remains an A1 ledger-kernel gap and is not fixed by this T06 change.
- The common database-wide §4 decision ledger, ledger_seq/as-of projections, all T06/A1 decision-stream conformance, exhaustive fault injection and all A1 C1–H7/T05/P1-R7 requirements remain outside this implementation slice and are not accepted.
- No production/runtime integration, Telegram, workflow, secrets, main branch or runtime database was changed.

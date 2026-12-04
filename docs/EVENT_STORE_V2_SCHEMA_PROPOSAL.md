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
- decision_id; event_id FK; article_id FK.
- classification: new_event, duplicate, substantive_update, correction, reaction.
- match_confidence: high, medium, low, uncertain.
- review_status: unreviewed, needs_review, reviewed, rejected.
- decision_rationale; rule_or_model_version; decided_at.
- supersedes_decision_id nullable self-FK; decision_action: assert, supersede, revoke.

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

EVENT_OBJECT_ASSIGNMENT is the authoritative append-only mapping:
- assignment_id; object_type (article_relation, claim, event_update, assessment).
- object_id; event_id; operation_id; supersedes_assignment_id; assigned_at.

A merge explicitly assigns every affected object from source events to the surviving/result event. A split explicitly assigns each affected object to exactly one resulting event or marks it unresolved for manual review. Never infer split membership from JSON arrays.

Enforce one active assignment per object, no self-assignment and no cycles. resolve_current_event(event_id) follows active event aliases/merge lineage and fails closed on cycles or ambiguous mappings. Original event IDs and assignments remain queryable. Undo appends inverse assignments; it never deletes the original operation.

### ENTITY and ENTITY_ALIAS
- Preserve alias_original exactly; store alias_normalized separately.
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

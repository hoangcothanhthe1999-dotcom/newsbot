# Event Update Engine v0.1 — source specification

**Source:** `NEWSBOT_RND_LAB_P0_DELIVERABLES_2026-12-01.md`, section 4, reproduced verbatim for traceability.
**Purpose:** authoritative baseline for schema design comparison; this copy does not amend the source specification.

## 4. Event Update Engine — Technical Specification v0.1

### 4.1 Objective

For every relevant incoming article, determine whether it:
1. introduces a new event;
2. repeats information already known;
3. adds a material development to an existing event;
4. corrects previously reported information; or
5. records a new reaction/statement by a relevant actor.

The engine must prevent duplicate alerts without suppressing meaningful developments. It is an event-history and classification layer, not a summarizer and not a replacement for the existing topic relevance filter.

### 4.2 Non-goals and hard constraints

- No change to Telegram layout, `/bat`, `/tat`, border labels, topic scope, source policy, or send schedule.
- No production integration in this milestone.
- No AI-only authority to merge events or overwrite facts.
- No destructive updates: earlier claims and article records remain immutable.
- No assumption that two articles are independent merely because their domains differ; syndication and translation lineage must be considered.
- No event merge solely because an actor, place, or broad topic matches.

### 4.3 Classification vocabulary

| Label | Meaning | Default system action |
|---|---|---|
| `new_event` | A distinct event not represented by an existing event record | Create event candidate; eligible for normal relevance/send gates |
| `duplicate` | Same factual development already captured; wording, language, outlet or headline differs | Attach article to existing event; do not send again |
| `substantive_update` | New fact changes the event's state, scale, timing, location, participants, outcome, implementation or consequences | Append an update; eligible for send under existing policy |
| `correction` | A source explicitly corrects/retracts a previously reported fact | Preserve old and corrected versions; eligible for send when material |
| `reaction` | A relevant actor makes a new statement or takes a position in response to an existing event | Append a reaction; send only when the statement is materially significant under existing topic rules |

A `reaction` is not automatically a substantive update. A routine comment may be recorded without a Telegram alert. A new official position, denial, threat, acceptance, rejection, or policy commitment may qualify for an alert if it materially changes the picture.

### 4.4 Separation of concerns

The processing order should be:

1. **Article normalization:** canonical URL, title, source, language, publication time, first-seen time, text excerpt and provenance.
2. **Article duplicate detection:** exact URL/signature, normalized title, near-identical content and syndication lineage.
3. **Topic relevance:** use the existing Newsbot scope and filters; event matching must not rescue off-topic material.
4. **Event candidate retrieval:** search recent/open events using time, actor, location, action, topic and multilingual aliases.
5. **Event matching:** compare structured facts and evidence; return match / no-match / uncertain.
6. **Classification:** assign one of the five labels with rationale and confidence.
7. **Policy gate:** decide send / record-only / manual review without changing the Telegram contract.
8. **Append-only persistence:** store article, classification, evidence and event update without overwriting previous facts.

### 4.5 Event matching rules

Use a two-stage method:

**Stage A — candidate retrieval**
- Same or alias-matched core actors.
- Same location or a geographically compatible location.
- Compatible event type/action.
- Time window appropriate to the topic (hours for a clash; days/weeks for negotiations; months for a policy process).
- Relevant cross-language aliases in Khmer, Thai, English and Chinese.

**Stage B — decision**
- Require at least two independent matching dimensions beyond broad topic.
- Treat actor + location alone as insufficient.
- Compare action, object/target, date, result, quantities, operational status and named agreement/document.
- Penalize contradictory hard facts and distinct operation identifiers.
- If two plausible events remain, return `uncertain` for review; do not force a merge.
- An article may describe more than one event; split into multiple article-event relations rather than forcing one event ID.

A score may rank candidates, but thresholds must be calibrated on the Golden set. The score must not be represented as a probability until calibrated.

### 4.6 Materiality rules

A change is normally `substantive_update` when it adds one or more of:
- a new decision, agreement, signature, approval or rejection;
- a meeting that actually occurred, with a result, after an earlier announcement that it would occur;
- a change in troop deployment, operational status, control, access, closure or monitoring;
- a new confirmed location, date, quantity, casualty figure or scale;
- implementation beginning, being delayed, suspended or completed;
- a new consequence affecting border communities, trade, security or diplomatic relations.

A change is normally `duplicate` when it only:
- republishes the same official statement;
- translates or paraphrases an existing report;
- changes headline, image, URL token or formatting;
- adds no new evidence or factual development.

A `correction` requires an identifiable earlier claim and a source that explicitly corrects, retracts or supersedes it. Silent disagreement between sources is not automatically a correction; it is a verification conflict.

### 4.7 Reaction rules

Record:
- actor and role;
- statement time;
- stance (support / reject / deny / warn / accuse / clarify / unknown);
- target claim or event;
- exact source/article evidence;
- whether the statement changes policy, negotiations, operational posture or official position.

Default to `record_only` for routine commentary. Consider alerting only if the actor is relevant (e.g., head of state/government, minister, military command, official negotiating body, or major international institution) and the statement adds a meaningful position or consequence. Do not infer intent beyond the statement.

### 4.8 Data model (logical, append-only)

**ARTICLE**
- `article_id` (stable ID)
- `canonical_url`, `original_url`
- `title_original`, `title_normalized`
- `source_id`, `source_name`, `source_family`
- `language`
- `published_at`, `first_seen_at`, `ingested_at`
- `content_hash`, `text_fingerprint`
- `syndication_parent_id` (nullable)
- `provenance` (direct / proxy / Telegram / search / other)

**EVENT**
- `event_id`
- `canonical_title`
- `topic`
- `event_type`
- `status` (candidate / ongoing / paused / concluded / disputed)
- `first_seen_at`, `last_updated_at`
- `primary_actor_ids`, `location_ids`
- `current_assessment_id` (pointer only; prior assessments remain stored)

**EVENT_ARTICLE**
- `event_id`, `article_id`
- `classification`
- `match_confidence`
- `decision_rationale`
- `review_status`
- `created_at`

**EVENT_UPDATE**
- `update_id`, `event_id`
- `update_type` (substantive_update / correction / reaction)
- `effective_time`, `reported_time`
- `fact_delta` (structured before/after fields)
- `evidence_article_ids`
- `confidence`, `verification_status`
- `supersedes_update_id` (nullable; never delete old update)

**CLAIM**
- `claim_id`, `event_id`, `article_id`
- `subject_id`, `predicate`, `object/value`
- `valid_time`, `reported_time`
- `attribution` (who says it)
- `verification_status`

**ENTITY**
- `entity_id`, `entity_type`, `canonical_name`
- `aliases` with language/script and source evidence
- `valid_from`, `valid_to` where applicable

**EVIDENCE**
- `evidence_id`, `article_id`, `claim_id`
- `evidence_type`, `source_family`, `independence_group`
- `excerpt_or_locator`, `captured_at`

**ASSESSMENT**
- `assessment_id`, `event_id`
- `summary_of_known_facts`
- `uncertainties`, `conflicts`
- `confidence`, `assessed_at`, `method_version`

`RELATION` and `TIMELINE` can initially be derived from these append-only links; do not create redundant storage until a concrete query/use case requires it.

### 4.9 Verification and source independence

- Two outlets repeating one official statement are one underlying evidence chain, not two independent confirmations.
- Preserve both publication records but group them under a shared `independence_group` when they clearly derive from the same source/wire.
- Attribute every claim: “X said/reported” is different from “X happened”.
- A government statement confirms that the government made the statement; it does not independently prove the underlying allegation.
- Conflicting official accounts remain conflicting claims until evidence resolves them.
- Confidence is attached to a claim/update and method version, not treated as a permanent truth label for the whole event.

### 4.10 Persistence and lifecycle

For the first prototype, use local SQLite or JSONL append-only files; do not add a hosted database or paid service.

- Store raw article metadata separately from event records.
- Use stable IDs and schema versioning.
- Keep immutable article and update rows.
- Rebuild derived event views from the append-only ledger.
- Support event merge/split as explicit audited operations with old IDs retained as aliases; never silently rewrite historical links.
- Retain an audit trail of model/rule version, input article IDs, candidate events and decision rationale.

### 4.11 Confidence bands and abstention

Initial prototype thresholds (to be calibrated, not production defaults):
- `high`: strong fact alignment, no hard contradiction; auto-link candidate for offline evaluation.
- `medium`: plausible link but one or more important fields missing; record as uncertain.
- `low`: insufficient evidence or conflicting candidates; do not merge.

The engine must abstain when the evidence is inadequate. False merges are especially costly because they contaminate the event timeline.

### 4.12 Evaluation metrics

Report separately:
- Per-label precision, recall and F1.
- Event-link precision/recall.
- False merge rate (different events incorrectly combined).
- False split rate (same event incorrectly separated).
- Material-update recall (important updates incorrectly marked duplicate).
- Duplicate alert rate.
- Correction preservation rate.
- Reaction materiality precision.
- Abstention rate and human-review load.
- Results by language, topic, source class and source-independence group.

Do not report a single aggregate score without the per-language/per-topic breakdown.

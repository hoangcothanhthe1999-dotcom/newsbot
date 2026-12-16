"""A1 integrated schema additions for EventStore v8 (spec: EVENT_STORE_V2_SCHEMA_PROPOSAL §3-§5, §10.1).

Pure data/DDL generation, no I/O. ``event_store.py`` executes these statements inside the
schema-initialisation transaction. Every fact/decision row carries ``ledger_seq`` as a
foreign key to ``ledger_entry`` (no UNIQUE on it). Decision tables are typed extensions of the
canonical ``decision_record`` chain (§4, D3); each extension row must match its canonical record.
"""
from __future__ import annotations

from dataclasses import dataclass

ATTRIBUTE_NAMES = ("canonical_title", "topic", "event_type", "primary_actor_ids_json", "location_ids_json", "status")
VERIFICATION_STATUSES = ("unverified", "partially_verified", "verified", "disputed", "retracted")
VERIFICATION_SCOPES = ("attribution", "underlying_truth", "existence_only")
IDENTITY_TYPES = ("canonical_url_version", "content_hash", "text_fingerprint", "publisher_item_id")
ASSIGNMENT_OBJECT_TYPES = ("event_article_relation", "claim", "evidence_eligibility", "event_update", "assessment")
ASSESSMENT_INPUT_TYPES = ("claim", "update", "evidence")
ALIAS_STATUSES = ("active", "retired", "corrected")


def _in(values: tuple[str, ...]) -> str:
    return ",".join("'" + value + "'" for value in values)


@dataclass(frozen=True)
class DecisionSpec:
    """One typed decision table: the canonical identity it must mirror and its domain columns."""

    table: str
    decision_type: str
    subject_type: str
    subject_expr: str          # SQL over NEW.<col> producing decision_record.subject_id
    subject_columns: tuple[str, ...]
    columns_sql: str           # domain column definitions (after the common columns)


DECISION_SPECS: tuple[DecisionSpec, ...] = (
    DecisionSpec(
        "event_attribute_decision", "event_attribute", "event_attribute",
        "NEW.event_id || ':' || NEW.attribute_name", ("event_id", "attribute_name"),
        f"""event_id TEXT NOT NULL REFERENCES event_identity(event_id),
 attribute_name TEXT NOT NULL CHECK(attribute_name IN ({_in(ATTRIBUTE_NAMES)})),
 attribute_value_json TEXT NOT NULL CHECK(json_valid(attribute_value_json)),
 source_operation_id TEXT CHECK(source_operation_id IS NULL)""",
    ),
    DecisionSpec(
        "event_article_decision", "event_article", "event_article_relation", "NEW.relation_id", ("relation_id",),
        """relation_id TEXT NOT NULL REFERENCES event_article(relation_id),
 classification TEXT NOT NULL CHECK(classification IN ('new_event','duplicate','substantive_update','correction','reaction')),
 match_confidence TEXT NOT NULL CHECK(match_confidence IN ('high','medium','low','uncertain')),
 review_status TEXT NOT NULL CHECK(review_status IN ('unreviewed','needs_review','reviewed','rejected')),
 membership_status TEXT NOT NULL CHECK(membership_status IN ('candidate','accepted','rejected','unresolved'))""",
    ),
    DecisionSpec(
        "event_evidence_eligibility_decision", "event_evidence_eligibility", "evidence_eligibility",
        "NEW.eligibility_id", ("eligibility_id",),
        """eligibility_id TEXT NOT NULL REFERENCES event_evidence_eligibility(eligibility_id),
 status TEXT NOT NULL CHECK(status IN ('eligible','ineligible')),
 exception_reason TEXT CHECK(exception_reason IS NULL OR length(trim(exception_reason)) > 0)""",
    ),
    DecisionSpec(
        "evidence_independence_decision", "evidence_independence", "evidence_independence", "NEW.evidence_id",
        ("evidence_id",),
        """evidence_id TEXT NOT NULL REFERENCES evidence(evidence_id),
 source_family_asserted TEXT NOT NULL CHECK(length(trim(source_family_asserted)) > 0),
 independence_group TEXT NOT NULL CHECK(length(trim(independence_group)) > 0),
 lineage_parent_evidence_id TEXT REFERENCES evidence(evidence_id) CHECK(lineage_parent_evidence_id IS NULL OR lineage_parent_evidence_id <> evidence_id),
 relationship TEXT NOT NULL CHECK(relationship IN ('independent','same_origin','syndicated','translated','unclear')),
 CHECK((relationship IN ('same_origin','syndicated','translated') AND lineage_parent_evidence_id IS NOT NULL)
    OR (relationship IN ('independent','unclear') AND lineage_parent_evidence_id IS NULL))""",
    ),
    DecisionSpec(
        "claim_evidence_link_decision", "claim_evidence_link", "claim_evidence_link", "NEW.link_id", ("link_id",),
        """link_id TEXT NOT NULL REFERENCES claim_evidence_link(link_id),
 stance TEXT NOT NULL CHECK(stance IN ('supports','contradicts','contextualizes','mentions')),
 link_status TEXT NOT NULL CHECK(link_status IN ('active','inactive')),
 error_type TEXT NOT NULL CHECK(error_type IN ('extraction_error','source_retraction','none'))""",
    ),
    DecisionSpec(
        "claim_verification_decision", "claim_verification", "claim_verification",
        "NEW.claim_id || ':' || NEW.verification_scope", ("claim_id", "verification_scope"),
        f"""claim_id TEXT NOT NULL REFERENCES claim(claim_id),
 verification_scope TEXT NOT NULL CHECK(verification_scope IN ({_in(VERIFICATION_SCOPES)})),
 status TEXT NOT NULL CHECK(status IN ({_in(VERIFICATION_STATUSES)})),
 qualifying_evidence_ids_json TEXT NOT NULL CHECK(json_valid(qualifying_evidence_ids_json) AND json_type(qualifying_evidence_ids_json)='array'),
 CHECK(status NOT IN ('verified','partially_verified') OR json_array_length(qualifying_evidence_ids_json) > 0)""",
    ),
    DecisionSpec(
        "event_update_verification_decision", "event_update_verification", "event_update_verification",
        "NEW.update_id || ':' || NEW.verification_scope", ("update_id", "verification_scope"),
        f"""update_id TEXT NOT NULL REFERENCES event_update(update_id),
 verification_scope TEXT NOT NULL CHECK(verification_scope IN ({_in(VERIFICATION_SCOPES)})),
 status TEXT NOT NULL CHECK(status IN ({_in(VERIFICATION_STATUSES)})),
 qualifying_evidence_ids_json TEXT NOT NULL CHECK(json_valid(qualifying_evidence_ids_json) AND json_type(qualifying_evidence_ids_json)='array'),
 CHECK(status NOT IN ('verified','partially_verified') OR json_array_length(qualifying_evidence_ids_json) > 0)""",
    ),
    DecisionSpec(
        "update_evidence_decision", "update_evidence", "update_evidence", "NEW.update_evidence_id",
        ("update_evidence_id",),
        """update_evidence_id TEXT NOT NULL REFERENCES update_evidence(update_evidence_id),
 stance TEXT NOT NULL CHECK(stance IN ('supports','contradicts','contextualizes','mentions')),
 link_status TEXT NOT NULL CHECK(link_status IN ('active','inactive')),
 error_type TEXT NOT NULL CHECK(error_type IN ('extraction_error','source_retraction','none'))""",
    ),
    DecisionSpec(
        "entity_alias_decision", "entity_alias", "entity_alias", "NEW.alias_id", ("alias_id",),
        f"""alias_id TEXT NOT NULL REFERENCES entity_alias(alias_id),
 alias_status TEXT NOT NULL CHECK(alias_status IN ({_in(ALIAS_STATUSES)})),
 valid_from TEXT, valid_to TEXT,
 provenance TEXT NOT NULL CHECK(length(trim(provenance)) > 0)""",
    ),
)

A1_DECISION_TABLES: dict[str, tuple[str, str, str]] = {
    spec.table: (spec.decision_type, spec.subject_type, spec.subject_expr) for spec in DECISION_SPECS
}


def _decision_ddl(spec: DecisionSpec) -> str:
    t = spec.table
    return f"""
CREATE TABLE IF NOT EXISTS {t} (
 ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 decision_id TEXT PRIMARY KEY REFERENCES decision_record(decision_id),
 decision_action TEXT NOT NULL CHECK(decision_action IN ('assert','supersede','revoke')),
 previous_decision_id TEXT REFERENCES {t}(decision_id),
 revokes_decision_id TEXT REFERENCES {t}(decision_id),
 decided_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
 decided_at TEXT NOT NULL, rationale TEXT NOT NULL, method_version TEXT NOT NULL,
 {spec.columns_sql},
 UNIQUE(previous_decision_id)
);
CREATE TRIGGER IF NOT EXISTS {t}_matches_record BEFORE INSERT ON {t}
WHEN NOT EXISTS (SELECT 1 FROM decision_record d WHERE d.decision_id=NEW.decision_id
 AND d.ledger_seq=NEW.ledger_seq AND d.decision_table='{t}' AND d.decision_type='{spec.decision_type}'
 AND d.subject_type='{spec.subject_type}' AND d.subject_id=({spec.subject_expr})
 AND d.decision_action=NEW.decision_action AND d.previous_decision_id IS NEW.previous_decision_id
 AND d.revokes_decision_id IS NEW.revokes_decision_id AND d.decided_by_actor_id=NEW.decided_by_actor_id
 AND d.decided_at=NEW.decided_at AND d.rationale=NEW.rationale AND d.method_version=NEW.method_version)
BEGIN SELECT RAISE(ABORT,'{t} must match its canonical decision_record'); END;
CREATE TRIGGER IF NOT EXISTS {t}_human_actor BEFORE INSERT ON {t}
WHEN NOT EXISTS (SELECT 1 FROM actor WHERE actor_id=NEW.decided_by_actor_id AND actor_type='human')
BEGIN SELECT RAISE(ABORT,'{t} requires a registered human ACTOR'); END;
"""


A1_FACT_SQL = f"""
CREATE TABLE IF NOT EXISTS article_identity (
 ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 identity_id TEXT PRIMARY KEY,
 article_id TEXT NOT NULL REFERENCES article(article_id),
 identity_type TEXT NOT NULL CHECK(identity_type IN ({_in(IDENTITY_TYPES)})),
 identity_value TEXT NOT NULL CHECK(length(trim(identity_value)) > 0),
 normalization_version TEXT NOT NULL CHECK(length(trim(normalization_version)) > 0),
 observed_at TEXT NOT NULL,
 UNIQUE(article_id, identity_type, identity_value, normalization_version)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_article_identity_unique_semantics
 ON article_identity(identity_type, identity_value, normalization_version)
 WHERE identity_type IN ('canonical_url_version','publisher_item_id');
CREATE INDEX IF NOT EXISTS idx_article_identity_lookup ON article_identity(identity_type, identity_value);
CREATE INDEX IF NOT EXISTS idx_article_canonical_url ON article(canonical_url);
CREATE INDEX IF NOT EXISTS idx_article_content_hash ON article(content_hash);
CREATE INDEX IF NOT EXISTS idx_article_text_fingerprint ON article(text_fingerprint);
CREATE INDEX IF NOT EXISTS idx_entity_alias_normalized ON entity_alias(alias_normalized);

CREATE TRIGGER IF NOT EXISTS article_syndication_parent_guard BEFORE INSERT ON article
WHEN NEW.syndication_parent_id IS NOT NULL
 AND (NEW.syndication_parent_id = NEW.article_id
      OR NOT EXISTS (SELECT 1 FROM article WHERE article_id = NEW.syndication_parent_id))
BEGIN SELECT RAISE(ABORT,'syndication parent must be an earlier, different article (cycles are impossible)'); END;

CREATE TABLE IF NOT EXISTS event_candidate_decision (
 ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 candidate_record_id TEXT PRIMARY KEY,
 input_article_id TEXT NOT NULL REFERENCES article(article_id),
 candidate_event_id TEXT NOT NULL REFERENCES event_identity(event_id),
 retrieval_method TEXT NOT NULL CHECK(length(trim(retrieval_method)) > 0),
 retrieval_version TEXT NOT NULL CHECK(length(trim(retrieval_version)) > 0),
 matching_dimensions_json TEXT NOT NULL CHECK(json_valid(matching_dimensions_json)),
 score REAL,
 rationale TEXT NOT NULL CHECK(length(trim(rationale)) > 0),
 created_at TEXT NOT NULL,
 UNIQUE(input_article_id, candidate_event_id, retrieval_method, retrieval_version)
);

CREATE TABLE IF NOT EXISTS relation_identity (
 ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 relation_id TEXT PRIMARY KEY,
 relation_kind TEXT NOT NULL CHECK(relation_kind = 'origin'),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event_evidence_eligibility (
 ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 eligibility_id TEXT PRIMARY KEY,
 relation_id TEXT NOT NULL UNIQUE REFERENCES relation_identity(relation_id),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS claim_evidence_link (
 ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 link_id TEXT PRIMARY KEY,
 claim_id TEXT NOT NULL REFERENCES claim(claim_id),
 evidence_id TEXT NOT NULL REFERENCES evidence(evidence_id),
 created_at TEXT NOT NULL,
 linker_version TEXT NOT NULL CHECK(length(trim(linker_version)) > 0),
 UNIQUE(claim_id, evidence_id)
);
CREATE TRIGGER IF NOT EXISTS claim_evidence_link_same_event BEFORE INSERT ON claim_evidence_link
WHEN NOT EXISTS (
 SELECT 1 FROM claim c JOIN evidence e ON e.event_id = c.event_id
 WHERE c.claim_id = NEW.claim_id AND e.evidence_id = NEW.evidence_id)
BEGIN SELECT RAISE(ABORT,'claim and evidence must belong to the same event'); END;

CREATE TABLE IF NOT EXISTS assessment_input (
 ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 input_id TEXT PRIMARY KEY,
 assessment_id TEXT NOT NULL REFERENCES assessment(assessment_id),
 input_type TEXT NOT NULL CHECK(input_type IN ({_in(ASSESSMENT_INPUT_TYPES)})),
 input_ref_id TEXT NOT NULL CHECK(length(trim(input_ref_id)) > 0),
 UNIQUE(assessment_id, input_type, input_ref_id)
);
CREATE TRIGGER IF NOT EXISTS assessment_input_same_batch BEFORE INSERT ON assessment_input
WHEN NOT EXISTS (SELECT 1 FROM assessment a WHERE a.assessment_id = NEW.assessment_id AND a.ledger_seq = NEW.ledger_seq)
BEGIN SELECT RAISE(ABORT,'assessment inputs must be written in the same ledger batch as the assessment'); END;
CREATE TRIGGER IF NOT EXISTS assessment_input_same_event BEFORE INSERT ON assessment_input
WHEN NOT EXISTS (
 SELECT 1 FROM assessment a WHERE a.assessment_id = NEW.assessment_id AND (
  (NEW.input_type = 'claim'  AND EXISTS (SELECT 1 FROM claim x WHERE x.claim_id = NEW.input_ref_id AND x.event_id = a.event_id)) OR
  (NEW.input_type = 'update' AND EXISTS (SELECT 1 FROM event_update x WHERE x.update_id = NEW.input_ref_id AND x.event_id = a.event_id)) OR
  (NEW.input_type = 'evidence' AND EXISTS (SELECT 1 FROM evidence x WHERE x.evidence_id = NEW.input_ref_id AND x.event_id = a.event_id))))
BEGIN SELECT RAISE(ABORT,'assessment input must exist and belong to the assessment event'); END;

CREATE TABLE IF NOT EXISTS event_object_assignment (
 ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 assignment_id TEXT PRIMARY KEY,
 object_type TEXT NOT NULL CHECK(object_type IN ({_in(ASSIGNMENT_OBJECT_TYPES)})),
 object_id TEXT NOT NULL,
 origin_event_id TEXT NOT NULL REFERENCES event_identity(event_id),
 assigned_event_id TEXT NOT NULL REFERENCES event_identity(event_id),
 operation_id TEXT CHECK(operation_id IS NULL),
 previous_assignment_id TEXT CHECK(previous_assignment_id IS NULL),
 assigned_at TEXT NOT NULL,
 UNIQUE(object_type, object_id),
 CHECK(assigned_event_id = origin_event_id)
);
"""

# A1: every origin object gets exactly one root assignment, written by the database in the
# same batch (no API can forget it and none can reassign: reassignment is A2).
A1_ASSIGNMENT_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS assign_event_article_relation AFTER INSERT ON event_article
BEGIN INSERT INTO event_object_assignment(ledger_seq,assignment_id,object_type,object_id,origin_event_id,assigned_event_id,assigned_at)
 VALUES (NEW.ledger_seq,'ASG:event_article_relation:'||NEW.relation_id,'event_article_relation',NEW.relation_id,NEW.event_id,NEW.event_id,NEW.created_at); END;
CREATE TRIGGER IF NOT EXISTS assign_claim AFTER INSERT ON claim
BEGIN INSERT INTO event_object_assignment(ledger_seq,assignment_id,object_type,object_id,origin_event_id,assigned_event_id,assigned_at)
 VALUES (NEW.ledger_seq,'ASG:claim:'||NEW.claim_id,'claim',NEW.claim_id,NEW.event_id,NEW.event_id,NEW.reported_time); END;
CREATE TRIGGER IF NOT EXISTS assign_event_update AFTER INSERT ON event_update
BEGIN INSERT INTO event_object_assignment(ledger_seq,assignment_id,object_type,object_id,origin_event_id,assigned_event_id,assigned_at)
 VALUES (NEW.ledger_seq,'ASG:event_update:'||NEW.update_id,'event_update',NEW.update_id,NEW.event_id,NEW.event_id,NEW.reported_time); END;
CREATE TRIGGER IF NOT EXISTS assign_assessment AFTER INSERT ON assessment
BEGIN INSERT INTO event_object_assignment(ledger_seq,assignment_id,object_type,object_id,origin_event_id,assigned_event_id,assigned_at)
 VALUES (NEW.ledger_seq,'ASG:assessment:'||NEW.assessment_id,'assessment',NEW.assessment_id,NEW.event_id,NEW.event_id,NEW.assessed_at); END;
CREATE TRIGGER IF NOT EXISTS assign_evidence_eligibility AFTER INSERT ON event_evidence_eligibility
BEGIN INSERT INTO event_object_assignment(ledger_seq,assignment_id,object_type,object_id,origin_event_id,assigned_event_id,assigned_at)
 SELECT NEW.ledger_seq,'ASG:evidence_eligibility:'||NEW.eligibility_id,'evidence_eligibility',NEW.eligibility_id,ea.event_id,ea.event_id,NEW.created_at
 FROM event_article ea WHERE ea.relation_id = NEW.relation_id; END;
CREATE TRIGGER IF NOT EXISTS event_article_needs_relation_identity BEFORE INSERT ON event_article
WHEN NOT EXISTS (SELECT 1 FROM relation_identity WHERE relation_id = NEW.relation_id)
BEGIN SELECT RAISE(ABORT,'event_article requires its relation_identity row in the same batch'); END;
"""

# Effective assertion = the latest assert/supersede not withdrawn by a revoke (§4.2). One generic
# view over decision_record serves every decision table.
A1_VIEW_SQL = """
CREATE VIEW IF NOT EXISTS decision_effective AS
SELECT dr.* FROM decision_record dr
WHERE dr.decision_action IN ('assert','supersede')
 AND NOT EXISTS (SELECT 1 FROM decision_record r WHERE r.revokes_decision_id = dr.decision_id)
 AND NOT EXISTS (SELECT 1 FROM decision_record n
   WHERE n.subject_type = dr.subject_type AND n.subject_id = dr.subject_id
     AND n.decision_action IN ('assert','supersede') AND n.ledger_seq > dr.ledger_seq
     AND NOT EXISTS (SELECT 1 FROM decision_record r2 WHERE r2.revokes_decision_id = n.decision_id));


"""


def _attr(name: str, snapshot: str, *, scalar: bool) -> str:
    value = "json_extract(a.attribute_value_json,'$')" if scalar else "a.attribute_value_json"
    return (
        f"COALESCE((SELECT {value} FROM event_attribute_decision a JOIN decision_effective e ON e.decision_id=a.decision_id "
        f"WHERE a.event_id=i.event_id AND a.attribute_name='{name}'), {snapshot})"
    )


# last_updated_at = thời điểm muộn nhất (julianday), không phải chuỗi lớn nhất: decided_at giữ offset nguồn
# (khớp event_store_projection). CREATE VIEW IF NOT EXISTS: DB đã có view cũ cần event_store.py tạo lại view.
A1_EVENT_VIEW_SQL = f"""
CREATE VIEW IF NOT EXISTS event AS
SELECT i.event_id,
 {_attr('canonical_title', 'i.canonical_title', scalar=True)} AS canonical_title,
 {_attr('topic', 'i.topic', scalar=True)} AS topic,
 {_attr('event_type', 'i.event_type', scalar=True)} AS event_type,
 {_attr('status', 'i.initial_status', scalar=True)} AS status,
 i.first_seen_at,
 (SELECT decided_at FROM (
   SELECT a.decided_at FROM event_attribute_decision a JOIN decision_effective e ON e.decision_id=a.decision_id WHERE a.event_id=i.event_id
   UNION ALL
   SELECT u.decided_at FROM update_decision u JOIN decision_effective e ON e.decision_id=u.decision_id
     JOIN event_update ev ON ev.update_id=u.update_id WHERE ev.event_id=i.event_id AND u.publication_status='published')
   ORDER BY julianday(decided_at) DESC, decided_at DESC LIMIT 1) AS last_updated_at,
 {_attr('primary_actor_ids_json', 'i.primary_actor_ids_json', scalar=False)} AS primary_actor_ids_json,
 {_attr('location_ids_json', 'i.location_ids_json', scalar=False)} AS location_ids_json,
 (SELECT assessment_id FROM assessment WHERE event_id=i.event_id ORDER BY ledger_seq DESC LIMIT 1) AS current_assessment_id
FROM event_identity i;
"""

A1_DECISION_SQL = "".join(_decision_ddl(spec) for spec in DECISION_SPECS)

A1_VIEWS = ("decision_effective", "event")

A1_FACT_TABLES = (
    "article_identity", "event_candidate_decision", "relation_identity", "event_evidence_eligibility",
    "claim_evidence_link", "assessment_input", "event_object_assignment",
)

# Domain (non-common) columns of every A1 decision table, in insert order.
A1_DOMAIN_FIELDS: dict[str, tuple[str, ...]] = {
    "event_attribute_decision": ("event_id", "attribute_name", "attribute_value_json", "source_operation_id"),
    "event_article_decision": ("relation_id", "classification", "match_confidence", "review_status", "membership_status"),
    "event_evidence_eligibility_decision": ("eligibility_id", "status", "exception_reason"),
    "evidence_independence_decision": (
        "evidence_id", "source_family_asserted", "independence_group", "lineage_parent_evidence_id", "relationship",
    ),
    "claim_evidence_link_decision": ("link_id", "stance", "link_status", "error_type"),
    "claim_verification_decision": ("claim_id", "verification_scope", "status", "qualifying_evidence_ids_json"),
    "event_update_verification_decision": ("update_id", "verification_scope", "status", "qualifying_evidence_ids_json"),
    "update_evidence_decision": ("update_evidence_id", "stance", "link_status", "error_type"),
    "entity_alias_decision": ("alias_id", "alias_status", "valid_from", "valid_to", "provenance"),
}
# Columns that identify the chain subject (the rest are the judged value).
A1_SUBJECT_FIELDS: dict[str, tuple[str, ...]] = {spec.table: spec.subject_columns for spec in DECISION_SPECS}
assert set(A1_DOMAIN_FIELDS) == set(A1_SUBJECT_FIELDS) == set(A1_DECISION_TABLES)

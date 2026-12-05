"""Offline, append-only SQLite store for Newsbot Event Update Engine v0.1.

This module is deliberately not imported by bot.py and has no network, AI,
Telegram, workflow, secret, or production-state dependencies.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from event_store_write import SQLiteWriteCoordinator

SCHEMA_VERSION = 7

# These tables are governed by T06 review/decision APIs or deferred A1 operation gates.
# Generic append APIs must never be an alternate write path around those invariants.
CONTROLLED_WRITE_TABLES = frozenset({
    "event_update", "event_operation", "event_update_t06_identity",
    "event_update_review", "event_update_review_evidence", "event_update_review_decision",
    "update_decision", "update_record_status_decision", "update_relationship_decision",
    "update_evidence",
})

TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "article": (
        "article_id", "canonical_url", "original_url", "title_original",
        "title_normalized", "source_id", "source_name", "source_family",
        "language", "published_at", "first_seen_at", "ingested_at",
        "content_hash", "text_fingerprint", "syndication_parent_id",
        "provenance", "raw_metadata_json",
    ),
    "event": (
        "event_id", "canonical_title", "topic", "event_type", "initial_status",
        "first_seen_at", "created_at", "primary_actor_ids_json", "location_ids_json",
    ),
    "event_article": (
        "relation_id", "event_id", "article_id", "classification",
        "match_confidence", "decision_rationale", "review_status", "created_at",
    ),
    "event_update": (
        "update_id", "event_id", "update_type", "effective_time", "reported_time",
        "fact_delta_json", "evidence_article_ids_json", "confidence_band",
        "verification_status", "supersedes_update_id",
    ),
    "claim": (
        "claim_id", "event_id", "article_id", "subject_id", "predicate",
        "object_value", "valid_time", "reported_time", "attribution",
        "verification_status",
    ),
    "entity": ("entity_id", "entity_type", "canonical_name", "created_at"),
    "entity_alias": (
        "alias_id", "entity_id", "alias", "language", "script", "source_article_id",
        "valid_from", "valid_to", "created_at",
    ),
    "evidence": (
        "evidence_id", "event_id", "article_id", "claim_id", "evidence_type", "source_family",
        "independence_group", "excerpt_or_locator", "captured_at",
    ),
    "assessment": (
        "assessment_id", "event_id", "summary_of_known_facts", "uncertainties_json",
        "conflicts_json", "confidence_band", "assessed_at", "method_version",
    ),
    "event_operation": (
        "operation_id", "operation_type", "source_event_ids_json",
        "resulting_event_ids_json", "rationale", "created_at",
    ),
}

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "article": ("article_id", "original_url", "title_original", "title_normalized", "language", "ingested_at"),
    "event": ("event_id", "canonical_title", "topic", "event_type", "initial_status", "created_at"),
    "event_article": (
        "relation_id", "event_id", "article_id", "classification",
        "match_confidence", "decision_rationale", "review_status", "created_at",
    ),
    "event_update": (
        "update_id", "event_id", "update_type", "reported_time", "fact_delta_json",
        "evidence_article_ids_json", "confidence_band", "verification_status",
    ),
    "claim": (
        "claim_id", "event_id", "article_id", "subject_id", "predicate",
        "object_value", "reported_time", "attribution", "verification_status",
    ),
    "entity": ("entity_id", "entity_type", "canonical_name", "created_at"),
    "entity_alias": ("alias_id", "entity_id", "alias", "language", "script", "created_at"),
    "evidence": (
        "evidence_id", "article_id", "evidence_type", "source_family",
        "independence_group", "excerpt_or_locator", "captured_at",
    ),
    "assessment": (
        "assessment_id", "event_id", "summary_of_known_facts", "uncertainties_json",
        "conflicts_json", "confidence_band", "assessed_at", "method_version",
    ),
    "event_operation": (
        "operation_id", "operation_type", "source_event_ids_json",
        "resulting_event_ids_json", "rationale", "created_at",
    ),
}

JSON_COLUMNS = {
    "raw_metadata_json", "primary_actor_ids_json", "location_ids_json",
    "fact_delta_json", "evidence_article_ids_json", "uncertainties_json",
    "conflicts_json", "source_event_ids_json", "resulting_event_ids_json",
}

ENUM_VALUES: dict[tuple[str, str], set[str]] = {
    ("article", "provenance"): {"direct", "proxy", "telegram", "search", "other"},
    ("event", "initial_status"): {"candidate", "ongoing", "paused", "concluded", "disputed"},
    ("event_article", "classification"): {
        "new_event", "duplicate", "substantive_update", "correction", "reaction",
    },
    ("event_article", "match_confidence"): {"high", "medium", "low", "uncertain"},
    ("event_article", "review_status"): {"unreviewed", "reviewed", "needs_review"},
    ("event_update", "update_type"): {"substantive_update", "correction", "reaction", "retraction"},
    ("event_update", "confidence_band"): {"high", "medium", "low", "uncertain"},
    ("event_update", "verification_status"): {
        "unverified", "partially_verified", "verified", "disputed", "retracted",
    },
    ("claim", "verification_status"): {
        "unverified", "partially_verified", "verified", "disputed", "retracted",
    },
    ("assessment", "confidence_band"): {"high", "medium", "low", "uncertain"},
    ("event_operation", "operation_type"): {"merge", "split"},
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS actor (
    actor_id TEXT PRIMARY KEY,
    actor_type TEXT NOT NULL CHECK(actor_type IN ('human','system','model')),
    display_label TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by_actor_id TEXT REFERENCES actor(actor_id)
);
CREATE TABLE IF NOT EXISTS transition_fact_path_registry (
    path_id TEXT PRIMARY KEY,
    subject_type TEXT NOT NULL,
    canonical_fact_path TEXT NOT NULL,
    normalization_version TEXT NOT NULL,
    rationale TEXT NOT NULL,
    created_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    created_at TEXT NOT NULL,
    UNIQUE(subject_type,canonical_fact_path,normalization_version)
);
CREATE TABLE IF NOT EXISTS transition_family_registry (
    family_key TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event(event_id),
    path_id TEXT NOT NULL REFERENCES transition_fact_path_registry(path_id),
    subject_id TEXT NOT NULL,
    normalization_version TEXT NOT NULL,
    created_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    created_at TEXT NOT NULL,
    UNIQUE(event_id,path_id,subject_id)
);
CREATE TABLE IF NOT EXISTS transition_state_registry (
    state_key TEXT PRIMARY KEY,
    family_key TEXT NOT NULL REFERENCES transition_family_registry(family_key),
    normalized_state_json TEXT NOT NULL,
    normalization_version TEXT NOT NULL,
    created_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    created_at TEXT NOT NULL,
    UNIQUE(family_key,normalized_state_json,normalization_version)
);

CREATE TABLE IF NOT EXISTS article (
    article_id TEXT PRIMARY KEY,
    canonical_url TEXT,
    original_url TEXT NOT NULL,
    title_original TEXT NOT NULL,
    title_normalized TEXT NOT NULL,
    source_id TEXT,
    source_name TEXT,
    source_family TEXT,
    language TEXT NOT NULL,
    published_at TEXT,
    first_seen_at TEXT,
    ingested_at TEXT NOT NULL,
    content_hash TEXT,
    text_fingerprint TEXT,
    syndication_parent_id TEXT,
    provenance TEXT CHECK (provenance IS NULL OR provenance IN ('direct','proxy','telegram','search','other')),
    raw_metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS event (
    event_id TEXT PRIMARY KEY,
    canonical_title TEXT NOT NULL,
    topic TEXT NOT NULL,
    event_type TEXT NOT NULL,
    initial_status TEXT NOT NULL CHECK (initial_status IN ('candidate','ongoing','paused','concluded','disputed')),
    first_seen_at TEXT,
    created_at TEXT NOT NULL,
    primary_actor_ids_json TEXT,
    location_ids_json TEXT
);

CREATE TABLE IF NOT EXISTS event_article (
    relation_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event(event_id),
    article_id TEXT NOT NULL REFERENCES article(article_id),
    classification TEXT NOT NULL CHECK (classification IN ('new_event','duplicate','substantive_update','correction','reaction')),
    match_confidence TEXT NOT NULL CHECK (match_confidence IN ('high','medium','low','uncertain')),
    decision_rationale TEXT NOT NULL,
    review_status TEXT NOT NULL CHECK (review_status IN ('unreviewed','reviewed','needs_review')),
    created_at TEXT NOT NULL,
    UNIQUE(event_id, article_id)
);

CREATE TABLE IF NOT EXISTS event_update (
    update_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event(event_id),
    update_type TEXT NOT NULL CHECK (update_type IN ('substantive_update','correction','reaction','retraction')),
    effective_time TEXT,
    reported_time TEXT NOT NULL,
    fact_delta_json TEXT NOT NULL,
    evidence_article_ids_json TEXT NOT NULL,
    confidence_band TEXT NOT NULL CHECK (confidence_band IN ('high','medium','low','uncertain')),
    verification_status TEXT NOT NULL CHECK (verification_status IN ('unverified','partially_verified','verified','disputed','retracted')),
    supersedes_update_id TEXT REFERENCES event_update(update_id)
);

CREATE TABLE IF NOT EXISTS entity (
    entity_id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_alias (
    alias_id TEXT PRIMARY KEY,
    entity_id TEXT NOT NULL REFERENCES entity(entity_id),
    alias TEXT NOT NULL,
    language TEXT NOT NULL,
    script TEXT NOT NULL,
    source_article_id TEXT REFERENCES article(article_id),
    valid_from TEXT,
    valid_to TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(entity_id, alias, language, script)
);

CREATE TABLE IF NOT EXISTS claim (
    claim_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event(event_id),
    article_id TEXT NOT NULL REFERENCES article(article_id),
    subject_id TEXT NOT NULL REFERENCES entity(entity_id),
    predicate TEXT NOT NULL,
    object_value TEXT NOT NULL,
    valid_time TEXT,
    reported_time TEXT NOT NULL,
    attribution TEXT NOT NULL,
    verification_status TEXT NOT NULL CHECK (verification_status IN ('unverified','partially_verified','verified','disputed','retracted')),
    UNIQUE(claim_id, event_id),
    FOREIGN KEY(event_id, article_id) REFERENCES event_article(event_id, article_id)
);

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT PRIMARY KEY,
    event_id TEXT,
    article_id TEXT NOT NULL REFERENCES article(article_id),
    claim_id TEXT,
    evidence_type TEXT NOT NULL,
    source_family TEXT NOT NULL,
    independence_group TEXT NOT NULL,
    excerpt_or_locator TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    CHECK (claim_id IS NULL OR event_id IS NOT NULL),
    FOREIGN KEY(event_id, article_id) REFERENCES event_article(event_id, article_id),
    FOREIGN KEY(claim_id, event_id) REFERENCES claim(claim_id, event_id)
);

CREATE TABLE IF NOT EXISTS assessment (
    assessment_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event(event_id),
    summary_of_known_facts TEXT NOT NULL,
    uncertainties_json TEXT NOT NULL,
    conflicts_json TEXT NOT NULL,
    confidence_band TEXT NOT NULL CHECK (confidence_band IN ('high','medium','low','uncertain')),
    assessed_at TEXT NOT NULL,
    method_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_operation (
    operation_id TEXT PRIMARY KEY,
    operation_type TEXT NOT NULL CHECK (operation_type IN ('merge','split')),
    source_event_ids_json TEXT NOT NULL,
    resulting_event_ids_json TEXT NOT NULL,
    rationale TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_event_article_article ON event_article(article_id);
CREATE INDEX IF NOT EXISTS idx_event_update_event_time ON event_update(event_id, reported_time);
CREATE INDEX IF NOT EXISTS idx_claim_event ON claim(event_id);
CREATE INDEX IF NOT EXISTS idx_evidence_independence ON evidence(independence_group);

CREATE TRIGGER IF NOT EXISTS claim_verification_fail_closed
BEFORE INSERT ON claim
WHEN NEW.verification_status IN ('verified','partially_verified')
BEGIN
    SELECT RAISE(ABORT, 'claim verification requires a supported scope and currently eligible qualifying evidence');
END;

CREATE TRIGGER IF NOT EXISTS event_update_verification_fail_closed
BEFORE INSERT ON event_update
WHEN NEW.verification_status IN ('verified','partially_verified')
BEGIN
    SELECT RAISE(ABORT, 'update verification requires a supported scope and currently eligible qualifying evidence');
END;

CREATE TRIGGER IF NOT EXISTS event_update_supersedes_same_event
BEFORE INSERT ON event_update
WHEN NEW.supersedes_update_id IS NOT NULL
AND NOT EXISTS (
    SELECT 1 FROM event_update
    WHERE update_id = NEW.supersedes_update_id AND event_id = NEW.event_id
)
BEGIN
    SELECT RAISE(ABORT, 'supersedes_update_id must belong to the same event');
END;

"""


SCHEMA_SQL += '''
CREATE TABLE IF NOT EXISTS event_update_t06_identity (
 update_id TEXT PRIMARY KEY REFERENCES event_update(update_id),
 time_precision TEXT NOT NULL CHECK(time_precision IN ('instant','hour','day')),
 source_timezone TEXT, normalized_fact_delta_hash TEXT NOT NULL,
 transition_family_key TEXT REFERENCES transition_family_registry(family_key),
 transition_state_key TEXT REFERENCES transition_state_registry(state_key), transition_instance_id TEXT,
 transition_classification TEXT NOT NULL CHECK(transition_classification IN ('transition','non_transition','unresolved')),
 target_update_id TEXT REFERENCES event_update(update_id),
 related_update_id TEXT REFERENCES event_update(update_id),
 replaces_voided_update_id TEXT REFERENCES event_update(update_id) CHECK(replaces_voided_update_id IS NULL OR replaces_voided_update_id <> update_id),
 CHECK ((transition_classification='transition' AND transition_family_key IS NOT NULL AND transition_state_key IS NOT NULL)
 OR (transition_classification IN ('non_transition','unresolved') AND transition_family_key IS NULL AND transition_state_key IS NULL))
);
CREATE TRIGGER IF NOT EXISTS t06_replaces_guard BEFORE INSERT ON event_update_t06_identity
WHEN NEW.replaces_voided_update_id IS NOT NULL
BEGIN
 SELECT RAISE(ABORT,'replaced record is not voided') WHERE NOT EXISTS (SELECT 1 FROM update_record_status_decision WHERE update_id=NEW.replaces_voided_update_id AND status='voided');
 SELECT RAISE(ABORT,'replacement must keep event, type and target') WHERE NOT EXISTS (
  SELECT 1 FROM event_update n JOIN event_update o ON o.update_id=NEW.replaces_voided_update_id
  JOIN event_update_t06_identity oi ON oi.update_id=o.update_id
  WHERE n.update_id=NEW.update_id AND n.event_id=o.event_id AND n.update_type=o.update_type
    AND oi.target_update_id IS NEW.target_update_id);
END;
CREATE TRIGGER IF NOT EXISTS t06_one_valid_identity BEFORE INSERT ON event_update_t06_identity
WHEN (SELECT update_type FROM event_update WHERE update_id=NEW.update_id) <> 'reaction'
BEGIN
 SELECT RAISE(ABORT,'active T06 identity already exists') WHERE EXISTS (
  SELECT 1 FROM event_update n JOIN event_update_t06_identity i
  JOIN event_update u ON u.update_id=i.update_id
  WHERE n.update_id=NEW.update_id AND u.event_id=n.event_id
    AND u.update_type=n.update_type AND u.effective_time=n.effective_time
    AND i.time_precision=NEW.time_precision
    AND i.source_timezone IS NEW.source_timezone
    AND i.normalized_fact_delta_hash=NEW.normalized_fact_delta_hash
    AND i.target_update_id IS NEW.target_update_id
    AND i.transition_classification=NEW.transition_classification
    AND i.transition_family_key IS NEW.transition_family_key
    AND i.transition_state_key IS NEW.transition_state_key
    AND i.transition_instance_id IS NEW.transition_instance_id
    AND NOT EXISTS (SELECT 1 FROM update_record_status_decision v
                    WHERE v.update_id=u.update_id AND v.status='voided')
 );
END;
CREATE TABLE IF NOT EXISTS event_update_review (
 review_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES event(event_id),
 proposed_update_type TEXT NOT NULL CHECK(proposed_update_type IN ('substantive_update','correction','reaction','retraction')),
 effective_time TEXT, time_precision TEXT CHECK(time_precision IS NULL OR time_precision IN ('instant','hour','day')),
 source_timezone TEXT, fact_delta_json TEXT NOT NULL, normalized_fact_delta_hash TEXT NOT NULL,
  transition_family_key TEXT REFERENCES transition_family_registry(family_key),
  transition_state_key TEXT REFERENCES transition_state_registry(state_key), transition_instance_id TEXT,
  transition_classification TEXT NOT NULL CHECK(transition_classification IN ('transition','non_transition','unresolved')),
 review_reason TEXT NOT NULL,
 time_issue TEXT NOT NULL CHECK(time_issue IN ('missing','conflicting','precision_unrepresentable','timezone_uncertain','near_or_overlapping_candidate','insufficient_time_to_distinguish_transitions','transition_mapping_unresolved','other')),
 related_update_id TEXT REFERENCES event_update(update_id), replaces_voided_update_id TEXT REFERENCES event_update(update_id), evidence_article_ids_json TEXT NOT NULL, created_at TEXT NOT NULL,
 CHECK ((transition_classification='transition' AND transition_family_key IS NOT NULL AND transition_state_key IS NOT NULL)
 OR (transition_classification IN ('non_transition','unresolved') AND transition_family_key IS NULL AND transition_state_key IS NULL))
);
CREATE TABLE IF NOT EXISTS event_update_review_decision (
 decision_id TEXT PRIMARY KEY, review_id TEXT NOT NULL REFERENCES event_update_review(review_id),
 decision_action TEXT NOT NULL CHECK(decision_action IN ('assert','supersede','revoke')),
 previous_decision_id TEXT REFERENCES event_update_review_decision(decision_id),
 revokes_decision_id TEXT REFERENCES event_update_review_decision(decision_id),
 outcome TEXT NOT NULL CHECK(outcome IN ('approved_new','merged_into_existing','rejected','needs_more_evidence')),
 existing_update_id TEXT REFERENCES event_update(update_id), resolved_effective_time TEXT,
 resolved_time_precision TEXT CHECK(resolved_time_precision IS NULL OR resolved_time_precision IN ('instant','hour','day')),
 resolved_source_timezone TEXT, resolved_transition_classification TEXT CHECK(resolved_transition_classification IS NULL OR resolved_transition_classification IN ('transition','non_transition')),
 resolved_transition_family_key TEXT REFERENCES transition_family_registry(family_key),
 resolved_transition_state_key TEXT REFERENCES transition_state_registry(state_key), transition_instance_id TEXT, created_update_id TEXT REFERENCES event_update(update_id),
 decided_by_actor_type TEXT NOT NULL CHECK(decided_by_actor_type='human'),
 decided_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id), rationale TEXT NOT NULL,
 evidence_article_ids_json TEXT NOT NULL, decided_at TEXT NOT NULL, UNIQUE(previous_decision_id)
);
CREATE TABLE IF NOT EXISTS update_decision (
 decision_id TEXT PRIMARY KEY, update_id TEXT NOT NULL REFERENCES event_update(update_id),
 decision_action TEXT NOT NULL CHECK(decision_action IN ('assert','supersede','revoke')),
 previous_decision_id TEXT REFERENCES update_decision(decision_id), revokes_decision_id TEXT REFERENCES update_decision(decision_id),
 publication_status TEXT NOT NULL CHECK(publication_status IN ('published','withheld')), interpretation_status TEXT,
 decided_by_actor_type TEXT NOT NULL CHECK(decided_by_actor_type IN ('human','system')),
 decided_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
 rationale TEXT NOT NULL, decided_at TEXT NOT NULL, UNIQUE(previous_decision_id)
);
CREATE TABLE IF NOT EXISTS update_record_status_decision (
 decision_id TEXT PRIMARY KEY, update_id TEXT NOT NULL UNIQUE REFERENCES event_update(update_id),
 status TEXT NOT NULL CHECK(status='voided'), decided_by_actor_type TEXT NOT NULL CHECK(decided_by_actor_type='human'),
 decided_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id), rationale TEXT NOT NULL, decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS update_relationship_decision (
 decision_id TEXT PRIMARY KEY, reaction_update_id TEXT NOT NULL REFERENCES event_update(update_id),
 decision_action TEXT NOT NULL CHECK(decision_action IN ('assert','supersede','revoke')),
 previous_decision_id TEXT REFERENCES update_relationship_decision(decision_id),
 revokes_decision_id TEXT REFERENCES update_relationship_decision(decision_id),
 action TEXT NOT NULL CHECK(action IN ('retain','detach','repoint')), related_update_id TEXT REFERENCES event_update(update_id),
 decided_by_actor_type TEXT NOT NULL CHECK(decided_by_actor_type='human'),
 decided_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id), rationale TEXT NOT NULL,
 evidence_article_ids_json TEXT NOT NULL, decided_at TEXT NOT NULL, UNIQUE(previous_decision_id),
 CHECK ((action IN ('retain','repoint') AND related_update_id IS NOT NULL) OR (action='detach' AND related_update_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_t06_replaces ON event_update_t06_identity(replaces_voided_update_id) WHERE replaces_voided_update_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_review_created ON event_update_review_decision(created_update_id) WHERE created_update_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_review_decision_root ON event_update_review_decision(review_id) WHERE previous_decision_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_update_decision_root ON update_decision(update_id) WHERE previous_decision_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_relationship_decision_root ON update_relationship_decision(reaction_update_id) WHERE previous_decision_id IS NULL;
CREATE TABLE IF NOT EXISTS event_update_review_evidence (
 review_id TEXT NOT NULL REFERENCES event_update_review(review_id), article_id TEXT NOT NULL REFERENCES article(article_id),
 created_at TEXT NOT NULL, PRIMARY KEY(review_id, article_id)
);
CREATE TABLE IF NOT EXISTS update_evidence (
 update_id TEXT NOT NULL REFERENCES event_update(update_id), article_id TEXT NOT NULL REFERENCES article(article_id),
 created_at TEXT NOT NULL, PRIMARY KEY(update_id, article_id)
);
CREATE TRIGGER IF NOT EXISTS t06_review_decision_actor_guard BEFORE INSERT ON event_update_review_decision
WHEN NOT EXISTS (SELECT 1 FROM actor WHERE actor_id=NEW.decided_by_actor_id AND actor_type='human')
BEGIN SELECT RAISE(ABORT,'review decision requires a registered human ACTOR'); END;
CREATE TRIGGER IF NOT EXISTS t06_update_decision_actor_guard BEFORE INSERT ON update_decision
WHEN NOT EXISTS (SELECT 1 FROM actor WHERE actor_id=NEW.decided_by_actor_id AND actor_type=NEW.decided_by_actor_type AND actor_type IN ('human','system'))
BEGIN SELECT RAISE(ABORT,'update decision actor type must match registered ACTOR'); END;
CREATE TRIGGER IF NOT EXISTS t06_status_decision_actor_guard BEFORE INSERT ON update_record_status_decision
WHEN NOT EXISTS (SELECT 1 FROM actor WHERE actor_id=NEW.decided_by_actor_id AND actor_type='human')
BEGIN SELECT RAISE(ABORT,'void decision requires a registered human ACTOR'); END;
CREATE TRIGGER IF NOT EXISTS t06_relationship_decision_actor_guard BEFORE INSERT ON update_relationship_decision
WHEN NOT EXISTS (SELECT 1 FROM actor WHERE actor_id=NEW.decided_by_actor_id AND actor_type='human')
BEGIN SELECT RAISE(ABORT,'relationship decision requires a registered human ACTOR'); END;
CREATE TRIGGER IF NOT EXISTS t06_transition_registry_guard
BEFORE INSERT ON event_update_t06_identity
WHEN NEW.transition_classification='transition'
AND NOT EXISTS (
 SELECT 1 FROM event_update u
 JOIN transition_family_registry f ON f.family_key=NEW.transition_family_key AND f.event_id=u.event_id
 JOIN transition_state_registry s ON s.state_key=NEW.transition_state_key AND s.family_key=f.family_key
 WHERE u.update_id=NEW.update_id
)
BEGIN SELECT RAISE(ABORT,'T06 transition keys must resolve through the human-approved registry for this event'); END;
CREATE TRIGGER IF NOT EXISTS t06_review_transition_registry_guard
BEFORE INSERT ON event_update_review
WHEN NEW.transition_classification='transition'
AND NOT EXISTS (
 SELECT 1 FROM transition_family_registry f
 JOIN transition_state_registry s ON s.state_key=NEW.transition_state_key AND s.family_key=f.family_key
 WHERE f.event_id=NEW.event_id AND f.family_key=NEW.transition_family_key
)
BEGIN SELECT RAISE(ABORT,'T06 review transition keys must resolve through the human-approved registry for this event'); END;
CREATE TRIGGER IF NOT EXISTS t06_review_decision_transition_registry_guard
BEFORE INSERT ON event_update_review_decision
WHEN NEW.resolved_transition_classification='transition'
AND NOT EXISTS (
 SELECT 1 FROM event_update_review r
 JOIN transition_family_registry f ON f.event_id=r.event_id AND f.family_key=NEW.resolved_transition_family_key
 JOIN transition_state_registry s ON s.family_key=f.family_key AND s.state_key=NEW.resolved_transition_state_key
 WHERE r.review_id=NEW.review_id
)
BEGIN SELECT RAISE(ABORT,'T06 review resolution transition keys must resolve through the human-approved registry'); END;
'''


IMMUTABLE_TABLES = tuple(TABLE_COLUMNS)
IMMUTABLE_TABLES += ("schema_meta", "actor", "transition_fact_path_registry", "transition_family_registry", "transition_state_registry", "event_update_t06_identity", "event_update_review", "event_update_review_decision", "update_decision", "update_record_status_decision", "update_relationship_decision", "update_evidence", "event_update_review_evidence")


class EventStore:
    """Small local SQLite ledger; all domain tables are append-only."""

    @staticmethod
    def _execute_schema_statements(script: str, connection: sqlite3.Connection) -> None:
        """Execute complete SQL statements inside the caller's explicit transaction."""
        pending = ""
        for line in script.splitlines():
            pending += line + "\n"
            if sqlite3.complete_statement(pending):
                statement = pending.strip()
                if statement:
                    connection.execute(statement)
                pending = ""
        if pending.strip():
            raise RuntimeError("Incomplete SQL statement in EventStore schema")

    def _integrity_checks_ok(self, connection: sqlite3.Connection) -> bool:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        return integrity is not None and str(integrity[0]) == "ok" and not foreign_key_errors

    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path.startswith(("http://", "https://")):
            raise ValueError("EventStore chỉ nhận đường dẫn SQLite cục bộ")
        connection = sqlite3.connect(self.path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA recursive_triggers = ON")
        connection.execute("PRAGMA busy_timeout = 3000")
        try:
            existing_objects = connection.execute(
                "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            ).fetchall()
            if existing_objects:
                meta_exists = any(row["type"] == "table" and row["name"] == "schema_meta" for row in existing_objects)
                if not meta_exists:
                    raise RuntimeError("Unversioned non-empty EventStore database rejected before DDL")
                columns = {row["name"] for row in connection.execute("PRAGMA table_info(schema_meta)")}
                if not {"key", "value"} <= columns:
                    raise RuntimeError("Malformed schema_meta rejected before DDL")
                version_row = connection.execute(
                    "SELECT value FROM schema_meta WHERE key = ?", ("schema_version",)
                ).fetchone()
                if version_row is None or str(version_row["value"]) != str(SCHEMA_VERSION):
                    found = "missing" if version_row is None else str(version_row["value"])
                    raise RuntimeError(
                        f"Unsupported EventStore schema version: {found}; expected {SCHEMA_VERSION}; no migration performed"
                    )
                required_columns = {
                    table: set(columns) for table, columns in TABLE_COLUMNS.items()
                }
                required_columns.update({
                    "event_update_t06_identity": {"update_id","time_precision","source_timezone","normalized_fact_delta_hash","transition_classification","transition_family_key","transition_state_key","transition_instance_id","target_update_id","related_update_id","replaces_voided_update_id"},
                    "event_update_review": {"review_id","source_timezone","review_reason","time_issue","transition_classification","transition_family_key","transition_state_key","transition_instance_id","replaces_voided_update_id"},
                    "event_update_review_decision": {"decision_id","review_id","decision_action","previous_decision_id","revokes_decision_id","outcome","resolved_source_timezone","decided_by_actor_type","created_update_id"},
                    "update_decision": {"decision_id","update_id","decision_action","previous_decision_id","revokes_decision_id","publication_status"},
                    "update_record_status_decision": {"decision_id","update_id","status"},
                    "update_relationship_decision": {"decision_id","reaction_update_id","decision_action","previous_decision_id","revokes_decision_id","action","related_update_id"},
                    "update_evidence": {"update_id","article_id","created_at"},
                    "event_update_review_evidence": {"review_id","article_id","created_at"},
                    "actor": {"actor_id","actor_type","display_label","created_at","created_by_actor_id"},
                    "transition_fact_path_registry": {"path_id","subject_type","canonical_fact_path","normalization_version","rationale","created_by_actor_id","created_at"},
                    "transition_family_registry": {"family_key","event_id","path_id","subject_id","normalization_version","created_by_actor_id","created_at"},
                    "transition_state_registry": {"state_key","family_key","normalized_state_json","normalization_version","created_by_actor_id","created_at"},
                })
                for table, expected_columns in required_columns.items():
                    actual_columns = {
                        row["name"] for row in connection.execute(f"PRAGMA table_info({table})")
                    }
                    if not expected_columns <= actual_columns:
                        raise RuntimeError(
                            f"Malformed schema v{SCHEMA_VERSION} rejected before DDL: {table} missing {sorted(expected_columns - actual_columns)}"
                        )
                expected_triggers = {
                    f"{table}_{suffix}"
                    for table in IMMUTABLE_TABLES
                    for suffix in ("no_update","no_delete")
                } | {"claim_verification_fail_closed", "event_update_verification_fail_closed", "t06_replaces_guard", "t06_one_valid_identity", "t06_transition_registry_guard", "t06_review_transition_registry_guard", "t06_review_decision_transition_registry_guard", "t06_review_decision_actor_guard", "t06_update_decision_actor_guard", "t06_status_decision_actor_guard", "t06_relationship_decision_actor_guard"}
                actual_triggers = {
                    row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='trigger'"
                    )
                }
                if not expected_triggers <= actual_triggers:
                    raise RuntimeError(
                        f"Malformed schema v{SCHEMA_VERSION} rejected before DDL: missing triggers {sorted(expected_triggers - actual_triggers)}"
                    )
                if connection.execute("PRAGMA foreign_key_check").fetchall():
                    raise RuntimeError(f"Malformed schema v{SCHEMA_VERSION} rejected before DDL: foreign-key violations")
            connection.execute("BEGIN IMMEDIATE")
            self._execute_schema_statements(SCHEMA_SQL, connection)
            for table in IMMUTABLE_TABLES:
                connection.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_update "
                    f"BEFORE UPDATE ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, 'append-only table: {table}'); END"
                )
                connection.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete "
                    f"BEFORE DELETE ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, 'append-only table: {table}'); END"
                )
            if not self._integrity_checks_ok(connection):
                raise RuntimeError("New EventStore schema failed integrity checks")
            if not existing_objects:
                connection.execute(
                    "INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
            connection.commit()
        except BaseException:
            if connection.in_transaction:
                connection.rollback()
            connection.close()
            raise
        self._writer = SQLiteWriteCoordinator.from_connection(
            connection,
            allowed_write_tables=(set(TABLE_COLUMNS) - {"event_operation"}) | {
                "actor",
                "event_update",
                "event_update_t06_identity",
                "update_decision",
                "event_update_review",
                "event_update_review_evidence",
                "event_update_review_decision",
                "update_evidence",
                "update_relationship_decision",
                "update_record_status_decision",
                "transition_fact_path_registry",
                "transition_family_registry",
                "transition_state_registry",
            },
        )

    @property
    def connection(self):
        """Read-only compatibility facade; writable SQLite connection stays private."""
        return self._writer.read_only_connection

    def close(self) -> None:
        if self._writer.batch_active:
            self._writer.rollback_batch()
        self._writer.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._writer.batch_active:
            if exc_type is None:
                self._writer.commit_batch()
            else:
                self._writer.rollback_batch()
        self.close()

    def register_actor(
        self, *, actor_id: str, actor_type: str, display_label: str,
        created_at: str, created_by_actor_id: str | None = None,
    ) -> None:
        """Register an immutable actor; the first row is the explicit bootstrap identity."""
        if self._writer.in_transaction:
            raise RuntimeError("actor registration cannot run inside an external transaction")
        if not all(isinstance(value, str) and value.strip() for value in (actor_id, actor_type, display_label)):
            raise ValueError("actor_id, actor_type and display_label are required")
        if actor_type not in {"human", "system", "model"}:
            raise ValueError("unsupported actor_type")
        try:
            parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("created_at must be timezone-aware ISO-8601") from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware ISO-8601")
        self._writer.begin()
        try:
            existing = self._writer.execute("SELECT * FROM actor WHERE actor_id=?", (actor_id,)).fetchone()
            if existing is not None:
                actual = (existing["actor_type"], existing["display_label"], existing["created_at"], existing["created_by_actor_id"])
                expected = (actor_type, display_label, created_at, created_by_actor_id)
                if actual != expected:
                    raise ValueError("actor_id is already registered with different immutable attributes")
                self._writer.commit_batch()
                return
            count = int(self._writer.execute("SELECT count(*) FROM actor").fetchone()[0])
            if count == 0 and created_by_actor_id is not None:
                raise ValueError("first actor must be the explicit bootstrap identity")
            if count > 0:
                if not created_by_actor_id:
                    raise ValueError("subsequent actor registration requires created_by_actor_id")
                creator = self._writer.execute(
                    "SELECT actor_type FROM actor WHERE actor_id=?", (created_by_actor_id,)
                ).fetchone()
                if creator is None or creator["actor_type"] not in {"human", "system"}:
                    raise ValueError("actor registrar must be a registered human or system actor")
            self._writer.execute(
                "INSERT INTO actor(actor_id,actor_type,display_label,created_at,created_by_actor_id) VALUES (?,?,?,?,?)",
                (actor_id, actor_type, display_label, created_at, created_by_actor_id),
            )
            self._writer.commit_batch()
        except BaseException:
            if self._writer.batch_active:
                self._writer.rollback_batch()
            raise

    def append(self, table: str, record: dict[str, Any]) -> None:
        """Insert one immutable row. Unknown tables/columns and invalid enums fail closed."""
        if table in CONTROLLED_WRITE_TABLES:
            raise ValueError(f"{table} is controlled by T06/A1 and cannot use the generic append API")
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Unsupported event-store table: {table}")
        if table == "claim" and record.get("verification_status") in {"verified", "partially_verified"}:
            raise ValueError(
                "claim verification requires a supported scope and currently eligible qualifying evidence"
            )
        if table == "event_update" and record.get("verification_status") in {"verified", "partially_verified"}:
            raise ValueError(
                "update verification requires a supported scope and currently eligible qualifying evidence"
            )
        if table == "evidence" and record.get("claim_id") is not None and not record.get("event_id"):
            raise ValueError("claim-linked evidence requires event_id")
        columns = TABLE_COLUMNS[table]
        unknown = set(record) - set(columns)
        if unknown:
            raise ValueError(f"Unknown {table} columns: {sorted(unknown)}")
        missing = [name for name in REQUIRED_FIELDS[table] if record.get(name) is None]
        if missing:
            raise ValueError(f"Missing required {table} fields: {missing}")
        # Validate JSON references before inserting; JSON alone is not a relational constraint.
        if table == "event_update":
            evidence_ids = record.get("evidence_article_ids_json", [])
            if isinstance(evidence_ids, str):
                evidence_ids = json.loads(evidence_ids)
            if not isinstance(evidence_ids, list) or any(
                not isinstance(article_id, str) or not article_id for article_id in evidence_ids
            ):
                raise ValueError("event_update.evidence_article_ids_json must be a list of article IDs")
            if len(evidence_ids) != len(set(evidence_ids)):
                raise ValueError("event_update evidence article IDs must be unique")
            for article_id in evidence_ids:
                linked = self._writer.execute(
                    "SELECT 1 FROM event_article WHERE event_id = ? AND article_id = ?",
                    (record["event_id"], article_id),
                ).fetchone()
                if linked is None:
                    raise ValueError(
                        f"event_update evidence article {article_id} is not linked to event {record['event_id']}"
                    )
        elif table == "event_operation":
            for field in ("source_event_ids_json", "resulting_event_ids_json"):
                ids = record.get(field, [])
                if isinstance(ids, str):
                    ids = json.loads(ids)
                if not isinstance(ids, list) or not ids or any(
                    not isinstance(event_id, str) or not event_id for event_id in ids
                ):
                    raise ValueError(f"event_operation.{field} must be a non-empty list of event IDs")
                if len(ids) != len(set(ids)):
                    raise ValueError(f"event_operation.{field} must contain unique event IDs")
                for event_id in ids:
                    exists = self._writer.execute(
                        "SELECT 1 FROM event WHERE event_id = ?", (event_id,)
                    ).fetchone()
                    if exists is None:
                        raise ValueError(
                            f"event_operation references unknown event ID: {event_id}"
                        )

        values: list[Any] = []
        for column in columns:
            value = record.get(column)
            allowed = ENUM_VALUES.get((table, column))
            if value is not None and allowed is not None and value not in allowed:
                raise ValueError(f"Invalid {table}.{column}: {value}")
            if value is not None and column in JSON_COLUMNS:
                if isinstance(value, str):
                    try:
                        json.loads(value)
                    except json.JSONDecodeError as error:
                        raise ValueError(f"Invalid JSON in {table}.{column}") from error
                else:
                    value = json.dumps(value, ensure_ascii=False, sort_keys=True)
            values.append(value)
        placeholders = ", ".join("?" for _ in columns)
        names = ", ".join(columns)
        owns_transaction = not self._writer.batch_active
        if owns_transaction:
            self._writer.begin()
        try:
            self._writer.execute(
                f"INSERT INTO {table} ({names}) VALUES ({placeholders})",
                values,
            )
            if owns_transaction:
                self._writer.commit_batch()
        except BaseException:
            if owns_transaction and self._writer.batch_active:
                self._writer.rollback_batch()
            raise

    def append_batch(self, records: list[tuple[str, dict[str, Any]]]) -> None:
        """Append multiple rows atomically; any validation/SQL error rolls back the batch."""
        if self._writer.in_transaction:
            raise RuntimeError("append_batch cannot run inside an existing transaction")
        blocked = sorted({table for table, _ in records if table in CONTROLLED_WRITE_TABLES})
        if blocked:
            raise ValueError(f"T06/A1-controlled tables cannot use generic append_batch: {blocked}")
        self._writer.begin()
        try:
            for table, record in records:
                self.append(table, record)
            self._writer.commit_batch()
        except BaseException:
            if self._writer.batch_active:
                self._writer.rollback_batch()
            raise

    def rows(self, table: str) -> list[dict[str, Any]]:
        """Read rows from a known domain table; no arbitrary SQL is accepted."""
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Unsupported event-store table: {table}")
        result = self._writer.execute(f"SELECT * FROM {table}").fetchall()
        return [dict(row) for row in result]

    def count(self, table: str) -> int:
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Unsupported event-store table: {table}")
        row = self._writer.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
        return int(row["n"])

    def integrity_check(self) -> str:
        row = self._writer.execute("PRAGMA integrity_check").fetchone()
        return str(row[0])

    def foreign_key_check(self) -> list[dict[str, Any]]:
        rows = self._writer.execute("PRAGMA foreign_key_check").fetchall()
        return [dict(row) for row in rows]

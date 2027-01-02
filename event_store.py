"""Offline, append-only SQLite store for Newsbot Event Update Engine v0.1.

This module is deliberately not imported by bot.py and has no network, AI,
Telegram, workflow, secret, or production-state dependencies.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import event_store_ledger as ledger
from event_store_a1_schema import (
    A1_ASSIGNMENT_TRIGGERS,
    A1_DECISION_SQL,
    A1_DECISION_TABLES,
    A1_EVENT_VIEW_SQL,
    A1_FACT_SQL,
    A1_FACT_TABLES,
    A1_VIEW_SQL,
)
from event_store_text import (
    ALIAS_KEY_VERSION,
    normalize_alias_key,
    validate_language_tag,
    validate_script,
)
from event_store_write import LedgerBinding, SQLiteWriteCoordinator, TrustedActorContext

SCHEMA_VERSION = 8

# Typed T06 decision extension tables -> (decision_type, subject_type, subject column).
# Each extension row must match one canonical ledger decision_record (§4, D3).
T06_DECISION_TABLES: dict[str, tuple[str, str, str]] = {
    "update_decision": ("update_publication", "update_publication", "update_id"),
    "update_record_status_decision": ("update_record_status", "update_record_status", "update_id"),
    "update_relationship_decision": ("update_relationship", "update_relationship", "reaction_update_id"),
    "event_update_review_decision": ("event_update_review", "event_update_review", "review_id"),
}

# These tables are governed by T06 review/decision APIs or deferred A1 operation gates.
# Generic append APIs must never be an alternate write path around those invariants.
CONTROLLED_WRITE_TABLES = frozenset({
    "event_update", "event_operation", "event_update_t06_identity",
    "event_update_review", "event_update_review_evidence", "event_update_review_decision",
    "update_decision", "update_record_status_decision", "update_relationship_decision",
    "update_evidence", "assessment", "assessment_input",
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
        "alias_id", "entity_id", "alias", "alias_normalized", "language", "script",
        "source_article_id", "source_evidence_id", "valid_from", "valid_to", "recorded_at", "created_at",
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

# Logical API table -> physical table. ``event`` is the read-only projection view (spec §3.3);
# immutable creation snapshots live in ``event_identity``.
PHYSICAL_TABLE: dict[str, str] = {"event": "event_identity"}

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

CREATE TABLE IF NOT EXISTS transition_fact_path_registry (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    family_key TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event_identity(event_id),
    path_id TEXT NOT NULL REFERENCES transition_fact_path_registry(path_id),
    subject_id TEXT NOT NULL,
    normalization_version TEXT NOT NULL,
    created_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    created_at TEXT NOT NULL,
    UNIQUE(event_id,path_id,subject_id)
);
CREATE TABLE IF NOT EXISTS transition_state_registry (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    state_key TEXT PRIMARY KEY,
    family_key TEXT NOT NULL REFERENCES transition_family_registry(family_key),
    normalized_state_json TEXT NOT NULL,
    normalization_version TEXT NOT NULL,
    created_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    created_at TEXT NOT NULL,
    UNIQUE(family_key,normalized_state_json,normalization_version)
);

CREATE TABLE IF NOT EXISTS article (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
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

CREATE TABLE IF NOT EXISTS event_identity (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    relation_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event_identity(event_id),
    article_id TEXT NOT NULL REFERENCES article(article_id),
    classification TEXT NOT NULL CHECK (classification IN ('new_event','duplicate','substantive_update','correction','reaction')),
    match_confidence TEXT NOT NULL CHECK (match_confidence IN ('high','medium','low','uncertain')),
    decision_rationale TEXT NOT NULL,
    review_status TEXT NOT NULL CHECK (review_status IN ('unreviewed','reviewed','needs_review')),
    created_at TEXT NOT NULL,
    UNIQUE(event_id, article_id)
);

CREATE TABLE IF NOT EXISTS event_update (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    update_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event_identity(event_id),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    entity_id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_alias (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    alias_id TEXT PRIMARY KEY,
    entity_id TEXT NOT NULL REFERENCES entity(entity_id),
    alias TEXT NOT NULL CHECK(length(trim(alias)) > 0),
    alias_normalized TEXT NOT NULL CHECK(length(trim(alias_normalized)) > 0),
    language TEXT NOT NULL CHECK(length(trim(language)) > 0),
    script TEXT NOT NULL CHECK(length(trim(script)) > 0),
    source_article_id TEXT REFERENCES article(article_id),
    source_evidence_id TEXT REFERENCES evidence(evidence_id),
    valid_from TEXT,
    valid_to TEXT,
    recorded_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(entity_id, alias, language, script)
);

CREATE TABLE IF NOT EXISTS claim (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    claim_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event_identity(event_id),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    assessment_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event_identity(event_id),
    summary_of_known_facts TEXT NOT NULL,
    uncertainties_json TEXT NOT NULL,
    conflicts_json TEXT NOT NULL,
    confidence_band TEXT NOT NULL CHECK (confidence_band IN ('high','medium','low','uncertain')),
    assessed_at TEXT NOT NULL,
    method_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_operation (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 review_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES event_identity(event_id),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 decision_id TEXT PRIMARY KEY REFERENCES decision_record(decision_id), review_id TEXT NOT NULL REFERENCES event_update_review(review_id),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 decision_id TEXT PRIMARY KEY REFERENCES decision_record(decision_id), update_id TEXT NOT NULL REFERENCES event_update(update_id),
 decision_action TEXT NOT NULL CHECK(decision_action IN ('assert','supersede','revoke')),
 previous_decision_id TEXT REFERENCES update_decision(decision_id), revokes_decision_id TEXT REFERENCES update_decision(decision_id),
 publication_status TEXT NOT NULL CHECK(publication_status IN ('published','withheld')), interpretation_status TEXT,
 decided_by_actor_type TEXT NOT NULL CHECK(decided_by_actor_type IN ('human','system')),
 decided_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
 rationale TEXT NOT NULL, decided_at TEXT NOT NULL, UNIQUE(previous_decision_id)
);
CREATE TABLE IF NOT EXISTS update_record_status_decision (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 decision_id TEXT PRIMARY KEY REFERENCES decision_record(decision_id), update_id TEXT NOT NULL UNIQUE REFERENCES event_update(update_id),
 status TEXT NOT NULL CHECK(status='voided'), decided_by_actor_type TEXT NOT NULL CHECK(decided_by_actor_type='human'),
 decided_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id), rationale TEXT NOT NULL, decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS update_relationship_decision (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 decision_id TEXT PRIMARY KEY REFERENCES decision_record(decision_id), reaction_update_id TEXT NOT NULL REFERENCES event_update(update_id),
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
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 review_id TEXT NOT NULL REFERENCES event_update_review(review_id), article_id TEXT NOT NULL REFERENCES article(article_id),
 created_at TEXT NOT NULL, PRIMARY KEY(review_id, article_id)
);
CREATE TABLE IF NOT EXISTS update_evidence (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
 update_id TEXT NOT NULL REFERENCES event_update(update_id), article_id TEXT NOT NULL REFERENCES article(article_id),
 created_at TEXT NOT NULL,
 update_evidence_id TEXT GENERATED ALWAYS AS ('UEV:' || update_id || ':' || article_id) STORED UNIQUE,
 PRIMARY KEY(update_id, article_id)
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



def _decision_match_trigger(table: str, decision_type: str, subject_type: str, subject_column: str) -> str:
    chain = (
        "AND d.decision_action='assert' AND d.previous_decision_id IS NULL AND d.revokes_decision_id IS NULL"
        if table == "update_record_status_decision" else
        "AND d.decision_action=NEW.decision_action AND d.previous_decision_id IS NEW.previous_decision_id "
        "AND d.revokes_decision_id IS NEW.revokes_decision_id"
    )
    return (
        f"CREATE TRIGGER IF NOT EXISTS {table}_matches_record BEFORE INSERT ON {table}\n"
        "WHEN NOT EXISTS (SELECT 1 FROM decision_record d WHERE d.decision_id=NEW.decision_id "
        f"AND d.ledger_seq=NEW.ledger_seq AND d.decision_table='{table}' AND d.decision_type='{decision_type}' "
        f"AND d.subject_type='{subject_type}' AND d.subject_id=NEW.{subject_column} {chain} "
        "AND d.decided_by_actor_id=NEW.decided_by_actor_id AND d.decided_at=NEW.decided_at "
        "AND d.rationale=NEW.rationale)\n"
        f"BEGIN SELECT RAISE(ABORT,'{table} must match its canonical decision_record'); END;\n"
    )


SCHEMA_SQL += "".join(
    _decision_match_trigger(table, *spec) for table, spec in T06_DECISION_TABLES.items()
)

IMMUTABLE_TABLES = tuple(PHYSICAL_TABLE.get(name, name) for name in TABLE_COLUMNS)
IMMUTABLE_TABLES += ("schema_meta", "actor", "transition_fact_path_registry", "transition_family_registry", "transition_state_registry", "event_update_t06_identity", "event_update_review", "event_update_review_decision", "update_decision", "update_record_status_decision", "update_relationship_decision", "update_evidence", "event_update_review_evidence")
IMMUTABLE_TABLES += A1_FACT_TABLES + tuple(A1_DECISION_TABLES)

# The logical EVENT record is a read-only projection (spec §3.3, D8): no direct write of any kind.
EVENT_VIEW_GUARDS = "".join(
    f"CREATE TRIGGER IF NOT EXISTS event_no_{op.lower()} INSTEAD OF {op} ON event "
    f"BEGIN SELECT RAISE(ABORT, 'event is a read-only projection of event_identity'); END;\n"
    for op in ("INSERT", "UPDATE", "DELETE")
)
A1_SQL = A1_FACT_SQL + A1_DECISION_SQL + A1_ASSIGNMENT_TRIGGERS + A1_VIEW_SQL + A1_EVENT_VIEW_SQL + EVENT_VIEW_GUARDS
A1_ALL_DECISION_TABLES = tuple(T06_DECISION_TABLES) + tuple(A1_DECISION_TABLES)


class _CreatedConcurrently(Exception):
    """Another process created objects between the pre-DDL read and our write lock."""


# Cột thời gian của API append chung: bắt buộc có múi giờ, lưu dạng UTC "Z". Dòng cũ không bị sửa.
_UTC_COLUMNS: dict[str, tuple[str, ...]] = {
    "article": ("published_at", "first_seen_at", "ingested_at"),
    "event": ("first_seen_at", "created_at"),
    "event_article": ("created_at",),
    "claim": ("reported_time",),
    "entity": ("created_at",),
    "entity_alias": ("valid_from", "valid_to", "recorded_at", "created_at"),
    "evidence": ("captured_at",),
    "assessment": ("assessed_at",),
}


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

    def __init__(
        self, path: str | Path, *, actor_context: TrustedActorContext | None = None,
        clock: Callable[[], str] | None = None, busy_timeout_ms: int = 3000,
    ):
        """Open or create a schema-v8 store.

        ``busy_timeout_ms`` bounds how long a statement waits for another connection's lock (default 3000,
        unchanged for every existing caller); a host that must not stall, such as the shadow ingest, passes less.

        Writes require ``actor_context`` from the trusted host; without it the
        store is read-only and every write fails closed.
        """
        self.path = str(path)
        if self.path.startswith(("http://", "https://")):
            raise ValueError("EventStore chỉ nhận đường dẫn SQLite cục bộ")
        if isinstance(busy_timeout_ms, bool) or not isinstance(busy_timeout_ms, int) or not 0 <= busy_timeout_ms <= 60000:
            raise ValueError("busy_timeout_ms must be an int in 0..60000")
        connection = sqlite3.connect(self.path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA recursive_triggers = ON")
        connection.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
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
                    PHYSICAL_TABLE.get(table, table): set(columns) | {"ledger_seq"}
                    for table, columns in TABLE_COLUMNS.items()
                }
                required_columns.update({
                    "event_update_t06_identity": {"update_id","time_precision","source_timezone","normalized_fact_delta_hash","transition_classification","transition_family_key","transition_state_key","transition_instance_id","target_update_id","related_update_id","replaces_voided_update_id"},
                    "event_update_review": {"review_id","source_timezone","review_reason","time_issue","transition_classification","transition_family_key","transition_state_key","transition_instance_id","replaces_voided_update_id"},
                    "event_update_review_decision": {"decision_id","review_id","decision_action","previous_decision_id","revokes_decision_id","outcome","resolved_source_timezone","decided_by_actor_type","created_update_id"},
                    "update_decision": {"decision_id","update_id","decision_action","previous_decision_id","revokes_decision_id","publication_status"},
                    "update_record_status_decision": {"decision_id","update_id","status"},
                    "update_relationship_decision": {"decision_id","reaction_update_id","decision_action","previous_decision_id","revokes_decision_id","action","related_update_id"},
                    "update_evidence": {"update_id","article_id","created_at","update_evidence_id"},
                    "article_identity": {"identity_id","article_id","identity_type","identity_value","normalization_version","observed_at"},
                    "event_candidate_decision": {"candidate_record_id","input_article_id","candidate_event_id","retrieval_method","retrieval_version","matching_dimensions_json","score","rationale","created_at"},
                    "relation_identity": {"relation_id","relation_kind","created_at"},
                    "event_evidence_eligibility": {"eligibility_id","relation_id","created_at"},
                    "claim_evidence_link": {"link_id","claim_id","evidence_id","created_at","linker_version"},
                    "assessment_input": {"input_id","assessment_id","input_type","input_ref_id"},
                    "event_object_assignment": {"assignment_id","object_type","object_id","origin_event_id","assigned_event_id","operation_id","previous_assignment_id","assigned_at"},
                    **{table: {"decision_id","decision_action","previous_decision_id","revokes_decision_id","decided_by_actor_id","decided_at","rationale","method_version"} for table in A1_DECISION_TABLES},
                    "event_update_review_evidence": {"review_id","article_id","created_at"},
                    "transition_fact_path_registry": {"path_id","subject_type","canonical_fact_path","normalization_version","rationale","created_by_actor_id","created_at"},
                    "transition_family_registry": {"family_key","event_id","path_id","subject_id","normalization_version","created_by_actor_id","created_at"},
                    "transition_state_registry": {"state_key","family_key","normalized_state_json","normalization_version","created_by_actor_id","created_at"},
                })
                for expected_columns in required_columns.values():
                    expected_columns.add("ledger_seq")
                for table, expected_columns in required_columns.items():
                    actual_columns = {
                        row["name"] for row in connection.execute(f"PRAGMA table_xinfo({table})")
                    }
                    if not expected_columns <= actual_columns:
                        raise RuntimeError(
                            f"Malformed schema v{SCHEMA_VERSION} rejected before DDL: {table} missing {sorted(expected_columns - actual_columns)}"
                        )
                ledger.validate_ledger_schema(connection)
                expected_triggers = {
                    f"{table}_{suffix}"
                    for table in IMMUTABLE_TABLES
                    for suffix in ("no_update","no_delete")
                } | {"claim_verification_fail_closed", "event_update_verification_fail_closed", "t06_replaces_guard", "t06_one_valid_identity", "t06_transition_registry_guard", "t06_review_transition_registry_guard", "t06_review_decision_transition_registry_guard", "t06_review_decision_actor_guard", "t06_update_decision_actor_guard", "t06_status_decision_actor_guard", "t06_relationship_decision_actor_guard"} | {
                    f"{table}_matches_record" for table in A1_ALL_DECISION_TABLES
                } | {
                    f"{table}_human_actor" for table in A1_DECISION_TABLES
                } | {
                    "event_no_insert", "event_no_update", "event_no_delete", "article_syndication_parent_guard",
                    "claim_evidence_link_same_event", "assessment_input_same_batch", "assessment_input_same_event",
                    "event_article_needs_relation_identity", "assign_event_article_relation", "assign_claim",
                    "assign_event_update", "assign_assessment", "assign_evidence_eligibility",
                }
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
            if not existing_objects and connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
            ).fetchone() is not None:
                raise _CreatedConcurrently
            # DB tạo trước 16/12/2026 còn view `event` cũ (last_updated_at = MAX theo chuỗi);
            # CREATE VIEW IF NOT EXISTS không thay nó, nên xóa để SCHEMA_SQL tạo lại (kèm trigger event_no_*).
            old_view = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='view' AND name='event'"
            ).fetchone()
            if old_view is not None and "julianday(decided_at) DESC" not in (old_view[0] or ""):
                connection.execute("DROP VIEW event")
            self._execute_schema_statements(ledger.LEDGER_SCHEMA, connection)
            self._execute_schema_statements(SCHEMA_SQL, connection)
            self._execute_schema_statements(A1_SQL, connection)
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
            # Additive and idempotent: also back-fills the guard on v8 files created before it existed.
            ledger.install_replace_guards(connection)
            unguarded = ledger.missing_replace_guards(connection)
            if unguarded:
                raise RuntimeError(f"EventStore schema lacks REPLACE guards on {unguarded}")
            if not self._integrity_checks_ok(connection):
                raise RuntimeError("New EventStore schema failed integrity checks")
            if not existing_objects:
                connection.execute(
                    "INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
            connection.commit()
        except _CreatedConcurrently:
            connection.rollback()
            connection.close()
            # Mở lại từ đầu để DB vừa xuất hiện đi qua đủ kiểm tra của một DB có sẵn.
            self.__init__(path, actor_context=actor_context, clock=clock, busy_timeout_ms=busy_timeout_ms)
            return
        except BaseException:
            if connection.in_transaction:
                connection.rollback()
            connection.close()
            raise
        binding = LedgerBinding(actor_context=actor_context) if clock is None else LedgerBinding(
            actor_context=actor_context, clock=clock
        )
        self._writer = SQLiteWriteCoordinator.from_connection(
            connection,
            busy_timeout_ms=busy_timeout_ms,
            ledger_binding=binding,
            allowed_write_tables=({PHYSICAL_TABLE.get(t, t) for t in TABLE_COLUMNS} - {"event_operation"}) | set(A1_FACT_TABLES) | set(A1_DECISION_TABLES) | {
                "actor",
                ledger.ELIGIBILITY_TABLE,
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
        try:
            if self._writer.batch_active:
                self._writer.rollback_batch()
        except RuntimeError:
            return
        self._writer.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if self._writer.batch_active:
                if exc_type is None:
                    self._writer.commit_batch()
                else:
                    self._writer.rollback_batch()
        except RuntimeError:
            return
        self.close()

    @property
    def actor_id(self) -> str | None:
        """Trusted principal for writes through this handle (None = read-only)."""
        return self._writer.actor_id

    def bootstrap(
        self, *, actor_type: str, display_label: str, created_at: str, capabilities: Iterable[str] = (),
    ) -> int:
        """Provision the trusted context's identity as the first ACTOR (ledger sequence 1).

        The bootstrap actor receives ledger.append, actor.register and
        decision:actor_eligibility plus ``capabilities``. Being first grants
        nothing by itself: this is allowed only for the host-supplied context
        on an empty registry.
        """
        return self._writer.bootstrap_ledger(
            actor_type=actor_type, display_label=display_label, created_at=created_at,
            capabilities=capabilities,
        )

    @staticmethod
    def _require_aware(value: str, field: str) -> None:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError(f"{field} must be timezone-aware ISO-8601") from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"{field} must be timezone-aware ISO-8601")

    def _grant(self, *, actor_id: str, capabilities: Iterable[str], eligible: bool,
               decided_at: str, rationale: str, batch_tag: str) -> None:
        granter = self._writer.actor_id
        assert granter is not None
        seq = self._writer._ledger_seq_for(None)
        for index, capability in enumerate(dict.fromkeys(capabilities)):
            item = ledger.eligibility_decision(
                _ReadAdapter(self._writer), decision_id=f"ELIG:{seq}:{batch_tag}:{index}", granted_by=granter,
                actor_id=actor_id, capability=capability, eligible=eligible, decided_at=decided_at,
                rationale=rationale,
            )
            self._writer._record_decision(None, item)
            ledger.write_eligibility(self._writer, seq, item)

    def register_actor(
        self, *, actor_id: str, actor_type: str, display_label: str,
        created_at: str, created_by_actor_id: str | None = None,
        capabilities: Iterable[str] = (),
    ) -> None:
        """Register an immutable ACTOR identity as one ledger batch.

        On an empty registry this is the bootstrap of the trusted context's own
        identity. Afterwards the registrar is always the trusted context actor
        (it must hold actor.register); ``capabilities`` are granted in the same
        batch (requires decision:actor_eligibility).
        """
        if self._writer.in_transaction:
            raise RuntimeError("actor registration cannot run inside an external transaction")
        if not all(isinstance(value, str) and value.strip() for value in (actor_id, actor_type, display_label)):
            raise ValueError("actor_id, actor_type and display_label are required")
        if actor_type not in {"human", "system", "model"}:
            raise ValueError("unsupported actor_type")
        self._require_aware(created_at, "created_at")
        caps = tuple(capabilities)
        count_row = self._writer.read_one("SELECT count(*) FROM actor")
        empty = count_row is not None and count_row[0] == 0
        if empty:
            if created_by_actor_id is not None:
                raise ValueError("first actor must be the explicit bootstrap identity")
            if actor_id != self._writer.actor_id:
                raise PermissionError("bootstrap may only register the trusted context's own identity")
            self.bootstrap(actor_type=actor_type, display_label=display_label, created_at=created_at, capabilities=caps)
            return
        registrar = self._writer.actor_id
        if created_by_actor_id is None:
            raise ValueError("subsequent actor registration requires created_by_actor_id")
        if registrar is None or created_by_actor_id != registrar:
            raise PermissionError("actor registrar must be the trusted context actor (no delegation)")
        self._writer.begin(entry_type="actor.register")
        try:
            existing = self._writer.execute("SELECT * FROM actor WHERE actor_id=?", (actor_id,)).fetchone()
            if existing is not None:
                actual = (existing["actor_type"], existing["display_label"], existing["created_at"], existing["created_by_actor_id"])
                expected = (actor_type, display_label, created_at, created_by_actor_id)
                if actual != expected:
                    raise ValueError("actor_id is already registered with different immutable attributes")
                self._writer.commit_batch()
                return
            creator = self._writer.execute(
                "SELECT actor_type FROM actor WHERE actor_id=?", (created_by_actor_id,)
            ).fetchone()
            if creator is None or creator["actor_type"] not in {"human", "system"}:
                raise ValueError("actor registrar must be a registered human or system actor")
            self._writer.execute(
                "INSERT INTO actor(actor_id,actor_type,display_label,created_at,created_by_actor_id,ledger_seq) VALUES (?,?,?,?,?,?)",
                (actor_id, actor_type, display_label, created_at, created_by_actor_id, self._writer._ledger_seq_for(None)),
            )
            if caps:
                self._grant(actor_id=actor_id, capabilities=caps, eligible=True, decided_at=created_at,
                            rationale="Eligibility granted at registration", batch_tag="reg")
            self._writer.commit_batch()
        except BaseException:
            if self._writer.batch_active:
                self._writer.rollback_batch()
            raise

    def set_actor_eligibility(
        self, *, actor_id: str, capabilities: Iterable[str], eligible: bool, decided_at: str, rationale: str,
    ) -> None:
        """Append eligibility decisions (grant, revoke or reinstate); never mutates ACTOR."""
        caps = tuple(capabilities)
        if not caps:
            raise ValueError("at least one capability is required")
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError("rationale is required")
        self._require_aware(decided_at, "decided_at")
        self._writer.begin(entry_type="actor.eligibility")
        try:
            if self._writer.execute("SELECT 1 FROM actor WHERE actor_id=?", (actor_id,)).fetchone() is None:
                raise ValueError("unknown actor")
            self._grant(actor_id=actor_id, capabilities=caps, eligible=eligible, decided_at=decided_at,
                        rationale=rationale, batch_tag="set")
            self._writer.commit_batch()
        except BaseException:
            if self._writer.batch_active:
                self._writer.rollback_batch()
            raise

    def is_eligible_as_of(self, actor_id: str, capability: str, as_of_ledger_seq: int) -> bool:
        """Eligibility as recorded at a past ledger sequence; later decisions are invisible."""
        return ledger.is_eligible_as_of(self._writer.read_only_connection, actor_id, capability, as_of_ledger_seq)

    def is_eligible(self, actor_id: str, capability: str) -> bool:
        """Current eligibility head (read outside any write batch)."""
        row = self._writer.read_one(f"SELECT {ledger.eligible_sql('?', '?')}", (actor_id, capability))
        return row is not None and bool(row[0])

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
        record = dict(record)
        if table == "entity_alias":
            # Original text is stored untouched; the NFC lookup key is derived, never accepted blindly.
            key = normalize_alias_key(record.get("alias"))  # type: ignore[arg-type]
            if record.get("alias_normalized") not in (None, key):
                raise ValueError(f"entity_alias.alias_normalized must equal the {ALIAS_KEY_VERSION} key")
            record["alias_normalized"] = key
            record.setdefault("recorded_at", record.get("created_at"))
            validate_script(record.get("script"))  # type: ignore[arg-type]
            if record.get("source_article_id") is None and record.get("source_evidence_id") is None:
                raise ValueError("entity_alias requires source_article_id and/or source_evidence_id provenance")
        missing = [name for name in REQUIRED_FIELDS[table] if record.get(name) is None]
        if missing:
            raise ValueError(f"Missing required {table} fields: {missing}")
        for column in _UTC_COLUMNS.get(table, ()):
            if record.get(column) is not None:
                record[column] = ledger.utc_timestamp(record[column], f"{table}.{column}")
        if table in {"article", "entity_alias"}:
            validate_language_tag(record["language"], f"{table}.language")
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
                        "SELECT 1 FROM event_identity WHERE event_id = ?", (event_id,)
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
        placeholders = ", ".join("?" for _ in (*columns, "ledger_seq"))
        names = ", ".join((*columns, "ledger_seq"))
        physical = PHYSICAL_TABLE.get(table, table)
        owns_transaction = not self._writer.batch_active
        if owns_transaction:
            self._writer.begin(entry_type="event_store.append")
        try:
            seq = self._writer._ledger_seq_for(None)
            if table == "event_article":
                self._writer.execute(
                    "INSERT INTO relation_identity(relation_id,relation_kind,created_at,ledger_seq) VALUES (?,?,?,?)",
                    (record["relation_id"], "origin", record["created_at"], seq),
                )
            self._writer.execute(
                f"INSERT INTO {physical} ({names}) VALUES ({placeholders})", (*values, seq),
            )
            if table == "event_article":
                # Exactly one eligibility root per relation identity (§3.5); decisions come later.
                self._writer.execute(
                    "INSERT INTO event_evidence_eligibility(eligibility_id,relation_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                    ("ELIG:" + record["relation_id"], record["relation_id"], record["created_at"], seq),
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
        self._writer.begin(entry_type="event_store.append_batch")
        try:
            for table, record in records:
                self.append(table, record)
            self._writer.commit_batch()
        except BaseException:
            if self._writer.batch_active:
                self._writer.rollback_batch()
            raise

    def append_article_with_identities(self, article: dict[str, Any], identities: list[dict[str, Any]]) -> None:
        """Insert an article and its already-validated identity keys in ONE batch (one ``ledger_seq``).

        Called by ``A1Ledger.ingest_article``; any error (including a duplicate identity key) rolls the whole
        batch back, so an article can never exist without its identities because of a crash between two batches.
        """
        if self._writer.in_transaction:
            raise RuntimeError("append_article_with_identities cannot run inside an existing transaction")
        self._writer.begin(entry_type="a1.ingest_article")
        try:
            self.append("article", article)  # joins the active batch
            seq = self._writer._ledger_seq_for(None)
            for identity in identities:
                self._writer.execute(
                    "INSERT INTO article_identity(identity_id,article_id,identity_type,identity_value,normalization_version,"
                    "observed_at,ledger_seq) VALUES (?,?,?,?,?,?,?)",
                    (identity["identity_id"], article["article_id"], identity["identity_type"], identity["identity_value"],
                     identity["normalization_version"], identity["observed_at"], seq),
                )
            self._writer.commit_batch()
        except BaseException:
            if self._writer.batch_active:
                self._writer.rollback_batch()
            raise

    def rows(self, table: str) -> list[dict[str, Any]]:
        """Read rows from a known domain table; no arbitrary SQL is accepted."""
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Unsupported event-store table: {table}")
        result = self._writer.execute(f"SELECT * FROM {PHYSICAL_TABLE.get(table, table)}").fetchall()
        return [dict(row) for row in result]

    def count(self, table: str) -> int:
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Unsupported event-store table: {table}")
        row = self._writer.execute(f"SELECT COUNT(*) AS n FROM {PHYSICAL_TABLE.get(table, table)}").fetchone()
        return int(row["n"])

    def integrity_check(self) -> str:
        row = self._writer.execute("PRAGMA integrity_check").fetchone()
        return str(row[0])

    def foreign_key_check(self) -> list[dict[str, Any]]:
        rows = self._writer.execute("PRAGMA foreign_key_check").fetchall()
        return [dict(row) for row in rows]


class _ReadAdapter:
    """Lets ledger helpers read through the coordinator inside its own batch."""

    __slots__ = ("__writer",)

    def __init__(self, writer: SQLiteWriteCoordinator) -> None:
        self.__writer = writer

    def execute(self, sql: str, parameters: Any = ()) -> Any:
        return self.__writer.execute(sql, parameters)

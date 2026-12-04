"""Offline, append-only SQLite store for Newsbot Event Update Engine v0.1.

This module is deliberately not imported by bot.py and has no network, AI,
Telegram, workflow, secret, or production-state dependencies.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import TracebackType
from typing import Any, Self

SCHEMA_VERSION = 1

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
        "evidence_id", "article_id", "claim_id", "evidence_type", "source_family",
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
    ("event_update", "update_type"): {"substantive_update", "correction", "reaction"},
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
    update_type TEXT NOT NULL CHECK (update_type IN ('substantive_update','correction','reaction')),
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
    UNIQUE(claim_id, article_id),
    FOREIGN KEY(event_id, article_id) REFERENCES event_article(event_id, article_id)
);

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT PRIMARY KEY,
    article_id TEXT NOT NULL REFERENCES article(article_id),
    claim_id TEXT REFERENCES claim(claim_id),
    evidence_type TEXT NOT NULL,
    source_family TEXT NOT NULL,
    independence_group TEXT NOT NULL,
    excerpt_or_locator TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    FOREIGN KEY(claim_id, article_id) REFERENCES claim(claim_id, article_id)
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

IMMUTABLE_TABLES = tuple(TABLE_COLUMNS)


class EventStore:
    """Small local SQLite ledger; all domain tables are append-only."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path.startswith(("http://", "https://")):
            raise ValueError("EventStore chỉ nhận đường dẫn SQLite cục bộ")
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript(SCHEMA_SQL)
        self.connection.execute(
            "INSERT OR IGNORE INTO schema_meta(key, value) VALUES (?, ?)",
            ("schema_version", str(SCHEMA_VERSION)),
        )
        for table in IMMUTABLE_TABLES:
            self.connection.executescript(
                f"""
                CREATE TRIGGER IF NOT EXISTS {table}_no_update
                BEFORE UPDATE ON {table}
                BEGIN SELECT RAISE(ABORT, 'append-only table: {table}'); END;
                CREATE TRIGGER IF NOT EXISTS {table}_no_delete
                BEFORE DELETE ON {table}
                BEGIN SELECT RAISE(ABORT, 'append-only table: {table}'); END;
                """
            )
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if exc_type is None:
            self.connection.commit()
        else:
            self.connection.rollback()
        self.close()

    def append(self, table: str, record: dict[str, Any]) -> None:
        """Insert one immutable row. Unknown tables/columns and invalid enums fail closed."""
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Unsupported event-store table: {table}")
        columns = TABLE_COLUMNS[table]
        unknown = set(record) - set(columns)
        if unknown:
            raise ValueError(f"Unknown {table} columns: {sorted(unknown)}")
        missing = [name for name in REQUIRED_FIELDS[table] if record.get(name) is None]
        if missing:
            raise ValueError(f"Missing required {table} fields: {missing}")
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
        self.connection.execute(
            f"INSERT INTO {table} ({names}) VALUES ({placeholders})",
            values,
        )
        self.connection.commit()

    def rows(self, table: str) -> list[dict[str, Any]]:
        """Read rows from a known domain table; no arbitrary SQL is accepted."""
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Unsupported event-store table: {table}")
        result = self.connection.execute(f"SELECT * FROM {table}").fetchall()
        return [dict(row) for row in result]

    def count(self, table: str) -> int:
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Unsupported event-store table: {table}")
        row = self.connection.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
        return int(row["n"])

    def integrity_check(self) -> str:
        row = self.connection.execute("PRAGMA integrity_check").fetchone()
        return str(row[0])

    def foreign_key_check(self) -> list[dict[str, Any]]:
        rows = self.connection.execute("PRAGMA foreign_key_check").fetchall()
        return [dict(row) for row in rows]

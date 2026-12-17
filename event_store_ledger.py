"""Database-wide append-batch ledger kernel for the A1 Event Store.

EventStore embeds ``LEDGER_SCHEMA`` in its own schema and drives the
primitives below from ``SQLiteWriteCoordinator`` on the connection that the
coordinator owns. ``initialize_ledger``/``append_batch``/``register_actor``/
``set_actor_eligibility`` are a standalone harness over a raw connection used
by kernel-level tests; EventStore never calls them.

Actor model (A1 v0.1, approved 2026-12-07):
- ACTOR is an immutable identity row; it has no ``active`` flag.
- Authorization is an append-only ``actor_eligibility`` decision stream per
  (actor, capability). Only assert/supersede are allowed; the chain head is
  the current state. Eligibility is resolved inside the write transaction.
- The ledger batch actor and every decision actor in the batch must match
  (no delegation).
- An actor_id string is not authentication: the host supplies a trusted
  identity (see ``event_store.TrustedActorContext``).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

LEDGER_SCHEMA_VERSION = 4
BOOTSTRAP_ENTRY_TYPE = "actor.bootstrap"
CAP_LEDGER_APPEND = "ledger.append"
CAP_ACTOR_REGISTER = "actor.register"
CAP_TRANSITION_REGISTRY = "transition.registry.manage"
ELIGIBILITY_DECISION_TYPE = "actor_eligibility"
ELIGIBILITY_SUBJECT_TYPE = "actor_capability"
ELIGIBILITY_TABLE = "actor_eligibility_decision"
ELIGIBILITY_METHOD_VERSION = "actor-eligibility-v1"


def decision_capability(decision_type: str) -> str:
    """Capability required to record one decision type."""
    return "decision:" + decision_type


BOOTSTRAP_CAPABILITIES = (
    CAP_LEDGER_APPEND,
    CAP_ACTOR_REGISTER,
    decision_capability(ELIGIBILITY_DECISION_TYPE),
)
HUMAN_ONLY_DECISION_TYPES = frozenset({
    "event_update_review", "update_record_status", "update_relationship",
    "event_attribute", "event_article", "event_evidence_eligibility",
    "claim_evidence_link", "claim_verification", "event_update_verification",
    "evidence_independence", "entity_alias", "event_operation",
})
_PLACEHOLDERS = {"system", "unspecified", "prototype", "prototype-v1"}
_LEDGER_INTERNAL_TABLES = frozenset({
    "ledger_schema_meta", "ledger_clock", "ledger_entry", "ledger_entry_object",
    "decision_record", "decision_subject_seq",
})


def eligible_sql(actor_expr: str, capability_expr: str) -> str:
    """SQL predicate: the actor's current eligibility head for a capability is eligible."""
    return (
        "EXISTS (SELECT 1 FROM actor_eligibility_decision e "
        f"WHERE e.actor_id = {actor_expr} AND e.capability = {capability_expr} AND e.eligible = 1 "
        "AND NOT EXISTS (SELECT 1 FROM decision_record c WHERE c.previous_decision_id = e.decision_id))"
    )


_HUMAN_ONLY_SQL = ",".join("'" + name + "'" for name in sorted(HUMAN_ONLY_DECISION_TYPES))

LEDGER_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS actor (
    actor_id TEXT PRIMARY KEY CHECK (length(trim(actor_id)) > 0),
    actor_type TEXT NOT NULL CHECK (actor_type IN ('human','system','model')),
    display_label TEXT NOT NULL CHECK (length(trim(display_label)) > 0),
    created_at TEXT NOT NULL,
    created_by_actor_id TEXT REFERENCES actor(actor_id),
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq) DEFERRABLE INITIALLY DEFERRED
);
CREATE TRIGGER IF NOT EXISTS actor_no_update
BEFORE UPDATE ON actor BEGIN SELECT RAISE(ABORT, 'actor registry is append-only'); END;
CREATE TRIGGER IF NOT EXISTS actor_no_delete
BEFORE DELETE ON actor BEGIN SELECT RAISE(ABORT, 'actor registry is append-only'); END;
CREATE TRIGGER IF NOT EXISTS actor_registration_policy
BEFORE INSERT ON actor
BEGIN
    SELECT RAISE(ABORT, 'first actor must be the explicit bootstrap identity')
      WHERE NOT EXISTS (SELECT 1 FROM actor)
        AND (NEW.created_by_actor_id IS NOT NULL OR NEW.ledger_seq != 1
             OR (SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1) != 0);
    SELECT RAISE(ABORT, 'actor registrar must be the batch actor and an eligible human or system actor')
      WHERE EXISTS (SELECT 1 FROM actor)
        AND (NEW.created_by_actor_id IS NULL
             OR NEW.created_by_actor_id IS NOT (SELECT actor_id FROM ledger_entry WHERE ledger_seq = NEW.ledger_seq)
             OR NOT EXISTS (SELECT 1 FROM actor WHERE actor_id = NEW.created_by_actor_id AND actor_type IN ('human','system'))
             OR NOT {eligible_sql("NEW.created_by_actor_id", "'" + CAP_ACTOR_REGISTER + "'")});
END;
CREATE TABLE IF NOT EXISTS ledger_clock (
    clock_id INTEGER PRIMARY KEY CHECK (clock_id = 1),
    last_ledger_seq INTEGER NOT NULL CHECK (last_ledger_seq >= 0)
);
INSERT OR IGNORE INTO ledger_clock(clock_id, last_ledger_seq) VALUES (1, 0);
CREATE TRIGGER IF NOT EXISTS ledger_clock_validate_update
BEFORE UPDATE ON ledger_clock
WHEN NEW.clock_id != OLD.clock_id
  OR NEW.last_ledger_seq != OLD.last_ledger_seq + 1
  OR NOT EXISTS (SELECT 1 FROM ledger_entry WHERE ledger_seq = NEW.last_ledger_seq)
BEGIN
    SELECT RAISE(ABORT, 'ledger_clock must advance exactly to an existing ledger entry');
END;
CREATE TRIGGER IF NOT EXISTS ledger_clock_no_delete
BEFORE DELETE ON ledger_clock BEGIN SELECT RAISE(ABORT, 'ledger_clock singleton cannot be deleted'); END;
CREATE TABLE IF NOT EXISTS ledger_entry (
    ledger_seq INTEGER PRIMARY KEY CHECK (ledger_seq > 0),
    batch_id TEXT NOT NULL UNIQUE CHECK (length(trim(batch_id)) > 0),
    entry_type TEXT NOT NULL CHECK (length(trim(entry_type)) > 0),
    recorded_at TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    payload_hash TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ledger_entry_insert_policy
BEFORE INSERT ON ledger_entry
BEGIN
    SELECT RAISE(ABORT, 'ledger_entry must use the next clock sequence')
      WHERE NEW.ledger_seq IS NOT (SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1) + 1;
    SELECT RAISE(ABORT, 'ledger_entry payload hash must start pending')
      WHERE NEW.payload_hash != 'PENDING';
    SELECT RAISE(ABORT, 'bootstrap entry is allowed only for the first ledger sequence and actor')
      WHERE NEW.entry_type = '{BOOTSTRAP_ENTRY_TYPE}'
        AND (NEW.ledger_seq != 1 OR (SELECT count(*) FROM actor) != 1
             OR NOT EXISTS (SELECT 1 FROM actor WHERE actor_id = NEW.actor_id AND ledger_seq = 1));
    SELECT RAISE(ABORT, 'batch actor lacks current ledger.append eligibility')
      WHERE NEW.entry_type != '{BOOTSTRAP_ENTRY_TYPE}'
        AND NOT {eligible_sql("NEW.actor_id", "'" + CAP_LEDGER_APPEND + "'")};
END;
CREATE TRIGGER IF NOT EXISTS ledger_entry_finalize_payload_hash
BEFORE UPDATE ON ledger_entry
WHEN OLD.payload_hash != 'PENDING'
  OR NEW.payload_hash = 'PENDING'
  OR NEW.ledger_seq != OLD.ledger_seq
  OR NEW.batch_id != OLD.batch_id
  OR NEW.entry_type != OLD.entry_type
  OR NEW.recorded_at != OLD.recorded_at
  OR NEW.actor_id IS NOT OLD.actor_id
BEGIN
    SELECT RAISE(ABORT, 'ledger_entry is immutable except one-time payload hash finalization');
END;
CREATE TABLE IF NOT EXISTS ledger_entry_object (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    entry_role TEXT NOT NULL,
    PRIMARY KEY (ledger_seq, object_type, object_id, entry_role)
);
CREATE TABLE IF NOT EXISTS decision_record (
    decision_id TEXT PRIMARY KEY CHECK (length(trim(decision_id)) > 0),
    decision_type TEXT NOT NULL,
    decision_table TEXT NOT NULL,
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    decision_action TEXT NOT NULL CHECK (decision_action IN ('assert','supersede','revoke')),
    previous_decision_id TEXT REFERENCES decision_record(decision_id),
    revokes_decision_id TEXT REFERENCES decision_record(decision_id),
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    decided_by_actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    decided_at TEXT NOT NULL,
    rationale TEXT NOT NULL,
    method_version TEXT NOT NULL,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    UNIQUE(decision_id, ledger_seq, subject_type, subject_id),
    CHECK ((decision_action = 'revoke' AND revokes_decision_id IS NOT NULL) OR (decision_action != 'revoke' AND revokes_decision_id IS NULL)),
    CHECK ((decision_action = 'assert' AND previous_decision_id IS NULL) OR (decision_action != 'assert' AND previous_decision_id IS NOT NULL)),
    CHECK (previous_decision_id IS NULL OR previous_decision_id != decision_id),
    CHECK (revokes_decision_id IS NULL OR revokes_decision_id != decision_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS decision_record_one_root_per_subject
ON decision_record(subject_type, subject_id) WHERE previous_decision_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS decision_record_one_child_per_parent
ON decision_record(previous_decision_id) WHERE previous_decision_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS decision_record_revokes
    ON decision_record(revokes_decision_id) WHERE revokes_decision_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS decision_record_subject_seq
ON decision_record(subject_type, subject_id, ledger_seq);
CREATE TABLE IF NOT EXISTS decision_subject_seq (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    decision_id TEXT NOT NULL UNIQUE,
    PRIMARY KEY (ledger_seq, subject_type, subject_id),
    FOREIGN KEY (decision_id, ledger_seq, subject_type, subject_id)
      REFERENCES decision_record(decision_id, ledger_seq, subject_type, subject_id)
);
CREATE TRIGGER IF NOT EXISTS ledger_entry_no_delete
BEFORE DELETE ON ledger_entry BEGIN SELECT RAISE(ABORT, 'ledger_entry is immutable'); END;
CREATE TRIGGER IF NOT EXISTS ledger_entry_object_no_update
BEFORE UPDATE ON ledger_entry_object BEGIN SELECT RAISE(ABORT, 'ledger_entry_object is immutable'); END;
CREATE TRIGGER IF NOT EXISTS ledger_entry_object_no_delete
BEFORE DELETE ON ledger_entry_object BEGIN SELECT RAISE(ABORT, 'ledger_entry_object is immutable'); END;
CREATE TRIGGER IF NOT EXISTS decision_record_actor_policy
BEFORE INSERT ON decision_record
BEGIN
    SELECT RAISE(ABORT, 'decision actor must be a registered actor')
      WHERE NOT EXISTS (SELECT 1 FROM actor WHERE actor_id = NEW.decided_by_actor_id);
    SELECT RAISE(ABORT, 'decision actor must match the batch actor')
      WHERE NEW.decided_by_actor_id IS NOT (SELECT actor_id FROM ledger_entry WHERE ledger_seq = NEW.ledger_seq);
    SELECT RAISE(ABORT, 'decision type requires a human actor')
      WHERE NEW.decision_type IN ({_HUMAN_ONLY_SQL})
        AND NOT EXISTS (SELECT 1 FROM actor WHERE actor_id = NEW.decided_by_actor_id AND actor_type = 'human');
    SELECT RAISE(ABORT, 'decision actor lacks current eligibility for this decision type')
      WHERE (SELECT entry_type FROM ledger_entry WHERE ledger_seq = NEW.ledger_seq) IS NOT '{BOOTSTRAP_ENTRY_TYPE}'
        AND NOT {eligible_sql("NEW.decided_by_actor_id", "'decision:' || NEW.decision_type")};
    SELECT RAISE(ABORT, 'actor eligibility is changed only by assert/supersede, never revoke')
      WHERE NEW.decision_type = '{ELIGIBILITY_DECISION_TYPE}' AND NEW.decision_action = 'revoke';
    SELECT RAISE(ABORT, 'decision sequence must increase along the chain')
      WHERE NEW.previous_decision_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM decision_record p WHERE p.decision_id = NEW.previous_decision_id
          AND p.subject_type = NEW.subject_type AND p.subject_id = NEW.subject_id
          AND p.ledger_seq < NEW.ledger_seq);
END;
CREATE TRIGGER IF NOT EXISTS decision_record_add_subject_guard
AFTER INSERT ON decision_record
BEGIN
    INSERT INTO decision_subject_seq(ledger_seq, subject_type, subject_id, decision_id)
    VALUES (NEW.ledger_seq, NEW.subject_type, NEW.subject_id, NEW.decision_id);
END;
CREATE TRIGGER IF NOT EXISTS decision_record_no_update
BEFORE UPDATE ON decision_record BEGIN SELECT RAISE(ABORT, 'decision_record is immutable'); END;
CREATE TRIGGER IF NOT EXISTS decision_record_no_delete
BEFORE DELETE ON decision_record BEGIN SELECT RAISE(ABORT, 'decision_record is immutable'); END;
CREATE TRIGGER IF NOT EXISTS decision_subject_seq_no_update
BEFORE UPDATE ON decision_subject_seq BEGIN SELECT RAISE(ABORT, 'decision_subject_seq is immutable'); END;
CREATE TRIGGER IF NOT EXISTS decision_subject_seq_no_delete
BEFORE DELETE ON decision_subject_seq BEGIN SELECT RAISE(ABORT, 'decision_subject_seq is immutable'); END;
CREATE TABLE IF NOT EXISTS actor_eligibility_decision (
    decision_id TEXT PRIMARY KEY REFERENCES decision_record(decision_id),
    actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    capability TEXT NOT NULL CHECK (length(trim(capability)) > 0),
    eligible INTEGER NOT NULL CHECK (eligible IN (0,1)),
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq)
);
CREATE INDEX IF NOT EXISTS actor_eligibility_lookup ON actor_eligibility_decision(actor_id, capability);
CREATE TRIGGER IF NOT EXISTS actor_eligibility_decision_matches_record
BEFORE INSERT ON actor_eligibility_decision
WHEN NOT EXISTS (
    SELECT 1 FROM decision_record d
    WHERE d.decision_id = NEW.decision_id AND d.ledger_seq = NEW.ledger_seq
      AND d.decision_type = '{ELIGIBILITY_DECISION_TYPE}' AND d.decision_table = '{ELIGIBILITY_TABLE}'
      AND d.subject_type = '{ELIGIBILITY_SUBJECT_TYPE}'
      AND d.subject_id = json_array(NEW.actor_id, NEW.capability)
      AND json_extract(d.payload_json, '$.eligible') IS NEW.eligible
)
BEGIN
    SELECT RAISE(ABORT, 'actor eligibility row must match its canonical decision record');
END;
CREATE TRIGGER IF NOT EXISTS actor_eligibility_decision_no_update
BEFORE UPDATE ON actor_eligibility_decision BEGIN SELECT RAISE(ABORT, 'actor_eligibility_decision is append-only'); END;
CREATE TRIGGER IF NOT EXISTS actor_eligibility_decision_no_delete
BEFORE DELETE ON actor_eligibility_decision BEGIN SELECT RAISE(ABORT, 'actor_eligibility_decision is append-only'); END;
"""

LEDGER_META_SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger_schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ledger_schema_meta_no_update
BEFORE UPDATE ON ledger_schema_meta BEGIN SELECT RAISE(ABORT, 'ledger schema metadata is immutable'); END;
CREATE TRIGGER IF NOT EXISTS ledger_schema_meta_no_delete
BEFORE DELETE ON ledger_schema_meta BEGIN SELECT RAISE(ABORT, 'ledger schema metadata is immutable'); END;
"""

LEDGER_REQUIRED_COLUMNS: dict[str, set[str]] = {
    "actor": {"actor_id", "actor_type", "display_label", "created_at", "created_by_actor_id", "ledger_seq"},
    "ledger_clock": {"clock_id", "last_ledger_seq"},
    "ledger_entry": {"ledger_seq", "batch_id", "entry_type", "recorded_at", "actor_id", "payload_hash"},
    "ledger_entry_object": {"ledger_seq", "object_type", "object_id", "entry_role"},
    "decision_record": {
        "decision_id", "decision_type", "decision_table", "subject_type", "subject_id",
        "decision_action", "previous_decision_id", "revokes_decision_id", "ledger_seq",
        "decided_by_actor_id", "decided_at", "rationale", "method_version", "payload_json",
    },
    "decision_subject_seq": {"ledger_seq", "subject_type", "subject_id", "decision_id"},
    ELIGIBILITY_TABLE: {"decision_id", "actor_id", "capability", "eligible", "ledger_seq"},
}
LEDGER_PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "actor": ("actor_id",),
    "ledger_clock": ("clock_id",),
    "ledger_entry": ("ledger_seq",),
    "ledger_entry_object": ("ledger_seq", "object_type", "object_id", "entry_role"),
    "decision_record": ("decision_id",),
    "decision_subject_seq": ("ledger_seq", "subject_type", "subject_id"),
    ELIGIBILITY_TABLE: ("decision_id",),
}
LEDGER_FOREIGN_KEYS = {
    ("actor", "created_by_actor_id", "actor", "actor_id"),
    ("actor", "ledger_seq", "ledger_entry", "ledger_seq"),
    ("ledger_entry", "actor_id", "actor", "actor_id"),
    ("ledger_entry_object", "ledger_seq", "ledger_entry", "ledger_seq"),
    ("decision_record", "previous_decision_id", "decision_record", "decision_id"),
    ("decision_record", "revokes_decision_id", "decision_record", "decision_id"),
    ("decision_record", "ledger_seq", "ledger_entry", "ledger_seq"),
    ("decision_record", "decided_by_actor_id", "actor", "actor_id"),
    ("decision_subject_seq", "ledger_seq", "ledger_entry", "ledger_seq"),
    (ELIGIBILITY_TABLE, "decision_id", "decision_record", "decision_id"),
    (ELIGIBILITY_TABLE, "actor_id", "actor", "actor_id"),
    (ELIGIBILITY_TABLE, "ledger_seq", "ledger_entry", "ledger_seq"),
}
LEDGER_REQUIRED_INDEXES = {
    "decision_record_one_root_per_subject", "decision_record_one_child_per_parent",
}


class SQLExecutor(Protocol):
    """Anything with sqlite3-style execute (a raw connection or a coordinator session)."""

    def execute(self, sql: str, parameters: Any = ..., /) -> Any: ...


@dataclass(frozen=True)
class LedgerObject:
    object_type: str
    object_id: str
    entry_role: str = "created"


@dataclass(frozen=True)
class DecisionIdentity:
    decision_id: str
    decision_table: str
    subject_type: str
    subject_id: str
    decided_by_actor_id: str
    decided_at: str
    rationale: str
    method_version: str
    payload_json: str
    decision_type: str
    decision_action: str = "assert"
    previous_decision_id: str | None = None
    revokes_decision_id: str | None = None


@dataclass(frozen=True)
class BatchResult:
    ledger_seq: int
    batch_id: str
    payload_hash: str


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def quote_identifier(value: str) -> str:
    if not value or not value.replace("_", "").isalnum() or value[0].isdigit():
        raise ValueError(f"invalid SQL identifier: {value!r}")
    return '"' + value + '"'


_quote_identifier = quote_identifier


def statements(script: str) -> tuple[str, ...]:
    """Split a schema script into complete statements (no executescript)."""
    result: list[str] = []
    buffer = ""
    for line in script.splitlines():
        buffer += line + "\n"
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                result.append(statement)
            buffer = ""
    if buffer.strip():
        raise ValueError("incomplete ledger schema statement")
    return tuple(result)


_statements = statements


def require_aware_timestamp(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")


_require_aware_timestamp = require_aware_timestamp


def utc_timestamp(value: str, field: str) -> str:
    """Validate an aware ISO-8601 timestamp and return the same instant as UTC with a ``Z`` suffix."""
    require_aware_timestamp(value, field)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except OverflowError as error:
        raise ValueError(f"{field} is out of the representable UTC range") from error
    return parsed.isoformat().replace("+00:00", "Z")


# decided_at is stored as written and ordered by julianday() in the ``event`` view, so it must be a shape that
# SQLite parses. Python's fromisoformat also accepts basic format, week dates, "+07", "+0700" and "," fractions.
_SQLITE_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})"
)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def eligibility_subject_id(actor_id: str, capability: str) -> str:
    """Matches SQLite json_array(actor_id, capability)."""
    return json.dumps([actor_id, capability], ensure_ascii=False, separators=(",", ":"))


# -- REPLACE guard --------------------------------------------------------------------------------------
# SQLite resolves an INSERT OR REPLACE / REPLACE conflict by deleting the old row. That delete fires
# DELETE triggers only when the connection has PRAGMA recursive_triggers=ON, a per-connection setting
# that cannot be stored in the database file. A raw connection (sqlite3 CLI, ad-hoc script) therefore
# bypasses every "<table>_no_delete" trigger and can rewrite or roll back append-only rows, including
# ledger_clock. BEFORE INSERT triggers run before conflict resolution on every connection, so a
# "<table>_no_replace" trigger that refuses a conflicting insert closes that path whatever the pragma.

REPLACE_GUARD_SUFFIX = "_no_replace"
# Tables whose own write paths rely on INSERT OR IGNORE. A conflicting insert there is skipped
# (RAISE(IGNORE)) instead of aborted, which keeps OR IGNORE working and still never deletes a row.
REPLACE_GUARD_IGNORE_TABLES = frozenset({"ledger_clock", "event_update_review_evidence"})
_SQL_TOKEN = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|[A-Za-z_][A-Za-z0-9_]*|\S")


def _qualify_new(expression: str, columns: set[str]) -> str:
    """Rewrite bare column names in a partial-index WHERE clause as NEW."col" (string literals untouched)."""
    out: list[str] = []
    for token in _SQL_TOKEN.findall(expression):
        bare = token[1:-1].replace('""', '"') if token.startswith('"') else token
        out.append(f"NEW.{quote_identifier(bare)}" if bare in columns else token)
    return " ".join(out)


def append_only_tables(connection: sqlite3.Connection) -> list[str]:
    """Base tables guarded by a <table>_no_delete trigger, i.e. the append-only set."""
    rows = connection.execute(
        "SELECT DISTINCT t.tbl_name FROM sqlite_master AS t JOIN sqlite_master AS b "
        "ON b.type = 'table' AND b.name = t.tbl_name "
        "WHERE t.type = 'trigger' AND t.name LIKE '%\\_no\\_delete' ESCAPE '\\' ORDER BY 1"
    ).fetchall()
    return [str(row[0]) for row in rows]


def replace_guard_sql(connection: sqlite3.Connection, table: str) -> str | None:
    """CREATE TRIGGER statement refusing any insert that would collide with an existing row of ``table``."""
    info = connection.execute(f"PRAGMA table_info({quote_identifier(table)})").fetchall()
    columns = {str(row[1]) for row in info}
    alias = quote_identifier("o")
    keys: list[str] = []
    has_pk_index = False
    for row in connection.execute(f"PRAGMA index_list({quote_identifier(table)})").fetchall():
        name, unique, origin, partial = str(row[1]), int(row[2]), str(row[3]), int(row[4])
        if not unique:
            continue
        has_pk_index = has_pk_index or origin == "pk"
        parts = []
        for item in connection.execute(f"PRAGMA index_xinfo({quote_identifier(name)})").fetchall():
            if not int(item[5]):  # auxiliary rowid column, not part of the key
                continue
            if item[2] is None:
                raise RuntimeError(f"REPLACE guard cannot cover expression index {name} on {table}")
            column = quote_identifier(str(item[2]))
            collation = f" COLLATE {item[4]}" if item[4] and str(item[4]).upper() != "BINARY" else ""
            parts.append(f"{alias}.{column}{collation} = NEW.{column}")
        clause = " AND ".join(parts)
        if partial:
            index_sql = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (name,)
            ).fetchone()[0]
            match = re.search(r"\bWHERE\b(.*)$", str(index_sql), flags=re.IGNORECASE | re.DOTALL)
            if match is None:
                raise RuntimeError(f"REPLACE guard cannot read partial index {name} on {table}")
            where = match.group(1).strip()
            clause += f" AND ({where}) AND ({_qualify_new(where, columns)})"
        keys.append(f"({clause})")
    if not has_pk_index:  # INTEGER PRIMARY KEY aliases rowid and has no index of its own
        pk = [str(row[1]) for row in sorted(info, key=lambda row: int(row[5])) if int(row[5])]
        if pk:
            keys.append("(" + " AND ".join(f"{alias}.{quote_identifier(c)} = NEW.{quote_identifier(c)}" for c in pk) + ")")
    if not keys:
        return None
    action = (
        "RAISE(IGNORE)" if table in REPLACE_GUARD_IGNORE_TABLES
        else f"RAISE(ABORT, 'UNIQUE constraint failed: append-only table {table} refuses a conflicting insert (REPLACE guard)')"
    )
    return (
        f"CREATE TRIGGER IF NOT EXISTS {quote_identifier(table + REPLACE_GUARD_SUFFIX)} "
        f"BEFORE INSERT ON {quote_identifier(table)} "
        f"WHEN EXISTS (SELECT 1 FROM {quote_identifier(table)} AS {alias} WHERE {' OR '.join(keys)}) "
        f"BEGIN SELECT {action}; END"
    )


def install_replace_guards(connection: sqlite3.Connection) -> list[str]:
    """Create <table>_no_replace on every append-only table; return the guarded table names.

    Same additive, idempotent setup hook (run by EventStore on every open, after all DDL) also creates the
    ledger_seq lookup indexes, see ``install_ledger_seq_indexes``."""
    guarded = []
    for table in append_only_tables(connection):
        statement = replace_guard_sql(connection, table)
        if statement is not None:
            connection.execute(statement)
            guarded.append(table)
    install_ledger_seq_indexes(connection)
    return guarded


LEDGER_SEQ_INDEX_SUFFIX = "_ledger_seq_idx"


def install_ledger_seq_indexes(connection: sqlite3.Connection) -> list[str]:
    """CREATE INDEX IF NOT EXISTS <table>_ledger_seq_idx on every table with a ledger_seq column whose existing
    indexes do not already start with ledger_seq. Every batch reads its own rows back with
    ``WHERE ledger_seq=?`` (derive_created_objects / verify_decisions / compute_payload_hash); without an index that
    is a full scan per table per batch, so the per-write cost grew with the database. Additive and idempotent;
    non-unique, so it does not change any REPLACE guard."""
    created: list[str] = []
    tables = [str(row[0]) for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()]
    for table in tables:
        qtable = quote_identifier(table)
        info = connection.execute(f"PRAGMA table_info({qtable})").fetchall()
        if "ledger_seq" not in {str(row[1]) for row in info}:
            continue
        pk = [str(row[1]) for row in sorted(info, key=lambda row: int(row[5])) if int(row[5])]
        if pk and pk[0] == "ledger_seq":
            continue  # PRIMARY KEY (or its rowid alias) already starts with ledger_seq
        leading = False
        for index in connection.execute(f"PRAGMA index_list({qtable})").fetchall():
            first = connection.execute(f"PRAGMA index_info({quote_identifier(str(index[1]))})").fetchone()
            if first is not None and str(first[2]) == "ledger_seq" and not int(index[4]):
                leading = True
                break
        if leading:
            continue
        name = table + LEDGER_SEQ_INDEX_SUFFIX
        connection.execute(f"CREATE INDEX IF NOT EXISTS {quote_identifier(name)} ON {qtable}(ledger_seq)")
        created.append(name)
    return created


def missing_replace_guards(connection: sqlite3.Connection) -> list[str]:
    """Append-only tables with a unique key but no <table>_no_replace trigger."""
    triggers = {
        str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
    }
    return [
        table for table in append_only_tables(connection)
        if table + REPLACE_GUARD_SUFFIX not in triggers and replace_guard_sql(connection, table) is not None
    ]


def validate_ledger_schema(connection: sqlite3.Connection, *, extra_tables: Mapping[str, set[str]] | None = None) -> None:
    """Verify ledger tables, keys, FKs, indexes and triggers before any DDL."""
    names = {
        str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    required = dict(LEDGER_REQUIRED_COLUMNS)
    if extra_tables:
        required.update(extra_tables)
    for table, expected in required.items():
        if table not in names:
            raise RuntimeError(f"malformed ledger schema rejected before DDL: missing {table}")
        actual = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({quote_identifier(table)})")}
        if not expected <= actual:
            raise RuntimeError(f"malformed ledger schema rejected before DDL: {table} missing {sorted(expected - actual)}")
    for table, expected_pk in LEDGER_PRIMARY_KEYS.items():
        info = connection.execute(f"PRAGMA table_info({quote_identifier(table)})").fetchall()
        actual_pk = tuple(name for _, name in sorted((int(row[5]), str(row[1])) for row in info if int(row[5]) > 0))
        if actual_pk != expected_pk:
            raise RuntimeError(f"malformed ledger schema rejected before DDL: {table} primary key {actual_pk} != {expected_pk}")
    actual_foreign_keys = {
        (table, str(row[3]), str(row[2]), str(row[4]))
        for table in LEDGER_REQUIRED_COLUMNS
        for row in connection.execute(f"PRAGMA foreign_key_list({quote_identifier(table)})")
    }
    if not LEDGER_FOREIGN_KEYS <= actual_foreign_keys:
        raise RuntimeError(
            f"malformed ledger schema rejected before DDL: missing foreign keys {sorted(LEDGER_FOREIGN_KEYS - actual_foreign_keys)}"
        )
    groups: dict[int, set[tuple[str, str]]] = {}
    for row in connection.execute("PRAGMA foreign_key_list(decision_subject_seq)").fetchall():
        if str(row[2]) == "decision_record":
            groups.setdefault(int(row[0]), set()).add((str(row[3]), str(row[4])))
    if {("decision_id", "decision_id"), ("ledger_seq", "ledger_seq"), ("subject_type", "subject_type"),
            ("subject_id", "subject_id")} not in groups.values():
        raise RuntimeError("malformed ledger schema rejected before DDL: decision_subject_seq composite decision FK missing")

    def has_unique_index(table: str, columns: tuple[str, ...]) -> bool:
        for index in connection.execute(f"PRAGMA index_list({quote_identifier(table)})").fetchall():
            if int(index[2]) != 1:
                continue
            actual = tuple(
                str(row[2]) for row in connection.execute(f"PRAGMA index_info({quote_identifier(str(index[1]))})")
            )
            if actual == columns:
                return True
        return False

    for table, columns in (
        ("ledger_entry", ("batch_id",)),
        ("decision_record", ("decision_id", "ledger_seq", "subject_type", "subject_id")),
        ("decision_subject_seq", ("decision_id",)),
    ):
        if not has_unique_index(table, columns):
            raise RuntimeError(f"malformed ledger schema rejected before DDL: unique index missing on {table}{columns}")
    required_triggers = set(re.findall(r"CREATE TRIGGER IF NOT EXISTS\s+([A-Za-z_][A-Za-z0-9_]*)", LEDGER_SCHEMA))
    actual_triggers = {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    if not required_triggers <= actual_triggers:
        raise RuntimeError(f"malformed ledger schema rejected before DDL: missing triggers {sorted(required_triggers - actual_triggers)}")
    actual_indexes = {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    if not LEDGER_REQUIRED_INDEXES <= actual_indexes:
        raise RuntimeError(f"malformed ledger schema rejected before DDL: missing indexes {sorted(LEDGER_REQUIRED_INDEXES - actual_indexes)}")


# ---------------------------------------------------------------------------
# Primitives used inside an already-open BEGIN IMMEDIATE transaction
# ---------------------------------------------------------------------------

def actor_type(connection: sqlite3.Connection, actor_id: str) -> str | None:
    row = connection.execute("SELECT actor_type FROM actor WHERE actor_id=?", (actor_id,)).fetchone()
    return None if row is None else str(row[0])


def is_eligible(connection: sqlite3.Connection, actor_id: str, capability: str) -> bool:
    """Current eligibility head for (actor, capability), read in the caller's transaction."""
    row = connection.execute(f"SELECT {eligible_sql('?', '?')}", (actor_id, capability)).fetchone()
    return bool(row[0])


def is_eligible_as_of(connection: SQLExecutor, actor_id: str, capability: str, as_of_ledger_seq: int) -> bool:
    """Eligibility state visible at ``as_of_ledger_seq``: the last chain decision with ledger_seq <= N."""
    row = connection.execute(
        "SELECT e.eligible FROM decision_record d JOIN actor_eligibility_decision e ON e.decision_id = d.decision_id "
        "WHERE d.subject_type=? AND d.subject_id=? AND d.ledger_seq <= ? ORDER BY d.ledger_seq DESC LIMIT 1",
        (ELIGIBILITY_SUBJECT_TYPE, eligibility_subject_id(actor_id, capability), int(as_of_ledger_seq)),
    ).fetchone()
    return row is not None and bool(row[0])


def eligibility_head(connection: SQLExecutor, actor_id: str, capability: str) -> str | None:
    row = connection.execute(
        "SELECT d.decision_id FROM decision_record d WHERE d.subject_type=? AND d.subject_id=? "
        "AND NOT EXISTS (SELECT 1 FROM decision_record c WHERE c.previous_decision_id=d.decision_id)",
        (ELIGIBILITY_SUBJECT_TYPE, eligibility_subject_id(actor_id, capability)),
    ).fetchone()
    return None if row is None else str(row[0])


def allocate_entry(
    connection: sqlite3.Connection, *, batch_id: str, entry_type: str, recorded_at: str, actor_id: str,
) -> int:
    """Insert the pending ledger entry and advance the clock exactly once."""
    if not connection.in_transaction:
        raise RuntimeError("ledger sequence allocation requires an active write transaction")
    if not isinstance(batch_id, str) or not batch_id.strip() or not isinstance(entry_type, str) or not entry_type.strip():
        raise ValueError("batch_id and entry_type are required")
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise ValueError("append batch requires a registered actor_id")
    require_aware_timestamp(recorded_at, "recorded_at")
    if entry_type != BOOTSTRAP_ENTRY_TYPE:
        if actor_type(connection, actor_id) is None:
            raise PermissionError("append batch actor must be a registered actor")
        if not is_eligible(connection, actor_id, CAP_LEDGER_APPEND):
            raise PermissionError(f"append batch actor must be a registered actor currently eligible for {CAP_LEDGER_APPEND}")
    clock = connection.execute("SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1").fetchone()
    if clock is None:
        raise sqlite3.IntegrityError("ledger clock singleton missing")
    seq = int(clock[0]) + 1
    connection.execute(
        "INSERT INTO ledger_entry(ledger_seq,batch_id,entry_type,recorded_at,actor_id,payload_hash) VALUES (?,?,?,?,?,?)",
        (seq, batch_id, entry_type, recorded_at, actor_id, "PENDING"),
    )
    connection.execute("UPDATE ledger_clock SET last_ledger_seq=? WHERE clock_id=1", (seq,))
    return seq


def validate_decision_identity(item: DecisionIdentity, batch_actor_id: str) -> None:
    if not all(isinstance(value, str) and value.strip() for value in (
        item.decision_id, item.decision_table, item.subject_type, item.subject_id,
        item.decision_type, item.decided_by_actor_id, item.decided_at,
        item.rationale, item.method_version, item.payload_json,
    )):
        raise ValueError("decision actor, time, rationale, method version and payload are mandatory")
    if any(value.strip().lower() in _PLACEHOLDERS for value in (
        item.decided_by_actor_id, item.decided_at, item.rationale, item.method_version
    )):
        raise ValueError("placeholder decision metadata is not accepted")
    require_aware_timestamp(item.decided_at, "decided_at")
    quote_identifier(item.decision_table)
    if item.decision_table in _LEDGER_INTERNAL_TABLES:
        raise ValueError("ledger internal tables cannot be decision extension tables")
    try:
        payload = json.loads(item.payload_json)
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("decision payload_json must be valid JSON") from error
    if not isinstance(payload, dict):
        raise TypeError("decision payload_json must encode a JSON object")
    if item.decided_by_actor_id != batch_actor_id:
        raise ValueError("decision actor must match the append-batch actor")


def effective_assertion(connection: sqlite3.Connection, subject_type: str, subject_id: str) -> str | None:
    """Nearest assertion in the subject chain that is not revoked (§4)."""
    chain = connection.execute(
        "SELECT decision_id, decision_action, revokes_decision_id FROM decision_record "
        "WHERE subject_type=? AND subject_id=? ORDER BY ledger_seq",
        (subject_type, subject_id),
    ).fetchall()
    revoked: set[str] = set()
    assertions: list[str] = []
    for chain_id, chain_action, chain_target in chain:
        if chain_action in {"assert", "supersede"}:
            assertions.append(str(chain_id))
            continue
        effective_before = next((c for c in reversed(assertions) if c not in revoked), None)
        if chain_target is None or chain_target != effective_before:
            raise sqlite3.IntegrityError("existing decision chain has invalid revoke target")
        revoked.add(str(chain_target))
    return next((c for c in reversed(assertions) if c not in revoked), None)


def insert_decision(connection: sqlite3.Connection, seq: int, item: DecisionIdentity, *, batch_actor_id: str) -> None:
    """Validate the §4 chain contract and insert the canonical decision record."""
    validate_decision_identity(item, batch_actor_id)
    if not _SQLITE_TIMESTAMP.fullmatch(item.decided_at):
        raise ValueError("decided_at must look like 2026-12-07T10:00:00+07:00 or end in Z (readable by SQLite julianday)")
    kind = actor_type(connection, item.decided_by_actor_id)
    if kind is None:
        raise sqlite3.IntegrityError("decision actor is missing")
    if item.decision_type in HUMAN_ONLY_DECISION_TYPES and kind != "human":
        raise sqlite3.IntegrityError("decision type requires a human actor")
    entry = connection.execute("SELECT entry_type FROM ledger_entry WHERE ledger_seq=?", (seq,)).fetchone()
    if entry is None:
        raise sqlite3.IntegrityError("decision ledger entry is missing")
    if str(entry[0]) != BOOTSTRAP_ENTRY_TYPE and not is_eligible(
        connection, item.decided_by_actor_id, decision_capability(item.decision_type)
    ):
        raise PermissionError(
            f"decision actor lacks current eligibility for {decision_capability(item.decision_type)}"
        )
    if item.decision_action not in {"assert", "supersede", "revoke"}:
        raise sqlite3.IntegrityError("unsupported decision action")
    if item.decision_action == "assert":
        if item.previous_decision_id is not None or item.revokes_decision_id is not None:
            raise sqlite3.IntegrityError("root assertion cannot have predecessor or revoke target")
        if connection.execute(
            "SELECT 1 FROM decision_record WHERE subject_type=? AND subject_id=?",
            (item.subject_type, item.subject_id),
        ).fetchone() is not None:
            raise sqlite3.IntegrityError("decision subject already has a root")
    else:
        if item.previous_decision_id is None:
            raise sqlite3.IntegrityError("non-root decision requires previous_decision_id")
        previous = connection.execute(
            "SELECT subject_type,subject_id,ledger_seq FROM decision_record WHERE decision_id=?",
            (item.previous_decision_id,),
        ).fetchone()
        if previous is None or (previous[0], previous[1]) != (item.subject_type, item.subject_id):
            raise sqlite3.IntegrityError("previous decision missing or belongs to another subject")
        if int(previous[2]) >= seq:
            raise sqlite3.IntegrityError("decision sequence must increase")
        if connection.execute(
            "SELECT 1 FROM decision_record WHERE previous_decision_id=?", (item.previous_decision_id,)
        ).fetchone() is not None:
            raise sqlite3.IntegrityError("previous decision is not the current chain head")
        if item.decision_action == "revoke":
            if item.decision_type == ELIGIBILITY_DECISION_TYPE:
                raise sqlite3.IntegrityError("actor eligibility is changed only by assert/supersede, never revoke")
            effective = effective_assertion(connection, item.subject_type, item.subject_id)
            if effective is None or item.revokes_decision_id != effective:
                raise sqlite3.IntegrityError("revoke target is not the currently effective assertion")
        elif item.revokes_decision_id is not None:
            raise sqlite3.IntegrityError("only revoke decisions may name a revoke target")
    connection.execute(
        "INSERT INTO decision_record(decision_id,decision_type,decision_table,subject_type,subject_id,decision_action,"
        "previous_decision_id,revokes_decision_id,ledger_seq,decided_by_actor_id,decided_at,rationale,method_version,payload_json) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (item.decision_id, item.decision_type, item.decision_table, item.subject_type, item.subject_id,
         item.decision_action, item.previous_decision_id, item.revokes_decision_id, seq,
         item.decided_by_actor_id, item.decided_at, item.rationale, item.method_version, item.payload_json),
    )


def eligibility_decision(
    connection: SQLExecutor, *, decision_id: str, granted_by: str, actor_id: str, capability: str,
    eligible: bool, decided_at: str, rationale: str,
) -> DecisionIdentity:
    """Build the next eligibility decision (assert for a new chain, else supersede the head)."""
    if not isinstance(capability, str) or not capability.strip():
        raise ValueError("capability is required")
    head = eligibility_head(connection, actor_id, capability)
    return DecisionIdentity(
        decision_id=decision_id, decision_table=ELIGIBILITY_TABLE,
        subject_type=ELIGIBILITY_SUBJECT_TYPE, subject_id=eligibility_subject_id(actor_id, capability),
        decided_by_actor_id=granted_by, decided_at=decided_at, rationale=rationale,
        method_version=ELIGIBILITY_METHOD_VERSION,
        payload_json=canonical_json({"actor_id": actor_id, "capability": capability, "eligible": 1 if eligible else 0}),
        decision_type=ELIGIBILITY_DECISION_TYPE,
        decision_action="assert" if head is None else "supersede",
        previous_decision_id=head,
    )


def write_eligibility(connection: SQLExecutor, seq: int, item: DecisionIdentity) -> None:
    payload = json.loads(item.payload_json)
    connection.execute(
        "INSERT INTO actor_eligibility_decision(decision_id,actor_id,capability,eligible,ledger_seq) VALUES (?,?,?,?,?)",
        (item.decision_id, payload["actor_id"], payload["capability"], payload["eligible"], seq),
    )


_DDL_ACTIONS = frozenset(
    getattr(sqlite3, name) for name in (
        "SQLITE_CREATE_INDEX", "SQLITE_CREATE_TABLE", "SQLITE_CREATE_TEMP_INDEX",
        "SQLITE_CREATE_TEMP_TABLE", "SQLITE_CREATE_TEMP_TRIGGER", "SQLITE_CREATE_TEMP_VIEW",
        "SQLITE_CREATE_TRIGGER", "SQLITE_CREATE_VIEW", "SQLITE_CREATE_VTABLE",
        "SQLITE_DROP_INDEX", "SQLITE_DROP_TABLE", "SQLITE_DROP_TEMP_INDEX",
        "SQLITE_DROP_TEMP_TABLE", "SQLITE_DROP_TEMP_TRIGGER", "SQLITE_DROP_TEMP_VIEW",
        "SQLITE_DROP_TRIGGER", "SQLITE_DROP_VIEW", "SQLITE_DROP_VTABLE",
        "SQLITE_ALTER_TABLE", "SQLITE_ATTACH", "SQLITE_DETACH",
    ) if hasattr(sqlite3, name)
)


def install_seq_guards(connection: sqlite3.Connection, seq: int, tables: Iterable[str]) -> list[str]:
    """Temporary per-batch triggers: every inserted row must carry the current sequence."""
    created: list[str] = []
    for table in sorted(set(tables)):
        qtable = quote_identifier(table)
        columns = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({qtable})")}
        if "ledger_seq" not in columns:
            raise sqlite3.IntegrityError(f"writer table lacks ledger_seq: {table}")
        name = f"ledger_batch_seq_guard_{seq}_{table}"
        connection.execute(
            f"CREATE TEMP TRIGGER {quote_identifier(name)} BEFORE INSERT ON main.{qtable} "
            "WHEN NEW.ledger_seq IS NOT (SELECT last_ledger_seq FROM main.ledger_clock WHERE clock_id=1) "
            "BEGIN SELECT RAISE(ABORT, 'domain row ledger_seq must equal current batch sequence'); END"
        )
        created.append(name)
    return created


def drop_seq_guards(connection: sqlite3.Connection, names: Iterable[str]) -> None:
    for name in reversed(list(names)):
        connection.execute(f"DROP TRIGGER IF EXISTS temp.{quote_identifier(name)}")


def _row_values(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    values = dict(zip([str(col[0]) for col in cursor.description], row))
    for key, value in tuple(values.items()):
        if isinstance(value, bytes):
            values[key] = {"$bytes_hex": value.hex()}
    return values


def primary_key_columns(connection: sqlite3.Connection, table: str) -> tuple[str, ...]:
    info = connection.execute(f"PRAGMA table_info({quote_identifier(table)})").fetchall()
    return tuple(name for _, name in sorted((int(row[5]), str(row[1])) for row in info if int(row[5]) > 0))


def stable_object_id(values: Mapping[str, Any], pk: tuple[str, ...]) -> str:
    """Stable logical identity: the PK value, or canonical JSON of a composite PK."""
    if len(pk) == 1:
        return str(values[pk[0]])
    return canonical_json([values[name] for name in pk])


def is_decision_extension_table(connection: sqlite3.Connection, table: str) -> bool:
    return any(
        str(row[2]) == "decision_record" and str(row[3]) == "decision_id" and str(row[4]) == "decision_id"
        for row in connection.execute(f"PRAGMA foreign_key_list({quote_identifier(table)})")
    )


def derive_created_objects(connection: sqlite3.Connection, seq: int, tables: Iterable[str]) -> list[dict[str, Any]]:
    """Every non-decision row written with this sequence, read back from the database."""
    snapshots: list[dict[str, Any]] = []
    for table in sorted(set(tables)):
        if table in _LEDGER_INTERNAL_TABLES or is_decision_extension_table(connection, table):
            continue
        pk = primary_key_columns(connection, table)
        if not pk:
            raise sqlite3.IntegrityError(f"ledgered table lacks a stable primary key: {table}")
        cursor = connection.execute(f"SELECT * FROM {quote_identifier(table)} WHERE ledger_seq=?", (seq,))
        for row in cursor.fetchall():
            values = _row_values(cursor, row)
            snapshots.append({
                "object_type": table, "object_id": stable_object_id(values, pk), "entry_role": "created",
                "table": table, "row": values,
            })
    return snapshots


def verify_decisions(
    connection: sqlite3.Connection, seq: int, *, writable_tables: Iterable[str],
    declared: Iterable[DecisionIdentity] | None = None,
) -> list[dict[str, Any]]:
    """Canonical decision rows ↔ typed extension rows must match one-to-one for this batch."""
    records = connection.execute(
        "SELECT decision_id, decision_table, subject_id FROM decision_record WHERE ledger_seq=? ORDER BY decision_id", (seq,)
    ).fetchall()
    record_ids = {str(row[0]) for row in records}
    if declared is not None and record_ids != {item.decision_id for item in declared}:
        raise sqlite3.IntegrityError("canonical decision rows do not match the declared batch decisions")
    extension_tables = {str(row[1]) for row in records}
    extension_tables |= {t for t in set(writable_tables) if t not in _LEDGER_INTERNAL_TABLES and is_decision_extension_table(connection, t)}
    snapshots: list[dict[str, Any]] = []
    for table in sorted(extension_tables):
        qtable = quote_identifier(table)
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is None:
            raise sqlite3.IntegrityError(f"decision table does not exist: {table}")
        columns = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({qtable})")}
        if "decision_id" not in columns or "ledger_seq" not in columns:
            raise sqlite3.IntegrityError(f"decision table lacks decision_id or ledger_seq: {table}")
        fks = connection.execute(f"PRAGMA foreign_key_list({qtable})").fetchall()
        if not any(row[2] == "decision_record" and row[3] == "decision_id" and row[4] == "decision_id" for row in fks):
            raise sqlite3.IntegrityError(f"decision table lacks FK to decision_record: {table}")
        if not any(row[2] == "ledger_entry" and row[3] == "ledger_seq" and row[4] == "ledger_seq" for row in fks):
            raise sqlite3.IntegrityError(f"decision table lacks ledger_seq FK: {table}")
        cursor = connection.execute(f"SELECT * FROM {qtable} WHERE ledger_seq=?", (seq,))
        rows = cursor.fetchall()
        actual = {str(dict(zip([c[0] for c in cursor.description], row))["decision_id"]): _row_values(cursor, row) for row in rows}
        expected = {str(row[0]): str(row[2]) for row in records if str(row[1]) == table}
        if set(actual) != set(expected):
            raise sqlite3.IntegrityError(f"decision extension rows do not match declared decisions in {table}")
        for decision_id, values in sorted(actual.items()):
            if "subject_id" in values and str(values["subject_id"]) != expected[decision_id]:
                raise sqlite3.IntegrityError(f"decision extension subject mismatch in {table}: {decision_id}")
            snapshots.append({"decision_id": decision_id, "decision_table": table, "row": values})
    return snapshots


def compute_payload_hash(
    connection: SQLExecutor, seq: int, *, batch_id: str, entry_type: str, recorded_at: str, actor_id: str,
    objects: list[dict[str, Any]], decision_snapshots: list[dict[str, Any]],
) -> str:
    """Hash binding the batch metadata, every created row and every decision of ``seq``."""
    cursor = connection.execute("SELECT * FROM decision_record WHERE ledger_seq=? ORDER BY decision_id", (seq,))
    canonical = [_row_values(cursor, row) for row in cursor.fetchall()]
    payload = {
        "batch": {"batch_id": batch_id, "entry_type": entry_type, "recorded_at": recorded_at, "actor_id": actor_id},
        "objects": sorted(objects, key=lambda row: (row["object_type"], row["object_id"], row["entry_role"])),
        "decisions": canonical,
        "decision_domain_rows": sorted(decision_snapshots, key=lambda row: row["decision_id"]),
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def finalize_entry(
    connection: sqlite3.Connection, seq: int, *, batch_id: str, entry_type: str, recorded_at: str,
    actor_id: str, objects: list[dict[str, Any]], decision_snapshots: list[dict[str, Any]],
) -> BatchResult:
    """Record the object manifest, bind the payload hash and run the FK check."""
    for item in objects:
        connection.execute(
            "INSERT INTO ledger_entry_object(ledger_seq,object_type,object_id,entry_role) VALUES (?,?,?,?)",
            (seq, item["object_type"], item["object_id"], item["entry_role"]),
        )
    payload_hash = compute_payload_hash(
        connection, seq, batch_id=batch_id, entry_type=entry_type, recorded_at=recorded_at, actor_id=actor_id,
        objects=objects, decision_snapshots=decision_snapshots,
    )
    connection.execute("UPDATE ledger_entry SET payload_hash=? WHERE ledger_seq=?", (payload_hash, seq))
    # Chỉ kiểm FK các bảng batch này ghi (không quét cả DB mỗi batch: chi phí tăng theo kích thước DB).
    # Bảng append-only: chèn thêm không thể làm hỏng FK của bảng khác. Object thiếu "table" → kiểm cả DB.
    tables: set[str] | None = {"ledger_entry", "ledger_entry_object"}
    for item in objects:
        table = item.get("table")
        if not isinstance(table, str) or not table:
            tables = None
            break
        assert tables is not None
        tables.add(table)
    if tables is not None:
        for snapshot in decision_snapshots:
            tables |= {"decision_record", "decision_subject_seq", str(snapshot["decision_table"])}
    checks = ["PRAGMA foreign_key_check"] if tables is None else [
        f"PRAGMA foreign_key_check({quote_identifier(table)})" for table in sorted(tables)
    ]
    if any(connection.execute(check).fetchall() for check in checks):
        raise sqlite3.IntegrityError("ledger batch foreign-key check failed")
    return BatchResult(seq, batch_id, payload_hash)


def writer_authorizer(allowed_insert_tables: set[str] | frozenset[str]) -> Callable[..., int]:
    protected = _LEDGER_INTERNAL_TABLES

    def authorize(action: int, arg1: str | None, arg2: str | None, database: str | None, source: str | None) -> int:
        del database, source
        if action in {sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT, sqlite3.SQLITE_PRAGMA} or action in _DDL_ACTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() == "load_extension":
            return sqlite3.SQLITE_DENY
        if action in {sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE}:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_INSERT and (arg1 in protected or arg1 not in allowed_insert_tables):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    return authorize


# ---------------------------------------------------------------------------
# Standalone harness (raw connection) — kernel tests only
# ---------------------------------------------------------------------------

def initialize_ledger(connection: sqlite3.Connection) -> None:
    """Create/validate the standalone ledger schema; never migrate an older ledger."""
    if connection.in_transaction:
        raise RuntimeError("ledger initialization requires an idle connection")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA recursive_triggers = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    existing = connection.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
    fresh = not existing
    if not fresh:
        names = {str(row[1]) for row in existing if str(row[0]) == "table"}
        if "ledger_schema_meta" not in names:
            raise RuntimeError("unversioned ledger database rejected before DDL; no migration performed")
        meta_columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(ledger_schema_meta)")}
        if not {"key", "value"} <= meta_columns:
            raise RuntimeError("malformed ledger schema metadata rejected before DDL")
        version = connection.execute("SELECT value FROM ledger_schema_meta WHERE key='schema_version'").fetchone()
        if version is None or str(version[0]) != str(LEDGER_SCHEMA_VERSION):
            found = "missing" if version is None else str(version[0])
            raise RuntimeError(
                f"unsupported ledger schema version: {found}; expected {LEDGER_SCHEMA_VERSION}; no migration performed"
            )
        validate_ledger_schema(connection)
    connection.execute("BEGIN IMMEDIATE")
    try:
        for statement in statements(LEDGER_META_SCHEMA + LEDGER_SCHEMA):
            connection.execute(statement)
        install_ledger_seq_indexes(connection)
        clock_rows = connection.execute("SELECT clock_id,last_ledger_seq FROM ledger_clock").fetchall()
        if len(clock_rows) != 1 or int(clock_rows[0][0]) != 1 or int(clock_rows[0][1]) < 0:
            raise sqlite3.IntegrityError("ledger clock singleton is malformed")
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise sqlite3.IntegrityError("ledger schema foreign-key check failed")
        if fresh:
            connection.execute(
                "INSERT INTO ledger_schema_meta(key,value) VALUES ('schema_version',?)", (str(LEDGER_SCHEMA_VERSION),)
            )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


class _WriteCursor:
    """Cursor facade that does not expose sqlite3.Cursor.connection."""

    __slots__ = ("__cursor",)

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        self.__cursor = cursor

    @property
    def lastrowid(self) -> int | None:
        return self.__cursor.lastrowid

    @property
    def rowcount(self) -> int:
        return self.__cursor.rowcount

    @property
    def description(self) -> Any:
        return self.__cursor.description

    def fetchone(self) -> Any:
        return self.__cursor.fetchone()

    def fetchmany(self, size: int | None = None) -> list[Any]:
        return self.__cursor.fetchmany() if size is None else self.__cursor.fetchmany(size)

    def fetchall(self) -> list[Any]:
        return self.__cursor.fetchall()


class _WriteConnection:
    """Restricted SQL surface passed to a domain writer; transaction control stays with the kernel."""

    __slots__ = ("__connection",)

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.__connection = connection

    @staticmethod
    def _reject_replace(sql: str) -> None:
        if re.search(r"\bREPLACE\b", sql, flags=re.IGNORECASE):
            raise sqlite3.DatabaseError("REPLACE conflict actions are forbidden in append-only batches")

    def execute(self, sql: str, parameters: Any = ()) -> _WriteCursor:
        self._reject_replace(sql)
        return _WriteCursor(self.__connection.execute(sql, parameters))

    def executemany(self, sql: str, parameters: Any) -> _WriteCursor:
        self._reject_replace(sql)
        return _WriteCursor(self.__connection.executemany(sql, parameters))


def _declared_snapshot(
    connection: sqlite3.Connection, item: LedgerObject, object_table_map: Mapping[str, tuple[str, str]], seq: int,
) -> dict[str, Any]:
    """Resolve a declared object to exactly one existing row through a unique key."""
    mapping = object_table_map.get(item.object_type)
    if not isinstance(mapping, tuple) or len(mapping) != 2:
        raise ValueError(f"object_table_map entry must be (table, key_column): {item.object_type}")
    table, key_column = mapping
    qtable, qkey = quote_identifier(table), quote_identifier(key_column)
    info = connection.execute(f"PRAGMA table_info({qtable})").fetchall()
    columns = [str(row[1]) for row in info]
    if not columns or key_column not in columns:
        raise sqlite3.IntegrityError(f"object mapping does not resolve to a real key: {item.object_type}")
    if "ledger_seq" not in columns:
        raise sqlite3.IntegrityError(f"mapped object table lacks ledger_seq: {table}")
    pk = primary_key_columns(connection, table)
    unique_key = pk == (key_column,)
    if not unique_key:
        for index in connection.execute(f"PRAGMA index_list({qtable})").fetchall():
            if int(index[2]) != 1:
                continue
            indexed = [str(row[2]) for row in connection.execute(f"PRAGMA index_info({quote_identifier(str(index[1]))})")]
            if indexed == [key_column]:
                unique_key = True
                break
    if not unique_key or not pk:
        raise sqlite3.IntegrityError(f"mapped object key is not unique: {table}.{key_column}")
    if not any(str(row[2]) == "ledger_entry" and str(row[3]) == "ledger_seq" and str(row[4]) == "ledger_seq"
               for row in connection.execute(f"PRAGMA foreign_key_list({qtable})")):
        raise sqlite3.IntegrityError(f"mapped object table lacks ledger_seq FK: {table}")
    cursor = connection.execute(f"SELECT * FROM {qtable} WHERE {qkey}=?", (item.object_id,))
    rows = cursor.fetchall()
    if len(rows) != 1:
        raise sqlite3.IntegrityError(
            f"ledger object manifest does not resolve to exactly one row: {item.object_type}/{item.object_id}"
        )
    values = _row_values(cursor, rows[0])
    if values["ledger_seq"] is None or int(values["ledger_seq"]) > seq:
        raise sqlite3.IntegrityError(f"mapped object row has wrong ledger_seq: {table}/{item.object_id}")
    return {"object_type": item.object_type, "object_id": item.object_id, "entry_role": item.entry_role,
            "table": table, "pk_id": stable_object_id(values, pk), "row": values}


def append_batch(
    connection: sqlite3.Connection,
    *,
    batch_id: str,
    entry_type: str,
    recorded_at: str,
    actor_id: str | None,
    objects: Iterable[LedgerObject],
    object_table_map: Mapping[str, tuple[str, str]],
    decisions: Iterable[DecisionIdentity] = (),
    write: Callable[[Any, int], Any],
) -> BatchResult:
    """Standalone harness: one sequence, declared manifest, atomic commit or rollback."""
    if connection.in_transaction:
        raise RuntimeError("append_batch requires an idle connection")
    object_rows = tuple(objects)
    decision_rows = tuple(decisions)
    if not object_rows:
        raise ValueError("an append batch must enumerate at least one object")
    if any(not all(isinstance(v, str) and v.strip() for v in (x.object_type, x.object_id, x.entry_role)) for x in object_rows):
        raise ValueError("ledger object type, ID and role are mandatory")
    if len({(x.object_type, x.object_id, x.entry_role) for x in object_rows}) != len(object_rows):
        raise ValueError("duplicate ledger object mapping")
    if len({x.decision_id for x in decision_rows}) != len(decision_rows):
        raise ValueError("duplicate decision_id in batch")
    if not isinstance(object_table_map, Mapping):
        raise TypeError("object_table_map must map each object type to (table, key column)")
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise ValueError("append batch requires a registered actor_id")
    for item in decision_rows:
        validate_decision_identity(item, actor_id)
    used_mappings: set[tuple[str, str]] = set()
    for item in object_rows:
        if item.object_type not in object_table_map:
            raise ValueError(f"missing object_table_map entry for {item.object_type}")
        mapping = object_table_map[item.object_type]
        if not isinstance(mapping, tuple) or len(mapping) != 2:
            raise ValueError(f"object_table_map entry must be (table, key_column): {item.object_type}")
        quote_identifier(mapping[0])
        quote_identifier(mapping[1])
        used_mappings.add(mapping)
    if actor_type(connection, actor_id) is None or not is_eligible(connection, actor_id, CAP_LEDGER_APPEND):
        raise ValueError(f"append batch actor must be a registered actor currently eligible for {CAP_LEDGER_APPEND}")
    mapped_tables = {table for table, _ in used_mappings}
    decision_tables = {item.decision_table for item in decision_rows}
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA recursive_triggers = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("BEGIN IMMEDIATE")
    try:
        seq = allocate_entry(connection, batch_id=batch_id, entry_type=entry_type, recorded_at=recorded_at, actor_id=actor_id)
        for item in decision_rows:
            insert_decision(connection, seq, item, batch_actor_id=actor_id)
        allowed_insert_tables = mapped_tables | decision_tables
        guards = install_seq_guards(connection, seq, allowed_insert_tables)
        connection.set_authorizer(writer_authorizer(allowed_insert_tables))
        try:
            write(_WriteConnection(connection), seq)
            if not connection.in_transaction:
                raise sqlite3.IntegrityError("domain writer ended the kernel transaction")
        finally:
            connection.set_authorizer(None)
            drop_seq_guards(connection, guards)
        decision_snapshots = verify_decisions(connection, seq, writable_tables=decision_tables, declared=decision_rows)
        declared = [_declared_snapshot(connection, item, object_table_map, seq) for item in object_rows]
        created = derive_created_objects(connection, seq, mapped_tables)
        created_keys = {(row["table"], row["object_id"]) for row in created}
        declared_new = {(row["table"], row["pk_id"]) for row in declared if int(row["row"]["ledger_seq"]) == seq}
        if created_keys != declared_new:
            raise sqlite3.IntegrityError("unmanifested or missing new domain rows in " + ", ".join(sorted(
                {table for table, _ in created_keys ^ declared_new})))
        manifest = [{key: row[key] for key in ("object_type", "object_id", "entry_role", "table", "row")} for row in declared]
        result = finalize_entry(
            connection, seq, batch_id=batch_id, entry_type=entry_type, recorded_at=recorded_at,
            actor_id=actor_id, objects=manifest, decision_snapshots=decision_snapshots,
        )
        connection.commit()
        return result
    except BaseException:
        connection.rollback()
        raise


def _standalone_batch(connection: sqlite3.Connection, run: Callable[[], BatchResult]) -> BatchResult:
    if connection.in_transaction:
        raise RuntimeError("standalone ledger operation requires an idle connection")
    connection.execute("BEGIN IMMEDIATE")
    try:
        result = run()
        connection.commit()
        return result
    except BaseException:
        connection.rollback()
        raise


def bootstrap_actor_batch(
    connection: Any, *, actor_id: str, actor_type_value: str, display_label: str, created_at: str,
    batch_id: str, decision_id_prefix: str, capabilities: Iterable[str],
) -> int:
    """Inside an open transaction: first actor, seq 1 bootstrap entry and its eligibility grants."""
    if actor_type_value not in {"human", "system"}:
        raise ValueError("bootstrap actor must be a human or system actor")
    connection.execute(
        "INSERT INTO actor(actor_id,actor_type,display_label,created_at,created_by_actor_id,ledger_seq) VALUES (?,?,?,?,?,1)",
        (actor_id, actor_type_value, display_label, created_at, None),
    )
    seq = allocate_entry(connection, batch_id=batch_id, entry_type=BOOTSTRAP_ENTRY_TYPE, recorded_at=created_at, actor_id=actor_id)
    if seq != 1:
        raise sqlite3.IntegrityError("bootstrap must allocate ledger sequence 1")
    for index, capability in enumerate(dict.fromkeys(capabilities)):
        item = eligibility_decision(
            connection, decision_id=f"{decision_id_prefix}:{index}", granted_by=actor_id, actor_id=actor_id,
            capability=capability, eligible=True, decided_at=created_at,
            rationale="Bootstrap eligibility provisioned by the trusted offline host",
        )
        insert_decision(connection, seq, item, batch_actor_id=actor_id)
        write_eligibility(connection, seq, item)
    return seq


def register_actor(
    connection: sqlite3.Connection,
    *,
    actor_id: str,
    actor_type: str,
    display_label: str,
    created_at: str,
    created_by_actor_id: str | None = None,
    capabilities: Iterable[str] = (),
) -> BatchResult:
    """Standalone harness: register an immutable actor as its own ledger batch.

    The first actor is the bootstrap identity and receives BOOTSTRAP_CAPABILITIES
    plus ``capabilities``. Later actors are registered by an eligible registrar,
    who also grants ``capabilities`` in the same batch.
    """
    if not all(isinstance(value, str) and value.strip() for value in (actor_id, actor_type, display_label)):
        raise ValueError("actor_id, actor_type and display_label are required")
    if actor_type not in {"human", "system", "model"}:
        raise ValueError("unsupported actor_type")
    require_aware_timestamp(created_at, "created_at")
    caps = tuple(capabilities)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA recursive_triggers = ON")

    def run() -> BatchResult:
        empty = connection.execute("SELECT count(*) FROM actor").fetchone()[0] == 0
        if empty:
            if created_by_actor_id is not None:
                raise ValueError("first actor must be the explicit bootstrap identity")
            seq = bootstrap_actor_batch(
                connection, actor_id=actor_id, actor_type_value=actor_type, display_label=display_label,
                created_at=created_at, batch_id=f"actor-bootstrap:{actor_id}", decision_id_prefix=f"ELIG:{actor_id}:boot",
                capabilities=BOOTSTRAP_CAPABILITIES + caps,
            )
            batch_actor, entry_type = actor_id, BOOTSTRAP_ENTRY_TYPE
        else:
            if not created_by_actor_id:
                raise ValueError("subsequent actor registration requires created_by_actor_id")
            if actor_type_of(connection, created_by_actor_id) not in {"human", "system"} or not is_eligible(
                connection, created_by_actor_id, CAP_ACTOR_REGISTER
            ):
                raise ValueError("actor registrar must be an eligible human or system actor")
            seq = allocate_entry(
                connection, batch_id=f"actor-register:{actor_id}", entry_type="actor.register",
                recorded_at=created_at, actor_id=created_by_actor_id,
            )
            connection.execute(
                "INSERT INTO actor(actor_id,actor_type,display_label,created_at,created_by_actor_id,ledger_seq) VALUES (?,?,?,?,?,?)",
                (actor_id, actor_type, display_label, created_at, created_by_actor_id, seq),
            )
            for index, capability in enumerate(dict.fromkeys(caps)):
                item = eligibility_decision(
                    connection, decision_id=f"ELIG:{actor_id}:reg:{index}", granted_by=created_by_actor_id,
                    actor_id=actor_id, capability=capability, eligible=True, decided_at=created_at,
                    rationale="Eligibility granted at registration",
                )
                insert_decision(connection, seq, item, batch_actor_id=created_by_actor_id)
                write_eligibility(connection, seq, item)
            batch_actor, entry_type = created_by_actor_id, "actor.register"
        tables = {"actor", ELIGIBILITY_TABLE}
        snapshots = verify_decisions(connection, seq, writable_tables=tables)
        return finalize_entry(
            connection, seq, batch_id=f"actor-{'bootstrap' if empty else 'register'}:{actor_id}",
            entry_type=entry_type, recorded_at=created_at, actor_id=batch_actor,
            objects=derive_created_objects(connection, seq, tables), decision_snapshots=snapshots,
        )

    return _standalone_batch(connection, run)


def actor_type_of(connection: sqlite3.Connection, actor_id: str) -> str | None:
    return actor_type(connection, actor_id)


def set_actor_eligibility(
    connection: sqlite3.Connection, *, granted_by: str, actor_id: str, capabilities: Iterable[str],
    eligible: bool, decided_at: str, batch_id: str, rationale: str,
) -> BatchResult:
    """Standalone harness: append eligibility decisions (grant, revoke or reinstate)."""
    caps = tuple(dict.fromkeys(capabilities))
    if not caps:
        raise ValueError("at least one capability is required")
    require_aware_timestamp(decided_at, "decided_at")

    def run() -> BatchResult:
        seq = allocate_entry(connection, batch_id=batch_id, entry_type="actor.eligibility", recorded_at=decided_at, actor_id=granted_by)
        for index, capability in enumerate(caps):
            item = eligibility_decision(
                connection, decision_id=f"ELIG:{batch_id}:{index}", granted_by=granted_by, actor_id=actor_id,
                capability=capability, eligible=eligible, decided_at=decided_at, rationale=rationale,
            )
            insert_decision(connection, seq, item, batch_actor_id=granted_by)
            write_eligibility(connection, seq, item)
        snapshots = verify_decisions(connection, seq, writable_tables={ELIGIBILITY_TABLE})
        return finalize_entry(
            connection, seq, batch_id=batch_id, entry_type="actor.eligibility", recorded_at=decided_at,
            actor_id=granted_by, objects=[], decision_snapshots=snapshots,
        )

    return _standalone_batch(connection, run)

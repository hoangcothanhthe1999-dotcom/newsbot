"""Isolated database-wide append-batch ledger kernel for the A1 prototype.

This module is not wired into EventStore v2 or production code.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

LEDGER_SCHEMA_VERSION = 3
HUMAN_ONLY_DECISION_TYPES = frozenset({
    "event_update_review", "update_record_status", "update_relationship",
    "event_attribute", "event_article", "event_evidence_eligibility",
    "claim_evidence_link", "claim_verification", "event_update_verification",
    "evidence_independence", "entity_alias", "event_operation",
})

LEDGER_SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger_schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ledger_schema_meta_no_update
BEFORE UPDATE ON ledger_schema_meta BEGIN SELECT RAISE(ABORT, "ledger schema metadata is immutable"); END;
CREATE TRIGGER IF NOT EXISTS ledger_schema_meta_no_delete
BEFORE DELETE ON ledger_schema_meta BEGIN SELECT RAISE(ABORT, "ledger schema metadata is immutable"); END;
CREATE TABLE IF NOT EXISTS actor (
    actor_id TEXT PRIMARY KEY,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('human','system','model')),
    display_label TEXT NOT NULL,
    active INTEGER NOT NULL CHECK (active IN (0,1)),
    created_at TEXT NOT NULL,
    created_by_actor_id TEXT REFERENCES actor(actor_id)
);
CREATE TRIGGER IF NOT EXISTS actor_no_update
BEFORE UPDATE ON actor BEGIN SELECT RAISE(ABORT, "actor registry is append-only"); END;
CREATE TRIGGER IF NOT EXISTS actor_no_delete
BEFORE DELETE ON actor BEGIN SELECT RAISE(ABORT, "actor registry is append-only"); END;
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
    SELECT RAISE(ABORT, "ledger_clock must advance exactly to an existing ledger entry");
END;
CREATE TRIGGER IF NOT EXISTS ledger_clock_no_delete
BEFORE DELETE ON ledger_clock BEGIN SELECT RAISE(ABORT, "ledger_clock singleton cannot be deleted"); END;
CREATE TABLE IF NOT EXISTS ledger_entry (
    ledger_seq INTEGER PRIMARY KEY CHECK (ledger_seq > 0),
    batch_id TEXT NOT NULL UNIQUE,
    entry_type TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES actor(actor_id),
    payload_hash TEXT NOT NULL
);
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
    SELECT RAISE(ABORT, "ledger_entry is immutable except one-time payload hash finalization");
END;
CREATE TABLE IF NOT EXISTS ledger_entry_object (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    entry_role TEXT NOT NULL,
    PRIMARY KEY (ledger_seq, object_type, object_id, entry_role)
);
CREATE TABLE IF NOT EXISTS decision_record (
    decision_id TEXT PRIMARY KEY,
    decision_type TEXT NOT NULL,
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
    CHECK ((decision_action = 'revoke' AND revokes_decision_id IS NOT NULL) OR (decision_action != 'revoke' AND revokes_decision_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS decision_record_one_root_per_subject
ON decision_record(subject_type, subject_id) WHERE previous_decision_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS decision_record_one_child_per_parent
ON decision_record(previous_decision_id) WHERE previous_decision_id IS NOT NULL;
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
BEFORE DELETE ON ledger_entry BEGIN SELECT RAISE(ABORT, "ledger_entry is immutable"); END;
CREATE TRIGGER IF NOT EXISTS ledger_entry_object_no_update
BEFORE UPDATE ON ledger_entry_object BEGIN SELECT RAISE(ABORT, "ledger_entry_object is immutable"); END;
CREATE TRIGGER IF NOT EXISTS ledger_entry_object_no_delete
BEFORE DELETE ON ledger_entry_object BEGIN SELECT RAISE(ABORT, "ledger_entry_object is immutable"); END;
CREATE TRIGGER IF NOT EXISTS decision_record_actor_policy
BEFORE INSERT ON decision_record
BEGIN
    SELECT RAISE(ABORT, "decision actor must be active")
      WHERE NOT EXISTS (SELECT 1 FROM actor WHERE actor_id=NEW.decided_by_actor_id AND active=1);
    SELECT RAISE(ABORT, "decision type requires a human actor")
      WHERE NEW.decision_type IN ('event_update_review','update_record_status','update_relationship',
        'event_attribute','event_article','event_evidence_eligibility','claim_evidence_link',
        'claim_verification','event_update_verification','evidence_independence','entity_alias','event_operation')
        AND NOT EXISTS (SELECT 1 FROM actor WHERE actor_id=NEW.decided_by_actor_id AND actor_type='human' AND active=1);
END;
CREATE TRIGGER IF NOT EXISTS decision_record_add_subject_guard
AFTER INSERT ON decision_record
BEGIN
    INSERT INTO decision_subject_seq(ledger_seq, subject_type, subject_id, decision_id)
    VALUES (NEW.ledger_seq, NEW.subject_type, NEW.subject_id, NEW.decision_id);
END;
CREATE TRIGGER IF NOT EXISTS decision_record_no_update
BEFORE UPDATE ON decision_record BEGIN SELECT RAISE(ABORT, "decision_record is immutable"); END;
CREATE TRIGGER IF NOT EXISTS decision_record_no_delete
BEFORE DELETE ON decision_record BEGIN SELECT RAISE(ABORT, "decision_record is immutable"); END;
CREATE TRIGGER IF NOT EXISTS decision_subject_seq_no_update
BEFORE UPDATE ON decision_subject_seq BEGIN SELECT RAISE(ABORT, "decision_subject_seq is immutable"); END;
CREATE TRIGGER IF NOT EXISTS decision_subject_seq_no_delete
BEFORE DELETE ON decision_subject_seq BEGIN SELECT RAISE(ABORT, "decision_subject_seq is immutable"); END;
"""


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


def initialize_ledger(connection: sqlite3.Connection) -> None:
    """Create/validate the isolated ledger schema; never migrate an older ledger."""
    if connection.in_transaction:
        raise RuntimeError("ledger initialization requires an idle connection")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA recursive_triggers = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    existing = connection.execute(
        "SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
    ).fetchall()
    fresh = not existing
    if not fresh:
        names = {str(row[1]) for row in existing if str(row[0]) == "table"}
        if "ledger_schema_meta" not in names:
            raise RuntimeError("unversioned ledger database rejected before DDL; no migration performed")
        meta_columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(ledger_schema_meta)")}
        if not {"key", "value"} <= meta_columns:
            raise RuntimeError("malformed ledger schema metadata rejected before DDL")
        version = connection.execute(
            "SELECT value FROM ledger_schema_meta WHERE key='schema_version'"
        ).fetchone()
        if version is None or str(version[0]) != str(LEDGER_SCHEMA_VERSION):
            found = "missing" if version is None else str(version[0])
            raise RuntimeError(
                f"unsupported ledger schema version: {found}; expected {LEDGER_SCHEMA_VERSION}; no migration performed"
            )
        required = {
            "ledger_schema_meta": {"key", "value"},
            "actor": {"actor_id", "actor_type", "display_label", "active", "created_at", "created_by_actor_id"},
            "ledger_clock": {"clock_id", "last_ledger_seq"},
            "ledger_entry": {"ledger_seq", "batch_id", "entry_type", "recorded_at", "actor_id", "payload_hash"},
            "ledger_entry_object": {"ledger_seq", "object_type", "object_id", "entry_role"},
            "decision_record": {"decision_id", "decision_type", "subject_type", "subject_id", "decision_action", "previous_decision_id", "revokes_decision_id", "ledger_seq", "decided_by_actor_id", "decided_at", "rationale", "method_version", "payload_json"},
            "decision_subject_seq": {"ledger_seq", "subject_type", "subject_id", "decision_id"},
        }
        for table, expected in required.items():
            if table not in names:
                raise RuntimeError(f"malformed ledger schema rejected before DDL: missing {table}")
            actual = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({_quote_identifier(table)})")}
            if not expected <= actual:
                raise RuntimeError(f"malformed ledger schema rejected before DDL: {table} missing {sorted(expected-actual)}")

        expected_primary_keys = {
            "ledger_schema_meta": ("key",),
            "actor": ("actor_id",),
            "ledger_clock": ("clock_id",),
            "ledger_entry": ("ledger_seq",),
            "ledger_entry_object": ("ledger_seq", "object_type", "object_id", "entry_role"),
            "decision_record": ("decision_id",),
            "decision_subject_seq": ("ledger_seq", "subject_type", "subject_id"),
        }
        for table, expected_pk in expected_primary_keys.items():
            info = connection.execute(f"PRAGMA table_info({_quote_identifier(table)})").fetchall()
            actual_pk = tuple(name for _, name in sorted((int(row[5]), str(row[1])) for row in info if int(row[5]) > 0))
            if actual_pk != expected_pk:
                raise RuntimeError(f"malformed ledger schema rejected before DDL: {table} primary key {actual_pk} != {expected_pk}")

        expected_foreign_keys = {
            ("actor", "created_by_actor_id", "actor", "actor_id"),
            ("ledger_entry", "actor_id", "actor", "actor_id"),
            ("ledger_entry_object", "ledger_seq", "ledger_entry", "ledger_seq"),
            ("decision_record", "previous_decision_id", "decision_record", "decision_id"),
            ("decision_record", "revokes_decision_id", "decision_record", "decision_id"),
            ("decision_record", "ledger_seq", "ledger_entry", "ledger_seq"),
            ("decision_record", "decided_by_actor_id", "actor", "actor_id"),
            ("decision_subject_seq", "ledger_seq", "ledger_entry", "ledger_seq"),
        }
        actual_foreign_keys = {
            (table, str(row[3]), str(row[2]), str(row[4]))
            for table in required
            for row in connection.execute(f"PRAGMA foreign_key_list({_quote_identifier(table)})")
        }
        if not expected_foreign_keys <= actual_foreign_keys:
            raise RuntimeError(f"malformed ledger schema rejected before DDL: missing foreign keys {sorted(expected_foreign_keys-actual_foreign_keys)}")

        decision_subject_fk = connection.execute("PRAGMA foreign_key_list(decision_subject_seq)").fetchall()
        decision_subject_fk_groups = {}
        for row in decision_subject_fk:
            if str(row[2]) == "decision_record":
                decision_subject_fk_groups.setdefault(int(row[0]), set()).add((str(row[3]), str(row[4])))
        if not any(group == {
            ("decision_id", "decision_id"), ("ledger_seq", "ledger_seq"),
            ("subject_type", "subject_type"), ("subject_id", "subject_id")
        } for group in decision_subject_fk_groups.values()):
            raise RuntimeError("malformed ledger schema rejected before DDL: decision_subject_seq composite decision FK missing")

        def has_unique_index(table: str, columns: tuple[str, ...]) -> bool:
            for index in connection.execute(f"PRAGMA index_list({_quote_identifier(table)})").fetchall():
                if int(index[2]) != 1:
                    continue
                name = _quote_identifier(str(index[1]))
                actual = tuple(str(row[2]) for row in connection.execute(f"PRAGMA index_info({name})").fetchall())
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
        actual_triggers = {
            str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
        }
        if not required_triggers <= actual_triggers:
            raise RuntimeError(f"malformed ledger schema rejected before DDL: missing triggers {sorted(required_triggers-actual_triggers)}")

        required_indexes = {"decision_record_one_root_per_subject", "decision_record_one_child_per_parent"}
        actual_indexes = {
            str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")
        }
        if not required_indexes <= actual_indexes:
            raise RuntimeError(f"malformed ledger schema rejected before DDL: missing indexes {sorted(required_indexes-actual_indexes)}")

    connection.execute("BEGIN IMMEDIATE")
    try:
        for statement in _statements(LEDGER_SCHEMA):
            connection.execute(statement)
        clock_rows = connection.execute("SELECT clock_id,last_ledger_seq FROM ledger_clock").fetchall()
        if len(clock_rows) != 1 or int(clock_rows[0][0]) != 1 or int(clock_rows[0][1]) < 0:
            raise sqlite3.IntegrityError("ledger clock singleton is malformed")
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise sqlite3.IntegrityError("ledger schema foreign-key check failed")
        if fresh:
            connection.execute(
                "INSERT INTO ledger_schema_meta(key,value) VALUES ('schema_version',?)",
                (str(LEDGER_SCHEMA_VERSION),),
            )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def register_actor(
    connection: sqlite3.Connection,
    *,
    actor_id: str,
    actor_type: str,
    display_label: str,
    created_at: str,
    created_by_actor_id: str | None = None,
) -> None:
    """Register an immutable actor identity; first row is the explicit bootstrap identity."""
    if connection.in_transaction:
        raise RuntimeError("actor registration requires an idle connection")
    if not all(isinstance(value, str) and value.strip() for value in (actor_id, actor_type, display_label)):
        raise ValueError("actor_id, actor_type and display_label are required")
    if actor_type not in {"human", "system", "model"}:
        raise ValueError("unsupported actor_type")
    _require_aware_timestamp(created_at, "created_at")
    existing = connection.execute("SELECT count(*) FROM actor").fetchone()[0]
    if existing == 0 and created_by_actor_id is not None:
        raise ValueError("first actor must be the explicit bootstrap identity")
    if existing > 0:
        if not created_by_actor_id:
            raise ValueError("subsequent actor registration requires created_by_actor_id")
        creator = connection.execute(
            "SELECT actor_type,active FROM actor WHERE actor_id=?", (created_by_actor_id,)
        ).fetchone()
        if creator is None or int(creator[1]) != 1 or str(creator[0]) not in {"human", "system"}:
            raise ValueError("actor registrar must be an active human or system actor")
    connection.execute(
        "INSERT INTO actor(actor_id,actor_type,display_label,active,created_at,created_by_actor_id) VALUES (?,?,?,?,?,?)",
        (actor_id, actor_type, display_label, 1, created_at, created_by_actor_id),
    )
    connection.commit()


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


def _quote_identifier(value: str) -> str:
    if not value or not value.replace("_", "").isalnum() or value[0].isdigit():
        raise ValueError(f"invalid SQL identifier: {value!r}")
    return '"' + value + '"'


def _object_snapshot(
    connection: sqlite3.Connection,
    item: LedgerObject,
    object_table_map: Mapping[str, tuple[str, str]],
    ledger_seq: int,
) -> dict[str, Any]:
    if item.object_type not in object_table_map:
        raise sqlite3.IntegrityError(f"no physical table mapping for object type: {item.object_type}")
    mapping = object_table_map[item.object_type]
    if not isinstance(mapping, tuple) or len(mapping) != 2:
        raise ValueError(f"object_table_map entry must be (table, key_column): {item.object_type}")
    table, key_column = mapping
    qtable, qkey = _quote_identifier(table), _quote_identifier(key_column)
    table_info = connection.execute(f"PRAGMA table_info({qtable})").fetchall()
    columns = [str(row[1]) for row in table_info]
    if not columns or key_column not in columns:
        raise sqlite3.IntegrityError(f"object mapping does not resolve to a real key: {item.object_type}")
    if "ledger_seq" not in columns:
        raise sqlite3.IntegrityError(f"mapped object table lacks ledger_seq: {table}")
    primary_key_columns = [
        (int(row[5]), str(row[1])) for row in table_info if int(row[5]) > 0
    ]
    unique_key = primary_key_columns == [(1, key_column)]
    if not unique_key:
        for index in connection.execute(f"PRAGMA index_list({qtable})").fetchall():
            if int(index[2]) != 1:
                continue
            index_name = _quote_identifier(str(index[1]))
            indexed = [str(row[2]) for row in connection.execute(f"PRAGMA index_info({index_name})").fetchall()]
            if indexed == [key_column]:
                unique_key = True
                break
    if not unique_key:
        raise sqlite3.IntegrityError(f"mapped object key is not unique: {table}.{key_column}")
    foreign_keys = connection.execute(f"PRAGMA foreign_key_list({qtable})").fetchall()
    if not any(str(row[2]) == "ledger_entry" and str(row[3]) == "ledger_seq" and str(row[4]) == "ledger_seq" for row in foreign_keys):
        raise sqlite3.IntegrityError(f"mapped object table lacks ledger_seq FK: {table}")
    cursor = connection.execute(f"SELECT * FROM {qtable} WHERE {qkey}=?", (item.object_id,))
    rows = cursor.fetchall()
    if len(rows) != 1:
        raise sqlite3.IntegrityError(f"ledger object manifest does not resolve to exactly one row: {item.object_type}/{item.object_id}")
    values = dict(zip([str(col[0]) for col in cursor.description], rows[0]))
    if values["ledger_seq"] is None or int(values["ledger_seq"]) > ledger_seq:
        raise sqlite3.IntegrityError(f"mapped object row has wrong ledger_seq: {table}/{item.object_id}")
    for key, value in tuple(values.items()):
        if isinstance(value, bytes):
            values[key] = {"$bytes_hex": value.hex()}
    return {"object_type": item.object_type, "object_id": item.object_id, "entry_role": item.entry_role,
            "table": table, "key_column": key_column, "row": values}


def _require_aware_timestamp(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")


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
    _coordinator_managed: bool = False,
) -> BatchResult:
    """Allocate exactly one sequence and atomically write all batch members.

    `write` receives the allocated sequence; caller data cannot choose it.
    Decision rows must be inserted by `write` into their domain table and
    registered in decision_record/decision_subject_seq in this transaction.
    """
    if _coordinator_managed:
        if not connection.in_transaction:
            raise RuntimeError("coordinator-managed append_batch requires an active owner transaction")
    elif connection.in_transaction:
        raise RuntimeError("append_batch requires an idle connection")
    if not isinstance(batch_id, str) or not batch_id.strip() or not isinstance(entry_type, str) or not entry_type.strip():
        raise ValueError("batch_id and entry_type are required")
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise ValueError("append batch requires a registered actor_id")
    _require_aware_timestamp(recorded_at, "recorded_at")
    object_rows = tuple(objects)
    decision_rows = tuple(decisions)
    if not object_rows:
        raise ValueError("an append batch must enumerate at least one object")
    if any(not all(isinstance(value, str) and value.strip() for value in (x.object_type, x.object_id, x.entry_role)) for x in object_rows):
        raise ValueError("ledger object type, ID and role are mandatory")
    if len({(x.object_type, x.object_id, x.entry_role) for x in object_rows}) != len(object_rows):
        raise ValueError("duplicate ledger object mapping")
    if len({x.decision_id for x in decision_rows}) != len(decision_rows):
        raise ValueError("duplicate decision_id in batch")
    if not isinstance(object_table_map, Mapping):
        raise TypeError("object_table_map must map each object type to (table, key column)")
    for item in decision_rows:
        if not all(isinstance(value, str) and value.strip() for value in (
            item.decision_id, item.decision_table, item.subject_type, item.subject_id,
            item.decision_type, item.decided_by_actor_id, item.decided_at,
            item.rationale, item.method_version, item.payload_json
        )):
            raise ValueError("decision actor, time, rationale, method version and payload are mandatory")
        if any(value.strip().lower() in {"system", "unspecified", "prototype", "prototype-v1"} for value in (
            item.decided_by_actor_id, item.decided_at, item.rationale, item.method_version
        )):
            raise ValueError("placeholder decision metadata is not accepted")
        _require_aware_timestamp(item.decided_at, "decided_at")
        try:
            decision_payload = json.loads(item.payload_json)
        except (TypeError, json.JSONDecodeError) as error:
            raise ValueError("decision payload_json must be valid JSON") from error
        if not isinstance(decision_payload, dict):
            raise TypeError("decision payload_json must encode a JSON object")
        if actor_id is None or item.decided_by_actor_id != actor_id:
            raise ValueError("decision actor must match the append-batch actor")
    registered_actor = connection.execute(
        "SELECT active FROM actor WHERE actor_id=?", (actor_id,)
    ).fetchone()
    if registered_actor is None or int(registered_actor[0]) != 1:
        raise ValueError("append batch actor must be a registered actor and active")
    used_mappings: set[tuple[str, str]] = set()
    for item in object_rows:
        if item.object_type not in object_table_map:
            raise ValueError(f"missing object_table_map entry for {item.object_type}")
        mapping = object_table_map[item.object_type]
        if not isinstance(mapping, tuple) or len(mapping) != 2:
            raise ValueError(f"object_table_map entry must be (table, key_column): {item.object_type}")
        _quote_identifier(mapping[0])
        _quote_identifier(mapping[1])
        used_mappings.add(mapping)
    mapped_tables = {table for table, _ in used_mappings}
    decision_tables = {item.decision_table for item in decision_rows}
    for table in decision_tables:
        _quote_identifier(table)
    if not _coordinator_managed:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA recursive_triggers = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("BEGIN IMMEDIATE")
    try:
        batch_actor = connection.execute(
            "SELECT actor_type,active FROM actor WHERE actor_id=?", (actor_id,)
        ).fetchone()
        if batch_actor is None or int(batch_actor[1]) != 1:
            raise sqlite3.IntegrityError("append batch actor is missing or inactive")
        clock = connection.execute("SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1").fetchone()
        if clock is None:
            raise sqlite3.IntegrityError("ledger clock singleton missing")
        seq = int(clock[0]) + 1
        connection.execute(
            "INSERT INTO ledger_entry(ledger_seq,batch_id,entry_type,recorded_at,actor_id,payload_hash) VALUES (?,?,?,?,?,?)",
            (seq, batch_id, entry_type, recorded_at, actor_id, "PENDING"),
        )
        connection.execute("UPDATE ledger_clock SET last_ledger_seq=? WHERE clock_id=1", (seq,))
        for item in decision_rows:
            decision_actor = connection.execute(
                "SELECT actor_type,active FROM actor WHERE actor_id=?", (item.decided_by_actor_id,)
            ).fetchone()
            if decision_actor is None or int(decision_actor[1]) != 1:
                raise sqlite3.IntegrityError("decision actor is missing or inactive")
            if item.decision_type in HUMAN_ONLY_DECISION_TYPES and str(decision_actor[0]) != "human":
                raise sqlite3.IntegrityError("decision type requires a human actor")
            if item.decision_action not in {"assert", "supersede", "revoke"}:
                raise sqlite3.IntegrityError("unsupported decision action")
            if item.decision_action == "assert":
                if item.previous_decision_id is not None or item.revokes_decision_id is not None:
                    raise sqlite3.IntegrityError("root assertion cannot have predecessor or revoke target")
                prior = connection.execute(
                    "SELECT 1 FROM decision_record WHERE subject_type=? AND subject_id=?",
                    (item.subject_type, item.subject_id),
                ).fetchone()
                if prior is not None:
                    raise sqlite3.IntegrityError("decision subject already has a root")
            else:
                if item.previous_decision_id is None:
                    raise sqlite3.IntegrityError("non-root decision requires previous_decision_id")
                previous = connection.execute(
                    "SELECT subject_type,subject_id,ledger_seq,decision_action FROM decision_record WHERE decision_id=?",
                    (item.previous_decision_id,),
                ).fetchone()
                if previous is None or (previous[0], previous[1]) != (item.subject_type, item.subject_id):
                    raise sqlite3.IntegrityError("previous decision missing or belongs to another subject")
                if int(previous[2]) >= seq:
                    raise sqlite3.IntegrityError("decision sequence must increase")
                has_child = connection.execute(
                    "SELECT 1 FROM decision_record WHERE previous_decision_id=?",
                    (item.previous_decision_id,),
                ).fetchone()
                if has_child is not None:
                    raise sqlite3.IntegrityError("previous decision is not the current chain head")
                if item.decision_action == "revoke":
                    chain = connection.execute(
                        "SELECT decision_id, decision_action, revokes_decision_id "
                        "FROM decision_record WHERE subject_type=? AND subject_id=? "
                        "ORDER BY ledger_seq",
                        (item.subject_type, item.subject_id),
                    ).fetchall()
                    revoked: set[str] = set()
                    assertions: list[str] = []
                    for chain_row in chain:
                        chain_id, chain_action, chain_target = chain_row
                        if chain_action in {"assert", "supersede"}:
                            assertions.append(str(chain_id))
                        elif chain_action == "revoke":
                            if chain_target is None or chain_target not in assertions or chain_target in revoked:
                                raise sqlite3.IntegrityError("existing decision chain has invalid revoke target")
                            effective_before = next(
                                (candidate for candidate in reversed(assertions) if candidate not in revoked),
                                None,
                            )
                            if chain_target != effective_before:
                                raise sqlite3.IntegrityError("existing revoke does not target effective assertion")
                            revoked.add(str(chain_target))
                    effective = next(
                        (candidate for candidate in reversed(assertions) if candidate not in revoked),
                        None,
                    )
                    if item.revokes_decision_id != effective or effective is None:
                        raise sqlite3.IntegrityError("revoke target is not the currently effective assertion")
                elif item.revokes_decision_id is not None:
                    raise sqlite3.IntegrityError("only revoke decisions may name a revoke target")
            connection.execute(
                "INSERT INTO decision_record(decision_id,decision_type,subject_type,subject_id,decision_action,previous_decision_id,revokes_decision_id,ledger_seq,decided_by_actor_id,decided_at,rationale,method_version,payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (item.decision_id,item.decision_type,item.subject_type,item.subject_id,item.decision_action,item.previous_decision_id,item.revokes_decision_id,seq,item.decided_by_actor_id,item.decided_at,item.rationale,item.method_version,item.payload_json),
            )
        protected_tables = {"ledger_clock", "ledger_entry", "ledger_entry_object", "decision_record", "decision_subject_seq"}
        allowed_insert_tables = mapped_tables | decision_tables
        ddl_actions = {
            getattr(sqlite3, name) for name in (
                "SQLITE_CREATE_INDEX", "SQLITE_CREATE_TABLE", "SQLITE_CREATE_TEMP_INDEX",
                "SQLITE_CREATE_TEMP_TABLE", "SQLITE_CREATE_TEMP_TRIGGER", "SQLITE_CREATE_TEMP_VIEW",
                "SQLITE_CREATE_TRIGGER", "SQLITE_CREATE_VIEW", "SQLITE_CREATE_VTABLE",
                "SQLITE_DROP_INDEX", "SQLITE_DROP_TABLE", "SQLITE_DROP_TEMP_INDEX",
                "SQLITE_DROP_TEMP_TABLE", "SQLITE_DROP_TEMP_TRIGGER", "SQLITE_DROP_TEMP_VIEW",
                "SQLITE_DROP_TRIGGER", "SQLITE_DROP_VIEW", "SQLITE_DROP_VTABLE",
                "SQLITE_ALTER_TABLE", "SQLITE_ATTACH", "SQLITE_DETACH",
            ) if hasattr(sqlite3, name)
        }
        def authorize_writer(action: int, arg1: str | None, arg2: str | None, database: str | None, source: str | None) -> int:
            if action in {sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT, sqlite3.SQLITE_PRAGMA} or action in ddl_actions:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() == "load_extension":
                return sqlite3.SQLITE_DENY
            if action in {sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE}:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_INSERT and (arg1 in protected_tables or arg1 not in allowed_insert_tables):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        batch_guard_triggers: list[str] = []
        for table in sorted(allowed_insert_tables):
            qtable = _quote_identifier(table)
            columns = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({qtable})")}
            if "ledger_seq" not in columns:
                raise sqlite3.IntegrityError(f"writer table lacks ledger_seq: {table}")
            trigger_name = f"ledger_batch_seq_guard_{seq}_{table}"
            qtrigger = _quote_identifier(trigger_name)
            connection.execute(
                f"CREATE TEMP TRIGGER {qtrigger} BEFORE INSERT ON main.{qtable} "
                "WHEN NEW.ledger_seq IS NOT (SELECT last_ledger_seq FROM main.ledger_clock WHERE clock_id=1) "
                "BEGIN SELECT RAISE(ABORT, 'domain row ledger_seq must equal current batch sequence'); END"
            )
            batch_guard_triggers.append(trigger_name)
        connection.set_authorizer(authorize_writer)
        try:
            write(_WriteConnection(connection), seq)
            if not connection.in_transaction:
                raise sqlite3.IntegrityError("domain writer ended the kernel transaction")
        finally:
            connection.set_authorizer(None)
            for trigger_name in reversed(batch_guard_triggers):
                connection.execute(f"DROP TRIGGER temp.{_quote_identifier(trigger_name)}")
        decision_snapshots: list[dict[str, Any]] = []
        for item in decision_rows:
            table = item.decision_table
            quoted_table = _quote_identifier(table)
            table_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if table_exists is None:
                raise sqlite3.IntegrityError(f"decision table does not exist: {table}")
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({quoted_table})")}
            if "decision_id" not in columns or "ledger_seq" not in columns:
                raise sqlite3.IntegrityError(f"decision table lacks decision_id or ledger_seq: {table}")
            foreign_keys = connection.execute(f"PRAGMA foreign_key_list({quoted_table})").fetchall()
            if not any(row[2] == "decision_record" and row[3] == "decision_id" and row[4] == "decision_id" for row in foreign_keys):
                raise sqlite3.IntegrityError(f"decision table lacks FK to decision_record: {table}")
            if not any(row[2] == "ledger_entry" and row[3] == "ledger_seq" and row[4] == "ledger_seq" for row in foreign_keys):
                raise sqlite3.IntegrityError(f"decision table lacks ledger_seq FK: {table}")
            actual_extension_ids = {
                str(row[0]) for row in connection.execute(
                    f"SELECT decision_id FROM {quoted_table} WHERE ledger_seq=?", (seq,)
                ).fetchall()
            }
            expected_extension_ids = {
                candidate.decision_id for candidate in decision_rows if candidate.decision_table == table
            }
            if actual_extension_ids != expected_extension_ids:
                raise sqlite3.IntegrityError(f"decision extension rows do not match declared decisions in {table}")
            decision_cursor = connection.execute(f"SELECT * FROM {quoted_table} WHERE decision_id=?", (item.decision_id,))
            decision_rows_found = decision_cursor.fetchall()
            if len(decision_rows_found) != 1:
                raise sqlite3.IntegrityError(f"decision row missing or non-unique in {table}: {item.decision_id}")
            decision_values = dict(zip([str(col[0]) for col in decision_cursor.description], decision_rows_found[0]))
            if decision_values.get("ledger_seq") is None or int(decision_values["ledger_seq"]) != seq:
                raise sqlite3.IntegrityError(f"decision row has wrong ledger_seq in {table}: {item.decision_id}")
            if "subject_id" in decision_values and decision_values["subject_id"] != item.subject_id:
                raise sqlite3.IntegrityError(f"decision extension subject mismatch in {table}: {item.decision_id}")
            for key, value in tuple(decision_values.items()):
                if isinstance(value, bytes):
                    decision_values[key] = {"$bytes_hex": value.hex()}
            item_snapshot = {"decision_id": item.decision_id, "decision_table": table, "row": decision_values}
            # Preserve the complete domain decision row for the batch hash below.
            decision_snapshots.append(item_snapshot)
        object_snapshots = [_object_snapshot(connection, item, object_table_map, seq) for item in object_rows]
        for table, key_column in used_mappings:
            qtable, qkey = _quote_identifier(table), _quote_identifier(key_column)
            actual_ids = {
                str(row[0]) for row in connection.execute(
                    f"SELECT {qkey} FROM {qtable} WHERE ledger_seq=?", (seq,)
                ).fetchall()
            }
            expected_ids = {
                str(snapshot["object_id"]) for snapshot in object_snapshots
                if snapshot["table"] == table and snapshot["key_column"] == key_column
                and int(snapshot["row"]["ledger_seq"]) == seq
            }
            if actual_ids != expected_ids:
                raise sqlite3.IntegrityError(f"unmanifested or missing new domain rows in {table}")
        actual_decision_ids = {
            str(row[0]) for row in connection.execute(
                "SELECT decision_id FROM decision_record WHERE ledger_seq=?", (seq,)
            ).fetchall()
        }
        if actual_decision_ids != {item.decision_id for item in decision_rows}:
            raise sqlite3.IntegrityError("canonical decision rows do not match the declared batch decisions")
        for item in object_rows:
            connection.execute(
                "INSERT INTO ledger_entry_object(ledger_seq,object_type,object_id,entry_role) VALUES (?,?,?,?)",
                (seq, item.object_type, item.object_id, item.entry_role),
            )
        payload = {
            "batch": {"batch_id": batch_id, "entry_type": entry_type, "recorded_at": recorded_at, "actor_id": actor_id},
            "objects": sorted(object_snapshots, key=lambda row: (row["object_type"], row["object_id"], row["entry_role"])),
            "decisions": sorted(
                (x.decision_id, x.decision_table, x.decision_type, x.subject_type,
                 x.subject_id, x.decision_action, x.previous_decision_id,
                 x.revokes_decision_id, x.decided_by_actor_id, x.decided_at,
                 x.rationale, x.method_version, x.payload_json)
                for x in decision_rows
            ),
            "decision_domain_rows": sorted(
                decision_snapshots if decision_rows else [], key=lambda row: row["decision_id"]
            ),
        }
        payload_hash = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
        connection.execute("UPDATE ledger_entry SET payload_hash=? WHERE ledger_seq=?", (payload_hash, seq))
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise sqlite3.IntegrityError("ledger batch foreign-key check failed")
        if not _coordinator_managed:
            connection.commit()
        return BatchResult(seq, batch_id, payload_hash)
    except BaseException:
        if not _coordinator_managed:
            connection.rollback()
        raise


def _statements(script: str) -> tuple[str, ...]:
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines():
        buffer += line + "\n"
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                statements.append(statement)
            buffer = ""
    if buffer.strip():
        raise ValueError("incomplete ledger schema statement")
    return tuple(statements)

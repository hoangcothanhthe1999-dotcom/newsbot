"""Isolated database-wide append-batch ledger kernel for the A1 prototype.

This module is not wired into EventStore v2 or production code.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

LEDGER_SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger_clock (
    clock_id INTEGER PRIMARY KEY CHECK (clock_id = 1),
    last_ledger_seq INTEGER NOT NULL CHECK (last_ledger_seq >= 0)
);
INSERT OR IGNORE INTO ledger_clock(clock_id, last_ledger_seq) VALUES (1, 0);
CREATE TABLE IF NOT EXISTS ledger_entry (
    ledger_seq INTEGER PRIMARY KEY CHECK (ledger_seq > 0),
    batch_id TEXT NOT NULL UNIQUE,
    entry_type TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    actor_id TEXT,
    payload_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ledger_entry_object (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    entry_role TEXT NOT NULL,
    PRIMARY KEY (ledger_seq, object_type, object_id, entry_role)
);
CREATE TABLE IF NOT EXISTS decision_record (
    decision_id TEXT PRIMARY KEY,
    decision_table TEXT NOT NULL,
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    UNIQUE(decision_id, ledger_seq, subject_type, subject_id)
);
CREATE TABLE IF NOT EXISTS decision_subject_seq (
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    decision_id TEXT NOT NULL UNIQUE,
    PRIMARY KEY (ledger_seq, subject_type, subject_id),
    FOREIGN KEY (decision_id, ledger_seq, subject_type, subject_id)
      REFERENCES decision_record(decision_id, ledger_seq, subject_type, subject_id)
);
CREATE TRIGGER IF NOT EXISTS ledger_entry_no_update
BEFORE UPDATE ON ledger_entry BEGIN SELECT RAISE(ABORT, "ledger_entry is immutable"); END;
CREATE TRIGGER IF NOT EXISTS ledger_entry_no_delete
BEFORE DELETE ON ledger_entry BEGIN SELECT RAISE(ABORT, "ledger_entry is immutable"); END;
CREATE TRIGGER IF NOT EXISTS ledger_entry_object_no_update
BEFORE UPDATE ON ledger_entry_object BEGIN SELECT RAISE(ABORT, "ledger_entry_object is immutable"); END;
CREATE TRIGGER IF NOT EXISTS ledger_entry_object_no_delete
BEFORE DELETE ON ledger_entry_object BEGIN SELECT RAISE(ABORT, "ledger_entry_object is immutable"); END;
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


@dataclass(frozen=True)
class BatchResult:
    ledger_seq: int
    batch_id: str
    payload_hash: str


def initialize_ledger(connection: sqlite3.Connection) -> None:
    """Create the isolated ledger schema atomically; never migrate a domain DB."""
    if connection.in_transaction:
        raise RuntimeError("ledger initialization requires an idle connection")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA recursive_triggers = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("BEGIN IMMEDIATE")
    try:
        for statement in _statements(LEDGER_SCHEMA):
            connection.execute(statement)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise sqlite3.IntegrityError("ledger schema foreign-key check failed")
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def append_batch(
    connection: sqlite3.Connection,
    *,
    batch_id: str,
    entry_type: str,
    recorded_at: str,
    actor_id: str | None,
    objects: Iterable[LedgerObject],
    decisions: Iterable[DecisionIdentity] = (),
    write: Callable[[sqlite3.Connection, int], Any],
) -> BatchResult:
    """Allocate exactly one sequence and atomically write all batch members.

    `write` receives the allocated sequence; caller data cannot choose it.
    Decision rows must be inserted by `write` into their domain table and
    registered in decision_record/decision_subject_seq in this transaction.
    """
    if connection.in_transaction:
        raise RuntimeError("append_batch requires an idle connection")
    if not batch_id.strip() or not entry_type.strip() or not recorded_at.strip():
        raise ValueError("batch_id, entry_type and recorded_at are required")
    object_rows = tuple(objects)
    decision_rows = tuple(decisions)
    if not object_rows:
        raise ValueError("an append batch must enumerate at least one object")
    if len({(x.object_type, x.object_id, x.entry_role) for x in object_rows}) != len(object_rows):
        raise ValueError("duplicate ledger object mapping")
    if len({x.decision_id for x in decision_rows}) != len(decision_rows):
        raise ValueError("duplicate decision_id in batch")
    payload = {
        "objects": sorted((x.object_type, x.object_id, x.entry_role) for x in object_rows),
        "decisions": sorted((x.decision_id, x.decision_table, x.subject_type, x.subject_id) for x in decision_rows),
    }
    payload_hash = hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA recursive_triggers = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("BEGIN IMMEDIATE")
    try:
        clock = connection.execute("SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1").fetchone()
        if clock is None:
            raise sqlite3.IntegrityError("ledger clock singleton missing")
        seq = int(clock[0]) + 1
        connection.execute("UPDATE ledger_clock SET last_ledger_seq=? WHERE clock_id=1", (seq,))
        connection.execute(
            "INSERT INTO ledger_entry(ledger_seq,batch_id,entry_type,recorded_at,actor_id,payload_hash) VALUES (?,?,?,?,?,?)",
            (seq, batch_id, entry_type, recorded_at, actor_id, payload_hash),
        )
        for item in decision_rows:
            connection.execute(
                "INSERT INTO decision_record(decision_id,decision_table,subject_type,subject_id,ledger_seq) VALUES (?,?,?,?,?)",
                (item.decision_id, item.decision_table, item.subject_type, item.subject_id, seq),
            )
        write(connection, seq)
        for item in decision_rows:
            table = item.decision_table
            if not table.replace("_", "").isalnum():
                raise ValueError("invalid decision table identifier")
            table_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if table_exists is None:
                raise sqlite3.IntegrityError(f"decision table does not exist: {table}")
            columns = {row[1] for row in connection.execute('PRAGMA table_info("' + table + '")')}
            if "decision_id" not in columns:
                raise sqlite3.IntegrityError(f"decision table lacks decision_id: {table}")
            foreign_keys = connection.execute('PRAGMA foreign_key_list("' + table + '")').fetchall()
            if not any(row[2] == "decision_record" and row[3] == "decision_id" and row[4] == "decision_id" for row in foreign_keys):
                raise sqlite3.IntegrityError(f"decision table lacks FK to decision_record: {table}")
            quoted_table = '"' + table + '"'
            if connection.execute(f"SELECT 1 FROM {quoted_table} WHERE decision_id=?", (item.decision_id,)).fetchone() is None:
                raise sqlite3.IntegrityError(f"decision row missing from {table}: {item.decision_id}")
        for item in object_rows:
            connection.execute(
                "INSERT INTO ledger_entry_object(ledger_seq,object_type,object_id,entry_role) VALUES (?,?,?,?)",
                (seq, item.object_type, item.object_id, item.entry_role),
            )
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise sqlite3.IntegrityError("ledger batch foreign-key check failed")
        connection.commit()
        return BatchResult(seq, batch_id, payload_hash)
    except BaseException:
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


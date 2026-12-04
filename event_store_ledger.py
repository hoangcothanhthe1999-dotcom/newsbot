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
    decision_type TEXT NOT NULL,
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    decision_action TEXT NOT NULL CHECK (decision_action IN ('assert','supersede','revoke')),
    previous_decision_id TEXT REFERENCES decision_record(decision_id),
    revokes_decision_id TEXT REFERENCES decision_record(decision_id),
    ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq),
    decided_by_actor_id TEXT NOT NULL,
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
    decision_type: str = "generic"
    decision_action: str = "assert"
    previous_decision_id: str | None = None
    revokes_decision_id: str | None = None
    decided_by_actor_id: str = "system"
    decided_at: str = "unspecified"
    rationale: str = "prototype"
    method_version: str = "prototype-v1"
    payload_json: str = "{}"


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
        clock_rows = connection.execute("SELECT clock_id,last_ledger_seq FROM ledger_clock").fetchall()
        if len(clock_rows) != 1 or int(clock_rows[0][0]) != 1 or int(clock_rows[0][1]) < 0:
            raise sqlite3.IntegrityError("ledger clock singleton is malformed")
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
        "decisions": sorted(
            (
                x.decision_id, x.decision_table, x.decision_type, x.subject_type,
                x.subject_id, x.decision_action, x.previous_decision_id,
                x.revokes_decision_id, x.decided_by_actor_id, x.decided_at,
                x.rationale, x.method_version, x.payload_json,
            )
            for x in decision_rows
        ),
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
        connection.execute(
            "INSERT INTO ledger_entry(ledger_seq,batch_id,entry_type,recorded_at,actor_id,payload_hash) VALUES (?,?,?,?,?,?)",
            (seq, batch_id, entry_type, recorded_at, actor_id, payload_hash),
        )
        connection.execute("UPDATE ledger_clock SET last_ledger_seq=? WHERE clock_id=1", (seq,))
        for item in decision_rows:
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

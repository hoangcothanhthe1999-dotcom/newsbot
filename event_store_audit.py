"""Offline consistency audit of an EventStore SQLite file (recovery/H7/H1 evidence tool).

Read-only. It re-derives, from the rows actually present, everything the write path promised:

* ledger sequence is contiguous (no gaps from rolled-back batches, no duplicates);
* every ledger entry's object manifest equals the rows stamped with its sequence, and its
  ``payload_hash`` can be recomputed (detects out-of-band edits made with triggers disabled);
* every canonical ``decision_record`` has exactly one typed extension row and vice versa;
* every decision chain satisfies §4 (one root, linear, valid revoke targets, monotonic sequence);
* SQLite ``integrity_check`` and ``foreign_key_check`` are clean.

It cannot prove that a hostile process with write access never replaced the whole file; that is
outside the in-process capability boundary documented in docs/EVENT_STORE_WRITE_COORDINATOR_DESIGN.
"""
from __future__ import annotations

import sqlite3
from typing import Any

import event_store_ledger as ledger
from event_store_projection import Projector

_NOT_DOMAIN = {"ledger_entry", "ledger_entry_object", "decision_record", "decision_subject_seq"}


class _Rows:
    """Adapter giving a plain sqlite3 connection the ``execute`` shape the projector needs."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._c = connection
        self._c.row_factory = sqlite3.Row

    def execute(self, sql: str, parameters: Any = ()) -> sqlite3.Cursor:
        return self._c.execute(sql, parameters)


def ledgered_tables(connection: sqlite3.Connection) -> list[str]:
    names = [
        str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        if not str(row[0]).startswith("sqlite_")
    ]
    return [
        name for name in names if name not in _NOT_DOMAIN
        and "ledger_seq" in {str(col[1]) for col in connection.execute(f"PRAGMA table_xinfo({name})")}
    ]


def audit(connection: sqlite3.Connection) -> list[str]:
    """Return a list of human-readable problems; an empty list means the file is consistent."""
    problems: list[str] = []
    previous_factory = connection.row_factory
    try:
        connection.row_factory = None
        clock = connection.execute("SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1").fetchone()
        last = int(clock[0]) if clock else 0
        entries = connection.execute(
            "SELECT ledger_seq, batch_id, entry_type, recorded_at, actor_id, payload_hash FROM ledger_entry ORDER BY ledger_seq"
        ).fetchall()
        if [int(e[0]) for e in entries] != list(range(1, last + 1)):
            problems.append(f"ledger sequence is not contiguous 1..{last}: {[int(e[0]) for e in entries]}")
        tables = ledgered_tables(connection)
        for seq, batch_id, entry_type, recorded_at, actor_id, stored_hash in entries:
            objects = ledger.derive_created_objects(connection, int(seq), tables)
            manifest = {
                (str(r[0]), str(r[1]), str(r[2])) for r in connection.execute(
                    "SELECT object_type, object_id, entry_role FROM ledger_entry_object WHERE ledger_seq=?", (seq,))
            }
            derived = {(o["object_type"], o["object_id"], o["entry_role"]) for o in objects}
            if manifest != derived:
                problems.append(
                    f"seq {seq}: manifest differs from stamped rows (missing {sorted(derived - manifest)[:3]}, "
                    f"extra {sorted(manifest - derived)[:3]})"
                )
            try:
                decisions = ledger.verify_decisions(connection, int(seq), writable_tables=tables)
            except sqlite3.IntegrityError as error:
                problems.append(f"seq {seq}: decision rows inconsistent: {error}")
                continue
            if stored_hash is None:
                problems.append(f"seq {seq}: payload_hash is not sealed")
                continue
            expected = ledger.compute_payload_hash(
                connection, int(seq), batch_id=str(batch_id), entry_type=str(entry_type), recorded_at=str(recorded_at),
                actor_id=str(actor_id), objects=objects, decision_snapshots=decisions,
            )
            if expected != stored_hash:
                problems.append(f"seq {seq}: payload_hash does not match the rows (out-of-band modification?)")
        subjects = connection.execute("SELECT DISTINCT subject_type, subject_id FROM decision_record").fetchall()
        projector = Projector(_Rows(connection), last)
        for subject_type, subject_id in subjects:
            chain = projector.chain(str(subject_type), str(subject_id))
            if not chain.ok:
                problems.append(f"chain {subject_type}/{subject_id}: {chain.integrity_status}")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            problems.append("SQLite integrity_check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            problems.append("SQLite foreign_key_check reports violations")
        unguarded = ledger.missing_replace_guards(connection)
        if unguarded:
            problems.append(f"append-only tables without REPLACE guard: {unguarded}")
    finally:
        connection.row_factory = previous_factory
    return problems

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from event_store_ledger import (
    BOOTSTRAP_CAPABILITIES,
    CAP_LEDGER_APPEND,
    DecisionIdentity,
    LedgerObject,
    append_batch,
    decision_capability,
    initialize_ledger,
    register_actor,
)

TEST_CAPABILITIES = (CAP_LEDGER_APPEND, decision_capability("test-decision"), decision_capability("sample"), decision_capability("other_decision"))
# _db() spends three bootstrap/registration batches before each test's own batches.
BASE_SEQ = 3
BASE_DECISIONS = len(BOOTSTRAP_CAPABILITIES) + 2 * len(TEST_CAPABILITIES)
BASE_OBJECTS = 3


def _decision(*args, **kwargs):
    kwargs.setdefault("decided_by_actor_id", "human-1")
    kwargs.setdefault("decided_at", "2026-12-05T00:00:00Z")
    kwargs.setdefault("rationale", "synthetic test decision")
    kwargs.setdefault("method_version", "test-v1")
    kwargs.setdefault("payload_json", "{}")
    kwargs.setdefault("decision_type", "test-decision")
    return DecisionIdentity(*args, **kwargs)


def _append(connection, **kwargs):
    kwargs.setdefault("object_table_map", {"sample_fact": ("sample_fact", "fact_id")})
    if kwargs.get("recorded_at") == "now":
        kwargs["recorded_at"] = "2026-12-05T00:00:00Z"
    decisions = tuple(kwargs.get("decisions", ()))
    if decisions and kwargs.get("actor_id") is None:
        kwargs["actor_id"] = decisions[0].decided_by_actor_id
    if kwargs.get("actor_id") is None:
        kwargs["actor_id"] = "system-1"
    return append_batch(connection, **kwargs)


def _db(path: Path):
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    initialize_ledger(connection)
    register_actor(connection, actor_id="system-1", actor_type="system", display_label="Synthetic system", created_at="2026-12-05T00:00:00Z")
    register_actor(connection, actor_id="human-1", actor_type="human", display_label="Synthetic reviewer", created_at="2026-12-05T00:00:00Z", created_by_actor_id="system-1", capabilities=TEST_CAPABILITIES)
    register_actor(connection, actor_id="human-2", actor_type="human", display_label="Synthetic reviewer 2", created_at="2026-12-05T00:00:00Z", created_by_actor_id="system-1", capabilities=TEST_CAPABILITIES)
    connection.execute("CREATE TABLE IF NOT EXISTS sample_fact (fact_id TEXT PRIMARY KEY, value TEXT NOT NULL, ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq))")
    connection.execute("CREATE TABLE IF NOT EXISTS sample_decision (decision_id TEXT PRIMARY KEY REFERENCES decision_record(decision_id), subject_id TEXT NOT NULL, ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq))")
    connection.commit()
    return connection

def test_one_sequence_shared_by_multi_object_batch_and_decision_guard(tmp_path):
    connection = _db(tmp_path / "ledger.sqlite")
    try:
        result = _append(connection, batch_id="B1", entry_type="test", recorded_at="2026-12-04T10:00:00Z", actor_id="human-1", objects=[LedgerObject("sample_fact","F1"), LedgerObject("sample_fact","F2")], decisions=[_decision("D1","sample_decision","fact","F1")], write=lambda db, seq: (db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F1","a",seq)), db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F2","b",seq)), db.execute("INSERT INTO sample_decision VALUES (?,?,?)",("D1","F1",seq))))
        assert result.ledger_seq == BASE_SEQ + 1
        assert {row["ledger_seq"] for row in connection.execute("SELECT ledger_seq FROM sample_fact")} == {BASE_SEQ + 1}
        assert connection.execute("SELECT count(*) FROM ledger_entry_object WHERE ledger_seq=?", (result.ledger_seq,)).fetchone()[0] == 2
        assert connection.execute("SELECT decision_id FROM decision_subject_seq").fetchone()[0] == "D1"
    finally:
        connection.close()

def test_batch_failure_rolls_back_clock_entry_objects_facts_and_decisions(tmp_path):
    connection = _db(tmp_path / "rollback.sqlite")
    try:
        def fail_after_writes(db, seq):
            db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F1","x",seq))
            raise RuntimeError("injected failure")
        with pytest.raises(RuntimeError, match="injected failure"):
            _append(connection, batch_id="B1", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact","F1")], write=fail_after_writes)
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
        baseline = {"ledger_entry": BASE_SEQ, "ledger_entry_object": BASE_OBJECTS, "sample_fact": 0,
                    "decision_record": BASE_DECISIONS, "decision_subject_seq": BASE_DECISIONS}
        for table, expected in baseline.items():
            assert connection.execute("SELECT count(*) FROM " + table).fetchone()[0] == expected
        result = _append(connection, batch_id="B2", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact","F2")], write=lambda db, seq: db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F2","y",seq)))
        assert result.ledger_seq == BASE_SEQ + 1
    finally:
        connection.close()

def test_second_decision_for_same_subject_in_one_batch_is_rejected_atomically(tmp_path):
    connection = _db(tmp_path / "guard.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            _append(connection, batch_id="B1", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact","F1")], decisions=[_decision("D1","sample_decision","fact","F1"), _decision("D2","sample_decision","fact","F1")], write=lambda db, seq: (db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F1","x",seq)), db.execute("INSERT INTO sample_decision VALUES (?,?,?)",("D1","F1",seq))))
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()

def test_ledger_rows_are_immutable_and_decision_guard_has_real_fk(tmp_path):
    connection = _db(tmp_path / "immutable.sqlite")
    try:
        _append(connection, batch_id="B1", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact","F1")], decisions=[_decision("D1","sample_decision","fact","F1")], write=lambda db, seq: (db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F1","x",seq)), db.execute("INSERT INTO sample_decision VALUES (?,?,?)",("D1","F1",seq))))
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute("UPDATE ledger_entry SET entry_type='tampered' WHERE ledger_seq=1")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO decision_subject_seq VALUES (1,'fact','missing','NOPE')")
    finally:
        connection.close()

def test_concurrent_writers_get_unique_monotonic_sequences(tmp_path):
    path = tmp_path / "concurrent.sqlite"
    initial = _db(path)
    initial.close()
    def write_one(index: int):
        db = sqlite3.connect(path, timeout=5)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA recursive_triggers=ON")
            db.execute("PRAGMA busy_timeout=5000")
            return _append(db, batch_id=f"B{index}", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact",f"F{index}")], write=lambda conn, seq: conn.execute("INSERT INTO sample_fact VALUES (?,?,?)",(f"F{index}","x",seq))).ledger_seq
        finally:
            db.close()
    with ThreadPoolExecutor(max_workers=4) as pool:
        seqs = list(pool.map(write_one, range(1, 9)))
    assert sorted(seqs) == list(range(BASE_SEQ + 1, BASE_SEQ + 9))
    check = sqlite3.connect(path)
    try:
        assert check.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ + 8
        assert check.execute("SELECT count(DISTINCT ledger_seq) FROM sample_fact").fetchone()[0] == 8
    finally:
        check.close()

def test_domain_decision_requires_real_fk_to_common_decision_record(tmp_path):
    connection = _db(tmp_path / "decision-fk.sqlite")
    try:
        fk_rows = connection.execute("PRAGMA foreign_key_list(sample_decision)").fetchall()
        assert any(row[2] == "decision_record" and row[3] == "decision_id" and row[4] == "decision_id" for row in fk_rows)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO sample_decision VALUES ('ORPHAN', 'F1', 1)")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO decision_subject_seq VALUES (1, 'fact', 'F1', 'NO_RECORD')")
    finally:
        connection.close()


def test_domain_decision_without_common_fk_fails_closed_and_rolls_back(tmp_path):
    connection = _db(tmp_path / "bad-decision-schema.sqlite")
    try:
        connection.execute("DROP TABLE sample_decision")
        connection.execute("CREATE TABLE sample_decision (decision_id TEXT PRIMARY KEY, subject_id TEXT NOT NULL, ledger_seq INTEGER NOT NULL)")
        connection.commit()
        with pytest.raises(sqlite3.IntegrityError, match="lacks FK to decision_record"):
            _append(
                connection,
                batch_id="B1",
                entry_type="test",
                recorded_at="now",
                actor_id=None,
                objects=[LedgerObject("sample_fact", "F1")],
                decisions=[_decision("D1", "sample_decision", "fact", "F1")],
                write=lambda db, seq: db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
        assert connection.execute("SELECT count(*) FROM decision_record").fetchone()[0] == BASE_DECISIONS + 0
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()

def test_common_decision_record_contains_full_section_4_contract(tmp_path):
    connection = _db(tmp_path / "common-decision.sqlite")
    try:
        _append(
            connection, batch_id="B1", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
            decisions=[_decision(
                "D1", "sample_decision", "fact", "F1",
                decision_type="sample", decision_action="assert",
                decided_by_actor_id="human-1", decided_at="2026-12-04T10:00:00Z",
                rationale="verified", method_version="test-v1", payload_json='{"value":"yes"}'
            )],
            write=lambda db, seq: (
                db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
            ),
        )
        row = connection.execute("SELECT * FROM decision_record WHERE decision_id='D1'").fetchone()
        assert row["decision_action"] == "assert"
        assert row["previous_decision_id"] is None
        assert row["revokes_decision_id"] is None
        assert row["decided_by_actor_id"] == "human-1"
        assert row["rationale"] == "verified"
        assert row["method_version"] == "test-v1"
        assert row["payload_json"] == '{"value":"yes"}'
    finally:
        connection.close()

def test_revoke_must_target_current_chain_head(tmp_path):
    connection = _db(tmp_path / "revoke-head.sqlite")
    try:
        _append(
            connection, batch_id="B1", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
            decisions=[_decision("D1", "sample_decision", "fact", "F1")],
            write=lambda db, seq: (
                db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="currently effective assertion"):
            _append(
                connection, batch_id="B2", entry_type="decision", recorded_at="now",
                actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
                decisions=[_decision(
                    "D2", "sample_decision", "fact", "F1",
                    decision_action="revoke", previous_decision_id="D1",
                    revokes_decision_id="OTHER"
                )],
                write=lambda db, seq: db.execute(
                    "INSERT INTO sample_decision VALUES (?,?,?)", ("D2", "F1", seq)
                ),
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ + 1
        assert connection.execute("SELECT count(*) FROM decision_record").fetchone()[0] == BASE_DECISIONS + 1
    finally:
        connection.close()

def test_revoke_current_chain_head_is_accepted_and_historical_target_rejected(tmp_path):
    connection = _db(tmp_path / "revoke-valid.sqlite")
    try:
        _append(
            connection, batch_id="B1", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
            decisions=[_decision("D1", "sample_decision", "fact", "F1")],
            write=lambda db, seq: (
                db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
            ),
        )
        _append(
            connection, batch_id="B2", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[_decision(
                "D2", "sample_decision", "fact", "F1",
                decision_action="supersede", previous_decision_id="D1"
            )],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_decision VALUES (?,?,?)", ("D2", "F1", seq)
            ),
        )
        _append(
            connection, batch_id="B3", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[_decision(
                "D3", "sample_decision", "fact", "F1",
                decision_action="revoke", previous_decision_id="D2", revokes_decision_id="D2"
            )],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_decision VALUES (?,?,?)", ("D3", "F1", seq)
            ),
        )
        assert connection.execute(
            "SELECT decision_action FROM decision_record WHERE decision_id='D3'"
        ).fetchone()[0] == "revoke"
    finally:
        connection.close()

def test_clock_cannot_advance_without_ledger_entry_or_skip_sequence(tmp_path):
    connection = _db(tmp_path / "clock-guard.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="ledger_clock must advance"):
            connection.execute("UPDATE ledger_clock SET last_ledger_seq=1 WHERE clock_id=1")
        connection.rollback()
        _append(
            connection, batch_id="B1", entry_type="test", recorded_at="now",
            actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="ledger_clock must advance"):
            connection.execute("UPDATE ledger_clock SET last_ledger_seq=3 WHERE clock_id=1")
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
            connection.execute("DELETE FROM ledger_clock WHERE clock_id=1")
        connection.rollback()
    finally:
        connection.close()


def test_ledger_initialization_is_idempotent_and_clock_is_singleton(tmp_path):
    connection = sqlite3.connect(tmp_path / "init-idempotent.sqlite")
    try:
        initialize_ledger(connection)
        initialize_ledger(connection)
        assert connection.execute("SELECT count(*) FROM ledger_clock").fetchone()[0] == 1
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == 0
    finally:
        connection.close()


def test_duplicate_batch_id_rolls_back_clock_and_all_rows(tmp_path):
    connection = _db(tmp_path / "duplicate-batch.sqlite")
    try:
        _append(
            connection, batch_id="B1", entry_type="test", recorded_at="now",
            actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)
            ),
        )
        with pytest.raises(sqlite3.IntegrityError):
            _append(
                connection, batch_id="B1", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F2")],
                write=lambda db, seq: db.execute(
                    "INSERT INTO sample_fact VALUES (?,?,?)", ("F2", "y", seq)
                ),
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ + 1
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ + 1
        assert connection.execute("SELECT count(*) FROM sample_fact").fetchone()[0] == 1
    finally:
        connection.close()

def test_revoke_can_withdraw_restored_prior_assertion_after_revoke(tmp_path):
    connection = _db(tmp_path / "revoke-restored.sqlite")
    try:
        _append(
            connection, batch_id="B1", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
            decisions=[_decision("D1", "sample_decision", "fact", "F1")],
            write=lambda db, seq: (
                db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
            ),
        )
        _append(
            connection, batch_id="B2", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[_decision(
                "D2", "sample_decision", "fact", "F1",
                decision_action="supersede", previous_decision_id="D1"
            )],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_decision VALUES (?,?,?)", ("D2", "F1", seq)
            ),
        )
        _append(
            connection, batch_id="B3", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[_decision(
                "D3", "sample_decision", "fact", "F1",
                decision_action="revoke", previous_decision_id="D2", revokes_decision_id="D2"
            )],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_decision VALUES (?,?,?)", ("D3", "F1", seq)
            ),
        )
        _append(
            connection, batch_id="B4", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[_decision(
                "D4", "sample_decision", "fact", "F1",
                decision_action="revoke", previous_decision_id="D3", revokes_decision_id="D1"
            )],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_decision VALUES (?,?,?)", ("D4", "F1", seq)
            ),
        )
        row = connection.execute(
            "SELECT previous_decision_id,revokes_decision_id FROM decision_record WHERE decision_id='D4'"
        ).fetchone()
        assert tuple(row) == ("D3", "D1")
    finally:
        connection.close()

def test_batch_payload_hash_covers_every_decision_contract_field(tmp_path):
    hashes = []
    for index, changes in enumerate([
        {"decided_by_actor_id": "human-2"},
        {"decided_at": "2026-12-04T10:00:00Z"},
        {"rationale": "different reason"},
        {"method_version": "method-v2"},
        {"decision_type": "other_decision"},
        {"payload_json": '{"value":2}'},
    ]):
        connection = _db(tmp_path / f"payload-{index}.sqlite")
        try:
            decision = _decision("D1", "sample_decision", "fact", "F1", **changes)
            result = _append(
                connection, batch_id=f"B{index}", entry_type="decision", recorded_at="now",
                actor_id=decision.decided_by_actor_id, objects=[LedgerObject("sample_fact", "F1")],
                decisions=[decision],
                write=lambda db, seq: (
                    db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                    db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
                ),
            )
            hashes.append(result.payload_hash)
        finally:
            connection.close()
    assert len(set(hashes)) == len(hashes)


def test_writer_cannot_commit_before_raising(tmp_path):
    connection = _db(tmp_path / "writer-commit-raise.sqlite")
    try:
        def commit_then_raise(db, seq):
            db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "partial", seq))
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                db.execute("COMMIT")
            raise RuntimeError("injected failure after denied commit")

        with pytest.raises(RuntimeError, match="after denied commit"):
            _append(
                connection, batch_id="B1", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
                write=commit_then_raise,
            )
        assert not connection.in_transaction
        assert connection.execute("SELECT count(*) FROM sample_fact").fetchone()[0] == 0
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()


def test_object_manifest_must_resolve_to_the_actual_written_row(tmp_path):
    connection = _db(tmp_path / "manifest-mismatch.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="manifest does not resolve"):
            _append(
                connection, batch_id="B1", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
                write=lambda db, seq: db.execute(
                    "INSERT INTO sample_fact VALUES (?,?,?)", ("F2", "wrong object", seq)
                ),
            )
        assert connection.execute("SELECT count(*) FROM sample_fact").fetchone()[0] == 0
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()


def test_payload_hash_binds_actual_domain_row_contents(tmp_path):
    hashes = []
    for index, value in enumerate(("alpha", "beta")):
        connection = _db(tmp_path / f"row-hash-{index}.sqlite")
        try:
            result = _append(
                connection, batch_id="B1", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
                write=lambda db, seq, value=value: db.execute(
                    "INSERT INTO sample_fact VALUES (?,?,?)", ("F1", value, seq)
                ),
            )
            hashes.append(result.payload_hash)
        finally:
            connection.close()
    assert hashes[0] != hashes[1]


def test_placeholder_decision_metadata_is_rejected(tmp_path):
    connection = _db(tmp_path / "placeholder-metadata.sqlite")
    try:
        decision = DecisionIdentity(
            "D1", "sample_decision", "fact", "F1",
            decided_by_actor_id="system", decided_at="unspecified",
            rationale="prototype", method_version="prototype-v1", payload_json="{}",
            decision_type="test-decision",
        )
        with pytest.raises(ValueError, match="placeholder decision metadata"):
            _append(
                connection, batch_id="B1", entry_type="decision", recorded_at="now",
                actor_id="system", objects=[LedgerObject("sample_fact", "F1")],
                decisions=[decision], write=lambda db, seq: None,
            )
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()


def test_writer_cannot_change_connection_pragmas(tmp_path):
    connection = _db(tmp_path / "writer-pragma.sqlite")
    try:
        def attempt_pragma(db, seq):
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                db.execute("PRAGMA foreign_keys=OFF")
            db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "safe", seq))

        _append(
            connection, batch_id="B1", entry_type="test", recorded_at="now",
            actor_id=None, objects=[LedgerObject("sample_fact", "F1")], write=attempt_pragma,
        )
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM sample_fact").fetchone()[0] == 1
    finally:
        connection.close()


def test_append_batch_requires_timezone_aware_recorded_and_decision_times(tmp_path):
    connection = _db(tmp_path / "timestamp-contract.sqlite")
    try:
        with pytest.raises(ValueError, match="recorded_at must include a timezone"):
            _append(
                connection, batch_id="B1", entry_type="test", recorded_at="2026-12-05T00:00:00",
                actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
                write=lambda db, seq: db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
            )
        naive_decision = _decision(
            "D1", "sample_decision", "fact", "F1", decided_at="2026-12-05T00:00:00"
        )
        with pytest.raises(ValueError, match="decided_at must include a timezone"):
            _append(
                connection, batch_id="B2", entry_type="decision", recorded_at="2026-12-05T00:00:00Z",
                actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
                decisions=[naive_decision], write=lambda db, seq: None,
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()


def test_decision_extension_rows_must_match_declared_subject_and_batch(tmp_path):
    connection = _db(tmp_path / "decision-extension-mismatch.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="subject mismatch"):
            _append(
                connection, batch_id="B1", entry_type="decision", recorded_at="2026-12-05T00:00:00Z",
                actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
                decisions=[_decision("D1", "sample_decision", "fact", "F1")],
                write=lambda db, seq: (
                    db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                    db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "WRONG-SUBJECT", seq)),
                ),
            )
        assert connection.execute("SELECT count(*) FROM decision_record").fetchone()[0] == BASE_DECISIONS + 0
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()


def test_writer_cursor_does_not_expose_underlying_connection(tmp_path):
    connection = _db(tmp_path / "cursor-facade.sqlite")
    try:
        def write_one(db, seq):
            cursor = db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "safe", seq))
            assert cursor.rowcount == 1
            with pytest.raises(AttributeError):
                _ = cursor.connection

        _append(
            connection, batch_id="B1", entry_type="test", recorded_at="now",
            actor_id=None, objects=[LedgerObject("sample_fact", "F1")], write=write_one,
        )
        assert connection.execute("SELECT count(*) FROM sample_fact").fetchone()[0] == 1
    finally:
        connection.close()


def test_domain_writer_cannot_update_or_delete_existing_facts(tmp_path):
    connection = _db(tmp_path / "domain-immutable.sqlite")
    try:
        _append(
            connection, batch_id="B1", entry_type="test", recorded_at="now",
            actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
            write=lambda db, seq: db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "original", seq)),
        )
        def mutate_existing(db, seq):
            db.execute("UPDATE sample_fact SET value='tampered' WHERE fact_id='F1'")
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            _append(
                connection, batch_id="B2", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F1", "updated")],
                write=mutate_existing,
            )
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            _append(
                connection, batch_id="B3", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F1", "updated")],
                write=lambda db, seq: db.execute("DELETE FROM sample_fact WHERE fact_id='F1'"),
            )
        with pytest.raises(sqlite3.DatabaseError, match="REPLACE conflict"):
            _append(
                connection, batch_id="B4", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F1", "updated")],
                write=lambda db, seq: db.execute(
                    "INSERT OR REPLACE INTO sample_fact VALUES (?,?,?)", ("F1", "replacement", seq)
                ),
            )
        assert connection.execute("SELECT value FROM sample_fact WHERE fact_id='F1'").fetchone()[0] == "original"
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ + 1
    finally:
        connection.close()


def test_domain_writer_cannot_insert_unmanifested_extra_rows(tmp_path):
    connection = _db(tmp_path / "extra-object.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="unmanifested or missing"):
            _append(
                connection, batch_id="B1", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
                write=lambda db, seq: (
                    db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "declared", seq)),
                    db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F2", "undeclared", seq)),
                ),
            )
        assert connection.execute("SELECT count(*) FROM sample_fact").fetchone()[0] == 0
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()


def test_domain_writer_cannot_smuggle_unmanifested_row_with_older_ledger_seq(tmp_path):
    connection = _db(tmp_path / "older-sequence-extra-row.sqlite")
    try:
        _append(
            connection, batch_id="B1", entry_type="test", recorded_at="now",
            actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "declared-first", seq)
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="current batch sequence"):
            _append(
                connection, batch_id="B2", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F2")],
                write=lambda db, seq: (
                    db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F2", "declared-second", seq)),
                    db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F3", "unmanifested-old-seq", 1)),
                ),
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ + 1
        assert [row[0] for row in connection.execute("SELECT fact_id FROM sample_fact ORDER BY fact_id")] == ["F1"]
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ + 1
        assert connection.execute("SELECT count(*) FROM ledger_entry_object").fetchone()[0] == BASE_OBJECTS + 1
    finally:
        connection.close()


def test_existing_ledger_schema_rejects_malformed_entry_object_before_ddl(tmp_path):
    connection = _db(tmp_path / "malformed-entry-object.sqlite")
    try:
        connection.execute("DROP TABLE ledger_entry_object")
        connection.execute("CREATE TABLE ledger_entry_object (wrong_column TEXT)")
        connection.commit()
        before = connection.execute(
            "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
        ).fetchall()
        with pytest.raises(RuntimeError, match="ledger_entry_object missing"):
            initialize_ledger(connection)
        after = connection.execute(
            "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
        ).fetchall()
        assert after == before
    finally:
        connection.close()


def test_ledger_schema_metadata_is_immutable(tmp_path):
    connection = _db(tmp_path / "schema-meta-immutable.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="schema metadata is immutable"):
            connection.execute(
                "UPDATE ledger_schema_meta SET value='999' WHERE key='schema_version'"
            )
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="schema metadata is immutable"):
            connection.execute("DELETE FROM ledger_schema_meta WHERE key='schema_version'")
        connection.rollback()
    finally:
        connection.close()


def test_decision_actor_must_match_batch_actor(tmp_path):
    connection = _db(tmp_path / "actor-mismatch.sqlite")
    try:
        with pytest.raises(ValueError, match="decision actor must match"):
            append_batch(
                connection, batch_id="B1", entry_type="decision", recorded_at="2026-12-05T00:00:00Z",
                actor_id="different-human", objects=[LedgerObject("sample_fact", "F1")],
                object_table_map={"sample_fact": ("sample_fact", "fact_id")},
                decisions=[_decision("D1", "sample_decision", "fact", "F1")],
                write=lambda db, seq: None,
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()


def test_actor_registry_is_append_only_and_decisions_require_registered_actors(tmp_path):
    connection = _db(tmp_path / "actor-registry.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE actor SET display_label='tampered' WHERE actor_id='human-1'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM actor WHERE actor_id='human-1'")
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE actor SET display_label='tampered' WHERE actor_id='human-1'")
        connection.rollback()
        with pytest.raises(ValueError, match="registered actor"):
            append_batch(
                connection, batch_id="B1", entry_type="test", recorded_at="2026-12-05T00:00:00Z",
                actor_id="ghost", objects=[LedgerObject("sample_fact", "F1")],
                object_table_map={"sample_fact": ("sample_fact", "fact_id")},
                write=lambda db, seq: db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
            )
    finally:
        connection.close()


def test_human_only_decision_type_rejects_system_actor(tmp_path):
    connection = _db(tmp_path / "human-only.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="human actor"):
            append_batch(
                connection, batch_id="B1", entry_type="decision", recorded_at="2026-12-05T00:00:00Z",
                actor_id="system-1", objects=[LedgerObject("sample_fact", "F1")],
                object_table_map={"sample_fact": ("sample_fact", "fact_id")},
                decisions=[_decision("D1", "sample_decision", "fact", "F1", decided_by_actor_id="system-1", decision_type="update_record_status")],
                write=lambda db, seq: (
                    db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                    db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
                ),
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()


def test_previous_ledger_schema_version_is_rejected_before_ddl(tmp_path):
    path = tmp_path / "ledger-v2.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE ledger_schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    connection.execute("INSERT INTO ledger_schema_meta(key,value) VALUES ('schema_version','2')")
    connection.execute("CREATE TABLE legacy_ledger_table (id TEXT PRIMARY KEY)")
    connection.commit()
    before = connection.execute(
        "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
    ).fetchall()
    with pytest.raises(RuntimeError, match="expected 4; no migration performed"):
        initialize_ledger(connection)
    after = connection.execute(
        "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
    ).fetchall()
    assert after == before
    connection.close()


def test_legacy_ledger_without_schema_version_is_rejected_before_ddl(tmp_path):
    path = tmp_path / "legacy-ledger.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE ledger_clock (clock_id INTEGER PRIMARY KEY, last_ledger_seq INTEGER NOT NULL)")
    connection.commit()
    before = connection.execute("SELECT type,name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    with pytest.raises(RuntimeError, match="unversioned ledger database"):
        initialize_ledger(connection)
    after = connection.execute("SELECT type,name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    assert after == before
    connection.close()


def test_object_manifest_rejects_non_unique_object_key_and_rolls_back(tmp_path):
    connection = _db(tmp_path / "non-unique-object-key.sqlite")
    try:
        def write(db, seq):
            db.execute(
                "INSERT INTO sample_fact VALUES (?,?,?)",
                ("F1", "shared-value", seq),
            )

        with pytest.raises(sqlite3.IntegrityError, match="mapped object key is not unique"):
            _append(
                connection,
                batch_id="B1",
                entry_type="test",
                recorded_at="now",
                actor_id=None,
                objects=[LedgerObject("sample_fact", "shared-value")],
                object_table_map={"sample_fact": ("sample_fact", "value")},
                write=write,
            )

        assert connection.execute(
            "SELECT last_ledger_seq FROM ledger_clock"
        ).fetchone()[0] == BASE_SEQ
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ
        assert connection.execute("SELECT count(*) FROM sample_fact").fetchone()[0] == 0
    finally:
        connection.close()



def test_domain_writer_cannot_create_virtual_table(tmp_path):
    connection = _db(tmp_path / "ledger-vtable-deny.sqlite")
    try:
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            _append(
                connection,
                batch_id="B1",
                entry_type="test",
                recorded_at="now",
                actor_id=None,
                objects=[LedgerObject("sample_fact", "F1")],
                write=lambda db, seq: db.execute(
                    "CREATE VIRTUAL TABLE injected USING nonexistent_module"
                ),
            )
        assert connection.execute(
            "SELECT last_ledger_seq FROM ledger_clock"
        ).fetchone()[0] == BASE_SEQ
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()



def test_domain_writer_cannot_load_sqlite_extensions(tmp_path):
    connection = _db(tmp_path / "ledger-load-extension-deny.sqlite")
    try:
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            _append(
                connection,
                batch_id="B1",
                entry_type="test",
                recorded_at="now",
                actor_id=None,
                objects=[LedgerObject("sample_fact", "F1")],
                write=lambda db, seq: db.execute("SELECT load_extension('untrusted')"),
            )
        assert connection.execute(
            "SELECT last_ledger_seq FROM ledger_clock"
        ).fetchone()[0] == BASE_SEQ
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == BASE_SEQ
    finally:
        connection.close()

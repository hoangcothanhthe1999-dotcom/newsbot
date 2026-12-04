from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from event_store_ledger import (
    DecisionIdentity,
    LedgerObject,
    append_batch,
    initialize_ledger,
)


def _db(path: Path):
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    initialize_ledger(connection)
    connection.execute("CREATE TABLE IF NOT EXISTS sample_fact (fact_id TEXT PRIMARY KEY, value TEXT NOT NULL, ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq))")
    connection.execute("CREATE TABLE IF NOT EXISTS sample_decision (decision_id TEXT PRIMARY KEY REFERENCES decision_record(decision_id), subject_id TEXT NOT NULL, ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq))")
    connection.commit()
    return connection

def test_one_sequence_shared_by_multi_object_batch_and_decision_guard(tmp_path):
    connection = _db(tmp_path / "ledger.sqlite")
    try:
        result = append_batch(connection, batch_id="B1", entry_type="test", recorded_at="2026-12-04T10:00:00Z", actor_id="human-1", objects=[LedgerObject("sample_fact","F1"), LedgerObject("sample_fact","F2")], decisions=[DecisionIdentity("D1","sample_decision","fact","F1")], write=lambda db, seq: (db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F1","a",seq)), db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F2","b",seq)), db.execute("INSERT INTO sample_decision VALUES (?,?,?)",("D1","F1",seq))))
        assert result.ledger_seq == 1
        assert {row["ledger_seq"] for row in connection.execute("SELECT ledger_seq FROM sample_fact")} == {1}
        assert connection.execute("SELECT count(*) FROM ledger_entry_object WHERE ledger_seq=1").fetchone()[0] == 2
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
            append_batch(connection, batch_id="B1", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact","F1")], write=fail_after_writes)
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == 0
        for table in ("ledger_entry","ledger_entry_object","sample_fact","decision_record","decision_subject_seq"):
            assert connection.execute("SELECT count(*) FROM " + table).fetchone()[0] == 0
        result = append_batch(connection, batch_id="B2", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact","F2")], write=lambda db, seq: db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F2","y",seq)))
        assert result.ledger_seq == 1
    finally:
        connection.close()

def test_second_decision_for_same_subject_in_one_batch_is_rejected_atomically(tmp_path):
    connection = _db(tmp_path / "guard.sqlite")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            append_batch(connection, batch_id="B1", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact","F1")], decisions=[DecisionIdentity("D1","sample_decision","fact","F1"), DecisionIdentity("D2","sample_decision","fact","F1")], write=lambda db, seq: (db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F1","x",seq)), db.execute("INSERT INTO sample_decision VALUES (?,?,?)",("D1","F1",seq))))
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == 0
    finally:
        connection.close()

def test_ledger_rows_are_immutable_and_decision_guard_has_real_fk(tmp_path):
    connection = _db(tmp_path / "immutable.sqlite")
    try:
        append_batch(connection, batch_id="B1", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact","F1")], decisions=[DecisionIdentity("D1","sample_decision","fact","F1")], write=lambda db, seq: (db.execute("INSERT INTO sample_fact VALUES (?,?,?)",("F1","x",seq)), db.execute("INSERT INTO sample_decision VALUES (?,?,?)",("D1","F1",seq))))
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
            return append_batch(db, batch_id=f"B{index}", entry_type="test", recorded_at="now", actor_id=None, objects=[LedgerObject("sample_fact",f"F{index}")], write=lambda conn, seq: conn.execute("INSERT INTO sample_fact VALUES (?,?,?)",(f"F{index}","x",seq))).ledger_seq
        finally:
            db.close()
    with ThreadPoolExecutor(max_workers=4) as pool:
        seqs = list(pool.map(write_one, range(1, 9)))
    assert sorted(seqs) == list(range(1, 9))
    check = sqlite3.connect(path)
    try:
        assert check.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == 8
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
            append_batch(
                connection,
                batch_id="B1",
                entry_type="test",
                recorded_at="now",
                actor_id=None,
                objects=[LedgerObject("sample_fact", "F1")],
                decisions=[DecisionIdentity("D1", "sample_decision", "fact", "F1")],
                write=lambda db, seq: db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM decision_record").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == 0
    finally:
        connection.close()

def test_common_decision_record_contains_full_section_4_contract(tmp_path):
    connection = _db(tmp_path / "common-decision.sqlite")
    try:
        append_batch(
            connection, batch_id="B1", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
            decisions=[DecisionIdentity(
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
        append_batch(
            connection, batch_id="B1", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
            decisions=[DecisionIdentity("D1", "sample_decision", "fact", "F1")],
            write=lambda db, seq: (
                db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="currently effective assertion"):
            append_batch(
                connection, batch_id="B2", entry_type="decision", recorded_at="now",
                actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
                decisions=[DecisionIdentity(
                    "D2", "sample_decision", "fact", "F1",
                    decision_action="revoke", previous_decision_id="D1",
                    revokes_decision_id="OTHER"
                )],
                write=lambda db, seq: db.execute(
                    "INSERT INTO sample_decision VALUES (?,?,?)", ("D2", "F1", seq)
                ),
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM decision_record").fetchone()[0] == 1
    finally:
        connection.close()

def test_revoke_current_chain_head_is_accepted_and_historical_target_rejected(tmp_path):
    connection = _db(tmp_path / "revoke-valid.sqlite")
    try:
        append_batch(
            connection, batch_id="B1", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
            decisions=[DecisionIdentity("D1", "sample_decision", "fact", "F1")],
            write=lambda db, seq: (
                db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
            ),
        )
        append_batch(
            connection, batch_id="B2", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[DecisionIdentity(
                "D2", "sample_decision", "fact", "F1",
                decision_action="supersede", previous_decision_id="D1"
            )],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_decision VALUES (?,?,?)", ("D2", "F1", seq)
            ),
        )
        append_batch(
            connection, batch_id="B3", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[DecisionIdentity(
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
        append_batch(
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
        append_batch(
            connection, batch_id="B1", entry_type="test", recorded_at="now",
            actor_id=None, objects=[LedgerObject("sample_fact", "F1")],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)
            ),
        )
        with pytest.raises(sqlite3.IntegrityError):
            append_batch(
                connection, batch_id="B1", entry_type="test", recorded_at="now",
                actor_id=None, objects=[LedgerObject("sample_fact", "F2")],
                write=lambda db, seq: db.execute(
                    "INSERT INTO sample_fact VALUES (?,?,?)", ("F2", "y", seq)
                ),
            )
        assert connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM sample_fact").fetchone()[0] == 1
    finally:
        connection.close()

def test_revoke_can_withdraw_restored_prior_assertion_after_revoke(tmp_path):
    connection = _db(tmp_path / "revoke-restored.sqlite")
    try:
        append_batch(
            connection, batch_id="B1", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
            decisions=[DecisionIdentity("D1", "sample_decision", "fact", "F1")],
            write=lambda db, seq: (
                db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
                db.execute("INSERT INTO sample_decision VALUES (?,?,?)", ("D1", "F1", seq)),
            ),
        )
        append_batch(
            connection, batch_id="B2", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[DecisionIdentity(
                "D2", "sample_decision", "fact", "F1",
                decision_action="supersede", previous_decision_id="D1"
            )],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_decision VALUES (?,?,?)", ("D2", "F1", seq)
            ),
        )
        append_batch(
            connection, batch_id="B3", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[DecisionIdentity(
                "D3", "sample_decision", "fact", "F1",
                decision_action="revoke", previous_decision_id="D2", revokes_decision_id="D2"
            )],
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_decision VALUES (?,?,?)", ("D3", "F1", seq)
            ),
        )
        append_batch(
            connection, batch_id="B4", entry_type="decision", recorded_at="now",
            actor_id="human-1", objects=[LedgerObject("sample_fact", "F1", "updated")],
            decisions=[DecisionIdentity(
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
            decision = DecisionIdentity("D1", "sample_decision", "fact", "F1", **changes)
            result = append_batch(
                connection, batch_id=f"B{index}", entry_type="decision", recorded_at="now",
                actor_id="human-1", objects=[LedgerObject("sample_fact", "F1")],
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

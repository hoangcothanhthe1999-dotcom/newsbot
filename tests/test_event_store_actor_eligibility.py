"""A1 v0.1 ACTOR identity/eligibility contract (ACTOR_IDENTITY_ELIGIBILITY_CONTRACT §6.4).

Synthetic local SQLite only. Trusted contexts are test fixtures, not authentication.
"""
from __future__ import annotations

import sqlite3
import threading

import pytest
from event_store_test_support import (
    TEST_BOOTSTRAP,
    TEST_HUMAN,
    context,
    open_store,
    provision,
    raw_ledger_batch,
)

import event_store_ledger as ledger
from event_store import EventStore
from event_store_t06 import T06Ledger

LIMITED = "test:limited"


def _clock(store: EventStore) -> int:
    return int(store.connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0])


def _article(article_id: str) -> dict[str, str]:
    return {
        "article_id": article_id, "original_url": "https://example.org/" + article_id,
        "title_original": "Synthetic", "title_normalized": "synthetic", "language": "en",
        "ingested_at": "2026-12-05T01:00:00Z",
    }


def _seed_update(path, update_id: str = "UPD-1") -> None:
    with open_store(path) as store:
        store.append("event", {
            "event_id": "EVT-1", "canonical_title": "Synthetic", "topic": "border", "event_type": "incident",
            "initial_status": "candidate", "created_at": "2026-12-05T01:00:00Z",
            "primary_actor_ids_json": [], "location_ids_json": [],
        })
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        with raw_ledger_batch(connection) as seq:
            connection.execute(
                "INSERT INTO event_update(update_id,event_id,update_type,reported_time,fact_delta_json,"
                "evidence_article_ids_json,confidence_band,verification_status,ledger_seq) "
                "VALUES (?,?,'substantive_update','2026-12-05T01:00:00Z','{}','[]','medium','unverified',?)",
                (update_id, "EVT-1", seq),
            )
    finally:
        connection.close()


def _register_limited(path) -> None:
    provision(path)
    with EventStore(path, actor_context=context(TEST_BOOTSTRAP)) as boot:
        boot.register_actor(
            actor_id=LIMITED, actor_type="human", display_label="Synthetic limited reviewer",
            created_at="2026-12-05T00:30:00Z", created_by_actor_id=TEST_BOOTSTRAP,
            capabilities=(ledger.CAP_LEDGER_APPEND, ledger.decision_capability("update_publication")),
        )


def test_writes_fail_closed_without_trusted_actor_context(tmp_path):
    path = tmp_path / "no-context.sqlite"
    provision(path)
    with EventStore(path) as store:
        before = _clock(store)
        assert store.actor_id is None
        with pytest.raises(PermissionError, match="TrustedActorContext"):
            store.append("article", _article("A1"))
        with pytest.raises(PermissionError, match="trusted context"):
            T06Ledger(store, actor_id=TEST_HUMAN)
        assert _clock(store) == before
        assert store.count("article") == 0


def test_caller_supplied_actor_id_is_not_authentication(tmp_path):
    path = tmp_path / "spoof.sqlite"
    with open_store(path) as store:
        before = _clock(store)
        with pytest.raises(PermissionError, match="no delegation"):
            T06Ledger(store, actor_id=TEST_BOOTSTRAP)
        with pytest.raises(PermissionError, match="no delegation"):
            store.register_actor(
                actor_id="test:spoofed", actor_type="human", display_label="Spoofed",
                created_at="2026-12-05T00:00:00Z", created_by_actor_id=TEST_BOOTSTRAP,
            )
        assert _clock(store) == before
    with (
        EventStore(path, actor_context=context("test:not-registered")) as ghost,
        pytest.raises(PermissionError, match="registered actor"),
    ):
        ghost.append("article", _article("A-GHOST"))


def test_bootstrap_is_only_for_the_context_identity_on_an_empty_registry(tmp_path):
    path = tmp_path / "bootstrap.sqlite"
    with EventStore(path, actor_context=context("test:first")) as store:
        with pytest.raises(PermissionError, match="own identity"):
            store.register_actor(actor_id="test:someone-else", actor_type="system", display_label="x",
                                 created_at="2026-12-05T00:00:00Z")
        assert store.bootstrap(actor_type="system", display_label="First", created_at="2026-12-05T00:00:00Z") == 1
        with pytest.raises(PermissionError, match="already bootstrapped"):
            store.bootstrap(actor_type="system", display_label="Again", created_at="2026-12-05T00:00:00Z")
        entry = store.connection.execute("SELECT entry_type, actor_id FROM ledger_entry WHERE ledger_seq=1").fetchone()
        assert tuple(entry) == (ledger.BOOTSTRAP_ENTRY_TYPE, "test:first")
        assert all(store.is_eligible("test:first", cap) for cap in ledger.BOOTSTRAP_CAPABILITIES)
        assert not store.is_eligible("test:first", ledger.decision_capability("update_record_status"))


def test_actor_identity_is_immutable_and_eligibility_changes_append_history(tmp_path):
    path = tmp_path / "history.sqlite"
    provision(path)
    with EventStore(path, actor_context=context(TEST_BOOTSTRAP)) as boot:
        identity_before = tuple(boot.connection.execute("SELECT * FROM actor WHERE actor_id=?", (TEST_HUMAN,)).fetchone())
        for eligible in (False, True):
            boot.set_actor_eligibility(
                actor_id=TEST_HUMAN, capabilities=(ledger.CAP_LEDGER_APPEND,), eligible=eligible,
                decided_at="2026-12-05T02:00:00Z", rationale="Synthetic revoke/reinstate",
            )
        chain = boot.connection.execute(
            "SELECT d.decision_action, e.eligible FROM decision_record d "
            "JOIN actor_eligibility_decision e USING(decision_id) "
            "WHERE e.actor_id=? AND e.capability=? ORDER BY d.ledger_seq",
            (TEST_HUMAN, ledger.CAP_LEDGER_APPEND),
        ).fetchall()
        assert [tuple(row) for row in chain] == [("assert", 1), ("supersede", 0), ("supersede", 1)]
        assert tuple(boot.connection.execute("SELECT * FROM actor WHERE actor_id=?", (TEST_HUMAN,)).fetchone()) == identity_before
    raw = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            raw.execute("UPDATE actor SET actor_type='system' WHERE actor_id=?", (TEST_HUMAN,))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            raw.execute("UPDATE actor_eligibility_decision SET eligible=1")
    finally:
        raw.close()


def test_eligibility_cannot_be_revoked_only_superseded(tmp_path):
    path = tmp_path / "no-revoke.sqlite"
    provision(path)
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        head = ledger.eligibility_head(connection, TEST_HUMAN, ledger.CAP_LEDGER_APPEND)
        with pytest.raises(sqlite3.IntegrityError, match="never revoke"), raw_ledger_batch(connection, TEST_BOOTSTRAP) as seq:
            ledger.insert_decision(connection, seq, ledger.DecisionIdentity(
                decision_id="ELIG-REVOKE", decision_table=ledger.ELIGIBILITY_TABLE,
                subject_type=ledger.ELIGIBILITY_SUBJECT_TYPE,
                subject_id=ledger.eligibility_subject_id(TEST_HUMAN, ledger.CAP_LEDGER_APPEND),
                decided_by_actor_id=TEST_BOOTSTRAP, decided_at="2026-12-05T02:00:00Z", rationale="attempt",
                method_version=ledger.ELIGIBILITY_METHOD_VERSION, payload_json='{"eligible":0}',
                decision_type=ledger.ELIGIBILITY_DECISION_TYPE, decision_action="revoke",
                previous_decision_id=head, revokes_decision_id=head,
            ), batch_actor_id=TEST_BOOTSTRAP)
    finally:
        connection.close()


def test_revoked_actor_cannot_append_or_decide_and_as_of_history_is_stable(tmp_path):
    path = tmp_path / "revoked.sqlite"
    _seed_update(path)
    with EventStore(path, actor_context=context(TEST_BOOTSTRAP)) as boot:
        boot.set_actor_eligibility(
            actor_id=TEST_HUMAN, capabilities=(ledger.CAP_LEDGER_APPEND,), eligible=False,
            decided_at="2026-12-05T02:00:00Z", rationale="Synthetic revocation",
        )
        revoked_at = _clock(boot)
    with open_store(path) as store:
        with pytest.raises(PermissionError, match="ledger.append"):
            store.append("article", _article("A-AFTER-REVOKE"))
        with pytest.raises(PermissionError, match="ledger.append"):
            T06Ledger(store, actor_id=TEST_HUMAN).publish(
                decision_id="PUB-AFTER-REVOKE", update_id="UPD-1", publication_status="withheld",
                rationale="Should fail", decided_at="2026-12-05T02:01:00Z",
            )
        assert _clock(store) == revoked_at
        assert store.is_eligible_as_of(TEST_HUMAN, ledger.CAP_LEDGER_APPEND, revoked_at - 1)
        assert not store.is_eligible_as_of(TEST_HUMAN, ledger.CAP_LEDGER_APPEND, revoked_at)
    with EventStore(path, actor_context=context(TEST_BOOTSTRAP)) as boot:
        boot.set_actor_eligibility(
            actor_id=TEST_HUMAN, capabilities=(ledger.CAP_LEDGER_APPEND,), eligible=True,
            decided_at="2026-12-05T03:00:00Z", rationale="Synthetic reinstatement",
        )
    with open_store(path) as store:
        store.append("article", _article("A-REINSTATED"))
        assert not store.is_eligible_as_of(TEST_HUMAN, ledger.CAP_LEDGER_APPEND, revoked_at)
        assert store.is_eligible(TEST_HUMAN, ledger.CAP_LEDGER_APPEND)


def test_capability_scopes_are_independent_and_failed_authorization_rolls_back(tmp_path):
    path = tmp_path / "scopes.sqlite"
    _seed_update(path)
    _register_limited(path)
    with EventStore(path, actor_context=context(LIMITED)) as store:
        t06 = T06Ledger(store, actor_id=LIMITED)
        t06.publish(decision_id="PUB-LIMITED", update_id="UPD-1", publication_status="withheld",
                    rationale="Allowed scope", decided_at="2026-12-05T02:00:00Z")
        before = _clock(store)
        decisions_before = store.connection.execute("SELECT COUNT(*) FROM decision_record").fetchone()[0]
        with pytest.raises(PermissionError, match="decision:update_record_status"):
            t06.void_update(decision_id="VOID-LIMITED", update_id="UPD-1",
                            rationale="Scope not granted", decided_at="2026-12-05T02:01:00Z")
        assert _clock(store) == before
        assert store.connection.execute("SELECT COUNT(*) FROM decision_record").fetchone()[0] == decisions_before
        assert store.connection.execute("SELECT COUNT(*) FROM update_record_status_decision").fetchone()[0] == 0
        assert store.connection.execute(
            "SELECT COUNT(*) FROM ledger_entry WHERE ledger_seq > ?", (before,)
        ).fetchone()[0] == 0


def test_human_only_decision_rejects_system_actor_even_with_scope(tmp_path):
    path = tmp_path / "human-only.sqlite"
    _seed_update(path)
    with EventStore(path, actor_context=context(TEST_BOOTSTRAP)) as boot:
        boot.set_actor_eligibility(
            actor_id=TEST_BOOTSTRAP, capabilities=(ledger.decision_capability("update_record_status"),),
            eligible=True, decided_at="2026-12-05T02:00:00Z", rationale="Scope alone is not enough",
        )
        before = _clock(boot)
        with pytest.raises(PermissionError, match="required ACTOR type"):
            T06Ledger(boot, actor_id=TEST_BOOTSTRAP).void_update(
                decision_id="VOID-SYSTEM", update_id="UPD-1", rationale="System attempt",
                decided_at="2026-12-05T02:01:00Z", actor_type="system",
            )
        assert _clock(boot) == before
    # Below the T06 API, the canonical decision trigger also refuses a non-human actor.
    raw = sqlite3.connect(path, isolation_level=None)
    raw.execute("PRAGMA foreign_keys=ON")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="human actor"), raw_ledger_batch(raw, TEST_BOOTSTRAP) as seq:
            raw.execute(
                "INSERT INTO decision_record(decision_id,decision_type,decision_table,subject_type,subject_id,"
                "decision_action,ledger_seq,decided_by_actor_id,decided_at,rationale,method_version,payload_json) "
                "VALUES ('RAW-VOID','update_record_status','update_record_status_decision','update_record_status',"
                "'UPD-1','assert',?,?,'2026-12-05T02:02:00Z','raw','t06-decision-v1','{}')",
                (seq, TEST_BOOTSTRAP),
            )
    finally:
        raw.close()


@pytest.mark.parametrize("round_index", range(6))
def test_concurrent_revocation_and_protected_action_serialize(tmp_path, round_index):
    path = tmp_path / f"race-{round_index}.sqlite"
    provision(path)
    barrier = threading.Barrier(2)
    outcome: dict[str, object] = {}

    def revoke() -> None:
        with EventStore(path, actor_context=context(TEST_BOOTSTRAP)) as boot:
            barrier.wait()
            boot.set_actor_eligibility(
                actor_id=TEST_HUMAN, capabilities=(ledger.CAP_LEDGER_APPEND,), eligible=False,
                decided_at="2026-12-05T02:00:00Z", rationale="Concurrent revocation",
            )
            outcome["revoked_at"] = _clock(boot)

    def act() -> None:
        with EventStore(path, actor_context=context(TEST_HUMAN)) as store:
            barrier.wait()
            try:
                store.append("article", _article("A-RACE"))
                row = store.connection.execute("SELECT ledger_seq FROM article WHERE article_id='A-RACE'").fetchone()
                outcome["append_seq"] = row[0]
            except PermissionError:
                outcome["append_seq"] = None

    threads = [threading.Thread(target=revoke), threading.Thread(target=act)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    revoked_at = outcome["revoked_at"]
    assert isinstance(revoked_at, int)
    append_seq = outcome["append_seq"]
    # Either the append won the write lock first, or it was refused after the revocation.
    assert append_seq is None or (isinstance(append_seq, int) and append_seq < revoked_at)
    with EventStore(path) as check:
        assert check.integrity_check() == "ok"
        assert check.foreign_key_check() == []
        if append_seq is None:
            assert check.count("article") == 0

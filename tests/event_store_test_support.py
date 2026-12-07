"""Shared synthetic fixtures for schema-v8 EventStore tests.

The trusted host is simulated with explicit TrustedActorContext objects. These
are test identities only; no authentication, network or secret is involved.
"""
from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import event_store_ledger as ledger
from event_store import EventStore
from event_store_write import TrustedActorContext

TEST_BOOTSTRAP = "test:bootstrap"
TEST_HUMAN = "test:human"
TEST_CREATED_AT = "2026-12-05T00:00:00Z"
TEST_DECISION_TYPES = (
    "update_publication", "update_record_status", "update_relationship", "event_update_review",
    "event_attribute", "event_article", "event_evidence_eligibility", "evidence_independence",
    "claim_evidence_link", "claim_verification", "event_update_verification", "update_evidence", "entity_alias",
)
TEST_CAPABILITIES = (
    ledger.CAP_LEDGER_APPEND,
    ledger.CAP_TRANSITION_REGISTRY,
    *(ledger.decision_capability(name) for name in TEST_DECISION_TYPES),
)


def context(actor_id: str) -> TrustedActorContext:
    return TrustedActorContext(actor_id, "synthetic-test-fixture", "test-subject:" + actor_id)


def provision(path: str | Path) -> None:
    """Bootstrap test:bootstrap (system) and register test:human with TEST_CAPABILITIES once."""
    boot = EventStore(path, actor_context=context(TEST_BOOTSTRAP))
    try:
        if boot.connection.execute("SELECT count(*) FROM actor").fetchone()[0] == 0:
            boot.bootstrap(actor_type="system", display_label="Synthetic test bootstrap", created_at=TEST_CREATED_AT)
        if boot.connection.execute("SELECT 1 FROM actor WHERE actor_id=?", (TEST_HUMAN,)).fetchone() is None:
            boot.register_actor(
                actor_id=TEST_HUMAN, actor_type="human", display_label="Synthetic test reviewer",
                created_at=TEST_CREATED_AT, created_by_actor_id=TEST_BOOTSTRAP, capabilities=TEST_CAPABILITIES,
            )
    finally:
        boot.close()


def open_store(path: str | Path, actor_id: str = TEST_HUMAN) -> EventStore:
    """Open a provisioned store whose writes are attributed to ``actor_id``."""
    provision(path)
    return EventStore(path, actor_context=context(actor_id))


def ledgered_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if "ledger_seq" in {str(col[1]) for col in connection.execute(f"PRAGMA table_info({row[0]})")}
        and str(row[0]) not in {"ledger_entry", "ledger_entry_object", "decision_record", "decision_subject_seq"}
    }


@contextmanager
def raw_ledger_batch(connection: sqlite3.Connection, actor_id: str = TEST_HUMAN) -> Iterator[int]:
    """Deliberate API bypass for seeding/attack tests: a raw connection with a valid ledger entry.

    Rows written inside must carry the yielded sequence. The batch is sealed with
    the same manifest/hash rules as the coordinator, so a trigger under test (not
    a missing ledger_seq) is what rejects an invalid raw row.
    """
    connection.execute("BEGIN IMMEDIATE")
    try:
        batch_id = "raw-" + uuid.uuid4().hex
        seq = ledger.allocate_entry(
            connection, batch_id=batch_id, entry_type="test.raw_sql", recorded_at=TEST_CREATED_AT, actor_id=actor_id,
        )
        yield seq
        tables = ledgered_tables(connection)
        ledger.finalize_entry(
            connection, seq, batch_id=batch_id, entry_type="test.raw_sql", recorded_at=TEST_CREATED_AT,
            actor_id=actor_id, objects=ledger.derive_created_objects(connection, seq, tables),
            decision_snapshots=ledger.verify_decisions(connection, seq, writable_tables=tables),
        )
        connection.commit()
    except BaseException:
        if connection.in_transaction:
            connection.rollback()
        raise

from __future__ import annotations

import sqlite3
import weakref

import pytest
from event_store_test_support import context

import event_store_ledger as ledger_kernel
from event_store import EventStore
from event_store_t06 import T06Ledger
from event_store_transition import TransitionRegistry

REVIEWER_CAPABILITIES = (
    ledger_kernel.CAP_LEDGER_APPEND,
    ledger_kernel.CAP_TRANSITION_REGISTRY,
)

_EXTERNAL_CONNECTIONS: dict[int, sqlite3.Connection] = {}


def _close_external_connection(key: int, connection: sqlite3.Connection) -> None:
    _EXTERNAL_CONNECTIONS.pop(key, None)
    connection.close()


def _external_connection(store: EventStore) -> sqlite3.Connection:
    key = id(store)
    connection = _EXTERNAL_CONNECTIONS.get(key)
    if connection is None:
        connection = sqlite3.connect(store.path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA recursive_triggers = ON")
        _EXTERNAL_CONNECTIONS[key] = connection
        weakref.finalize(store, _close_external_connection, key, connection)
    return connection


def _open(path, actor_id: str = "human:reviewer") -> EventStore:
    """Provision synthetic actors once, then open a store for ``actor_id``."""
    with EventStore(path, actor_context=context("system:bootstrap")) as boot:
        if boot.connection.execute("SELECT COUNT(*) FROM actor").fetchone()[0] == 0:
            boot.bootstrap(actor_type="system", display_label="Synthetic bootstrap", created_at="2026-12-05T00:00:00Z")
            boot.register_actor(actor_id="human:reviewer", actor_type="human", display_label="Synthetic reviewer", created_at="2026-12-05T00:00:00Z", created_by_actor_id="system:bootstrap", capabilities=REVIEWER_CAPABILITIES)
            boot.register_actor(actor_id="human:no-registry", actor_type="human", display_label="Synthetic reviewer without registry scope", created_at="2026-12-05T00:00:00Z", created_by_actor_id="system:bootstrap", capabilities=(ledger_kernel.CAP_LEDGER_APPEND,))
            boot.register_actor(actor_id="model:extractor", actor_type="model", display_label="Synthetic model", created_at="2026-12-05T00:00:00Z", created_by_actor_id="system:bootstrap", capabilities=REVIEWER_CAPABILITIES)
    return EventStore(path, actor_context=context(actor_id))


def _seed(store: EventStore) -> None:
    store.append("event", {
        "event_id": "EVT-1", "canonical_title": "Synthetic checkpoint", "topic": "border_security",
        "event_type": "incident", "initial_status": "candidate", "created_at": "2026-12-05T00:00:00Z",
        "primary_actor_ids_json": [], "location_ids_json": [],
    })


def test_transition_family_is_derived_from_event_subject_and_fact_path(tmp_path):
    with _open(tmp_path / "transition.sqlite") as store:
        _seed(store)
        registry = TransitionRegistry(store)
        registry.register_path(
            path_id="checkpoint-access", subject_type="checkpoint", canonical_fact_path="access.status",
            normalization_version="fact-path-v1", rationale="Human-curated access state path",
            actor_id="human:reviewer", created_at="2026-12-05T00:01:00Z",
        )
        closed = registry.derive_keys(
            event_id="EVT-1", path_id="checkpoint-access", subject_id="checkpoint:alpha",
            state_value="closed", actor_id="human:reviewer", created_at="2026-12-05T00:02:00Z",
        )
        opened = registry.derive_keys(
            event_id="EVT-1", path_id="checkpoint-access", subject_id="checkpoint:alpha",
            state_value="open", actor_id="human:reviewer", created_at="2026-12-05T00:03:00Z",
        )
        assert closed.family_key == opened.family_key
        assert closed.state_key != opened.state_key
        assert registry.validate_keys(event_id="EVT-1", family_key=closed.family_key, state_key=closed.state_key)
        assert registry.validate_keys(event_id="EVT-1", family_key=opened.family_key, state_key=opened.state_key)
        assert not registry.validate_keys(event_id="EVT-1", family_key=closed.family_key, state_key=opened.state_key + "x")


def test_transition_family_changes_with_subject_path_or_event(tmp_path):
    with _open(tmp_path / "family-scope.sqlite") as store:
        _seed(store)
        store.append("event", {
            "event_id": "EVT-2", "canonical_title": "Another synthetic event", "topic": "border_security",
            "event_type": "incident", "initial_status": "candidate", "created_at": "2026-12-05T00:00:00Z",
            "primary_actor_ids_json": [], "location_ids_json": [],
        })
        registry = TransitionRegistry(store)
        for path_id, path in (("access", "access.status"), ("traffic", "traffic.status")):
            registry.register_path(path_id=path_id, subject_type="checkpoint", canonical_fact_path=path,
                normalization_version="fact-path-v1", rationale="Synthetic reviewed path",
                actor_id="human:reviewer", created_at="2026-12-05T00:01:00Z")
        base = registry.derive_keys(event_id="EVT-1", path_id="access", subject_id="checkpoint:alpha", state_value="closed", actor_id="human:reviewer", created_at="2026-12-05T00:02:00Z")
        other_subject = registry.derive_keys(event_id="EVT-1", path_id="access", subject_id="checkpoint:beta", state_value="closed", actor_id="human:reviewer", created_at="2026-12-05T00:03:00Z")
        other_path = registry.derive_keys(event_id="EVT-1", path_id="traffic", subject_id="checkpoint:alpha", state_value="closed", actor_id="human:reviewer", created_at="2026-12-05T00:04:00Z")
        other_event = registry.derive_keys(event_id="EVT-2", path_id="access", subject_id="checkpoint:alpha", state_value="closed", actor_id="human:reviewer", created_at="2026-12-05T00:05:00Z")
        assert len({base.family_key, other_subject.family_key, other_path.family_key, other_event.family_key}) == 4


def test_only_registered_human_can_register_or_derive_transition_keys(tmp_path):
    with _open(tmp_path / "actor-policy.sqlite") as store:
        _seed(store)
        registry = TransitionRegistry(store)
        with pytest.raises(PermissionError, match="registered human"):
            registry.register_path(path_id="bad", subject_type="checkpoint", canonical_fact_path="access.status",
                normalization_version="v1", rationale="No model approval", actor_id="model:extractor",
                created_at="2026-12-05T00:01:00Z")
        registry.register_path(path_id="access", subject_type="checkpoint", canonical_fact_path="access.status",
            normalization_version="v1", rationale="Reviewed path", actor_id="human:reviewer",
            created_at="2026-12-05T00:01:00Z")
        with pytest.raises(PermissionError, match="registered human"):
            registry.derive_keys(event_id="EVT-1", path_id="access", subject_id="checkpoint:alpha",
                state_value="closed", actor_id="model:extractor", created_at="2026-12-05T00:02:00Z")


def test_transition_registry_is_append_only_and_unregistered_paths_fail_closed(tmp_path):
    with _open(tmp_path / "append-only.sqlite") as store:
        _seed(store)
        registry = TransitionRegistry(store)
        with pytest.raises(ValueError, match="not registered"):
            registry.derive_keys(event_id="EVT-1", path_id="missing", subject_id="checkpoint:alpha",
                state_value="closed", actor_id="human:reviewer", created_at="2026-12-05T00:02:00Z")
        registry.register_path(path_id="access", subject_type="checkpoint", canonical_fact_path="access.status",
            normalization_version="v1", rationale="Reviewed path", actor_id="human:reviewer",
            created_at="2026-12-05T00:01:00Z")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            _external_connection(store).execute("UPDATE transition_fact_path_registry SET rationale='tampered' WHERE path_id='access'")
        _external_connection(store).rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            _external_connection(store).execute("DELETE FROM actor WHERE actor_id='human:reviewer'")
        _external_connection(store).rollback()



def test_t06_and_transition_registry_receive_only_coordinator_capability(tmp_path):
    with _open(tmp_path / "coordinator-handoff.sqlite") as store:
        _seed(store)
        ledger = T06Ledger(
            store, actor_id="human:reviewer"
        )
        registry = TransitionRegistry(store)
        assert ledger.db is not store._writer
        assert registry.db is not store._writer
        assert not hasattr(ledger, "store")
        assert not hasattr(registry, "store")
        assert not hasattr(ledger.db, "connection")
        assert not hasattr(registry.db, "connection")
        assert ledger.db is not registry.db


def test_transition_registry_requires_trusted_batch_actor_and_capability(tmp_path):
    path = tmp_path / "registry-eligibility.sqlite"
    with _open(path) as store:
        _seed(store)
        registry = TransitionRegistry(store)
        with pytest.raises(PermissionError, match="no delegation"):
            registry.register_path(path_id="access", subject_type="checkpoint", canonical_fact_path="access.status",
                normalization_version="v1", rationale="Reviewed path", actor_id="human:no-registry",
                created_at="2026-12-05T00:01:00Z")
    with _open(path, "human:no-registry") as store:
        before = store.connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0]
        with pytest.raises(PermissionError, match="transition.registry.manage"):
            TransitionRegistry(store).register_path(path_id="access", subject_type="checkpoint",
                canonical_fact_path="access.status", normalization_version="v1", rationale="Reviewed path",
                actor_id="human:no-registry", created_at="2026-12-05T00:01:00Z")
        assert store.connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == before
        assert store.connection.execute("SELECT COUNT(*) FROM transition_fact_path_registry").fetchone()[0] == 0
    with _open(path, "model:extractor") as store, pytest.raises(PermissionError, match="registered human"):
        TransitionRegistry(store).register_path(path_id="access", subject_type="checkpoint",
            canonical_fact_path="access.status", normalization_version="v1", rationale="Model attempt",
            actor_id="model:extractor", created_at="2026-12-05T00:01:00Z")

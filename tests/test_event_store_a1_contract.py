"""A1 contract tests: single write path (WP4), immutability of every new table (H1), C2 chains, H3 ordering."""
from __future__ import annotations

import ast
import sqlite3
from pathlib import Path

import pytest
from event_store_test_support import TEST_HUMAN, open_store
from test_event_store_a1 import (
    T0,
    accept_and_make_eligible,
    at,
    head,
    make_update,
    seed,
)

from event_store import EventStore
from event_store_a1_schema import A1_DECISION_TABLES, A1_FACT_TABLES

ROOT = Path(__file__).resolve().parents[1]
STORE_MODULES = sorted(ROOT.glob("event_store*.py"))
ALL_A1 = set(A1_FACT_TABLES) | set(A1_DECISION_TABLES)


# -- WP4: there is exactly one door for domain writes ---------------------------------------------------

def test_only_the_store_bootstrap_and_the_coordinator_ever_open_a_sqlite_connection():
    openers: dict[str, int] = {}
    for module in STORE_MODULES:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                target = node.func
                name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
                if name in {"connect", "sqlite_connect"} and "sqlite" in ast.unparse(target):
                    openers[module.name] = openers.get(module.name, 0) + 1
                if name in {"executescript"}:
                    pytest.fail(f"{module.name} uses executescript (bypasses statement-level authorization)")
    assert openers == {"event_store.py": 1, "event_store_write.py": 1}


def test_domain_modules_never_commit_or_roll_back_on_their_own():
    forbidden = {"commit", "rollback", "begin", "executemany"}
    for module in STORE_MODULES:
        if module.name in {"event_store_write.py", "event_store_ledger.py", "event_store.py", "event_store_audit.py"}:
            continue  # coordinator, kernel harness, schema bootstrap, read-only audit
        tree = ast.parse(module.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in forbidden:
                pytest.fail(f"{module.name}:{node.lineno} calls {node.func.attr}()")


def test_runtime_surfaces_cannot_write_outside_a_ledger_batch(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        seed(store)
        before = head(store)
        with pytest.raises(Exception, match="read|authoriz|not authorized|denied|Unsupported|attribute"):
            store.connection.execute("INSERT INTO article_identity(identity_id) VALUES ('x')")
        for table in sorted(ALL_A1):
            with pytest.raises(ValueError, match="Unsupported|controlled"):
                store.append(table, {"x": 1})
        with pytest.raises(ValueError, match="controlled|Unsupported"):
            store.append_batch([("event_object_assignment", {})])
        assert head(store) == before


# -- H1: every new table is append-only ------------------------------------------------------------------

@pytest.mark.parametrize("table", sorted(ALL_A1))
def test_every_a1_table_has_no_update_and_no_delete_triggers(tmp_path, table):
    path = tmp_path / "a.sqlite"
    with open_store(path):
        pass
    raw = sqlite3.connect(path)
    triggers = {r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,))}
    raw.close()
    assert {f"{table}_no_update", f"{table}_no_delete"} <= triggers


def test_update_and_delete_on_populated_a1_tables_are_rejected_by_triggers(tmp_path):
    path = tmp_path / "a.sqlite"
    with open_store(path) as store:
        a1 = seed(store)
        accept_and_make_eligible(a1, "REL-ART-1")
        a1.record_article_identity(identity_id="I", article_id="ART-1", identity_type="content_hash", identity_value="h",
                                   normalization_version="n", observed_at=T0)
        make_update(store, a1, evidence_articles=("ART-1",))
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA recursive_triggers = ON")  # the store always sets this; REPLACE then fires the delete trigger
    populated = [t for t in sorted(ALL_A1)
                 if raw.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()]
    assert {"article_identity", "event_article_decision", "event_evidence_eligibility_decision", "relation_identity",
            "event_evidence_eligibility", "event_object_assignment"} <= set(populated)
    for table in populated:
        for sql in (f"UPDATE {table} SET ledger_seq = ledger_seq", f"DELETE FROM {table}"):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                raw.execute(sql)
    with pytest.raises(sqlite3.DatabaseError):  # REPLACE is a DELETE+INSERT: refused as well
        raw.execute("INSERT OR REPLACE INTO relation_identity SELECT * FROM relation_identity")
    raw.close()


# -- C2: decision chains ---------------------------------------------------------------------------------

def test_a_decision_cannot_be_revoked_twice_and_current_state_is_rebuilt_from_the_chain(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store)
        fields = {"event_id": "EVT-1", "attribute_name": "topic"}
        for did, value in (("C1", "a"), ("C2", "b")):
            a1.decide("event_attribute_decision", decision_id=did, rationale="r", decided_at=T0,
                      fields={**fields, "attribute_value_json": f'"{value}"'})
        a1.decide("event_attribute_decision", decision_id="C3", rationale="r", decided_at=T0, action="revoke", fields=fields)
        chain = at(store).chain("event_attribute", "EVT-1:topic")
        assert (chain.head_id, chain.effective_id, chain.revoked_decision_ids) == ("C3", "C1", ("C2",))
        a1.decide("event_attribute_decision", decision_id="C4", rationale="r", decided_at=T0, action="revoke", fields=fields)
        chain = at(store).chain("event_attribute", "EVT-1:topic")
        assert (chain.head_id, chain.effective_id, chain.revoked_decision_ids) == ("C4", None, ("C2", "C1"))
        with pytest.raises(sqlite3.IntegrityError, match="no effective assertion"):
            a1.decide("event_attribute_decision", decision_id="C5", rationale="r", decided_at=T0, action="revoke", fields=fields)
        with pytest.raises(sqlite3.IntegrityError, match="already has a root"):
            a1.decide("event_attribute_decision", decision_id="C6", rationale="r", decided_at=T0, action="assert",
                      fields={**fields, "attribute_value_json": '"z"'})
        a1.decide("event_attribute_decision", decision_id="C7", rationale="new value after full revoke", decided_at=T0,
                  fields={**fields, "attribute_value_json": '"c"'})
        assert at(store).chain("event_attribute", "EVT-1:topic").effective_id == "C7"
        assert [r["decision_id"] for r in at(store).history("event_attribute_decision", "event_attribute", "EVT-1:topic")] == [
            "C1", "C2", "C3", "C4", "C7"]


def test_decisions_need_current_capability_and_a_human_actor(tmp_path):
    from event_store_test_support import TEST_BOOTSTRAP, context

    from event_store_a1 import A1Ledger
    path = tmp_path / "a.sqlite"
    with open_store(path) as store:
        seed(store)
    # a registered human actor that was never granted the decision capability
    with EventStore(path, actor_context=context(TEST_BOOTSTRAP)) as boot:
        boot.register_actor(actor_id="human:no-caps", actor_type="human", display_label="No capabilities",
                            created_at=T0, created_by_actor_id=TEST_BOOTSTRAP, capabilities=("ledger.append",))
    with EventStore(path, actor_context=context("human:no-caps")) as weak:
        before = head(weak)
        with pytest.raises(PermissionError, match="eligibility"):
            A1Ledger(weak, actor_id="human:no-caps").decide(
                "event_attribute_decision", decision_id="N1", rationale="r", decided_at=T0,
                fields={"event_id": "EVT-1", "attribute_name": "topic", "attribute_value_json": '"x"'})
        assert head(weak) == before
    assert TEST_HUMAN  # silence unused import in minimal runs


# -- H3: correction ordering -----------------------------------------------------------------------------

def test_correction_target_precedes_the_correction_in_ledger_order_and_corrections_need_an_existing_earlier_target(tmp_path):
    from event_store_t06 import T06Ledger
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store)
        t06, _ = make_update(store, a1, evidence_articles=("ART-1",))
        t06.record_candidate(
            update_id="UPD-FIX", review_id="REV-FIX", event_id="EVT-1", update_type="correction",
            effective_time="2026-12-02T12:00:00Z", time_precision="instant", source_timezone="UTC",
            fact_delta={"bridge": "open"}, normalized_fact_delta_hash="x", evidence_article_ids=["ART-1"],
            reported_time="2026-12-02T12:05:00Z", created_at="2026-12-02T12:06:00Z",
            transition_classification="non_transition", target_update_id="UPD-1",
        )
        seqs = {r["update_id"]: r["ledger_seq"] for r in store.connection.execute("SELECT update_id, ledger_seq FROM event_update")}
        assert seqs["UPD-1"] < seqs["UPD-FIX"]
        common = {
            "event_id": "EVT-1", "update_type": "correction", "effective_time": "2026-12-02T13:00:00Z",
            "time_precision": "instant", "source_timezone": "UTC", "fact_delta": {"bridge": "x"},
            "normalized_fact_delta_hash": "x2", "evidence_article_ids": ["ART-1"],
            "reported_time": "2026-12-02T13:05:00Z", "created_at": "2026-12-02T13:06:00Z",
            "transition_classification": "non_transition",
        }
        count = store.connection.execute("SELECT COUNT(*) FROM event_update").fetchone()[0]
        with pytest.raises(ValueError, match="target_update_id"):
            t06.record_candidate(update_id="UPD-NOTARGET", review_id="REV-NT", target_update_id=None, **common)
        with pytest.raises(ValueError):
            t06.record_candidate(update_id="UPD-GHOST", review_id="REV-GH", target_update_id="UPD-DOES-NOT-EXIST", **common)
        assert store.connection.execute("SELECT COUNT(*) FROM event_update").fetchone()[0] == count
        assert isinstance(t06, T06Ledger)

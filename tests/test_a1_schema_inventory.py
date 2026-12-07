"""A1 schema inventory tests: record exactly what schema v8 has and still lacks."""
from __future__ import annotations

import re
import sqlite3

import pytest
from event_store_test_support import open_store

from event_store import EventStore
from event_store_ledger import validate_ledger_schema
from scripts.a1_write_path_mapping import DOC, mutation_callsites, render

A1_REQUIRED_TABLES = {
    "article", "article_identity", "event_identity", "event_candidate_decision",
    "relation_identity", "event_article_relation", "event_article_decision",
    "claim", "evidence", "claim_evidence_link", "claim_evidence_link_decision",
    "claim_verification_decision", "event_evidence_eligibility",
    "event_evidence_eligibility_decision", "evidence_independence_decision",
    "event_update", "event_update_review", "event_update_review_decision",
    "update_evidence", "update_evidence_decision", "event_update_verification_decision",
    "update_decision", "update_record_status_decision", "update_relationship_decision",
    "entity", "entity_alias", "entity_alias_decision", "assessment", "assessment_input",
    "actor", "ledger_clock", "ledger_entry", "ledger_entry_object",
    "decision_subject_seq", "event_object_assignment",
}
PARTIAL_SCHEMA_TABLES = {
    "article", "event", "event_article", "event_update", "claim", "evidence",
    "entity", "entity_alias", "assessment", "event_update_review",
    "event_update_review_decision", "update_evidence", "update_decision",
    "update_record_status_decision", "update_relationship_decision", "actor",
    "transition_fact_path_registry", "transition_family_registry", "transition_state_registry",
    "ledger_clock", "ledger_entry", "ledger_entry_object", "decision_subject_seq",
}
LEDGER_INTERNAL_TABLES = {"ledger_clock", "ledger_entry", "ledger_entry_object", "decision_subject_seq"}

def _objects(connection):
    rows = connection.execute("SELECT name, type FROM sqlite_master").fetchall()
    return {row["name"].lower(): row["type"] for row in rows if not row["name"].startswith("sqlite_")}

def test_partial_schema_is_explicitly_not_a1_complete(tmp_path):
    with EventStore(tmp_path / "baseline.sqlite") as store:
        objects = _objects(store.connection)
        assert objects["event"] == "table"
        assert "schema_meta" in objects
        present_required = A1_REQUIRED_TABLES & objects.keys()
        missing_required = A1_REQUIRED_TABLES - objects.keys()
        assert present_required == PARTIAL_SCHEMA_TABLES & A1_REQUIRED_TABLES
        assert missing_required == A1_REQUIRED_TABLES - PARTIAL_SCHEMA_TABLES

def test_every_present_domain_table_carries_database_wide_ledger_seq_fk(tmp_path):
    with EventStore(tmp_path / "baseline.sqlite") as store:
        tables = {row["name"] for row in store.connection.execute("SELECT name FROM sqlite_master WHERE type=?", ("table",))}
        domain_tables = ((A1_REQUIRED_TABLES & tables) | PARTIAL_SCHEMA_TABLES) - LEDGER_INTERNAL_TABLES
        for table in sorted(domain_tables):
            columns = {row["name"]: row for row in store.connection.execute("PRAGMA table_info(" + table + ")")}
            assert "ledger_seq" in columns, table
            assert columns["ledger_seq"]["notnull"] == 1, table
            foreign_keys = {
                (row["from"], row["table"], row["to"])
                for row in store.connection.execute("PRAGMA foreign_key_list(" + table + ")")
            }
            assert ("ledger_seq", "ledger_entry", "ledger_seq") in foreign_keys, table

@pytest.mark.parametrize("bad_version", ["1", "2", "3", "4", "5", "6", "7", "999", "missing"])
def test_unsupported_schema_version_rejected_without_schema_mutation(tmp_path, bad_version):
    path = tmp_path / ("unsupported-" + bad_version + ".sqlite")
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    if bad_version != "missing":
        connection.execute("INSERT INTO schema_meta(key, value) VALUES (?, ?)", ("schema_version", bad_version))
    connection.commit()
    before = connection.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    connection.close()
    with pytest.raises(RuntimeError, match="Unsupported EventStore schema version"):
        EventStore(path)
    connection = sqlite3.connect(path)
    after = connection.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    connection.close()
    assert after == before


def test_a1_write_path_mapping_covers_all_direct_sql_mutations() -> None:
    """Keep the DRAFT mapping document synchronized with direct SQL mutation sites."""
    documented = {
        match.group(1)
        for line in DOC.read_text(encoding="utf-8").splitlines()
        if (match := re.match(r"^\|\s*([a-z0-9_]+\.py:\d+)\s*\|", line))
    }
    actual = {f"{filename}:{line}" for filename, line, _, _ in mutation_callsites()}
    assert actual, "scanner found no mutation sites"
    assert documented == actual, "regenerate with: python -m scripts.a1_write_path_mapping"
    assert DOC.read_text(encoding="utf-8") == render()


def test_kernel_and_eventstore_share_one_immutable_actor_contract(tmp_path) -> None:
    """The former ACTOR.active conflict is resolved: no active flag, eligibility is a decision stream."""
    path = tmp_path / "actor-contract.sqlite"
    with open_store(path):
        pass
    connection = sqlite3.connect(path)
    try:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(actor)")}
        assert "active" not in columns
        assert {"actor_id", "actor_type", "ledger_seq"} <= columns
        validate_ledger_schema(connection)
        assert connection.execute("SELECT COUNT(*) FROM actor_eligibility_decision").fetchone()[0] > 0
    finally:
        connection.close()

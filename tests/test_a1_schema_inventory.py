"""A1 schema inventory tests: explicitly record the partial schema gap."""
from __future__ import annotations

import sqlite3

import pytest

from event_store import EventStore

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
}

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

def test_partial_schema_has_no_database_wide_ledger_sequence(tmp_path):
    with EventStore(tmp_path / "baseline.sqlite") as store:
        tables = {row["name"] for row in store.connection.execute("SELECT name FROM sqlite_master WHERE type=?", ("table",))}
        domain_tables = (A1_REQUIRED_TABLES & tables) | PARTIAL_SCHEMA_TABLES
        for table in sorted(domain_tables):
            columns = {row["name"] for row in store.connection.execute("PRAGMA table_info(" + table + ")")}
            assert "ledger_seq" not in columns, table

@pytest.mark.parametrize("bad_version", ["1", "2", "3", "4", "5", "6", "999", "missing"])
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

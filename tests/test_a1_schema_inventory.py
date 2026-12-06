"""A1 schema inventory tests: explicitly record the partial schema gap."""
from __future__ import annotations

import ast
import re
import sqlite3
from pathlib import Path

import pytest

from event_store import EventStore
from event_store_ledger import initialize_ledger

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


MUTATION_SOURCE_FILES = (
    "event_store.py",
    "event_store_t06.py",
    "event_store_transition.py",
    "event_store_ledger.py",
)


def _direct_sql_mutation_callsites(root: Path) -> set[str]:
    """Find literal INSERT/UPDATE call sites in the four inventoried modules."""
    pattern = re.compile(
        r"^\s*(?:INSERT(?:\s+OR\s+(?:IGNORE|REPLACE))?\s+INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+"
        r"([A-Za-z_][A-Za-z0-9_]*|\{dynamic\})",
        re.IGNORECASE,
    )
    found: set[str] = set()
    for filename in MUTATION_SOURCE_FILES:
        source = (root / filename).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=filename)
        for node in ast.walk(tree):
            if (
                not isinstance(node, ast.Call)
                or not isinstance(node.func, ast.Attribute)
                or node.func.attr not in {"execute", "executemany"}
                or not node.args
            ):
                continue
            argument = node.args[0]
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                sql = argument.value
            elif isinstance(argument, ast.JoinedStr):
                sql = "".join(
                    value.value
                    if isinstance(value, ast.Constant) and isinstance(value.value, str)
                    else "{dynamic}"
                    for value in argument.values
                )
            else:
                continue
            if pattern.match(sql):
                found.add(f"{filename}:{node.lineno}")
    return found


def test_a1_write_path_mapping_covers_all_direct_sql_mutations() -> None:
    """Keep the DRAFT inventory synchronized with direct SQL mutation sites."""
    root = Path(__file__).resolve().parents[1]
    mapping = root / "docs" / "A1_WRITE_PATH_MAPPING_2026-12-06.md"
    documented = {
        match.group(1)
        for line in mapping.read_text(encoding="utf-8").splitlines()
        if (match := re.match(r"^\|\s*([a-z0-9_]+\.py:\d+)\s*\|", line))
    }
    actual = _direct_sql_mutation_callsites(root)
    assert len(actual) == 37
    assert documented == actual


def test_isolated_ledger_rejects_eventstore_actor_schema_before_ddl(tmp_path) -> None:
    """The kernel's ACTOR.active contract must not mutate EventStore v7."""
    path = tmp_path / "actor-contract-conflict.sqlite"
    with EventStore(path):
        pass

    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE ledger_schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO ledger_schema_meta(key, value) VALUES ('schema_version', '3')"
        )
        connection.commit()
        before = connection.execute(
            "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
        ).fetchall()

        with pytest.raises(RuntimeError, match="actor missing.*active"):
            initialize_ledger(connection)

        after = connection.execute(
            "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
        ).fetchall()
        assert after == before
    finally:
        connection.close()

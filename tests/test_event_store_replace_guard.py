"""REPLACE guard: append-only rows survive INSERT OR REPLACE on any connection.

SQLite resolves a REPLACE conflict by deleting the old row, and that delete fires DELETE triggers
only under PRAGMA recursive_triggers=ON, which is per connection and not stored in the file. These
tests use raw sqlite3 connections with the default pragma (OFF), as a CLI session or ad-hoc script
would, and check that <table>_no_replace keeps every append-only row unchanged.
Synthetic data on temporary SQLite files only.
"""
from __future__ import annotations

import ast
import re
import sqlite3
from pathlib import Path

import pytest
from event_store_test_support import open_store
from test_event_store_a1 import T0, accept_and_make_eligible, make_update, seed

import event_store_ledger as ledger
from event_store_audit import audit
from event_store_write import DatabaseError, _reject_replace

ROOT = Path(__file__).resolve().parents[1]


def populated_store(path: Path) -> None:
    with open_store(path) as store:
        a1 = seed(store)
        accept_and_make_eligible(a1, "REL-ART-1")
        a1.record_article_identity(identity_id="I", article_id="ART-1", identity_type="content_hash",
                                   identity_value="h", normalization_version="n", observed_at=T0)
        make_update(store, a1, evidence_articles=("ART-1",))


def snapshot(raw: sqlite3.Connection, table: str) -> list[tuple]:
    return sorted(raw.execute(f'SELECT rowid, * FROM "{table}"').fetchall(), key=repr) if table != "ledger_entry" \
        else sorted(raw.execute('SELECT * FROM "ledger_entry"').fetchall(), key=repr)


@pytest.mark.parametrize("recursive", [0, 1])
def test_replace_cannot_change_any_populated_append_only_table(tmp_path, recursive):
    path = tmp_path / "a.sqlite"
    populated_store(path)
    raw = sqlite3.connect(path, isolation_level=None)
    raw.execute(f"PRAGMA recursive_triggers = {recursive}")
    assert raw.execute("PRAGMA recursive_triggers").fetchone()[0] == recursive
    tables = [t for t in ledger.append_only_tables(raw) if raw.execute(f'SELECT 1 FROM "{t}" LIMIT 1').fetchone()]
    assert {"ledger_clock", "ledger_entry", "decision_record", "article", "article_identity",
            "relation_identity", "event_object_assignment"} <= set(tables)
    for table in tables:
        before = snapshot(raw, table)
        for verb in ("INSERT OR REPLACE INTO", "REPLACE INTO"):
            try:
                raw.execute(f'{verb} "{table}" SELECT * FROM "{table}"')
            except sqlite3.DatabaseError:
                pass  # refused: the expected outcome for every table but the OR IGNORE ones
            else:
                assert table in ledger.REPLACE_GUARD_IGNORE_TABLES, f"{verb} {table} was not refused"
            assert snapshot(raw, table) == before, f"{verb} changed {table}"
    raw.close()


def test_raw_replace_cannot_roll_back_the_ledger_clock(tmp_path):
    path = tmp_path / "a.sqlite"
    populated_store(path)
    raw = sqlite3.connect(path, isolation_level=None)
    head = raw.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0]
    assert head > 0
    raw.execute("INSERT OR REPLACE INTO ledger_clock(clock_id, last_ledger_seq) VALUES (1, 0)")
    assert raw.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == head
    raw.close()


def test_raw_replace_cannot_rewrite_an_article_or_a_decision(tmp_path):
    path = tmp_path / "a.sqlite"
    populated_store(path)
    raw = sqlite3.connect(path, isolation_level=None)
    row = raw.execute("SELECT * FROM article LIMIT 1").fetchone()
    cols = [r[1] for r in raw.execute("PRAGMA table_info(article)")]
    changed = list(row)
    changed[cols.index("title_original")] = "rewritten"
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed: append-only table article"):
        raw.execute(f"INSERT OR REPLACE INTO article VALUES ({','.join('?' * len(cols))})", changed)
    assert raw.execute("SELECT * FROM article LIMIT 1").fetchone() == row
    with pytest.raises(sqlite3.IntegrityError, match="REPLACE guard"):
        raw.execute("INSERT OR REPLACE INTO decision_record SELECT * FROM decision_record LIMIT 1")
    raw.close()


def test_every_append_only_table_carries_a_replace_guard(tmp_path):
    path = tmp_path / "a.sqlite"
    with open_store(path):
        pass
    raw = sqlite3.connect(path)
    tables = ledger.append_only_tables(raw)
    triggers = {r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    assert len(tables) >= 40
    assert [t for t in tables if t + ledger.REPLACE_GUARD_SUFFIX not in triggers] == []
    assert ledger.missing_replace_guards(raw) == []
    raw.close()


def test_partial_unique_keys_still_allow_non_conflicting_rows():
    raw = sqlite3.connect(":memory:")
    raw.executescript(
        "CREATE TABLE d(id TEXT PRIMARY KEY, subject TEXT, prev TEXT);"
        "CREATE UNIQUE INDEX d_root ON d(subject) WHERE prev IS NULL;"
        "CREATE TRIGGER d_no_delete BEFORE DELETE ON d BEGIN SELECT RAISE(ABORT,'append-only'); END;"
    )
    assert ledger.install_replace_guards(raw) == ["d"]
    raw.execute("INSERT INTO d VALUES ('R1','S',NULL)")
    raw.execute("INSERT INTO d VALUES ('C1','S','R1')")  # same subject, not a root: allowed
    raw.execute("INSERT INTO d VALUES ('R2','T',NULL)")
    with pytest.raises(sqlite3.IntegrityError, match="REPLACE guard"):
        raw.execute("INSERT OR REPLACE INTO d VALUES ('R3','S',NULL)")  # second root for S
    with pytest.raises(sqlite3.IntegrityError, match="REPLACE guard"):
        raw.execute("INSERT INTO d VALUES ('C1','U','R2')")  # primary-key collision
    assert raw.execute("SELECT COUNT(*) FROM d").fetchone()[0] == 3


def test_reopening_a_v8_file_without_guards_back_fills_them(tmp_path):
    path = tmp_path / "a.sqlite"
    populated_store(path)
    raw = sqlite3.connect(path, isolation_level=None)
    for (name,) in raw.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE '%\\_no\\_replace' ESCAPE '\\'").fetchall():
        raw.execute(f'DROP TRIGGER "{name}"')
    assert ledger.missing_replace_guards(raw)
    assert any("REPLACE guard" in problem for problem in audit(raw))  # the read-only audit flags the gap
    raw.close()
    with open_store(path):
        pass
    raw = sqlite3.connect(path)
    assert ledger.missing_replace_guards(raw) == []
    assert audit(raw) == []
    raw.close()


def test_insert_or_ignore_targets_are_exactly_the_ignore_guarded_tables():
    pattern = re.compile(r"INSERT\s+OR\s+IGNORE\s+INTO\s+\"?(\w+)", re.IGNORECASE)
    targets: set[str] = set(pattern.findall(ledger.LEDGER_SCHEMA))
    for module in sorted(ROOT.glob("event_store*.py")):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                targets |= set(pattern.findall(node.value))
    assert targets == set(ledger.REPLACE_GUARD_IGNORE_TABLES)


@pytest.mark.parametrize("sql", [
    "UPDATE OR REPLACE article SET title='x'",
    "update or\nreplace article set title='x'",
    "CREATE TABLE t(a TEXT UNIQUE ON CONFLICT REPLACE)",
    "INSERT /* c */ OR REPLACE INTO article VALUES (1)",
])
def test_coordinator_rejects_every_replace_conflict_form(sql):
    with pytest.raises(DatabaseError, match="REPLACE"):
        _reject_replace(sql)


@pytest.mark.parametrize("sql", [
    "SELECT replace(title, 'a', 'b') FROM article",
    "INSERT INTO article(title) VALUES ('OR REPLACE')",
])
def test_coordinator_allows_the_replace_function_and_string_literals(sql):
    _reject_replace(sql)

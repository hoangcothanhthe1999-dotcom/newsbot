from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from event_store_ledger import LedgerObject, initialize_ledger, register_actor
from event_store_write import SQLiteWriteCoordinator, WriteSession


def create_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE article (article_id TEXT PRIMARY KEY, title TEXT NOT NULL)")
    connection.execute("CREATE TABLE ledger_clock (clock_id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
    connection.execute("INSERT INTO ledger_clock VALUES (1, 0)")
    connection.commit()
    connection.close()


def test_coordinator_owns_connection_and_returns_detached_rows(tmp_path: Path) -> None:
    path = tmp_path / "owned.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        assert not hasattr(store, "connection")
        assert store.read_one("SELECT article_id FROM article") is None
        with store.write_batch() as writer:
            cursor = writer.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A1", "Title")
            )
            assert cursor.rowcount == 1
            assert not hasattr(cursor, "connection")
        row = store.read_one("SELECT title FROM article WHERE article_id='A1'")
        assert row is not None
        assert row["title"] == "Title"


def test_from_connection_enforces_coordinator_connection_invariants(tmp_path: Path) -> None:
    path = tmp_path / "transferred.sqlite"
    create_database(path)
    connection = sqlite3.connect(path)
    assert connection.isolation_level is not None
    assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 0
    assert connection.execute("PRAGMA recursive_triggers").fetchone()[0] == 0

    with SQLiteWriteCoordinator.from_connection(
        connection, allowed_write_tables={"article"}, busy_timeout_ms=1234
    ) as store:
        assert connection.isolation_level is None
        assert connection.row_factory is sqlite3.Row
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA recursive_triggers").fetchone()[0] == 1
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 1234
        with store.write_batch() as writer:
            writer.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A1", "Transferred")
            )
        row = store.read_one("SELECT title FROM article WHERE article_id='A1'")
        assert row is not None and row["title"] == "Transferred"


def test_write_capability_is_invalid_outside_batch(tmp_path: Path) -> None:
    path = tmp_path / "scope.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with pytest.raises(sqlite3.DatabaseError):
            store.execute("DELETE FROM article")
        with pytest.raises(RuntimeError, match="only inside write_batch"):
            store._execute_in_batch("DELETE FROM article", ())


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE injected (id INTEGER)",
        "DROP TABLE article",
        "ATTACH DATABASE ':memory:' AS injected",
        "DETACH DATABASE main",
        "PRAGMA foreign_keys = OFF",
        "BEGIN",
        "COMMIT",
        "ROLLBACK",
        "SAVEPOINT nested",
        "SELECT load_extension('untrusted')",
        "INSERT OR REPLACE INTO article(article_id,title) VALUES ('A1','Title')",
        "REPLACE INTO article(article_id,title) VALUES ('A1','Title')",
        "INSERT /* comment */ OR /* comment */ REPLACE INTO article(article_id,title) VALUES ('A1','Title')",
    ],
)
def test_batch_authorizer_denies_schema_and_transaction_control(
    tmp_path: Path, statement: str
) -> None:
    path = tmp_path / "deny.sqlite"
    create_database(path)
    with (
        SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store,
        pytest.raises(sqlite3.DatabaseError),
        store.write_batch() as writer,
    ):
        writer.execute(statement)


def test_batch_authorizer_denies_unlisted_and_ledger_tables(tmp_path: Path) -> None:
    path = tmp_path / "allowlist.sqlite"
    create_database(path)
    with (
        SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store,
        pytest.raises(sqlite3.DatabaseError),
        store.write_batch() as writer,
    ):
        writer.execute("UPDATE ledger_clock SET value=1 WHERE clock_id=1")
    with (
        SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store,
        pytest.raises(sqlite3.DatabaseError),
        store.write_batch() as writer,
    ):
        writer.execute("INSERT INTO ledger_clock VALUES (2, 1)")


def test_failed_batch_rolls_back_and_connection_remains_usable(tmp_path: Path) -> None:
    path = tmp_path / "rollback.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with (
            pytest.raises(RuntimeError, match="injected"),
            store.write_batch() as writer,
        ):
            writer.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A1", "Title")
            )
            raise RuntimeError("injected")
        assert store.read_one("SELECT article_id FROM article") is None
        with store.write_batch() as writer:
            writer.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A2", "Next")
            )
        row = store.read_one("SELECT article_id FROM article")
        assert row is not None
        assert row["article_id"] == "A2"


def test_public_read_surface_rejects_write_statements(tmp_path: Path) -> None:
    path = tmp_path / "readonly.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with pytest.raises(sqlite3.DatabaseError):
            store.read_all("DELETE FROM article")
        row = store.read_one("SELECT value FROM ledger_clock")
        assert row is not None
        assert row["value"] == 0


def test_nested_batch_rejected(tmp_path: Path) -> None:
    path = tmp_path / "nested.sqlite"
    create_database(path)
    with (  # noqa: SIM117 - nested batches are the behavior under test
        SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store,
        store.write_batch(),
    ):
        with pytest.raises(RuntimeError, match="cannot be nested"), store.write_batch():
            pass


def test_scoped_writer_cannot_write_outside_its_table_subset(tmp_path: Path) -> None:
    path = tmp_path / "scoped-writer.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article", "other"}) as store:
        article_writer = store.scoped_writer({"article"})
        assert not hasattr(article_writer, "begin")
        assert not hasattr(article_writer, "commit_batch")
        assert not hasattr(article_writer, "rollback_batch")

        def scoped_write(session: WriteSession) -> None:
            session.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A1", "Title")
            )
            with pytest.raises(sqlite3.DatabaseError):
                session.execute("UPDATE ledger_clock SET value=1 WHERE clock_id=1")
            with pytest.raises(sqlite3.DatabaseError):
                session.execute("UPDATE article SET title='Changed' WHERE article_id='A1'")
            with pytest.raises(sqlite3.DatabaseError):
                session.execute("DELETE FROM article WHERE article_id='A1'")

        article_writer.run_batch(scoped_write)
        article = store.read_one("SELECT article_id FROM article")
        clock = store.read_one("SELECT value FROM ledger_clock")
        assert article is not None
        assert clock is not None
        assert article["article_id"] == "A1"
        assert clock["value"] == 0


def test_scoped_writer_cannot_finish_another_transaction(tmp_path: Path) -> None:
    path = tmp_path / "scoped-transaction.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        first = store.scoped_writer({"article"})
        other = store.scoped_writer({"article"})
        assert not hasattr(first, "begin")
        assert not hasattr(other, "begin")

        def nested(_: WriteSession) -> None:
            with pytest.raises(RuntimeError, match="cannot be nested"):
                other.run_batch(lambda __: None)
            with pytest.raises(sqlite3.DatabaseError):
                other.execute("INSERT INTO article(article_id,title) VALUES ('A1','Title')")

        first.run_batch(nested)


def test_scoped_run_batch_commits_or_rolls_back_without_exposing_controls(
    tmp_path: Path,
) -> None:
    path = tmp_path / "scoped-run-batch.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        writer = store.scoped_writer({"article"})

        def insert(session: WriteSession) -> str:
            assert not hasattr(session, "commit_batch")
            assert not hasattr(session, "rollback_batch")
            session.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A1", "Title")
            )
            return "committed"

        assert writer.run_batch(insert) == "committed"

        def fail_after_insert(session: WriteSession) -> None:
            session.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A2", "Partial")
            )
            raise RuntimeError("injected")

        with pytest.raises(RuntimeError, match="injected"):
            writer.run_batch(fail_after_insert)
        rows = store.read_all("SELECT article_id FROM article ORDER BY article_id")
        assert [row["article_id"] for row in rows] == ["A1"]


def test_commit_time_foreign_key_failure_rolls_back_and_reuses_coordinator(
    tmp_path: Path,
) -> None:
    path = tmp_path / "commit-failure.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE parent (parent_id INTEGER PRIMARY KEY)")
    connection.execute("INSERT INTO parent(parent_id) VALUES (1)")
    connection.execute(
        "CREATE TABLE child (child_id INTEGER PRIMARY KEY, parent_id INTEGER NOT NULL "
        "REFERENCES parent(parent_id) DEFERRABLE INITIALLY DEFERRED)"
    )
    connection.commit()
    connection.close()

    with SQLiteWriteCoordinator(path, allowed_write_tables={"child"}) as store:
        try:
            with store.write_batch() as writer:
                writer.execute("INSERT INTO child(child_id,parent_id) VALUES (?,?)", (1, 999))
        except sqlite3.IntegrityError as error:
            assert "FOREIGN KEY constraint failed" in str(error)
        else:
            pytest.fail("deferred foreign-key violation unexpectedly committed")

        assert store.read_one("SELECT child_id FROM child") is None
        with store.write_batch() as writer:
            # A valid child insert proves the connection and authorizer were restored.
            writer.execute("INSERT INTO child(child_id,parent_id) VALUES (?,?)", (2, 1))
        row = store.read_one("SELECT child_id,parent_id FROM child")
        assert row is not None
        assert tuple(row) == (2, 1)



def test_batch_authorizer_denies_virtual_table_creation(tmp_path: Path) -> None:
    path = tmp_path / "deny-vtable-create.sqlite"
    create_database(path)
    with (
        SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store,
        pytest.raises(sqlite3.DatabaseError, match="not authorized"),
        store.write_batch() as writer,
    ):
        writer.execute("CREATE VIRTUAL TABLE injected USING nonexistent_module")


def test_batch_authorizer_denies_virtual_table_drop(tmp_path: Path) -> None:
    path = tmp_path / "deny-vtable-drop.sqlite"
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE VIRTUAL TABLE injected USING fts5(content)")
        connection.commit()
    except sqlite3.OperationalError:
        connection.close()
        pytest.skip("SQLite build does not include FTS5")
    connection.close()

    with (
        SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store,
        pytest.raises(sqlite3.DatabaseError) as error,
        store.write_batch() as writer,
    ):
        writer.execute("DROP TABLE injected")
    assert getattr(error.value, "sqlite_errorcode", None) == sqlite3.SQLITE_AUTH

    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE name='injected'"
        ).fetchone() is not None
    finally:
        connection.close()



def _create_ledger_coordinator_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    initialize_ledger(connection)
    register_actor(
        connection,
        actor_id="system-1",
        actor_type="system",
        display_label="Synthetic system",
        created_at="2026-12-06T00:00:00Z",
    )
    connection.execute(
        "CREATE TABLE sample_fact (fact_id TEXT PRIMARY KEY, value TEXT NOT NULL, "
        "ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq))"
    )
    connection.execute(
        "CREATE TABLE other_fact (fact_id TEXT PRIMARY KEY, value TEXT NOT NULL, "
        "ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq))"
    )
    connection.commit()
    connection.close()


def test_coordinator_owns_ledger_batch_connection_and_commit(tmp_path: Path) -> None:
    path = tmp_path / "coordinator-ledger.sqlite"
    _create_ledger_coordinator_database(path)

    with SQLiteWriteCoordinator(path, allowed_write_tables={"sample_fact"}) as store:
        def write(db, seq):
            assert not hasattr(db, "connection")
            db.execute(
                "INSERT INTO sample_fact(fact_id,value,ledger_seq) VALUES (?,?,?)",
                ("F1", "synthetic", seq),
            )

        result = store.run_ledger_batch(
            batch_id="B1",
            entry_type="test",
            recorded_at="2026-12-06T00:01:00Z",
            actor_id="system-1",
            objects=[LedgerObject("sample_fact", "F1")],
            object_table_map={"sample_fact": ("sample_fact", "fact_id")},
            write=write,
        )
        assert result.ledger_seq == 1
        assert not store.in_transaction
        fact = store.read_one("SELECT value,ledger_seq FROM sample_fact WHERE fact_id='F1'")
        assert fact is not None and tuple(fact) == ("synthetic", 1)
        entry = store.read_one("SELECT batch_id FROM ledger_entry WHERE ledger_seq=1")
        assert entry is not None and entry["batch_id"] == "B1"


def test_coordinator_ledger_batch_failure_rolls_back_and_reuses_sequence(tmp_path: Path) -> None:
    path = tmp_path / "coordinator-ledger-rollback.sqlite"
    _create_ledger_coordinator_database(path)

    with SQLiteWriteCoordinator(path, allowed_write_tables={"sample_fact"}) as store:
        def fail(db, seq):
            db.execute(
                "INSERT INTO sample_fact(fact_id,value,ledger_seq) VALUES (?,?,?)",
                ("F1", "partial", seq),
            )
            raise RuntimeError("injected ledger batch failure")

        with pytest.raises(RuntimeError, match="injected ledger batch failure"):
            store.run_ledger_batch(
                batch_id="B1",
                entry_type="test",
                recorded_at="2026-12-06T00:01:00Z",
                actor_id="system-1",
                objects=[LedgerObject("sample_fact", "F1")],
                object_table_map={"sample_fact": ("sample_fact", "fact_id")},
                write=fail,
            )

        clock = store.read_one("SELECT last_ledger_seq FROM ledger_clock")
        assert clock is not None and clock[0] == 0
        assert store.read_one("SELECT fact_id FROM sample_fact") is None

        result = store.run_ledger_batch(
            batch_id="B2",
            entry_type="test",
            recorded_at="2026-12-06T00:02:00Z",
            actor_id="system-1",
            objects=[LedgerObject("sample_fact", "F2")],
            object_table_map={"sample_fact": ("sample_fact", "fact_id")},
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_fact(fact_id,value,ledger_seq) VALUES (?,?,?)",
                ("F2", "committed", seq),
            ),
        )
        assert result.ledger_seq == 1
        assert not store.in_transaction


def test_coordinator_rejects_nested_ledger_batch(tmp_path: Path) -> None:
    path = tmp_path / "coordinator-ledger-nested.sqlite"
    _create_ledger_coordinator_database(path)
    with (
        SQLiteWriteCoordinator(path, allowed_write_tables={"sample_fact"}) as store,
        store.write_batch(),
        pytest.raises(RuntimeError, match="cannot be nested"),
    ):
        store.run_ledger_batch(
            batch_id="B1",
            entry_type="test",
            recorded_at="2026-12-06T00:01:00Z",
            actor_id="system-1",
            objects=[LedgerObject("sample_fact", "F1")],
            object_table_map={"sample_fact": ("sample_fact", "fact_id")},
            write=lambda db, seq: None,
        )



def test_coordinator_rejects_ledger_tables_outside_owner_allowlist(tmp_path: Path) -> None:
    path = tmp_path / "coordinator-ledger-allowlist.sqlite"
    _create_ledger_coordinator_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"sample_fact"}) as store:
        with pytest.raises(PermissionError, match="outside coordinator capability allowlist"):
            store.run_ledger_batch(
                batch_id="B1",
                entry_type="test",
                recorded_at="2026-12-06T00:01:00Z",
                actor_id="system-1",
                objects=[LedgerObject("other_fact", "O1")],
                object_table_map={"other_fact": ("other_fact", "fact_id")},
                write=lambda db, seq: db.execute(
                    "INSERT INTO other_fact(fact_id,value,ledger_seq) VALUES (?,?,?)",
                    ("O1", "must-not-write", seq),
                ),
            )
        clock = store.read_one("SELECT last_ledger_seq FROM ledger_clock")
        assert clock is not None and clock[0] == 0
        assert store.read_one("SELECT fact_id FROM other_fact") is None



def test_scoped_writer_runs_ledger_batch_only_within_its_tables(tmp_path: Path) -> None:
    path = tmp_path / "scoped-ledger-capability.sqlite"
    _create_ledger_coordinator_database(path)
    with SQLiteWriteCoordinator(
        path, allowed_write_tables={"sample_fact", "other_fact"}
    ) as store:
        scoped = store.scoped_writer({"sample_fact"})
        result = scoped.run_ledger_batch(
            batch_id="B1",
            entry_type="test",
            recorded_at="2026-12-06T00:01:00Z",
            actor_id="system-1",
            objects=[LedgerObject("sample_fact", "F1")],
            object_table_map={"sample_fact": ("sample_fact", "fact_id")},
            write=lambda db, seq: db.execute(
                "INSERT INTO sample_fact(fact_id,value,ledger_seq) VALUES (?,?,?)",
                ("F1", "scoped", seq),
            ),
        )
        assert result.ledger_seq == 1

        with pytest.raises(PermissionError, match="capability allowlist"):
            scoped.run_ledger_batch(
                batch_id="B2",
                entry_type="test",
                recorded_at="2026-12-06T00:02:00Z",
                actor_id="system-1",
                objects=[LedgerObject("other_fact", "O1")],
                object_table_map={"other_fact": ("other_fact", "fact_id")},
                write=lambda db, seq: db.execute(
                    "INSERT INTO other_fact(fact_id,value,ledger_seq) VALUES (?,?,?)",
                    ("O1", "must-not-write", seq),
                ),
            )
        clock = store.read_one("SELECT last_ledger_seq FROM ledger_clock")
        assert clock is not None and clock[0] == 1
        assert store.read_one("SELECT fact_id FROM other_fact") is None

from __future__ import annotations

import sqlite3

import pytest

from event_store_write import SQLiteWriteCoordinator


def create_database(path):
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE article (article_id TEXT PRIMARY KEY, title TEXT NOT NULL)")
    connection.execute("CREATE TABLE ledger_clock (clock_id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
    connection.execute("INSERT INTO ledger_clock VALUES (1, 0)")
    connection.commit()
    connection.close()


def test_coordinator_owns_connection_and_returns_detached_rows(tmp_path):
    path = tmp_path / "owned.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        assert not hasattr(store, "connection")
        row = store.read_one("SELECT article_id FROM article")
        assert row is None
        with store.write_batch() as writer:
            cursor = writer.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A1", "Title")
            )
            assert cursor.rowcount == 1
            assert not hasattr(cursor, "connection")
        assert store.read_one("SELECT title FROM article WHERE article_id='A1'")["title"] == "Title"


def test_write_capability_is_invalid_outside_batch(tmp_path):
    path = tmp_path / "scope.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with pytest.raises(AttributeError):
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
        "SAVEPOINT nested",
        "SELECT load_extension('untrusted')",
    ],
)
def test_batch_authorizer_denies_schema_and_transaction_control(tmp_path, statement):
    path = tmp_path / "deny.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with pytest.raises(sqlite3.DatabaseError):
            with store.write_batch() as writer:
                writer.execute(statement)


def test_batch_authorizer_denies_unlisted_and_ledger_tables(tmp_path):
    path = tmp_path / "allowlist.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with pytest.raises(sqlite3.DatabaseError):
            with store.write_batch() as writer:
                writer.execute("UPDATE ledger_clock SET value=1 WHERE clock_id=1")
        with pytest.raises(sqlite3.DatabaseError):
            with store.write_batch() as writer:
                writer.execute("INSERT INTO ledger_clock VALUES (2, 1)")


def test_failed_batch_rolls_back_and_connection_remains_usable(tmp_path):
    path = tmp_path / "rollback.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with pytest.raises(RuntimeError, match="injected"):
            with store.write_batch() as writer:
                writer.execute(
                    "INSERT INTO article(article_id,title) VALUES (?,?)", ("A1", "Title")
                )
                raise RuntimeError("injected")
        assert store.read_one("SELECT article_id FROM article") is None
        with store.write_batch() as writer:
            writer.execute(
                "INSERT INTO article(article_id,title) VALUES (?,?)", ("A2", "Next")
            )
        assert store.read_one("SELECT article_id FROM article")["article_id"] == "A2"


def test_public_read_surface_rejects_write_statements(tmp_path):
    path = tmp_path / "readonly.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with pytest.raises(sqlite3.DatabaseError):
            store.read_all("DELETE FROM article")
        assert store.read_one("SELECT value FROM ledger_clock")["value"] == 0


def test_nested_batch_rejected(tmp_path):
    path = tmp_path / "nested.sqlite"
    create_database(path)
    with SQLiteWriteCoordinator(path, allowed_write_tables={"article"}) as store:
        with store.write_batch():
            with pytest.raises(RuntimeError, match="cannot be nested"):
                with store.write_batch():
                    pass

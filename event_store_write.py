"""Connection-owning SQLite transaction boundary for the offline EventStore.

This module is an integration building block. EventStore has not yet been
migrated to it; do not claim the application write boundary is closed until
all raw connection references are removed and the service APIs use this owner.
"""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from sqlite3 import (
    SQLITE_ALTER_TABLE,
    SQLITE_ANALYZE,
    SQLITE_ATTACH,
    SQLITE_CREATE_INDEX,
    SQLITE_CREATE_TABLE,
    SQLITE_CREATE_TEMP_INDEX,
    SQLITE_CREATE_TEMP_TABLE,
    SQLITE_CREATE_TEMP_TRIGGER,
    SQLITE_CREATE_TEMP_VIEW,
    SQLITE_CREATE_TRIGGER,
    SQLITE_CREATE_VIEW,
    SQLITE_DELETE,
    SQLITE_DENY,
    SQLITE_DETACH,
    SQLITE_DROP_INDEX,
    SQLITE_DROP_TABLE,
    SQLITE_DROP_TEMP_INDEX,
    SQLITE_DROP_TEMP_TABLE,
    SQLITE_DROP_TEMP_TRIGGER,
    SQLITE_DROP_TEMP_VIEW,
    SQLITE_DROP_TRIGGER,
    SQLITE_DROP_VIEW,
    SQLITE_FUNCTION,
    SQLITE_INSERT,
    SQLITE_OK,
    SQLITE_PRAGMA,
    SQLITE_READ,
    SQLITE_RECURSIVE,
    SQLITE_REINDEX,
    SQLITE_SAVEPOINT,
    SQLITE_SELECT,
    SQLITE_TRANSACTION,
    SQLITE_UPDATE,
    DatabaseError,
)
from sqlite3 import Connection as SQLiteConnection
from sqlite3 import Cursor as SQLiteCursor
from sqlite3 import Row as SQLiteRow
from sqlite3 import connect as sqlite_connect
from types import TracebackType
from typing import Any, Self

_PROTECTED_TABLES = frozenset(
    {"schema_meta", "ledger_clock", "ledger_entry", "ledger_entry_object"}
)


def _sql_without_comments(sql: str) -> str:
    parts: list[str] = []
    index = 0
    quote: str | None = None
    while index < len(sql):
        char = sql[index]
        if quote is not None:
            parts.append(char)
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    parts.append(sql[index + 1])
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if char in {"'", '"', "`"}:
            quote = char
            parts.append(char)
            index += 1
            continue
        if char == "[":
            quote = "]"
            parts.append(char)
            index += 1
            continue
        if sql.startswith("--", index):
            newline = sql.find("\n", index)
            if newline < 0:
                break
            parts.append(" ")
            index = newline + 1
            continue
        if sql.startswith("/*", index):
            end = sql.find("*/", index + 2)
            if end < 0:
                parts.append(sql[index:])
                break
            parts.append(" ")
            index = end + 2
            continue
        parts.append(char)
        index += 1
    return "".join(parts)


def _reject_replace(sql: str) -> None:
    tokens = " ".join(_sql_without_comments(sql).upper().split()).split()
    for index in range(len(tokens)):
        if tokens[index:index + 3] == ["INSERT", "OR", "REPLACE"]:
            raise DatabaseError("INSERT OR REPLACE / REPLACE is forbidden")
        if tokens[index:index + 2] == ["REPLACE", "INTO"]:
            raise DatabaseError("INSERT OR REPLACE / REPLACE is forbidden")


class DetachedCursor:
    """Small cursor facade that never exposes SQLiteCursor.connection."""

    __slots__ = ("__cursor",)

    def __init__(self, cursor: SQLiteCursor):
        self.__cursor = cursor

    @property
    def rowcount(self) -> int:
        return self.__cursor.rowcount

    @property
    def lastrowid(self) -> int | None:
        return self.__cursor.lastrowid

    @property
    def description(self) -> tuple[Any, ...] | None:
        return self.__cursor.description

    def fetchone(self) -> Any:
        return self.__cursor.fetchone()

    def fetchall(self) -> list[Any]:
        return self.__cursor.fetchall()

    def __iter__(self) -> Iterator[Any]:
        return iter(self.__cursor)


class ReadOnlyConnection:
    """Public compatibility facade that can execute reads but never mutate."""

    __slots__ = ("__owner",)

    def __init__(self, owner: SQLiteWriteCoordinator):
        self.__owner = owner

    @property
    def in_transaction(self) -> bool:
        return self.__owner.in_transaction

    def execute(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> DetachedCursor:
        return self.__owner.execute_read(sql, parameters)


class WriteSession:
    """Transaction-scoped SQL capability; valid only during its parent batch."""

    __slots__ = ("__owner",)

    def __init__(self, owner: SQLiteWriteCoordinator):
        self.__owner = owner

    def execute(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> DetachedCursor:
        return self.__owner._execute_in_batch(sql, parameters)


class SQLiteWriteCoordinator:
    """Own one SQLite connection and expose read methods plus scoped write batches.

    This is an in-process capability boundary, not a sandbox against hostile
    code with arbitrary access to the database file or Python process.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        allowed_write_tables: set[str] | frozenset[str],
        busy_timeout_ms: int = 3000,
    ) -> None:
        if busy_timeout_ms < 0:
            raise ValueError("busy_timeout_ms must be non-negative")
        allowed = frozenset(allowed_write_tables)
        protected = allowed & _PROTECTED_TABLES
        if protected:
            raise ValueError(
                f"protected tables cannot be granted to ordinary writers: {sorted(protected)}"
            )
        self.__allowed_write_tables = allowed
        self.__connection = sqlite_connect(Path(path), isolation_level=None)
        self.__connection.row_factory = SQLiteRow
        self.__connection.execute("PRAGMA foreign_keys = ON")
        self.__connection.execute("PRAGMA recursive_triggers = ON")
        self.__connection.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
        self.__active = False
        self.__closed = False

    @classmethod
    def from_connection(
        cls,
        connection: SQLiteConnection,
        *,
        allowed_write_tables: set[str] | frozenset[str],
    ) -> Self:
        if connection.in_transaction:
            raise RuntimeError("cannot transfer a connection with an active transaction")
        allowed = frozenset(allowed_write_tables)
        protected = allowed & _PROTECTED_TABLES
        if protected:
            raise ValueError(
                f"protected tables cannot be granted to ordinary writers: {sorted(protected)}"
            )
        owner = cls.__new__(cls)
        owner.__allowed_write_tables = allowed
        owner.__connection = connection
        owner.__active = False
        owner.__closed = False
        return owner

    @property
    def in_transaction(self) -> bool:
        self.__ensure_open()
        return self.__connection.in_transaction

    @property
    def batch_active(self) -> bool:
        self.__ensure_open()
        return self.__active

    def execute(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> DetachedCursor:
        self.__ensure_open()
        if self.__active:
            return self.__execute_in_batch(sql, parameters)
        if self.__connection.in_transaction:
            raise RuntimeError("externally opened transaction detected outside coordinator")
        self.__connection.set_authorizer(self.__authorize_read_only)
        try:
            return DetachedCursor(self.__connection.execute(sql, parameters))
        finally:
            self.__connection.set_authorizer(None)

    def begin(self) -> None:
        self.__ensure_open()
        if self.__active or self.__connection.in_transaction:
            raise RuntimeError("write batches cannot be nested")
        self.__connection.execute("BEGIN IMMEDIATE")
        self.__active = True
        self.__connection.set_authorizer(self.__authorize_batch)

    def commit_batch(self) -> None:
        self.__ensure_open()
        if not self.__active or not self.__connection.in_transaction:
            raise RuntimeError("no coordinator-owned write batch is active")
        self.__connection.set_authorizer(None)
        try:
            self.__connection.commit()
        except BaseException:
            if self.__connection.in_transaction:
                self.__connection.rollback()
            raise
        finally:
            self.__active = False

    def rollback_batch(self) -> None:
        self.__ensure_open()
        if not self.__active or not self.__connection.in_transaction:
            raise RuntimeError("no coordinator-owned write batch is active")
        self.__connection.set_authorizer(None)
        try:
            self.__connection.rollback()
        finally:
            self.__active = False

    @property
    def read_only_connection(self) -> ReadOnlyConnection:
        self.__ensure_open()
        return ReadOnlyConnection(self)

    def execute_read(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> DetachedCursor:
        self.__ensure_public_read_allowed()
        self.__connection.set_authorizer(self.__authorize_read_only)
        try:
            return DetachedCursor(self.__connection.execute(sql, parameters))
        finally:
            self.__connection.set_authorizer(None)

    def read_one(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> SQLiteRow | None:
        self.__ensure_public_read_allowed()
        self.__connection.set_authorizer(self.__authorize_read_only)
        try:
            return self.__connection.execute(sql, parameters).fetchone()
        finally:
            self.__connection.set_authorizer(None)

    def read_all(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> list[SQLiteRow]:
        return self.execute_read(sql, parameters).fetchall()

    @contextmanager
    def write_batch(self) -> Iterator[WriteSession]:
        self.begin()
        try:
            yield WriteSession(self)
        except BaseException:
            if self.__active and self.__connection.in_transaction:
                self.rollback_batch()
            raise
        else:
            self.commit_batch()

    def close(self) -> None:
        if self.__closed:
            return
        if self.__active or self.__connection.in_transaction:
            raise RuntimeError("cannot close the coordinator during a write batch")
        self.__connection.close()
        self.__closed = True

    def __enter__(self) -> Self:
        self.__ensure_open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def __ensure_open(self) -> None:
        if self.__closed:
            raise RuntimeError("SQLite write coordinator is closed")

    def __ensure_public_read_allowed(self) -> None:
        self.__ensure_open()
        if self.__active:
            raise RuntimeError("public reads cannot escape an active write batch")
        if self.__connection.in_transaction:
            raise RuntimeError(
                "externally opened transaction detected outside coordinator"
            )

    def __execute_in_batch(
        self, sql: str, parameters: Sequence[Any]
    ) -> DetachedCursor:
        self.__ensure_open()
        if not self.__active or not self.__connection.in_transaction:
            raise RuntimeError("write capability is valid only inside write_batch")
        _reject_replace(sql)
        cursor = self.__connection.execute(sql, parameters)
        return DetachedCursor(cursor)

    def _execute_in_batch(
        self, sql: str, parameters: Sequence[Any]
    ) -> DetachedCursor:
        return self.__execute_in_batch(sql, parameters)

    @staticmethod
    def __authorize_read_only(
        action: int,
        arg1: str | None,
        arg2: str | None,
        database: str | None,
        trigger: str | None,
    ) -> int:
        del arg2, database, trigger
        allowed = {
            SQLITE_SELECT,
            SQLITE_READ,
            SQLITE_FUNCTION,
            SQLITE_RECURSIVE,
        }
        if action == SQLITE_PRAGMA and arg1 in {
            "table_info", "integrity_check", "foreign_key_check"
        }:
            return SQLITE_OK
        return SQLITE_OK if action in allowed else SQLITE_DENY

    def __authorize_batch(
        self,
        action: int,
        arg1: str | None,
        arg2: str | None,
        database: str | None,
        trigger: str | None,
    ) -> int:
        del database, trigger
        forbidden = {
            SQLITE_ALTER_TABLE,
            SQLITE_ANALYZE,
            SQLITE_ATTACH,
            SQLITE_CREATE_INDEX,
            SQLITE_CREATE_TABLE,
            SQLITE_CREATE_TEMP_INDEX,
            SQLITE_CREATE_TEMP_TABLE,
            SQLITE_CREATE_TEMP_TRIGGER,
            SQLITE_CREATE_TEMP_VIEW,
            SQLITE_CREATE_TRIGGER,
            SQLITE_CREATE_VIEW,
            SQLITE_DETACH,
            SQLITE_DROP_INDEX,
            SQLITE_DROP_TABLE,
            SQLITE_DROP_TEMP_INDEX,
            SQLITE_DROP_TEMP_TABLE,
            SQLITE_DROP_TEMP_TRIGGER,
            SQLITE_DROP_TEMP_VIEW,
            SQLITE_DROP_TRIGGER,
            SQLITE_DROP_VIEW,
            SQLITE_REINDEX,
            SQLITE_SAVEPOINT,
            SQLITE_TRANSACTION,
        }
        if action in forbidden:
            return SQLITE_DENY
        if action in {SQLITE_INSERT, SQLITE_UPDATE, SQLITE_DELETE}:
            if arg1 in self.__allowed_write_tables:
                return SQLITE_OK
            return SQLITE_DENY
        if action == SQLITE_PRAGMA:
            return SQLITE_DENY
        if action == SQLITE_FUNCTION and (arg2 or "").lower() == "load_extension":
            return SQLITE_DENY
        allowed = {
            SQLITE_SELECT,
            SQLITE_READ,
            SQLITE_FUNCTION,
            SQLITE_RECURSIVE,
        }
        return SQLITE_OK if action in allowed else SQLITE_DENY

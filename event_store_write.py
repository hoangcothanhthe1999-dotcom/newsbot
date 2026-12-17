"""Connection-owning SQLite transaction boundary for the offline EventStore.

EventStore owns the connection. Domain services receive scoped capabilities
that can write only their assigned tables and cannot finish another capability's
transaction. This remains an in-process API boundary, not a sandbox against
hostile code with arbitrary access to the process or database file.
"""
from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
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
    SQLITE_CREATE_VTABLE,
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
    SQLITE_DROP_VTABLE,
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
from typing import Any, Self, TypeVar

import event_store_ledger as ledger

_PROTECTED_TABLES = frozenset(
    {
        "schema_meta", "ledger_schema_meta", "ledger_clock", "ledger_entry",
        "ledger_entry_object", "decision_record", "decision_subject_seq",
    }
)
_Result = TypeVar("_Result")
_DEFAULT_ENTRY_TYPE = "domain.write"


@dataclass(frozen=True)
class TrustedActorContext:
    """Identity asserted by the trusted host, not by an untrusted request.

    The host maps an authenticated session/service subject to one immutable
    ACTOR row and passes this object to EventStore. ``actor_id`` alone is not
    authentication; ``authentication_method`` and ``subject_reference`` are the
    audit trail of how the host established it. Never put secrets here.
    """

    actor_id: str
    authentication_method: str
    subject_reference: str

    def __post_init__(self) -> None:
        for name in ("actor_id", "authentication_method", "subject_reference"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"TrustedActorContext.{name} is required")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class LedgerBinding:
    """Turns every coordinator write batch into one database-wide ledger batch."""

    actor_context: TrustedActorContext | None
    clock: Callable[[], str] = _utc_now
    batch_id_factory: Callable[[], str] = lambda: "batch-" + uuid.uuid4().hex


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
    without_literals = re.sub(r"'(?:[^']|'')*'", " ", _sql_without_comments(sql))
    tokens = re.findall(r"[A-Z_][A-Z0-9_]*", without_literals.upper())
    # OR REPLACE covers INSERT OR REPLACE and UPDATE OR REPLACE; CONFLICT REPLACE covers an
    # "ON CONFLICT REPLACE" clause in DDL. Fail closed: a false positive only refuses a statement.
    for index in range(len(tokens)):
        if tokens[index:index + 2] in (["OR", "REPLACE"], ["REPLACE", "INTO"], ["CONFLICT", "REPLACE"]):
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

    __slots__ = ("__owner", "__token")

    def __init__(
        self, owner: SQLiteWriteCoordinator, token: object | None = None
    ):
        self.__owner = owner
        self.__token = token

    def execute(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> DetachedCursor:
        if self.__token is not None:
            return self.__owner._execute_scoped(self.__token, sql, parameters)
        return self.__owner._execute_in_batch(sql, parameters)

    @property
    def ledger_seq(self) -> int:
        """Sequence allocated to the enclosing ledger batch; inject it into every row."""
        return self.__owner._ledger_seq_for(self.__token)

    def record_decision(self, item: ledger.DecisionIdentity) -> None:
        """Validate and insert the canonical decision record for this batch."""
        self.__owner._record_decision(self.__token, item)

    @property
    def actor_id(self) -> str | None:
        return self.__owner.actor_id

    def require_capability(self, capability: str) -> None:
        """Fail closed unless the batch actor currently holds ``capability``."""
        self.__owner._require_capability(self.__token, capability)


class ScopedWriteCapability:
    """A table-scoped writer that cannot access the owner's raw connection."""

    __slots__ = ("__owner", "__tables", "__token")

    def __init__(self, owner: SQLiteWriteCoordinator, tables: frozenset[str]) -> None:
        self.__owner = owner
        self.__tables = tables
        self.__token = object()

    @property
    def in_transaction(self) -> bool:
        return self.__owner.in_transaction

    @property
    def owns_batch(self) -> bool:
        return self.__owner._owns_scoped_batch(self.__token)

    def execute(self, sql: str, parameters: Sequence[Any] = ()) -> DetachedCursor:
        return self.__owner._execute_scoped(self.__token, sql, parameters)

    @property
    def ledger_seq(self) -> int:
        return self.__owner._ledger_seq_for(self.__token)

    @property
    def actor_id(self) -> str | None:
        return self.__owner.actor_id

    def record_decision(self, item: ledger.DecisionIdentity) -> None:
        self.__owner._record_decision(self.__token, item)

    def require_capability(self, capability: str) -> None:
        self.__owner._require_capability(self.__token, capability)

    @contextmanager
    def write_batch(
        self, *, entry_type: str = _DEFAULT_ENTRY_TYPE, batch_id: str | None = None
    ) -> Iterator[WriteSession]:
        """Run one scoped transaction and yield SQL-only access to its callback."""
        self.__owner._begin_scoped(self.__token, self.__tables, entry_type=entry_type, batch_id=batch_id)
        try:
            yield WriteSession(self.__owner, self.__token)
        except BaseException:
            if self.__owner._owns_scoped_batch(self.__token):
                self.__owner._rollback_scoped(self.__token)
            raise
        else:
            self.__owner._commit_scoped(self.__token)

    def run_batch(
        self, operation: Callable[[WriteSession], _Result], *,
        entry_type: str = _DEFAULT_ENTRY_TYPE, batch_id: str | None = None,
    ) -> _Result:
        """Execute a domain operation without exposing transaction controls."""
        with self.write_batch(entry_type=entry_type, batch_id=batch_id) as session:
            return operation(session)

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
        ledger_binding: LedgerBinding | None = None,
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
        self.__active_write_tables: frozenset[str] | None = None
        self.__active_capability: object | None = None
        self.__committing = False
        self.__rolling_back = False
        self.__closed = False
        self.__ledger = ledger_binding
        self.__ledger_batch: dict[str, Any] | None = None

    @classmethod
    def from_connection(
        cls,
        connection: SQLiteConnection,
        *,
        allowed_write_tables: set[str] | frozenset[str],
        busy_timeout_ms: int = 3000,
        ledger_binding: LedgerBinding | None = None,
    ) -> Self:
        if busy_timeout_ms < 0:
            raise ValueError("busy_timeout_ms must be non-negative")
        if connection.in_transaction:
            raise RuntimeError("cannot transfer a connection with an active transaction")
        # A transferred connection must satisfy the same invariants as one opened
        # by this coordinator. Do not rely on the caller's sqlite3 defaults.
        connection.isolation_level = None
        connection.row_factory = SQLiteRow
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA recursive_triggers = ON")
        connection.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise RuntimeError("coordinator requires SQLite foreign_keys=ON")
        if connection.execute("PRAGMA recursive_triggers").fetchone()[0] != 1:
            raise RuntimeError("coordinator requires SQLite recursive_triggers=ON")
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
        owner.__active_write_tables = None
        owner.__active_capability = None
        owner.__committing = False
        owner.__rolling_back = False
        owner.__closed = False
        owner.__ledger = ledger_binding
        owner.__ledger_batch = None
        return owner

    @property
    def ledger_enabled(self) -> bool:
        return self.__ledger is not None

    @property
    def actor_id(self) -> str | None:
        """Trusted batch principal, or None when no trusted context was supplied."""
        if self.__ledger is None or self.__ledger.actor_context is None:
            return None
        return self.__ledger.actor_context.actor_id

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
        if self.__active and self.__active_capability is None:
            return self.__execute_in_batch(sql, parameters)
        if self.__active:
            raise RuntimeError("owner SQL cannot join a scoped service batch")
        if self.__connection.in_transaction:
            raise RuntimeError("externally opened transaction detected outside coordinator")
        self.__connection.set_authorizer(self.__authorize_read_only)
        try:
            return DetachedCursor(self.__connection.execute(sql, parameters))
        finally:
            self.__connection.set_authorizer(None)

    def begin(self, *, entry_type: str = _DEFAULT_ENTRY_TYPE, batch_id: str | None = None) -> None:
        self.__begin(None, self.__allowed_write_tables, entry_type=entry_type, batch_id=batch_id)

    def scoped_writer(self, tables: set[str] | frozenset[str]) -> ScopedWriteCapability:
        """Issue a child writer restricted to a subset of the owner's tables."""
        self.__ensure_open()
        allowed = frozenset(tables)
        if not allowed or not allowed <= self.__allowed_write_tables:
            raise ValueError("scoped writer tables must be a non-empty subset of the owner allowlist")
        return ScopedWriteCapability(self, allowed)

    def _begin_scoped(
        self, token: object, tables: frozenset[str], *,
        entry_type: str = _DEFAULT_ENTRY_TYPE, batch_id: str | None = None,
    ) -> None:
        self.__begin(token, tables, entry_type=entry_type, batch_id=batch_id)

    def _owns_scoped_batch(self, token: object) -> bool:
        self.__ensure_open()
        return self.__active and self.__active_capability is token

    def __begin(
        self, token: object | None, tables: frozenset[str], *,
        entry_type: str = _DEFAULT_ENTRY_TYPE, batch_id: str | None = None,
    ) -> None:
        self.__ensure_open()
        if self.__active or self.__connection.in_transaction:
            raise RuntimeError("write batches cannot be nested")
        binding = self.__ledger
        if binding is not None and binding.actor_context is None:
            raise PermissionError("ledger writes require a TrustedActorContext supplied by the host")
        self.__connection.execute("BEGIN IMMEDIATE")
        try:
            if binding is not None and binding.actor_context is not None:
                actor = binding.actor_context.actor_id
                meta = {
                    "batch_id": batch_id or binding.batch_id_factory(),
                    "entry_type": entry_type,
                    "recorded_at": binding.clock(),
                    "actor_id": actor,
                }
                seq = ledger.allocate_entry(self.__connection, **meta)
                guards = ledger.install_seq_guards(self.__connection, seq, tables)
                self.__ledger_batch = {**meta, "seq": seq, "guards": guards, "tables": tables}
        except BaseException:
            self.__ledger_batch = None
            self.__connection.rollback()
            raise
        self.__active = True
        self.__active_write_tables = tables
        self.__active_capability = token
        self.__connection.set_authorizer(self.__authorize_batch)

    def _ledger_seq_for(self, token: object | None) -> int:
        self.__ensure_open()
        if not self.__active or self.__active_capability is not token:
            raise RuntimeError("ledger sequence is available only inside the caller's own write batch")
        if self.__ledger_batch is None:
            raise RuntimeError("this coordinator does not allocate ledger sequences")
        return int(self.__ledger_batch["seq"])

    def _record_decision(self, token: object | None, item: ledger.DecisionIdentity) -> None:
        seq = self._ledger_seq_for(token)
        assert self.__ledger_batch is not None
        if item.decision_table not in (self.__active_write_tables or frozenset()):
            raise PermissionError(f"decision extension table is outside the batch capability: {item.decision_table}")
        self.__connection.set_authorizer(None)
        try:
            ledger.insert_decision(
                self.__connection, seq, item, batch_actor_id=str(self.__ledger_batch["actor_id"])
            )
        finally:
            self.__connection.set_authorizer(self.__authorize_batch)

    def _require_capability(self, token: object | None, capability: str) -> None:
        self._ledger_seq_for(token)
        assert self.__ledger_batch is not None
        actor = str(self.__ledger_batch["actor_id"])
        self.__connection.set_authorizer(None)
        try:
            allowed = ledger.is_eligible(self.__connection, actor, capability)
        finally:
            self.__connection.set_authorizer(self.__authorize_batch)
        if not allowed:
            raise PermissionError(f"batch actor lacks current eligibility for {capability}")

    def __finalize_ledger_batch(self) -> bool:
        """Verify and seal the ledger entry. Returns False when nothing was written."""
        batch = self.__ledger_batch
        assert batch is not None
        connection = self.__connection
        connection.set_authorizer(None)
        ledger.drop_seq_guards(connection, batch["guards"])
        seq = int(batch["seq"])
        tables = batch["tables"]
        objects = ledger.derive_created_objects(connection, seq, tables)
        decisions = ledger.verify_decisions(connection, seq, writable_tables=tables)
        if not objects and not decisions:
            return False
        ledger.finalize_entry(
            connection, seq, batch_id=batch["batch_id"], entry_type=batch["entry_type"],
            recorded_at=batch["recorded_at"], actor_id=batch["actor_id"],
            objects=objects, decision_snapshots=decisions,
        )
        return True

    def bootstrap_ledger(
        self, *, actor_type: str, display_label: str, created_at: str,
        capabilities: Iterable[str] = (),
    ) -> int:
        """Register the first ACTOR (the trusted context's identity) at ledger sequence 1."""
        self.__ensure_open()
        binding = self.__ledger
        if binding is None or binding.actor_context is None:
            raise PermissionError("bootstrap requires a ledger binding with a TrustedActorContext")
        if self.__active or self.__connection.in_transaction:
            raise RuntimeError("bootstrap cannot run inside another transaction")
        actor = binding.actor_context.actor_id
        ledger.require_aware_timestamp(created_at, "created_at")
        connection = self.__connection
        connection.execute("BEGIN IMMEDIATE")
        try:
            if connection.execute("SELECT count(*) FROM actor").fetchone()[0] != 0:
                raise PermissionError("ledger is already bootstrapped; bootstrap is allowed only on an empty actor registry")
            batch_id = "bootstrap:" + actor
            seq = ledger.bootstrap_actor_batch(
                connection, actor_id=actor, actor_type_value=actor_type, display_label=display_label,
                created_at=created_at, batch_id=batch_id, decision_id_prefix="ELIG:bootstrap",
                capabilities=tuple(ledger.BOOTSTRAP_CAPABILITIES) + tuple(capabilities),
            )
            tables = frozenset({"actor", ledger.ELIGIBILITY_TABLE})
            ledger.finalize_entry(
                connection, seq, batch_id=batch_id, entry_type=ledger.BOOTSTRAP_ENTRY_TYPE,
                recorded_at=created_at, actor_id=actor,
                objects=ledger.derive_created_objects(connection, seq, tables),
                decision_snapshots=ledger.verify_decisions(connection, seq, writable_tables=tables),
            )
            connection.commit()
            return seq
        except BaseException:
            if connection.in_transaction:
                connection.rollback()
            raise

    def commit_batch(self) -> None:
        self.__commit(None)

    def _commit_scoped(self, token: object) -> None:
        self.__commit(token)

    def __commit(self, token: object | None) -> None:
        self.__ensure_open()
        if not self.__active:
            raise RuntimeError("no coordinator-owned write batch is active")
        if self.__active_capability is not token:
            raise RuntimeError("write capability cannot commit another capability's batch")
        if not self.__connection.in_transaction:
            # SQLite ended the transaction itself (OR ROLLBACK, SQLITE_FULL, ...): release the batch, report failure.
            self.__rollback(token)
            raise RuntimeError("write batch was rolled back by SQLite; nothing was committed")
        try:
            if self.__ledger_batch is not None and not self.__finalize_ledger_batch():
                # Nothing was written: release the allocated sequence instead of
                # sealing an empty ledger entry.
                self.__rolling_back = True
                try:
                    self.__connection.rollback()
                finally:
                    self.__rolling_back = False
                return
            # Keep the authorizer installed. It permits the sqlite3 COMMIT API
            # only while this owner-controlled flag is set; SQL COMMIT issued
            # by a writer remains denied.
            self.__connection.set_authorizer(self.__authorize_batch)
            self.__committing = True
            self.__connection.commit()
        except BaseException:
            if self.__connection.in_transaction:
                self.__rolling_back = True
                try:
                    self.__connection.rollback()
                finally:
                    self.__rolling_back = False
            raise
        finally:
            self.__committing = False
            self.__connection.set_authorizer(None)
            self.__active = False
            self.__active_write_tables = None
            self.__active_capability = None
            self.__ledger_batch = None

    def rollback_batch(self) -> None:
        self.__rollback(None)

    def _rollback_scoped(self, token: object) -> None:
        self.__rollback(token)

    def __rollback(self, token: object | None) -> None:
        # No in_transaction check: after SQLite rolled back by itself this call must still release the batch.
        self.__ensure_open()
        if not self.__active:
            raise RuntimeError("no coordinator-owned write batch is active")
        if self.__active_capability is not token:
            raise RuntimeError("write capability cannot roll back another capability's batch")
        try:
            self.__rolling_back = True
            self.__connection.rollback()
        finally:
            self.__rolling_back = False
            self.__connection.set_authorizer(None)
            self.__active = False
            self.__active_write_tables = None
            self.__active_capability = None
            self.__ledger_batch = None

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
    def write_batch(
        self, *, entry_type: str = _DEFAULT_ENTRY_TYPE, batch_id: str | None = None
    ) -> Iterator[WriteSession]:
        self.begin(entry_type=entry_type, batch_id=batch_id)
        try:
            yield WriteSession(self)
        except BaseException:
            if self.__active:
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

    def _execute_scoped(
        self, token: object, sql: str, parameters: Sequence[Any]
    ) -> DetachedCursor:
        if not self.__active:
            return self.execute_read(sql, parameters)
        if self.__active_capability is not token:
            self.__connection.set_authorizer(self.__authorize_read_only)
            try:
                return DetachedCursor(self.__connection.execute(sql, parameters))
            finally:
                self.__connection.set_authorizer(self.__authorize_batch)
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
            "table_info", "integrity_check", "foreign_key_check",
            "foreign_key_list", "index_list", "index_info",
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
            SQLITE_CREATE_VTABLE,
            SQLITE_DETACH,
            SQLITE_DROP_INDEX,
            SQLITE_DROP_TABLE,
            SQLITE_DROP_TEMP_INDEX,
            SQLITE_DROP_TEMP_TABLE,
            SQLITE_DROP_TEMP_TRIGGER,
            SQLITE_DROP_TEMP_VIEW,
            SQLITE_DROP_TRIGGER,
            SQLITE_DROP_VIEW,
            SQLITE_DROP_VTABLE,
            SQLITE_REINDEX,
            SQLITE_SAVEPOINT,
            SQLITE_TRANSACTION,
        }
        if action == SQLITE_TRANSACTION:
            if arg1 == "COMMIT" and self.__committing:
                return SQLITE_OK
            if arg1 == "ROLLBACK" and self.__rolling_back:
                return SQLITE_OK
            return SQLITE_DENY
        if action in forbidden:
            return SQLITE_DENY
        if action in {SQLITE_INSERT, SQLITE_UPDATE, SQLITE_DELETE}:
            if self.__active_write_tables is None or arg1 not in self.__active_write_tables:
                return SQLITE_DENY
            # Child services are append-only: even on their own table set they
            # may insert, but cannot rewrite or delete prior rows.
            if self.__active_capability is not None and action != SQLITE_INSERT:
                return SQLITE_DENY
            return SQLITE_OK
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

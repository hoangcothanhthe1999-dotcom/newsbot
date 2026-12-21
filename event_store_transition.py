"""Human-curated, versioned transition-family and state-key registry."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from event_store_ledger import CAP_TRANSITION_REGISTRY
from event_store_write import ScopedWriteCapability, WriteSession

TRANSITION_WRITE_TABLES = frozenset({
    "transition_fact_path_registry", "transition_family_registry",
    "transition_state_registry",
})


@dataclass(frozen=True)
class TransitionKeys:
    family_key: str
    state_key: str
    normalization_version: str

class TransitionRegistry:
    """Derive transition keys from registered fact paths; callers cannot choose keys."""
    def __init__(self, writer: Any) -> None:
        # Accept an EventStore for existing callers, but retain only a scoped
        # capability, never the store or its unscoped coordinator.
        if hasattr(writer, "_writer"):
            writer = writer._writer.scoped_writer(TRANSITION_WRITE_TABLES)
        if not isinstance(writer, ScopedWriteCapability):
            raise TypeError("TransitionRegistry requires a scoped write capability")
        self.db = writer

    @staticmethod
    def _timestamp(value: str) -> None:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("created_at must be timezone-aware ISO-8601") from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware ISO-8601")

    def _require_human(self, actor_id: str, session: WriteSession) -> None:
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise ValueError("registered human actor_id is required")
        row = session.execute("SELECT actor_type FROM actor WHERE actor_id=?", (actor_id,)).fetchone()
        if row is None or row["actor_type"] != "human":
            raise PermissionError("transition registry changes require a registered human actor")
        if actor_id != session.actor_id:
            raise PermissionError("transition registry actor must be the trusted batch actor (no delegation)")
        session.require_capability(CAP_TRANSITION_REGISTRY)

    @staticmethod
    def _normalize(value: Any) -> Any:
        if isinstance(value, str):
            return unicodedata.normalize("NFC", value)
        if isinstance(value, list):
            return [TransitionRegistry._normalize(item) for item in value]
        if isinstance(value, dict):
            normalized: dict[str, Any] = {}
            for key, item in value.items():
                if not isinstance(key, str):
                    raise TypeError("transition state object keys must be strings")
                normalized_key = unicodedata.normalize("NFC", key)
                if normalized_key in normalized:
                    raise ValueError("transition state keys collide after NFC normalization")
                normalized[normalized_key] = TransitionRegistry._normalize(item)
            return normalized
        if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
            return int(value)      # JSON 1 and 1.0 are the same number: one state key
        if value is None or isinstance(value, (bool, int, float)):
            return value
        raise TypeError("transition state must contain only JSON-compatible values")

    @staticmethod
    def _canonical_json(value: Any) -> str:
        try:
            return json.dumps(TransitionRegistry._normalize(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as error:
            raise ValueError("transition state must be finite canonical JSON") from error

    @staticmethod
    def _digest(prefix: str, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return prefix + hashlib.sha256((prefix + "\n" + canonical).encode("utf-8")).hexdigest()

    def register_path(self, *, path_id: str, subject_type: str, canonical_fact_path: str, normalization_version: str, rationale: str, actor_id: str, created_at: str) -> None:
        if self.db.in_transaction:
            raise RuntimeError("transition path registration cannot nest in an external transaction")
        values = (path_id, subject_type, canonical_fact_path, normalization_version, rationale)
        if not all(isinstance(value, str) and value.strip() for value in values):
            raise ValueError("path identity, normalization version and rationale are required")
        self._timestamp(created_at)
        canonical_fact_path = unicodedata.normalize("NFC", canonical_fact_path.strip())
        def register(session: WriteSession) -> None:
            self._require_human(actor_id, session)
            existing = session.execute(
                "SELECT * FROM transition_fact_path_registry WHERE path_id=?", (path_id,)
            ).fetchone()
            if existing is not None:
                expected = (
                    subject_type, canonical_fact_path, normalization_version,
                    rationale, actor_id, created_at,
                )
                actual = (
                    existing["subject_type"], existing["canonical_fact_path"],
                    existing["normalization_version"], existing["rationale"],
                    existing["created_by_actor_id"], existing["created_at"],
                )
                if actual != expected:
                    raise ValueError("path_id is already bound to different immutable path metadata")
                return
            session.execute(
                """INSERT INTO transition_fact_path_registry
                (path_id,subject_type,canonical_fact_path,normalization_version,rationale,created_by_actor_id,created_at,ledger_seq)
                VALUES (?,?,?,?,?,?,?,?)""",
                (path_id, subject_type, canonical_fact_path, normalization_version, rationale, actor_id, created_at, session.ledger_seq),
            )
        self.db.run_batch(register, entry_type="transition.register_path")

    def derive_keys(self, *, event_id: str, path_id: str, subject_id: str, state_value: Any, actor_id: str, created_at: str) -> TransitionKeys:
        if self.db.in_transaction:
            raise RuntimeError("transition-key derivation cannot nest in an external transaction")
        if not all(isinstance(value, str) and value.strip() for value in (event_id, path_id, subject_id)):
            raise ValueError("event_id, path_id and canonical subject_id are required")
        if subject_id != subject_id.strip():
            raise ValueError("subject_id must not contain surrounding whitespace")
        self._timestamp(created_at)
        normalized_state_json = self._canonical_json(state_value)

        def derive(session: WriteSession) -> TransitionKeys:
            self._require_human(actor_id, session)
            if session.execute("SELECT 1 FROM event_identity WHERE event_id=?", (event_id,)).fetchone() is None:
                raise ValueError("transition family requires an existing event identity")
            path = session.execute(
                "SELECT subject_type,canonical_fact_path,normalization_version FROM transition_fact_path_registry WHERE path_id=?",
                (path_id,),
            ).fetchone()
            if path is None:
                raise ValueError("transition fact path is not registered")
            version = str(path["normalization_version"])
            family_payload = {
                "event_id": event_id,
                "subject_type": str(path["subject_type"]),
                "subject_id": unicodedata.normalize("NFC", subject_id),
                "canonical_fact_path": str(path["canonical_fact_path"]),
                "normalization_version": version,
            }
            family_key = self._digest("tf1:", family_payload)
            state_key = self._digest("ts1:", {
                "family_key": family_key,
                "state": json.loads(normalized_state_json),
                "normalization_version": version,
            })
            existing_family = session.execute("SELECT * FROM transition_family_registry WHERE family_key=?", (family_key,)).fetchone()
            if existing_family is None:
                session.execute("""INSERT INTO transition_family_registry
                    (family_key,event_id,path_id,subject_id,normalization_version,created_by_actor_id,created_at,ledger_seq)
                    VALUES (?,?,?,?,?,?,?,?)""", (family_key,event_id,path_id,family_payload["subject_id"],version,actor_id,created_at, session.ledger_seq))
            else:
                actual=(existing_family["event_id"],existing_family["path_id"],existing_family["subject_id"],existing_family["normalization_version"])
                expected=(event_id,path_id,family_payload["subject_id"],version)
                if actual != expected:
                    raise sqlite3.IntegrityError("derived transition family key collision")
            existing_state = session.execute("SELECT * FROM transition_state_registry WHERE state_key=?", (state_key,)).fetchone()
            if existing_state is None:
                session.execute("""INSERT INTO transition_state_registry
                    (state_key,family_key,normalized_state_json,normalization_version,created_by_actor_id,created_at,ledger_seq)
                    VALUES (?,?,?,?,?,?,?)""", (state_key,family_key,normalized_state_json,version,actor_id,created_at, session.ledger_seq))
            else:
                actual=(existing_state["family_key"],existing_state["normalized_state_json"],existing_state["normalization_version"])
                expected=(family_key,normalized_state_json,version)
                if actual != expected:
                    raise sqlite3.IntegrityError("derived transition state key collision")
            return TransitionKeys(family_key,state_key,version)

        return self.db.run_batch(derive, entry_type="transition.derive_keys")

    def validate_keys(self, *, event_id: str, family_key: str, state_key: str) -> bool:
        row = self.db.execute("""SELECT 1 FROM transition_family_registry f
            JOIN transition_state_registry s ON s.family_key=f.family_key
            WHERE f.event_id=? AND f.family_key=? AND s.state_key=?""", (event_id,family_key,state_key)).fetchone()
        return row is not None

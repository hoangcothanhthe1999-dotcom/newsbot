"""A1 write API: typed decisions and the remaining A1 facts, each as ONE coordinator ledger batch.

Mirrors the T06 pattern: every public method is one coordinator-owned transaction with one
``ledger_seq``; decisions are canonical ``decision_record`` rows plus a typed extension row
written in the same batch; nothing here exposes a connection or transaction control.
Merge/split/undo/redirect/canonical-relation operations are A2 and have no entry point here.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime
from functools import wraps
from typing import Any

from event_store_a1_schema import (
    A1_DECISION_TABLES,
    A1_DOMAIN_FIELDS,
    A1_SUBJECT_FIELDS,
    ASSESSMENT_INPUT_TYPES,
    ATTRIBUTE_NAMES,
)
from event_store_ledger import DecisionIdentity, canonical_json, utc_timestamp
from event_store_projection import Projector
from event_store_write import ScopedWriteCapability

A1_DECISION_METHOD_VERSION = "a1-decision-v1"
A1_WRITE_TABLES = frozenset({
    "article_identity", "event_candidate_decision", "claim_evidence_link", "assessment",
    "assessment_input", "event_object_assignment", *A1_DECISION_TABLES,
})
# The operations of H2/A2 are rejected before a ledger sequence is allocated.
A2_OPERATIONS = frozenset({"merge", "split", "undo", "redirect", "canonical_relation", "reassign"})


def _batch(method: Any) -> Any:
    @wraps(method)
    def wrapped(self: A1Ledger, *args: Any, **kwargs: Any) -> Any:
        if self.db.owns_batch:
            return method(self, *args, **kwargs)
        if self.db.in_transaction:
            raise RuntimeError("A1 operation cannot join an externally opened transaction")
        return self.db.run_batch(lambda _s: method(self, *args, **kwargs), entry_type="a1." + method.__name__)

    return wrapped


def _parse_time(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as error:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed


def _id_part(value: str) -> str:
    """Escape ':' (and the escape character) so joined ids cannot collide; ids without either are unchanged."""
    return str(value).replace("%", "%25").replace(":", "%3A")


class A1Ledger:
    """Transactional helpers for the A1 decision streams and facts."""

    def __init__(self, store: Any, *, actor_id: str):
        if store.actor_id is None or actor_id != store.actor_id:
            raise PermissionError("A1 actor must be the store's trusted context actor (no delegation)")
        self._store = store
        self.db: ScopedWriteCapability = store._writer.scoped_writer(A1_WRITE_TABLES)
        self.actor_id = actor_id

    # -- helpers ---------------------------------------------------------------------------
    def _projector(self) -> Projector:
        return Projector(self.db, self.db.ledger_seq)

    @staticmethod
    def reject_a2(operation: str) -> None:
        """Fail closed *before* any ledger sequence exists (H2: deferred to A2)."""
        raise NotImplementedError(f"{operation} is an A2 operation and is rejected in A1")

    @staticmethod
    def _text(value: Any, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} is required")
        return value

    # -- facts ---------------------------------------------------------------------------
    @_batch
    def record_article_identity(
        self, *, identity_id: str, article_id: str, identity_type: str, identity_value: str,
        normalization_version: str, observed_at: str,
    ) -> None:
        for name, value in (("identity_id", identity_id), ("article_id", article_id), ("identity_value", identity_value),
                            ("normalization_version", normalization_version)):
            self._text(value, name)
        observed_at = utc_timestamp(observed_at, "observed_at")
        self.db.execute(
            "INSERT INTO article_identity(identity_id,article_id,identity_type,identity_value,normalization_version,observed_at,ledger_seq) "
            "VALUES (?,?,?,?,?,?,?)",
            (identity_id, article_id, identity_type, identity_value, normalization_version, observed_at, self.db.ledger_seq),
        )

    def ingest_article(self, *, article: dict[str, Any], identities: list[dict[str, Any]]) -> None:
        """Write an article and ALL of its identity keys in ONE coordinator batch (one ``ledger_seq``).

        Closes the crash window of the two-batch pattern (``store.append("article")`` then
        ``record_article_identity``): either the article and every identity are committed, or none is.
        A duplicate identity key (unique semantics index) or any other error rolls the whole batch back,
        article included. Each identity dict carries the ``record_article_identity`` fields except ``article_id``.
        """
        if not identities:
            raise ValueError("an article needs at least one identity key")
        self._text(article.get("article_id"), "article_id")
        rows = []
        for identity in identities:
            unknown = set(identity) - {"identity_id", "identity_type", "identity_value", "normalization_version", "observed_at"}
            if unknown:
                raise ValueError(f"unknown identity fields: {sorted(unknown)}")
            for name in ("identity_id", "identity_type", "identity_value", "normalization_version"):
                self._text(identity.get(name), name)
            observed = utc_timestamp(identity.get("observed_at"), "observed_at")  # type: ignore[arg-type]
            rows.append({**identity, "observed_at": observed})
        if len({r["identity_id"] for r in rows}) != len(rows):
            raise ValueError("identity_id values must be unique within one article")
        if self.db.owns_batch:
            raise RuntimeError("ingest_article cannot join an externally opened transaction")
        # Transaction control stays in the store/coordinator layer; domain modules never begin/commit.
        self._store.append_article_with_identities(article, rows)

    @_batch
    def record_candidate(
        self, *, candidate_record_id: str, input_article_id: str, candidate_event_id: str, retrieval_method: str,
        retrieval_version: str, matching_dimensions: Any, score: float | None, rationale: str, created_at: str,
    ) -> None:
        """Retrieval-log entry; every considered candidate is kept, including rejected ones."""
        self._text(candidate_record_id, "candidate_record_id")
        if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score)):
            raise ValueError("score must be a finite number or None (a score is not a probability)")
        created_at = utc_timestamp(created_at, "created_at")
        self.db.execute(
            "INSERT INTO event_candidate_decision(candidate_record_id,input_article_id,candidate_event_id,retrieval_method,"
            "retrieval_version,matching_dimensions_json,score,rationale,created_at,ledger_seq) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (candidate_record_id, input_article_id, candidate_event_id, retrieval_method, retrieval_version,
             canonical_json(matching_dimensions), score, rationale, created_at, self.db.ledger_seq),
        )

    @_batch
    def link_claim_evidence(self, *, link_id: str, claim_id: str, evidence_id: str, created_at: str, linker_version: str) -> None:
        """Stable association only; stance and validity are decided separately."""
        self._text(link_id, "link_id")
        created_at = utc_timestamp(created_at, "created_at")
        self.db.execute(
            "INSERT INTO claim_evidence_link(link_id,claim_id,evidence_id,created_at,linker_version,ledger_seq) VALUES (?,?,?,?,?,?)",
            (link_id, claim_id, evidence_id, created_at, linker_version, self.db.ledger_seq),
        )

    @_batch
    def record_assessment(
        self, *, assessment_id: str, event_id: str, summary_of_known_facts: str, uncertainties: Any, conflicts: Any,
        confidence_band: str, assessed_at: str, method_version: str, inputs: list[tuple[str, str]],
    ) -> None:
        """Assessment plus its exact inputs in ONE batch, so the input set can never grow later."""
        if not inputs:
            raise ValueError("an assessment needs at least one exact input")
        if len(set(inputs)) != len(inputs):
            raise ValueError("assessment inputs must be unique")
        assessed_at = utc_timestamp(assessed_at, "assessed_at")
        seq = self.db.ledger_seq
        self.db.execute(
            "INSERT INTO assessment(assessment_id,event_id,summary_of_known_facts,uncertainties_json,conflicts_json,"
            "confidence_band,assessed_at,method_version,ledger_seq) VALUES (?,?,?,?,?,?,?,?,?)",
            (assessment_id, event_id, summary_of_known_facts, canonical_json(uncertainties), canonical_json(conflicts),
             confidence_band, assessed_at, method_version, seq),
        )
        for input_type, ref_id in inputs:
            if input_type not in ASSESSMENT_INPUT_TYPES:
                raise ValueError(f"unsupported assessment input type: {input_type}")
            self.db.execute(
                "INSERT INTO assessment_input(input_id,assessment_id,input_type,input_ref_id,ledger_seq) VALUES (?,?,?,?,?)",
                (f"AIN:{_id_part(assessment_id)}:{input_type}:{_id_part(ref_id)}", assessment_id, input_type, ref_id, seq),
            )

    # -- decisions (§4) ----------------------------------------------------------------------
    @_batch
    def decide(
        self, table: str, *, decision_id: str, fields: dict[str, Any], rationale: str, decided_at: str,
        action: str | None = None, method_version: str = A1_DECISION_METHOD_VERSION,
    ) -> str:
        """Append one decision to its subject chain. Returns the decision_id.

        ``action`` None means assert for a new subject and supersede afterwards. ``revoke`` withdraws
        the currently effective assertion; its domain values are copied from that assertion.
        """
        if table not in A1_DECISION_TABLES:
            raise ValueError(f"unsupported A1 decision table: {table}")
        if action is not None and action not in {"assert", "supersede", "revoke"}:
            raise ValueError("action must be assert, supersede or revoke")
        self._text(decision_id, "decision_id")
        self._text(rationale, "rationale")
        _parse_time(decided_at, "decided_at")
        decision_type, subject_type, _ = A1_DECISION_TABLES[table]
        subject_fields = A1_SUBJECT_FIELDS[table]
        domain = A1_DOMAIN_FIELDS[table]
        unknown = set(fields) - set(domain)
        if unknown:
            raise ValueError(f"unknown {table} fields: {sorted(unknown)}")
        for name in subject_fields:
            self._text(fields.get(name), name)
        subject_id = ":".join(str(fields[name]) for name in subject_fields)

        projector = self._projector()
        chain = projector.chain(subject_type, subject_id)
        if not chain.ok:
            raise sqlite3.IntegrityError(chain.integrity_status)
        chosen = action or ("assert" if chain.length == 0 else "supersede")
        if chosen == "assert" and chain.length:
            raise sqlite3.IntegrityError("decision subject already has a root; use supersede or revoke")
        if chosen != "assert" and not chain.length:
            raise sqlite3.IntegrityError("subject has no decision chain yet")
        revokes: str | None = None
        values = {name: fields.get(name) for name in domain}
        if chosen == "revoke":
            if chain.effective_id is None:
                raise sqlite3.IntegrityError("no effective assertion to revoke")
            revokes = chain.effective_id
            row = projector._one(f"SELECT * FROM {table} WHERE decision_id=?", (revokes,))
            assert row is not None
            values = {name: row[name] for name in domain}
        else:
            if set(domain) - set(fields) - {"source_operation_id", "valid_from", "valid_to", "exception_reason",
                                             "lineage_parent_evidence_id"}:
                raise ValueError(f"missing {table} fields: {sorted(set(domain) - set(fields))}")
            if table == "entity_alias_decision":
                for name in ("valid_from", "valid_to"):
                    value = values[name]
                    if value is not None:
                        values[name] = utc_timestamp(value, name)
            self._validate(table, values, projector, decided_at)

        self.db.record_decision(DecisionIdentity(
            decision_id=decision_id, decision_table=table, subject_type=subject_type, subject_id=subject_id,
            decided_by_actor_id=self.actor_id, decided_at=decided_at, rationale=rationale, method_version=method_version,
            payload_json=canonical_json(values), decision_type=decision_type, decision_action=chosen,
            previous_decision_id=chain.head_id, revokes_decision_id=revokes,
        ))
        columns = ["decision_id", "decision_action", "previous_decision_id", "revokes_decision_id", "decided_by_actor_id",
                   "decided_at", "rationale", "method_version", *domain, "ledger_seq"]
        params = [decision_id, chosen, chain.head_id, revokes, self.actor_id, decided_at, rationale, method_version,
                  *(values[name] for name in domain), self.db.ledger_seq]
        self.db.execute(
            f"INSERT INTO {table}({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", tuple(params)
        )
        if chosen == "revoke" and table == "evidence_independence_decision":
            # Revoking a supersede can restore an older lineage_parent_evidence_id that now closes a cycle.
            post_projector = self._projector()
            _, restored = post_projector.effective(table, subject_type, subject_id)
            if restored is not None:
                self._validate_lineage(dict(restored), post_projector)
        return decision_id

    # -- per-table domain rules (fail closed) ------------------------------------------
    def _validate(self, table: str, v: dict[str, Any], projector: Projector, decided_at: str) -> None:
        if table == "event_attribute_decision":
            self._validate_attribute(v)
        elif table == "event_article_decision":
            if v["membership_status"] == "accepted" and v["review_status"] != "reviewed":
                raise ValueError("accepted membership requires review_status=reviewed")
        elif table == "event_evidence_eligibility_decision":
            if v["status"] == "eligible" and not (v["exception_reason"] or "").strip():
                relation = projector._one(
                    "SELECT relation_id FROM event_evidence_eligibility WHERE eligibility_id=?", (v["eligibility_id"],)
                )
                if relation is None or not projector.membership(relation["relation_id"])["accepted"]:
                    raise PermissionError(
                        "eligibility requires accepted membership or an explicit human-reviewed exception_reason"
                    )
        elif table == "evidence_independence_decision":
            self._validate_lineage(v, projector)
        elif table in {"claim_verification_decision", "event_update_verification_decision"}:
            self._validate_verification(table, v, projector)
        elif table == "entity_alias_decision":
            start, end = v.get("valid_from"), v.get("valid_to")
            if start and end and _parse_time(start, "valid_from") > _parse_time(end, "valid_to"):
                raise ValueError("valid_from must not be after valid_to")

    @staticmethod
    def _validate_attribute(v: dict[str, Any]) -> None:
        name = v["attribute_name"]
        if name not in ATTRIBUTE_NAMES:
            raise ValueError(f"unsupported event attribute: {name}")
        try:
            value = json.loads(v["attribute_value_json"])
        except (TypeError, json.JSONDecodeError) as error:
            raise ValueError("attribute_value_json must be valid JSON") from error
        if name in {"canonical_title", "topic", "event_type"}:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty JSON string")
        elif name == "status":
            if value not in {"candidate", "ongoing", "paused", "concluded", "disputed"}:
                raise ValueError("status must be one of candidate, ongoing, paused, concluded, disputed")
        elif not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
            raise ValueError(f"{name} must be a JSON array of non-empty strings")

    @staticmethod
    def _validate_lineage(v: dict[str, Any], projector: Projector) -> None:
        parent = v.get("lineage_parent_evidence_id")
        seen = {v["evidence_id"]}
        while parent is not None:
            if parent in seen:
                raise ValueError("lineage_parent_evidence_id would create a lineage cycle")
            seen.add(parent)
            _, row = projector.effective("evidence_independence_decision", "evidence_independence", parent)
            parent = row["lineage_parent_evidence_id"] if row else None

    @staticmethod
    def _validate_verification(table: str, v: dict[str, Any], projector: Projector) -> None:
        if v["verification_scope"] not in {"attribution", "underlying_truth", "existence_only"}:
            raise ValueError("unsupported verification scope")
        try:
            qualifying = json.loads(v["qualifying_evidence_ids_json"])
        except (TypeError, json.JSONDecodeError) as error:
            raise ValueError("qualifying_evidence_ids_json must be a JSON array") from error
        if not isinstance(qualifying, list) or any(not isinstance(i, str) or not i for i in qualifying) \
                or len(qualifying) != len(set(qualifying)):
            raise ValueError("qualifying evidence ids must be a list of unique non-empty strings")
        if v["status"] not in {"verified", "partially_verified"}:
            return
        if table == "claim_verification_decision":
            support = projector.claim_support(v["claim_id"], v["verification_scope"], v["status"], qualifying)
        else:
            support = projector.update_support(v["update_id"], v["verification_scope"], v["status"], qualifying)
        if not support.ok:
            raise PermissionError("verification fails closed: " + "; ".join(support.reasons))

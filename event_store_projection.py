"""As-of projections over the EventStore ledger (spec §4, §5, §12).

Every projection takes an explicit ``as_of_ledger_seq`` and first restricts each participating
table to ``ledger_seq <= N``; later facts and decisions are invisible. ``ledger_seq`` is the only
ordering key for decision history. Chains are checked for integrity and fail closed (§4): any
multi-root, branch, cross-link, non-monotonic sequence or invalid revoke target yields
``integrity_status != "ok"`` and no effective value.

This module only reads. ``executor`` is anything with ``execute(sql, params).fetchall()`` that
returns name-addressable rows (``EventStore.connection`` or a scoped write session).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from event_store_a1_schema import ATTRIBUTE_NAMES

VERIFICATION_POLICY_VERSION = "a1-verification-policy-v1"
_ASSERTING = frozenset({"assert", "supersede"})


def _instant(value: str) -> datetime:
    """Parse a stored decided_at (ISO-8601, timezone-aware by write-time validation) for ordering."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class Executor(Protocol):
    def execute(self, sql: str, parameters: Any = (), /) -> Any: ...


@dataclass(frozen=True)
class ChainProjection:
    subject_type: str
    subject_id: str
    head_id: str | None
    effective_id: str | None
    revoked_decision_ids: tuple[str, ...]
    integrity_status: str  # "ok" or "integrity_error: <reason>"
    length: int

    @property
    def ok(self) -> bool:
        return self.integrity_status == "ok"


@dataclass(frozen=True)
class Support:
    ok: bool
    reasons: tuple[str, ...] = ()
    qualifying: tuple[str, ...] = field(default=())


class Projector:
    def __init__(self, executor: Executor, as_of_ledger_seq: int):
        if not isinstance(as_of_ledger_seq, int) or isinstance(as_of_ledger_seq, bool) or as_of_ledger_seq < 0:
            raise ValueError("as_of_ledger_seq must be a non-negative integer")
        self._x = executor
        self.as_of = as_of_ledger_seq

    # -- low level -------------------------------------------------------------------------
    def _all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self._x.execute(sql, params).fetchall()]

    def _one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self._all(sql, params)
        return rows[0] if rows else None

    # -- decision chains (§4) --------------------------------------------------------------
    def chain(self, subject_type: str, subject_id: str) -> ChainProjection:
        rows = self._all(
            "SELECT decision_id, decision_action, previous_decision_id, revokes_decision_id, ledger_seq "
            "FROM decision_record WHERE subject_type=? AND subject_id=? AND ledger_seq<=? ORDER BY ledger_seq, decision_id",
            (subject_type, subject_id, self.as_of),
        )

        def bad(reason: str) -> ChainProjection:
            return ChainProjection(subject_type, subject_id, None, None, (), "integrity_error: " + reason, len(rows))

        assertions: list[str] = []
        revoked: list[str] = []
        previous: dict[str, Any] | None = None
        for row in rows:
            if previous is None:
                if row["previous_decision_id"] is not None or row["decision_action"] != "assert":
                    return bad("first decision is not the sole root assertion")
            else:
                if row["previous_decision_id"] != previous["decision_id"]:
                    return bad("branch, gap or multiple roots in chain")
                if row["ledger_seq"] <= previous["ledger_seq"]:
                    return bad("non-monotonic ledger_seq")
            if row["decision_action"] in _ASSERTING:
                if row["revokes_decision_id"] is not None:
                    return bad("assertion carries a revoke target")
                assertions.append(row["decision_id"])
            elif row["decision_action"] == "revoke":
                effective = next((a for a in reversed(assertions) if a not in revoked), None)
                if effective is None or row["revokes_decision_id"] != effective:
                    return bad("revoke target is not the currently effective assertion")
                revoked.append(effective)
            else:
                return bad("unknown decision action")
            previous = row
        effective_id = next((a for a in reversed(assertions) if a not in revoked), None)
        return ChainProjection(
            subject_type, subject_id, previous["decision_id"] if previous else None, effective_id,
            tuple(revoked), "ok", len(rows),
        )

    def effective(self, table: str, subject_type: str, subject_id: str) -> tuple[ChainProjection, dict[str, Any] | None]:
        """Chain projection and the typed row of its effective assertion (None if none)."""
        projection = self.chain(subject_type, subject_id)
        if not projection.ok or projection.effective_id is None:
            return projection, None
        row = self._one(f"SELECT * FROM {table} WHERE decision_id=?", (projection.effective_id,))
        return projection, row

    def history(self, table: str, subject_type: str, subject_id: str) -> list[dict[str, Any]]:
        return self._all(
            f"SELECT t.* FROM {table} t JOIN decision_record d ON d.decision_id=t.decision_id "
            "WHERE d.subject_type=? AND d.subject_id=? AND d.ledger_seq<=? ORDER BY d.ledger_seq",
            (subject_type, subject_id, self.as_of),
        )

    # -- events (§3.3, P1-R7) ----------------------------------------------------------------
    def event(self, event_id: str) -> dict[str, Any] | None:
        identity = self._one("SELECT * FROM event_identity WHERE event_id=? AND ledger_seq<=?", (event_id, self.as_of))
        if identity is None:
            return None
        values: dict[str, Any] = {
            "canonical_title": identity["canonical_title"], "topic": identity["topic"],
            "event_type": identity["event_type"], "status": identity["initial_status"],
            "primary_actor_ids_json": identity["primary_actor_ids_json"],
            "location_ids_json": identity["location_ids_json"],
        }
        decided: list[str] = []
        statuses: dict[str, str] = {}
        for attribute in ATTRIBUTE_NAMES:
            projection, row = self.effective("event_attribute_decision", "event_attribute", f"{event_id}:{attribute}")
            statuses[attribute] = projection.integrity_status
            if row is None:
                continue  # no effective assertion: fall back to the immutable identity snapshot
            raw = row["attribute_value_json"]
            values[attribute] = raw if attribute.endswith("_json") else json.loads(raw)
            decided.append(row["decided_at"])
        for update in self._all(
            "SELECT update_id FROM event_update WHERE event_id=? AND ledger_seq<=?", (event_id, self.as_of)
        ):
            _, row = self.effective("update_decision", "update_publication", update["update_id"])
            if row is not None and row["publication_status"] == "published":
                decided.append(row["decided_at"])
        assessment = self._one(
            "SELECT assessment_id FROM assessment WHERE event_id=? AND ledger_seq<=? ORDER BY ledger_seq DESC LIMIT 1",
            (event_id, self.as_of),
        )
        return {
            "event_id": event_id, **values, "first_seen_at": identity["first_seen_at"],
            # Latest instant, not the lexicographically largest string: decided_at keeps its source offset.
            "last_updated_at": max(decided, key=_instant) if decided else None,
            "current_assessment_id": assessment["assessment_id"] if assessment else None,
            "integrity_status": "ok" if all(v == "ok" for v in statuses.values()) else "integrity_error",
            "as_of_ledger_seq": self.as_of,
        }

    # -- membership, eligibility, links (§5.1) -------------------------------------------
    def membership(self, relation_id: str) -> dict[str, Any]:
        projection, row = self.effective("event_article_decision", "event_article_relation", relation_id)
        accepted = bool(
            row and row["review_status"] == "reviewed" and row["membership_status"] == "accepted"
        )
        return {"relation_id": relation_id, "accepted": accepted, "decision": row, "integrity_status": projection.integrity_status}

    def article_eligible(self, event_id: str, article_id: str) -> dict[str, Any]:
        relation = self._one(
            "SELECT relation_id FROM event_article WHERE event_id=? AND article_id=? AND ledger_seq<=?",
            (event_id, article_id, self.as_of),
        )
        if relation is None:
            return {"eligible": False, "reason": "article is not linked to the event"}
        root = self._one(
            "SELECT eligibility_id FROM event_evidence_eligibility WHERE relation_id=? AND ledger_seq<=?",
            (relation["relation_id"], self.as_of),
        )
        if root is None:
            return {"eligible": False, "reason": "no eligibility root"}
        projection, row = self.effective(
            "event_evidence_eligibility_decision", "evidence_eligibility", root["eligibility_id"]
        )
        if not projection.ok:
            return {"eligible": False, "reason": projection.integrity_status}
        if row is None or row["status"] != "eligible":
            return {"eligible": False, "reason": "no current eligible decision"}
        if row["exception_reason"] is None and not self.membership(relation["relation_id"])["accepted"]:
            return {"eligible": False, "reason": "membership is no longer accepted"}
        return {"eligible": True, "reason": "exception" if row["exception_reason"] else "accepted_membership"}

    def link(self, link_id: str) -> dict[str, Any]:
        link = self._one("SELECT * FROM claim_evidence_link WHERE link_id=? AND ledger_seq<=?", (link_id, self.as_of))
        if link is None:
            return {"link_id": link_id, "status": "missing", "stance": None}
        projection, row = self.effective("claim_evidence_link_decision", "claim_evidence_link", link_id)
        if not projection.ok:
            return {"link_id": link_id, "status": "integrity_error", "stance": None}
        if row is None:
            return {"link_id": link_id, "status": "undecided", "stance": None}
        if row["link_status"] == "inactive":
            return {"link_id": link_id, "status": "inactive", "stance": row["stance"]}
        evidence = self._one("SELECT event_id, article_id FROM evidence WHERE evidence_id=?", (link["evidence_id"],))
        if evidence is None or evidence["event_id"] is None or not self.article_eligible(
            evidence["event_id"], evidence["article_id"]
        )["eligible"]:
            return {"link_id": link_id, "status": "inactive_ineligible", "stance": row["stance"]}
        return {"link_id": link_id, "status": "active", "stance": row["stance"]}

    def independence(self, evidence_id: str) -> dict[str, Any]:
        projection, row = self.effective("evidence_independence_decision", "evidence_independence", evidence_id)
        if not projection.ok:
            return {"relationship": "unclear", "integrity_status": projection.integrity_status}
        if row is None:  # unknown lineage is unclear, never presumed independent (§5.2)
            return {"relationship": "unclear", "integrity_status": "ok", "decision": None}
        return {"relationship": row["relationship"], "integrity_status": "ok", "decision": row}

    # -- verification (§5.3, T05) ----------------------------------------------------------
    def _syndication_root(self, article_id: str) -> str:
        seen: set[str] = set()
        current = article_id
        while current not in seen:
            seen.add(current)
            row = self._one(
                "SELECT syndication_parent_id FROM article WHERE article_id=? AND ledger_seq<=?", (current, self.as_of)
            )
            if row is None or row["syndication_parent_id"] is None:
                return current
            current = row["syndication_parent_id"]
        return current

    def claim_support(self, claim_id: str, scope: str, status: str, qualifying: list[str]) -> Support:
        claim = self._one("SELECT * FROM claim WHERE claim_id=? AND ledger_seq<=?", (claim_id, self.as_of))
        if claim is None:
            return Support(False, ("claim does not exist at this sequence",))
        reasons: list[str] = []
        good: list[dict[str, Any]] = []
        for evidence_id in qualifying:
            evidence = self._one("SELECT * FROM evidence WHERE evidence_id=? AND ledger_seq<=?", (evidence_id, self.as_of))
            link = self._one(
                "SELECT link_id FROM claim_evidence_link WHERE claim_id=? AND evidence_id=? AND ledger_seq<=?",
                (claim_id, evidence_id, self.as_of),
            )
            if evidence is None or link is None:
                reasons.append(f"{evidence_id}: no link to this claim")
                continue
            state = self.link(link["link_id"])
            if state["status"] != "active" or state["stance"] != "supports":
                reasons.append(f"{evidence_id}: link is {state['status']}/{state['stance']}")
                continue
            good.append(evidence)
        if status in {"verified", "partially_verified"}:
            if not qualifying or len(good) != len(qualifying):
                reasons.append("every qualifying evidence must be a current, eligible, supporting link")
            elif status == "verified" and scope == "underlying_truth" and not any(
                e["article_id"] != claim["article_id"] and self.independence(e["evidence_id"])["relationship"] == "independent"
                for e in good
            ):
                reasons.append("underlying_truth needs independent evidence from an article other than the claim origin")
        return Support(not reasons, tuple(reasons), tuple(e["evidence_id"] for e in good))

    def update_support(self, update_id: str, scope: str, status: str, qualifying: list[str]) -> Support:
        update = self._one("SELECT * FROM event_update WHERE update_id=? AND ledger_seq<=?", (update_id, self.as_of))
        if update is None:
            return Support(False, ("update does not exist at this sequence",))
        reasons: list[str] = []
        good: list[dict[str, Any]] = []
        for ue_id in qualifying:
            row = self._one(
                "SELECT * FROM update_evidence WHERE update_evidence_id=? AND update_id=? AND ledger_seq<=?",
                (ue_id, update_id, self.as_of),
            )
            if row is None:
                reasons.append(f"{ue_id}: not evidence of this update")
                continue
            projection, decision = self.effective("update_evidence_decision", "update_evidence", ue_id)
            if not projection.ok or decision is None or decision["link_status"] != "active" or decision["stance"] != "supports":
                reasons.append(f"{ue_id}: no current active supporting decision")
                continue
            if not self.article_eligible(update["event_id"], row["article_id"])["eligible"]:
                reasons.append(f"{ue_id}: article is not currently eligible evidence for the event")
                continue
            good.append(row)
        if status in {"verified", "partially_verified"}:
            if not qualifying or len(good) != len(qualifying):
                reasons.append("every qualifying evidence must be a current, eligible, supporting decision")
            elif status == "verified" and scope == "underlying_truth" and len(
                {self._syndication_root(e["article_id"]) for e in good}
            ) < 2:
                reasons.append("underlying_truth needs corroboration from at least two independent syndication roots")
        return Support(not reasons, tuple(reasons), tuple(e["update_evidence_id"] for e in good))

    def verification(self, kind: str, subject_id: str, scope: str) -> dict[str, Any]:
        """Recorded versus *current* verification; stale 'verified' decisions are downgraded (§5.3)."""
        if kind == "claim":
            table, subject_type = "claim_verification_decision", "claim_verification"
        elif kind == "update":
            table, subject_type = "event_update_verification_decision", "event_update_verification"
        else:
            raise ValueError("kind must be 'claim' or 'update'")
        projection, row = self.effective(table, subject_type, f"{subject_id}:{scope}")
        if not projection.ok:
            return {"recorded_status": None, "current_status": "unverified", "integrity_status": projection.integrity_status, "support_lost": False}
        if row is None:
            return {"recorded_status": None, "current_status": "unverified", "integrity_status": "ok", "support_lost": False}
        recorded = row["status"]
        if recorded not in {"verified", "partially_verified"}:
            return {"recorded_status": recorded, "current_status": recorded, "integrity_status": "ok", "support_lost": False}
        qualifying = json.loads(row["qualifying_evidence_ids_json"])
        support = (
            self.claim_support(subject_id, scope, recorded, qualifying) if kind == "claim"
            else self.update_support(subject_id, scope, recorded, qualifying)
        )
        return {
            "recorded_status": recorded, "current_status": recorded if support.ok else "unverified",
            "integrity_status": "ok", "support_lost": not support.ok, "reasons": list(support.reasons),
            "policy_version": VERIFICATION_POLICY_VERSION,
        }

    # -- aliases, assessments, assignments -------------------------------------------------
    def alias_history(self, entity_id: str) -> list[dict[str, Any]]:
        result = []
        for alias in self._all(
            "SELECT * FROM entity_alias WHERE entity_id=? AND ledger_seq<=? ORDER BY ledger_seq, alias_id",
            (entity_id, self.as_of),
        ):
            projection, row = self.effective("entity_alias_decision", "entity_alias", alias["alias_id"])
            result.append({
                **alias, "alias_status": row["alias_status"] if row else "unreviewed",
                "reviewed": row is not None, "integrity_status": projection.integrity_status,
                "decisions": self.history("entity_alias_decision", "entity_alias", alias["alias_id"]),
            })
        return result

    def alias_lookup(self, normalized_key: str) -> list[dict[str, Any]]:
        """Active, human-reviewed aliases only; never infers cross-language identity."""
        found = []
        for alias in self._all(
            "SELECT * FROM entity_alias WHERE alias_normalized=? AND ledger_seq<=? ORDER BY ledger_seq, alias_id",
            (normalized_key, self.as_of),
        ):
            _, row = self.effective("entity_alias_decision", "entity_alias", alias["alias_id"])
            if row is not None and row["alias_status"] in {"active", "corrected"}:
                found.append(alias)
        return found

    def assessment_inputs(self, assessment_id: str) -> list[dict[str, Any]]:
        return self._all(
            "SELECT input_type, input_ref_id FROM assessment_input WHERE assessment_id=? AND ledger_seq<=? "
            "ORDER BY input_type, input_ref_id", (assessment_id, self.as_of),
        )

    def assignment(self, object_type: str, object_id: str) -> dict[str, Any] | None:
        return self._one(
            "SELECT * FROM event_object_assignment WHERE object_type=? AND object_id=? AND ledger_seq<=?",
            (object_type, object_id, self.as_of),
        )

    def head(self) -> int:
        row = self._one("SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1")
        return int(row["last_ledger_seq"]) if row else 0

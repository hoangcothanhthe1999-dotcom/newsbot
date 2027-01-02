"""T06 offline decision helpers for the EventStore v3 SQLite schema."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timedelta, timezone
from functools import wraps
from typing import Any
from zoneinfo import ZoneInfo

from event_store import T06_DECISION_TABLES
from event_store_ledger import DecisionIdentity, canonical_json, utc_timestamp
from event_store_transition import TRANSITION_WRITE_TABLES, TransitionRegistry
from event_store_write import ScopedWriteCapability

FACT_DELTA_NORMALIZATION_VERSION = "canonical-json-v1"
T06_DECISION_METHOD_VERSION = "t06-decision-v1"
T06_WRITE_TABLES = frozenset({
    "event_object_assignment", "event_update", "event_update_t06_identity", "update_decision",
    "update_evidence", "event_update_review", "event_update_review_evidence",
    "event_update_review_decision", "update_relationship_decision",
    "update_record_status_decision",
})


def _coordinated_batch(method: Any) -> Any:
    """Make a T06 write operation one coordinator-owned transaction."""
    @wraps(method)
    def wrapped(self: T06Ledger, *args: Any, **kwargs: Any) -> Any:
        if self.db.owns_batch:
            return method(self, *args, **kwargs)
        if self.db.in_transaction:
            raise RuntimeError("T06 operation cannot join an externally opened transaction")
        return self.db.run_batch(
            lambda _session: method(self, *args, **kwargs), entry_type="t06." + method.__name__
        )

    return wrapped


class T06Ledger:
    """Transactional helpers for reaction relationships and publication decisions."""

    def __init__(self, store: Any, *, actor_id: str):
        """Bind T06 writes to the store's trusted actor.

        v0.1 has no delegation: ``actor_id`` must equal the host-supplied
        TrustedActorContext of ``store``; every T06 fact and decision in a batch
        is attributed to that one actor (including the initial withheld
        publication decision, previously attributed to a separate system actor).
        """
        if store.actor_id is None or actor_id != store.actor_id:
            raise PermissionError("T06 actor must be the store's trusted context actor (no delegation)")
        self.db: ScopedWriteCapability = store._writer.scoped_writer(T06_WRITE_TABLES)
        self.transition_registry = TransitionRegistry(
            store._writer.scoped_writer(TRANSITION_WRITE_TABLES)
        )
        self.actor_id = actor_id
        self._require_actor_type({"human", "system", "model"})

    def _record_decision(
        self, *, table: str, decision_id: str, subject_id: str, action: str,
        previous_decision_id: str | None, revokes_decision_id: str | None,
        decided_at: str, rationale: str, payload: dict[str, Any],
    ) -> None:
        """Canonical §4 decision record for a typed T06 extension row (same batch)."""
        decision_type, subject_type, _ = T06_DECISION_TABLES[table]
        self.db.record_decision(DecisionIdentity(
            decision_id=decision_id, decision_table=table, subject_type=subject_type,
            subject_id=subject_id, decided_by_actor_id=self.actor_id, decided_at=decided_at,
            rationale=rationale, method_version=T06_DECISION_METHOD_VERSION,
            payload_json=canonical_json(payload), decision_type=decision_type,
            decision_action=action, previous_decision_id=previous_decision_id,
            revokes_decision_id=revokes_decision_id,
        ))

    def _initial_withheld_publication(self, update_id: str, rationale: str, decided_at: str) -> None:
        actor_type = self._require_actor_type({"human", "system"})
        self._record_decision(
            table="update_decision", decision_id="PUB-" + update_id, subject_id=update_id,
            action="assert", previous_decision_id=None, revokes_decision_id=None,
            decided_at=decided_at, rationale=rationale,
            payload={"publication_status": "withheld", "interpretation_status": None},
        )
        self.db.execute(
            """INSERT INTO update_decision
            (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id,
             publication_status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at,ledger_seq)
            VALUES (?,?, 'assert',NULL,NULL,'withheld',?,?,?,?,?)""",
            ("PUB-" + update_id, update_id, actor_type, self.actor_id, rationale, decided_at, self.db.ledger_seq),
        )

    def _require_actor_type(self, allowed: set[str], *, actor_id: str | None = None) -> str:
        identity = actor_id or self.actor_id
        row = self.db.execute("SELECT actor_type FROM actor WHERE actor_id=?", (identity,)).fetchone()
        if row is None or row["actor_type"] not in allowed:
            raise PermissionError("T06 action requires an actor registered with the required ACTOR type")
        return str(row["actor_type"])

    def _begin(self) -> None:
        if self.db.owns_batch:
            return
        raise RuntimeError("T06 writes must run inside a coordinator-owned batch")

    def _finish(self, error: BaseException | None = None) -> None:
        if self.db.owns_batch:
            return
        raise RuntimeError("T06 writes must run inside a coordinator-owned batch")

    def _exists(self, table: str, key: str, value: str) -> bool:
        return self.db.execute(
            f"SELECT 1 FROM {table} WHERE {key} = ?", (value,)
        ).fetchone() is not None

    @staticmethod
    def _normalized_fact_delta_hash(fact_delta: dict[str, Any]) -> str:
        if not isinstance(fact_delta, dict):
            raise TypeError("fact_delta must be a JSON object")
        canonical = json.dumps(
            fact_delta, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        payload = (FACT_DELTA_NORMALIZATION_VERSION + "\n" + canonical).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    @staticmethod
    def _time_interval(value: str, precision: str, source_timezone: str | None) -> tuple[datetime, datetime]:
        if precision not in {"instant","hour","day"}:
            raise ValueError("Unsupported effective-time precision")
        if precision in {"hour","day"} and not source_timezone:
            raise ValueError("hour/day precision requires an IANA source timezone")
        zone=ZoneInfo(source_timezone) if source_timezone else None
        def resolve_local(naive: datetime) -> datetime:
            if zone is None:
                raise ValueError("local precision requires an IANA source timezone")
            candidates = [naive.replace(tzinfo=zone, fold=fold) for fold in (0, 1)]
            valid = [candidate for candidate in candidates
                     if candidate.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) == naive]
            if not valid:
                raise ValueError("effective time falls in a nonexistent local-time interval")
            offsets = {candidate.utcoffset() for candidate in valid}
            if len(offsets) > 1:
                raise ValueError("effective time is ambiguous in the source timezone")
            return valid[0]
        if precision=="day":
            # Nửa đêm có thể không tồn tại hoặc xuất hiện hai lần (DST). fold=0 cho đúng điểm bắt đầu ngày trong cả hai
            # trường hợp: lần 00:00 đầu tiên, hoặc chính thời điểm nhảy giờ.
            local_date=date.fromisoformat(value)
            start=datetime.combine(local_date,time.min,tzinfo=zone)
            end=datetime.combine(local_date+timedelta(days=1),time.min,tzinfo=zone)
        elif precision=="hour":
            date_part, hour_part=value.split("T",1)
            if len(hour_part) != 2 or not hour_part.isdigit():
                raise ValueError("hour precision must use YYYY-MM-DDTHH")
            local_date=date.fromisoformat(date_part)
            start=resolve_local(datetime(
                local_date.year,local_date.month,local_date.day,int(hour_part),tzinfo=timezone.utc
            ).replace(tzinfo=None))
            end=start.astimezone(timezone.utc)+timedelta(hours=1)
            end=end.astimezone(zone)
        else:
            start=datetime.fromisoformat(value.replace("Z","+00:00"))
            if start.tzinfo is None or start.utcoffset() is None:
                raise ValueError("instant precision requires a timezone-aware timestamp")
            end=start
        return start.astimezone(timezone.utc),end.astimezone(timezone.utc)

    @staticmethod
    def _canonical_effective_time(value: str | None, precision: str | None) -> str | None:
        """Precision 'instant': cùng một thời điểm luôn lưu cùng một chuỗi UTC dạng 'Z'.

        ...03:00:00Z, ...03:00:00+00:00 và ...10:00:00+07:00 là một instant; so sánh chuỗi (truy vấn exact-match
        ở đây và trigger t06_one_valid_identity) trước đây coi là ba update khác nhau. Giá trị không parse được
        giữ nguyên để kiểm tra hợp lệ hiện có báo lỗi như cũ. Precision day/hour lưu dạng YYYY-MM-DD / YYYY-MM-DDTHH
        ("20261216" và "2026-12-16" là một ngày)."""
        if not isinstance(value, str):
            return value
        if precision in {"day", "hour"}:
            date_part, separator, hour_part = value.partition("T") if precision == "hour" else (value, "", "")
            try:
                day = date.fromisoformat(date_part).isoformat()
            except ValueError:
                return value
            if precision == "day":
                return day
            if not separator or len(hour_part) != 2 or not hour_part.isascii() or not hour_part.isdigit():
                return value
            return f"{day}T{hour_part}"
        if precision != "instant":
            return value
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return value
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @_coordinated_batch
    def record_candidate(
        self, *, update_id: str, review_id: str, event_id: str, update_type: str,
        effective_time: str, time_precision: str, source_timezone: str | None,
        fact_delta: dict[str, Any], normalized_fact_delta_hash: str,
        evidence_article_ids: list[str], reported_time: str, created_at: str,
        transition_classification: str, transition_family_key: str | None = None,
        transition_state_key: str | None = None, transition_instance_id: str | None = None,
        target_update_id: str | None = None, confidence_band: str = "medium",
    ) -> dict[str, Any]:
        if update_type == "reaction":
            raise ValueError("Use create_reaction so reaction relationship review is explicit")
        # Never trust a caller-supplied digest: derive the identity hash from the stored fact delta.
        normalized_fact_delta_hash = self._normalized_fact_delta_hash(fact_delta)
        reported_time = utc_timestamp(reported_time, "reported_time")
        created_at = utc_timestamp(created_at, "created_at")
        if not evidence_article_ids or len(evidence_article_ids) != len(set(evidence_article_ids)):
            raise ValueError("Candidate requires a non-empty unique evidence list")
        if update_type not in {"substantive_update","correction","retraction"}:
            raise ValueError("Unsupported update_type")
        candidate_interval=self._time_interval(effective_time,time_precision,source_timezone)
        effective_time = self._canonical_effective_time(effective_time, time_precision) or effective_time
        if transition_classification=="transition":
            if not transition_family_key or not transition_state_key:
                return self._route_candidate_to_review(
                    review_id=review_id,event_id=event_id,update_type=update_type,
                    effective_time=effective_time,time_precision=time_precision,source_timezone=source_timezone,
                    fact_delta=fact_delta,normalized_fact_delta_hash=normalized_fact_delta_hash,
                    evidence_article_ids=evidence_article_ids,created_at=created_at,
                    transition_classification="unresolved",time_issue="transition_mapping_unresolved",
                    review_reason="Transition subject or fact path cannot be mapped unambiguously",
                    target_update_id=target_update_id,
                    transition_instance_id=transition_instance_id,
                )
            if not self.transition_registry.validate_keys(
                event_id=event_id, family_key=transition_family_key, state_key=transition_state_key
            ):
                return self._route_candidate_to_review(
                    review_id=review_id,event_id=event_id,update_type=update_type,
                    effective_time=effective_time,time_precision=time_precision,source_timezone=source_timezone,
                    fact_delta=fact_delta,normalized_fact_delta_hash=normalized_fact_delta_hash,
                    evidence_article_ids=evidence_article_ids,created_at=created_at,
                    transition_classification="unresolved",time_issue="transition_mapping_unresolved",
                    review_reason="Transition keys are not backed by a human-registered canonical fact path",
                    target_update_id=target_update_id,transition_instance_id=transition_instance_id,
                )
        elif transition_classification=="non_transition":
            if transition_family_key is not None or transition_state_key is not None:
                raise ValueError("non_transition requires both transition keys to be NULL")
        else:
            raise ValueError("Candidate must be transition or explicit non_transition")

        self._begin()
        try:
            if not self._exists("event_identity","event_id",event_id):
                raise ValueError("Unknown event")
            if transition_instance_id is not None:
                approved_instance = self.db.execute(
                    """SELECT u.update_id,u.event_id,u.update_type,u.effective_time,i.time_precision,i.source_timezone,
                              i.normalized_fact_delta_hash,i.target_update_id,i.transition_classification,
                              i.transition_family_key,i.transition_state_key
                       FROM event_update u JOIN event_update_t06_identity i USING(update_id)
                       WHERE i.transition_instance_id=?""",
                    (transition_instance_id,),
                ).fetchall()
                if len(approved_instance) != 1:
                    raise ValueError("transition_instance_id must reference one existing human-approved occurrence")
                occurrence = approved_instance[0]
                expected_identity = (
                    event_id, update_type, effective_time, time_precision, source_timezone,
                    normalized_fact_delta_hash, target_update_id, transition_classification,
                    transition_family_key, transition_state_key,
                )
                stored_identity = (
                    occurrence["event_id"], occurrence["update_type"], occurrence["effective_time"],
                    occurrence["time_precision"], occurrence["source_timezone"], occurrence["normalized_fact_delta_hash"],
                    occurrence["target_update_id"], occurrence["transition_classification"],
                    occurrence["transition_family_key"], occurrence["transition_state_key"],
                )
                if stored_identity != expected_identity:
                    raise ValueError("transition_instance_id may only identify the exact approved recurrence key")
            for article_id in evidence_article_ids:
                if not self.db.execute(
                    "SELECT 1 FROM event_article WHERE event_id=? AND article_id=?",
                    (event_id,article_id),
                ).fetchone():
                    raise ValueError("Candidate evidence article is not linked to event")

            family_rows=[]
            if transition_classification=="transition":
                family_rows=self.db.execute(
                    """SELECT u.*, i.time_precision, i.source_timezone, i.transition_state_key,
                              i.transition_instance_id
                       FROM event_update u JOIN event_update_t06_identity i USING(update_id)
                       WHERE u.event_id=? AND i.transition_family_key=?
                         AND NOT EXISTS (SELECT 1 FROM update_record_status_decision v
                                         WHERE v.update_id=u.update_id)""",
                    (event_id,transition_family_key),
                ).fetchall()
            normalized_rows=[]
            for row in family_rows:
                if transition_instance_id is not None and row["transition_instance_id"] != transition_instance_id:
                    continue
                previous_interval=self._time_interval(
                    row["effective_time"],row["time_precision"],row["source_timezone"]
                )
                normalized_rows.append((row,previous_interval))
            # A contradictory state that overlaps or is nearly simultaneous is ambiguous.
            for row, previous_interval in normalized_rows:
                if row["transition_state_key"] == transition_state_key:
                    continue
                overlap=max(candidate_interval[0],previous_interval[0]) < min(candidate_interval[1],previous_interval[1])
                gap=max(
                    0.0,
                    (candidate_interval[0]-previous_interval[1]).total_seconds(),
                    (previous_interval[0]-candidate_interval[1]).total_seconds(),
                )
                near_instant = not (
                    time_precision == "day" and row["time_precision"] == "day"
                ) and gap <= 900
                if overlap or near_instant:
                    return self._route_candidate_to_review(
                        review_id=review_id,event_id=event_id,update_type=update_type,
                        effective_time=effective_time,time_precision=time_precision,source_timezone=source_timezone,
                        fact_delta=fact_delta,normalized_fact_delta_hash=normalized_fact_delta_hash,
                        evidence_article_ids=evidence_article_ids,created_at=created_at,
                        transition_classification="transition",transition_family_key=transition_family_key,
                        transition_state_key=transition_state_key,
                        time_issue="insufficient_time_to_distinguish_transitions" if overlap else "near_or_overlapping_candidate",
                        review_reason="A contradictory state in the same transition family overlaps or is within 15 minutes; human must decide same occurrence versus recurrence",
                        target_update_id=target_update_id,
                        transition_instance_id=transition_instance_id,
                    )
            # Close ? open ? close (or another repeated state after an intervening state)
            # is a recurrence ambiguity even when day-level intervals are separate, in BOTH temporal orders.
            prior_same_state = [
                interval[0] for row, interval in normalized_rows
                if row["transition_state_key"] == transition_state_key
                and interval[0] <= candidate_interval[0]
            ]
            later_same_state = [
                interval[0] for row, interval in normalized_rows
                if row["transition_state_key"] == transition_state_key
                and interval[0] >= candidate_interval[0]
            ]
            intervening = False
            if prior_same_state:
                earliest_matching = min(prior_same_state)
                intervening = any(
                    row["transition_state_key"] != transition_state_key
                    and earliest_matching <= interval[0] <= candidate_interval[0]
                    for row, interval in normalized_rows
                )
            if not intervening and later_same_state:
                latest_matching = max(later_same_state)
                intervening = any(
                    row["transition_state_key"] != transition_state_key
                    and candidate_interval[0] <= interval[0] <= latest_matching
                    for row, interval in normalized_rows
                )
            if intervening:
                return self._route_candidate_to_review(
                        review_id=review_id,event_id=event_id,update_type=update_type,
                        effective_time=effective_time,time_precision=time_precision,source_timezone=source_timezone,
                        fact_delta=fact_delta,normalized_fact_delta_hash=normalized_fact_delta_hash,
                        evidence_article_ids=evidence_article_ids,created_at=created_at,
                        transition_classification="transition",transition_family_key=transition_family_key,
                        transition_state_key=transition_state_key,
                        time_issue="insufficient_time_to_distinguish_transitions",
                        review_reason="The same state recurs after an intervening contradictory state; human must merge the prior occurrence or approve a distinct recurrence",
                        target_update_id=target_update_id,
                        transition_instance_id=transition_instance_id,
                    )

            exact_rows=self.db.execute(
                """SELECT u.update_id FROM event_update u
                   JOIN event_update_t06_identity i USING(update_id)
                   WHERE u.event_id=? AND u.update_type=? AND u.effective_time=?
                     AND i.time_precision=? AND i.source_timezone IS ? AND i.normalized_fact_delta_hash=?
                     AND COALESCE(i.target_update_id,'')=COALESCE(?,'')
                     AND COALESCE(i.transition_instance_id,'')=COALESCE(?,'')
                     AND i.transition_classification=?
                     AND COALESCE(i.transition_family_key,'')=COALESCE(?,'')
                     AND COALESCE(i.transition_state_key,'')=COALESCE(?,'')""",
                (event_id,update_type,effective_time,time_precision,source_timezone,normalized_fact_delta_hash,
                 target_update_id,transition_instance_id,transition_classification,
                 transition_family_key,transition_state_key),
            ).fetchall()
        except BaseException as error:
            self._finish(error)
            raise
        exact = None
        if exact_rows:
            exact_ids = {row["update_id"] for row in exact_rows}
            replaced_ids = {
                row["replaces_voided_update_id"] for row in self.db.execute(
                    "SELECT replaces_voided_update_id FROM event_update_t06_identity"
                    " WHERE replaces_voided_update_id IN (" + ",".join("?" * len(exact_ids)) + ")",
                    tuple(sorted(exact_ids)),
                ).fetchall()
            }
            tails = [row for row in exact_rows if row["update_id"] not in replaced_ids]
            if len(tails) != 1:
                return self._route_candidate_to_review(
                    review_id=review_id,event_id=event_id,update_type=update_type,
                    effective_time=effective_time,time_precision=time_precision,
                    source_timezone=source_timezone,fact_delta=fact_delta,
                    normalized_fact_delta_hash=normalized_fact_delta_hash,
                    evidence_article_ids=evidence_article_ids,created_at=created_at,
                    transition_classification=transition_classification,
                    transition_family_key=transition_family_key,transition_state_key=transition_state_key,
                    time_issue="other",review_reason="Multiple replacement-chain tails require human selection",
                    target_update_id=target_update_id,
                        transition_instance_id=transition_instance_id,
                )
            exact = tails[0]
            if self._exists("update_record_status_decision", "update_id", exact["update_id"]):
                return self._route_candidate_to_review(
                    review_id=review_id,event_id=event_id,update_type=update_type,
                    effective_time=effective_time,time_precision=time_precision,
                    source_timezone=source_timezone,fact_delta=fact_delta,
                    normalized_fact_delta_hash=normalized_fact_delta_hash,
                    evidence_article_ids=evidence_article_ids,created_at=created_at,
                    transition_classification=transition_classification,
                    transition_family_key=transition_family_key,
                    transition_state_key=transition_state_key,
                    time_issue="other",
                    review_reason="Exact logical match is voided; human must decide whether this is a distinct replacement update",
                    target_update_id=target_update_id,
                    replaces_voided_update_id=exact["update_id"],
                    transition_instance_id=transition_instance_id,
                )
            try:
                for article_id in evidence_article_ids:
                    exists=self.db.execute(
                        "SELECT 1 FROM update_evidence WHERE update_id=? AND article_id=?",
                        (exact["update_id"],article_id),
                    ).fetchone()
                    if exists is None:
                        self.db.execute(
                            "INSERT INTO update_evidence(update_id,article_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                            (exact["update_id"],article_id,created_at, self.db.ledger_seq),
                        )
                self._finish()
            except BaseException as error:
                self._finish(error)
                raise
            return {"action":"merged_evidence","update_id":exact["update_id"]}

        try:
            if update_type in {"correction","retraction"}:
                if target_update_id is None:
                    raise ValueError("Correction/retraction requires target_update_id")
                target=self.db.execute(
                    "SELECT event_id FROM event_update WHERE update_id=?",(target_update_id,)
                ).fetchone()
                if target is None or target["event_id"] != event_id:
                    raise ValueError("Correction/retraction target must exist in the same event")
                if self._exists("update_record_status_decision", "update_id", target_update_id):
                    raise ValueError("Correction/retraction target is voided")
                active_revision = self.db.execute(
                    """SELECT u.update_id FROM event_update_t06_identity i
                       JOIN event_update u USING(update_id)
                       WHERE i.target_update_id=?
                         AND u.update_type IN ('correction','retraction')
                         AND NOT EXISTS (
                             SELECT 1 FROM update_record_status_decision v WHERE v.update_id=u.update_id
                         )""",
                    (target_update_id,),
                ).fetchone()
                if active_revision is not None:
                    raise ValueError("Target already has an active correction/retraction")
                voided_revisions = self.db.execute(
                    """SELECT i.update_id FROM event_update_t06_identity i
                       JOIN event_update u USING(update_id)
                       WHERE i.target_update_id=? AND u.update_type IN ('correction','retraction')
                         AND EXISTS (SELECT 1 FROM update_record_status_decision v
                                     WHERE v.update_id=u.update_id)""",
                    (target_update_id,),
                ).fetchall()
                if voided_revisions:
                    voided_ids = {row["update_id"] for row in voided_revisions}
                    predecessor_ids = {
                        row["replaces_voided_update_id"] for row in self.db.execute(
                            "SELECT replaces_voided_update_id FROM event_update_t06_identity"
                            " WHERE replaces_voided_update_id IN (" + ",".join("?" * len(voided_ids)) + ")",
                            tuple(sorted(voided_ids)),
                        ).fetchall()
                    }
                    tails = [row["update_id"] for row in voided_revisions if row["update_id"] not in predecessor_ids]
                    if len(tails) != 1:
                        return self._route_candidate_to_review(
                            review_id=review_id,event_id=event_id,update_type=update_type,
                            effective_time=effective_time,time_precision=time_precision,
                            source_timezone=source_timezone,fact_delta=fact_delta,
                            normalized_fact_delta_hash=normalized_fact_delta_hash,
                            evidence_article_ids=evidence_article_ids,created_at=created_at,
                            transition_classification=transition_classification,
                            transition_family_key=transition_family_key,transition_state_key=transition_state_key,
                            time_issue="other",review_reason="Multiple voided correction chains require human selection",
                            target_update_id=target_update_id,
                            transition_instance_id=transition_instance_id,
                        )
                    return self._route_candidate_to_review(
                        review_id=review_id,event_id=event_id,update_type=update_type,
                        effective_time=effective_time,time_precision=time_precision,
                        source_timezone=source_timezone,fact_delta=fact_delta,
                        normalized_fact_delta_hash=normalized_fact_delta_hash,
                        evidence_article_ids=evidence_article_ids,created_at=created_at,
                        transition_classification=transition_classification,
                        transition_family_key=transition_family_key,transition_state_key=transition_state_key,
                        time_issue="other",
                        review_reason="A prior correction/retraction for this target was voided; human review is required before creating a changed replacement",
                        target_update_id=target_update_id,
                        replaces_voided_update_id=tails[0],
                        transition_instance_id=transition_instance_id,
                    )
            self.db.execute(
                """INSERT INTO event_update
                (update_id,event_id,update_type,effective_time,reported_time,fact_delta_json,
                 evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id,ledger_seq)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (update_id,event_id,update_type,effective_time,reported_time,
                 json.dumps(fact_delta,ensure_ascii=False,sort_keys=True),
                 json.dumps(evidence_article_ids),confidence_band,"unverified",target_update_id, self.db.ledger_seq),
            )
            self.db.execute(
                """INSERT INTO event_update_t06_identity
                (update_id,time_precision,source_timezone,normalized_fact_delta_hash,
                 transition_family_key,transition_state_key,transition_instance_id,
                 transition_classification,target_update_id,ledger_seq)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (update_id,time_precision,source_timezone,normalized_fact_delta_hash,
                 transition_family_key,transition_state_key,transition_instance_id,
                 transition_classification,target_update_id, self.db.ledger_seq),
            )
            self._initial_withheld_publication(update_id, "Initial publication withheld", created_at)
            for article_id in evidence_article_ids:
                self.db.execute(
                    "INSERT INTO update_evidence(update_id,article_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                    (update_id,article_id,created_at, self.db.ledger_seq),
                )
            self._finish()
            return {"action":"created","update_id":update_id}
        except BaseException as error:
            self._finish(error)
            raise

    def _route_candidate_to_review(self, *, review_id: str, event_id: str,
        update_type: str, effective_time: str | None, time_precision: str | None,
        source_timezone: str | None, fact_delta: dict[str,Any],
        normalized_fact_delta_hash: str, evidence_article_ids: list[str],
        created_at: str, transition_classification: str,
        time_issue: str, review_reason: str,
        transition_family_key: str | None = None, transition_state_key: str | None = None,
        target_update_id: str | None = None,
        replaces_voided_update_id: str | None = None,
        transition_instance_id: str | None = None) -> dict[str,Any]:
        transaction_already_open = self.db.in_transaction
        actual_review_id = self.submit_review(
                review_id=review_id,event_id=event_id,proposed_update_type=update_type,
                fact_delta=fact_delta,normalized_fact_delta_hash=normalized_fact_delta_hash,
                evidence_article_ids=evidence_article_ids,review_reason=review_reason,
                time_issue=time_issue,transition_classification=transition_classification,
                transition_family_key=transition_family_key,transition_state_key=transition_state_key,
                effective_time=effective_time,time_precision=time_precision,source_timezone=source_timezone,
                related_update_id=target_update_id,replaces_voided_update_id=replaces_voided_update_id,
                transition_instance_id=transition_instance_id,
                _internal_transaction=transaction_already_open, created_at=created_at,
            )
        if transaction_already_open:
            self._finish()
        return {"action":"manual_review","review_id":actual_review_id,"reason":time_issue}

    @_coordinated_batch
    def submit_review(
        self, *, review_id: str, event_id: str, proposed_update_type: str,
        fact_delta: dict[str, Any], normalized_fact_delta_hash: str,
        evidence_article_ids: list[str], review_reason: str, time_issue: str,
        transition_classification: str = "unresolved",
        transition_family_key: str | None = None,
        transition_state_key: str | None = None,
        effective_time: str | None = None, time_precision: str | None = None,
        source_timezone: str | None = None, related_update_id: str | None = None,
        replaces_voided_update_id: str | None = None,
        transition_instance_id: str | None = None,
        _internal_transaction: bool = False, created_at: str,
    ) -> str:
        created_at = utc_timestamp(created_at, "created_at")
        if not review_reason.strip():
            raise ValueError("review_reason is mandatory")
        effective_time = self._canonical_effective_time(effective_time, time_precision)
        # Candidate/review identity is always tied to canonical fact content, not caller metadata.
        normalized_fact_delta_hash = self._normalized_fact_delta_hash(fact_delta)
        if not evidence_article_ids or len(evidence_article_ids) != len(set(evidence_article_ids)):
            raise ValueError("Review requires a non-empty unique evidence list")
        if transition_classification == "transition":
            if not transition_family_key or not transition_state_key:
                raise ValueError("Mapped transition requires family and state keys")
            if not self.transition_registry.validate_keys(
                event_id=event_id, family_key=transition_family_key, state_key=transition_state_key
            ):
                raise ValueError("Transition review keys must come from a human-registered canonical fact path")
        elif transition_family_key is not None or transition_state_key is not None:
            raise ValueError("Non-transition/unresolved review cannot carry transition keys")
        if time_issue == "transition_mapping_unresolved" and transition_classification != "unresolved":
            raise ValueError("Unmapped transition must remain unresolved until human review")
        if transition_classification == "non_transition" and transition_instance_id is not None:
            raise ValueError("non_transition review cannot carry transition_instance_id")
        if self.db.in_transaction and not _internal_transaction and not self.db.owns_batch:
            raise RuntimeError("submit_review cannot join an externally opened transaction")
        if _internal_transaction and not self.db.in_transaction:
            raise RuntimeError("internal submit_review requires the caller's active transaction")
        owns_transaction = not self.db.in_transaction
        if owns_transaction:
            self._begin()
        try:
            if not self._exists("event_identity", "event_id", event_id):
                raise ValueError("Unknown event")
            for article_id in evidence_article_ids:
                if not self.db.execute(
                    "SELECT 1 FROM event_article WHERE event_id=? AND article_id=?",
                    (event_id,article_id),
                ).fetchone():
                    raise ValueError("Review evidence article is not linked to event")
            fingerprint = (
                event_id, proposed_update_type, effective_time, time_precision, source_timezone,
                normalized_fact_delta_hash, related_update_id, transition_family_key,
                transition_state_key, transition_classification, transition_instance_id,
                time_issue, review_reason, replaces_voided_update_id,
            )
            open_reviews = self.db.execute(
                """SELECT r.review_id FROM event_update_review r
                   WHERE r.event_id=? AND r.proposed_update_type=? AND r.effective_time IS ?
                     AND r.time_precision IS ? AND r.source_timezone IS ?
                     AND r.normalized_fact_delta_hash=? AND r.related_update_id IS ?
                     AND r.transition_family_key IS ? AND r.transition_state_key IS ?
                     AND r.transition_classification=? AND r.transition_instance_id IS ?
                     AND r.time_issue=? AND r.review_reason=?
                     AND r.replaces_voided_update_id IS ?
                     AND NOT EXISTS (SELECT 1 FROM event_update_review_decision d
                       WHERE d.review_id=r.review_id AND d.decision_action IN ('assert','supersede')
                         AND d.outcome IN ('approved_new','merged_into_existing','rejected'))""",
                fingerprint,
            ).fetchall()
            if len(open_reviews) > 1:
                raise RuntimeError("Multiple open reviews share the same candidate fingerprint")
            if open_reviews:
                actual_review_id = open_reviews[0]["review_id"]
                for article_id in evidence_article_ids:
                    self.db.execute(
                        "INSERT OR IGNORE INTO event_update_review_evidence(review_id,article_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                        (actual_review_id,article_id,created_at,self.db.ledger_seq),
                    )
                if owns_transaction:
                    self._finish()
                return actual_review_id
            if related_update_id is not None:
                target=self.db.execute(
                    "SELECT event_id FROM event_update WHERE update_id=?",(related_update_id,)
                ).fetchone()
                if target is None or target["event_id"] != event_id:
                    raise ValueError("related_update_id must exist in the same event")
            self.db.execute(
                """INSERT INTO event_update_review
                (review_id,event_id,proposed_update_type,effective_time,time_precision,source_timezone,
                 fact_delta_json,normalized_fact_delta_hash,transition_family_key,transition_state_key,
                 transition_instance_id,transition_classification,review_reason,time_issue,related_update_id,
                 replaces_voided_update_id,evidence_article_ids_json,created_at,ledger_seq)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (review_id,event_id,proposed_update_type,effective_time,time_precision,source_timezone,
                 json.dumps(fact_delta,ensure_ascii=False,sort_keys=True),normalized_fact_delta_hash,
                 transition_family_key,transition_state_key,transition_instance_id,transition_classification,
                 review_reason,time_issue,related_update_id,replaces_voided_update_id,
                 json.dumps(evidence_article_ids),created_at, self.db.ledger_seq),
            )
            for article_id in evidence_article_ids:
                self.db.execute(
                    "INSERT INTO event_update_review_evidence(review_id,article_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                    (review_id,article_id,created_at, self.db.ledger_seq),
                )
            if owns_transaction:
                self._finish()
            return review_id
        except BaseException as error:
            if owns_transaction:
                self._finish(error)
            raise

    @_coordinated_batch
    def decide_review(
        self, *, decision_id: str, review_id: str, outcome: str, rationale: str,
        evidence_article_ids: list[str], decided_at: str,
        update_id: str | None = None, existing_update_id: str | None = None,
        resolved_effective_time: str | None = None, resolved_time_precision: str | None = None,
        resolved_source_timezone: str | None = None,
        resolved_transition_classification: str | None = None,
        resolved_transition_family_key: str | None = None,
        resolved_transition_state_key: str | None = None,
        transition_instance_id: str | None = None, actor_type: str = "human",
    ) -> None:
        actual_actor_type = self._require_actor_type({"human"})
        if actor_type != actual_actor_type:
            raise ValueError("Registered human ACTOR required; caller actor_type does not match registry")
        if not rationale.strip():
            raise ValueError("Review decision rationale is mandatory")
        if outcome not in {"approved_new","merged_into_existing","rejected","needs_more_evidence"}:
            raise ValueError("Invalid review outcome")
        resolved_effective_time = self._canonical_effective_time(resolved_effective_time, resolved_time_precision)
        self._begin()
        try:
            review=self.db.execute("SELECT * FROM event_update_review WHERE review_id=?",(review_id,)).fetchone()
            if review is None:
                raise ValueError("Unknown review")
            if not evidence_article_ids or len(evidence_article_ids) != len(set(evidence_article_ids)):
                raise ValueError("Review decision requires a non-empty unique evidence list")
            canonical_evidence = {
                row["article_id"] for row in self.db.execute(
                    "SELECT article_id FROM event_update_review_evidence WHERE review_id=?",
                    (review_id,),
                ).fetchall()
            }
            if not canonical_evidence:
                raise ValueError("Review has no canonical accumulated evidence")
            if not set(evidence_article_ids) <= canonical_evidence:
                raise ValueError("Review decision evidence must already be accumulated on the review")
            if outcome in {"approved_new", "merged_into_existing"}:
                if set(evidence_article_ids) != canonical_evidence:
                    raise ValueError("Decision must include all accumulated review evidence")
                # The review-evidence table is canonical; legacy JSON and update_evidence
                # are synchronized from this complete set during approval/merge.
                evidence_article_ids = sorted(canonical_evidence)
            for article_id in evidence_article_ids:
                if not self.db.execute(
                    "SELECT 1 FROM event_article WHERE event_id=? AND article_id=?",
                    (review["event_id"],article_id),
                ).fetchone():
                    raise ValueError("Review decision evidence is not linked to event")
            decisions=self.db.execute(
                "SELECT * FROM event_update_review_decision WHERE review_id=?",(review_id,)
            ).fetchall()
            head=next((row for row in decisions if not any(
                child["previous_decision_id"]==row["decision_id"] for child in decisions
            )),None)
            if head is not None:
                if head["outcome"] != "needs_more_evidence":
                    raise ValueError("Terminal review outcome cannot be superseded or revoked")
                if canonical_evidence <= set(json.loads(head["evidence_article_ids_json"])):
                    raise ValueError("needs_more_evidence requires newly appended evidence")
            if review["transition_instance_id"] is not None:
                if transition_instance_id is not None and transition_instance_id != review["transition_instance_id"]:
                    raise ValueError("Review resolution must preserve the candidate transition_instance_id")
                transition_instance_id = review["transition_instance_id"]
            if outcome == "approved_new":
                if not update_id or not resolved_effective_time or resolved_time_precision not in {"instant","hour","day"}:
                    raise ValueError("approved_new requires update_id and resolved effective time/precision")
                self._time_interval(resolved_effective_time,resolved_time_precision,resolved_source_timezone)
                if review["transition_classification"] == "transition" and resolved_transition_classification != "transition":
                    raise ValueError("Mapped transition review must resolve as a transition")
                if review["transition_classification"] == "non_transition" and resolved_transition_classification != "non_transition":
                    raise ValueError("Explicit non_transition review must remain non_transition")
                replacement_id = review["replaces_voided_update_id"]
                inherited_voided_instance = False
                if replacement_id is not None:
                    old = self.db.execute(
                        """SELECT u.event_id,u.update_type,i.target_update_id,i.transition_family_key,
                                  i.transition_state_key,i.transition_instance_id,i.replaces_voided_update_id
                           FROM event_update u JOIN event_update_t06_identity i USING(update_id)
                           WHERE u.update_id=?""", (replacement_id,),
                    ).fetchone()
                    if old is None or old["event_id"] != review["event_id"] or old["update_type"] != review["proposed_update_type"]:
                        raise ValueError("Replacement must keep event and update type")
                    if not self._exists("update_record_status_decision", "update_id", replacement_id):
                        raise ValueError("Replacement target must already be voided")
                    if old["target_update_id"] != (review["related_update_id"] if review["proposed_update_type"] in {"correction","retraction"} else None):
                        raise ValueError("Replacement must preserve the original target")
                    successor = self.db.execute(
                        "SELECT update_id FROM event_update_t06_identity WHERE replaces_voided_update_id=?",
                        (replacement_id,),
                    ).fetchone()
                    if successor is not None:
                        raise ValueError("Replacement tail changed; review again")
                    if (resolved_transition_classification == "transition"
                            and old["transition_family_key"] == resolved_transition_family_key
                            and old["transition_state_key"] == resolved_transition_state_key):
                        transition_instance_id = old["transition_instance_id"]
                        inherited_voided_instance = True
                if resolved_transition_classification == "transition":
                    if not resolved_transition_family_key or not resolved_transition_state_key:
                        raise ValueError("Resolved transition requires family and state keys")
                    if not self.transition_registry.validate_keys(
                        event_id=review["event_id"], family_key=resolved_transition_family_key,
                        state_key=resolved_transition_state_key,
                    ):
                        raise ValueError("Resolved transition keys must come from the human-registered canonical fact-path registry")
                    same_state = self.db.execute(
                        """SELECT i.update_id FROM event_update_t06_identity i
                           JOIN event_update u USING(update_id)
                           WHERE u.event_id=? AND i.transition_family_key=? AND i.transition_state_key=?
                             AND NOT EXISTS (SELECT 1 FROM update_record_status_decision v
                                             WHERE v.update_id=u.update_id)""",
                        (review["event_id"],resolved_transition_family_key,resolved_transition_state_key),
                    ).fetchall()
                    if same_state:
                        if not transition_instance_id and not inherited_voided_instance:
                            raise ValueError("Distinct recurrence requires a unique transition_instance_id")
                        if transition_instance_id and self.db.execute(
                            """SELECT 1 FROM event_update_t06_identity i
                               JOIN event_update u USING(update_id)
                               WHERE i.transition_instance_id=?
                                 AND NOT EXISTS (SELECT 1 FROM update_record_status_decision v
                                                 WHERE v.update_id=u.update_id)""",
                            (transition_instance_id,),
                        ).fetchone():
                            raise ValueError("transition_instance_id must be unique among active occurrences")
                elif resolved_transition_classification == "non_transition":
                    if resolved_transition_family_key is not None or resolved_transition_state_key is not None:
                        raise ValueError("non_transition must not carry transition keys")
                else:
                    raise ValueError("Human must resolve transition or explicitly classify non_transition")
                if review["time_issue"] == "transition_mapping_unresolved" and not rationale.strip():
                    raise ValueError("Human rationale required to resolve unmappable transition")
                # F1: serialize exact-identity check with the approval transaction.
                duplicate = self.db.execute(
                    """SELECT u.update_id FROM event_update u JOIN event_update_t06_identity i USING(update_id)
                       WHERE u.event_id=? AND u.update_type=? AND u.effective_time=?
                         AND i.time_precision=? AND i.source_timezone IS ? AND i.normalized_fact_delta_hash=?
                         AND i.target_update_id IS ? AND i.transition_classification=?
                         AND i.transition_family_key IS ? AND i.transition_state_key IS ?
                         AND i.transition_instance_id IS ?
                         AND NOT EXISTS (SELECT 1 FROM update_record_status_decision v WHERE v.update_id=u.update_id)""",
                    (review["event_id"],review["proposed_update_type"],resolved_effective_time,
                     resolved_time_precision,resolved_source_timezone,review["normalized_fact_delta_hash"],
                     review["related_update_id"] if review["proposed_update_type"] in {"correction","retraction"} else None,
                     resolved_transition_classification,resolved_transition_family_key,resolved_transition_state_key,
                     transition_instance_id),
                ).fetchone()
                if duplicate is not None:
                    raise ValueError("Exact active identity already exists; merge into the existing update")
                if review["proposed_update_type"] in {"correction","retraction"}:
                    if review["related_update_id"] is None:
                        raise ValueError("Correction/retraction target is required")
                    target=self.db.execute(
                        "SELECT event_id FROM event_update WHERE update_id=?",
                        (review["related_update_id"],),
                    ).fetchone()
                    if target is None or target["event_id"] != review["event_id"]:
                        raise ValueError("Correction/retraction target must exist in the same event")
                    if self._exists("update_record_status_decision", "update_id", review["related_update_id"]):
                        raise ValueError("Correction/retraction target is voided")
                    active_revision = self.db.execute(
                        """SELECT u.update_id FROM event_update_t06_identity i
                           JOIN event_update u USING(update_id)
                           WHERE i.target_update_id=?
                             AND u.update_type IN ('correction','retraction')
                             AND NOT EXISTS (
                                 SELECT 1 FROM update_record_status_decision v WHERE v.update_id=u.update_id
                             )""",
                        (review["related_update_id"],),
                    ).fetchone()
                    if active_revision is not None:
                        raise ValueError("Target already has an active correction/retraction")
                if review["proposed_update_type"] == "reaction" and review["related_update_id"] is not None:
                    parent = self.db.execute(
                        "SELECT event_id FROM event_update WHERE update_id=?",
                        (review["related_update_id"],),
                    ).fetchone()
                    if parent is None or parent["event_id"] != review["event_id"]:
                        raise ValueError("Reaction parent must exist in the same event")
                    if self._exists("update_record_status_decision", "update_id", review["related_update_id"]):
                        raise ValueError("Reaction cannot relate to a voided update")
                self.db.execute(
                    """INSERT INTO event_update
                    (update_id,event_id,update_type,effective_time,reported_time,fact_delta_json,
                     evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id,ledger_seq)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (update_id,review["event_id"],review["proposed_update_type"],resolved_effective_time,
                     utc_timestamp(decided_at, "reported_time"),review["fact_delta_json"],
                     json.dumps(evidence_article_ids), "medium","unverified",
                     review["related_update_id"] if review["proposed_update_type"] in {"correction","retraction"} else None, self.db.ledger_seq),
                )
                self.db.execute(
                    """INSERT INTO event_update_t06_identity
                    (update_id,time_precision,source_timezone,normalized_fact_delta_hash,
                     transition_family_key,transition_state_key,transition_instance_id,
                     transition_classification,target_update_id,related_update_id,replaces_voided_update_id,ledger_seq)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (update_id,resolved_time_precision,resolved_source_timezone,
                     review["normalized_fact_delta_hash"],resolved_transition_family_key,
                     resolved_transition_state_key,transition_instance_id,
                     resolved_transition_classification,
                     review["related_update_id"] if review["proposed_update_type"] in {"correction","retraction"} else None,
                     review["related_update_id"] if review["proposed_update_type"]=="reaction" else None,
                     replacement_id, self.db.ledger_seq),
                )
                if review["proposed_update_type"] == "reaction" and review["related_update_id"] is not None:
                    self._record_decision(
                        table="update_relationship_decision", decision_id="RELDEC-" + update_id,
                        subject_id=update_id, action="assert", previous_decision_id=None,
                        revokes_decision_id=None, decided_at=decided_at, rationale=rationale,
                        payload={"action": "retain", "related_update_id": review["related_update_id"],
                                 "evidence_article_ids": evidence_article_ids},
                    )
                    self.db.execute(
                        """INSERT INTO update_relationship_decision
                        (decision_id,reaction_update_id,decision_action,previous_decision_id,
                         revokes_decision_id,action,related_update_id,decided_by_actor_type,decided_by_actor_id,
                         rationale,evidence_article_ids_json,decided_at,ledger_seq)
                        VALUES (?,?, 'assert',NULL,NULL,'retain',?,'human',?,?,?,?,?)""",
                        ("RELDEC-" + update_id, update_id, review["related_update_id"], self.actor_id,
                         rationale, json.dumps(evidence_article_ids), decided_at, self.db.ledger_seq),
                    )
                for article_id in evidence_article_ids:
                    if not self.db.execute(
                        "SELECT 1 FROM event_article WHERE event_id=? AND article_id=?",
                        (review["event_id"],article_id),
                    ).fetchone():
                        raise ValueError("Approved update evidence is not linked to the event")
                    self.db.execute(
                        "INSERT INTO update_evidence(update_id,article_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                        (update_id,article_id,decided_at, self.db.ledger_seq),
                    )
                if transition_instance_id is not None:
                    collision=self.db.execute(
                        """SELECT 1 FROM event_update u JOIN event_update_t06_identity i USING(update_id)
                           WHERE u.event_id=? AND u.update_type=? AND u.effective_time=?
                             AND i.time_precision=? AND i.normalized_fact_delta_hash=?
                             AND i.transition_instance_id=? AND i.update_id<>?
                             AND NOT EXISTS (SELECT 1 FROM update_record_status_decision v
                                             WHERE v.update_id=u.update_id)""",
                        (review["event_id"],review["proposed_update_type"],resolved_effective_time,
                         resolved_time_precision,review["normalized_fact_delta_hash"],transition_instance_id,update_id),
                    ).fetchone()
                    if collision:
                        raise ValueError("transition_instance_id already exists in this logical-key collision family")
                self._initial_withheld_publication(
                    update_id, "Initial publication withheld pending policy gate", decided_at
                )
            elif outcome == "merged_into_existing":
                existing = self.db.execute(
                    """SELECT u.event_id,u.update_type,i.target_update_id,i.related_update_id,
                              i.transition_classification,i.transition_family_key,i.transition_state_key,
                              i.transition_instance_id
                       FROM event_update u JOIN event_update_t06_identity i USING(update_id)
                       WHERE u.update_id=?""",
                    (existing_update_id,),
                ).fetchone() if existing_update_id else None
                if existing is None or existing["event_id"] != review["event_id"]:
                    raise ValueError("merged_into_existing requires an update in the same event")
                if existing_update_id is None:
                    raise ValueError("merged_into_existing requires existing_update_id")
                if existing["update_type"] != review["proposed_update_type"]:
                    raise ValueError("Merged update type must match the reviewed candidate")
                if review["proposed_update_type"] in {"correction","retraction"} and existing["target_update_id"] != review["related_update_id"]:
                    raise ValueError("Merged correction/retraction must preserve the original target")
                if review["proposed_update_type"] == "reaction" and existing["related_update_id"] != review["related_update_id"]:
                    raise ValueError("Merged reaction must preserve its contextual parent")
                if review["transition_classification"] == "transition":
                    if (
                        resolved_transition_classification != "transition"
                        or resolved_transition_family_key != review["transition_family_key"]
                        or resolved_transition_state_key != review["transition_state_key"]
                        or existing["transition_classification"] != "transition"
                        or existing["transition_family_key"] != review["transition_family_key"]
                        or existing["transition_state_key"] != review["transition_state_key"]
                        or (
                            review["transition_instance_id"] is not None
                            and existing["transition_instance_id"] != review["transition_instance_id"]
                        )
                    ):
                        raise ValueError("Merged transition must match the reviewed transition family and state")
                elif review["transition_classification"] == "non_transition":
                    if (
                        resolved_transition_classification != "non_transition"
                        or resolved_transition_family_key is not None
                        or resolved_transition_state_key is not None
                        or existing["transition_classification"] != "non_transition"
                    ):
                        raise ValueError("Merged non-transition must remain an explicit non-transition")
                else:
                    if resolved_transition_classification not in {"transition","non_transition"}:
                        raise ValueError("Human must resolve transition classification before merge")
                    if resolved_transition_classification == "transition":
                        if not resolved_transition_family_key or not resolved_transition_state_key:
                            raise ValueError("Resolved transition merge requires family and state keys")
                        if existing["transition_classification"] != "transition" or existing["transition_family_key"] != resolved_transition_family_key or existing["transition_state_key"] != resolved_transition_state_key:
                            raise ValueError("Merged update must match the human-resolved transition family and state")
                    elif (
                        resolved_transition_family_key is not None
                        or resolved_transition_state_key is not None
                        or existing["transition_classification"] != "non_transition"
                    ):
                        raise ValueError("Merged update is not an explicit non-transition")
                if self._exists("update_record_status_decision", "update_id", existing_update_id):
                    raise ValueError("Cannot merge evidence into a voided update")
                if not evidence_article_ids:
                    raise ValueError("Merge decision must append evidence")
                for article_id in evidence_article_ids:
                    linked=self.db.execute(
                        "SELECT 1 FROM event_article WHERE event_id=? AND article_id=?",
                        (review["event_id"],article_id),
                    ).fetchone()
                    if linked is None:
                        raise ValueError("Review evidence is not linked to the event")
                    attached=self.db.execute(
                        "SELECT 1 FROM update_evidence WHERE update_id=? AND article_id=?",
                        (existing_update_id,article_id),
                    ).fetchone()
                    if attached is None:
                        self.db.execute(
                            "INSERT INTO update_evidence(update_id,article_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                            (existing_update_id,article_id,decided_at, self.db.ledger_seq),
                        )
            for article_id in evidence_article_ids:
                self.db.execute(
                    "INSERT OR IGNORE INTO event_update_review_evidence(review_id,article_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                    (review_id,article_id,decided_at,self.db.ledger_seq),
                )
            self._record_decision(
                table="event_update_review_decision", decision_id=decision_id, subject_id=review_id,
                action="assert" if head is None else "supersede",
                previous_decision_id=head["decision_id"] if head else None, revokes_decision_id=None,
                decided_at=decided_at, rationale=rationale,
                payload={
                    "outcome": outcome, "existing_update_id": existing_update_id,
                    "resolved_effective_time": resolved_effective_time,
                    "resolved_time_precision": resolved_time_precision,
                    "resolved_source_timezone": resolved_source_timezone,
                    "resolved_transition_classification": resolved_transition_classification,
                    "resolved_transition_family_key": resolved_transition_family_key,
                    "resolved_transition_state_key": resolved_transition_state_key,
                    "transition_instance_id": transition_instance_id,
                    "created_update_id": update_id if outcome == "approved_new" else None,
                    "evidence_article_ids": evidence_article_ids,
                },
            )
            self.db.execute(
                """INSERT INTO event_update_review_decision
                (decision_id,review_id,decision_action,previous_decision_id,revokes_decision_id,
                 outcome,existing_update_id,resolved_effective_time,resolved_time_precision,
                 resolved_source_timezone,resolved_transition_classification,resolved_transition_family_key,
                 resolved_transition_state_key,transition_instance_id,created_update_id,decided_by_actor_type,decided_by_actor_id,rationale,
                 evidence_article_ids_json,decided_at,ledger_seq)
                VALUES (?,?,?, ?,NULL,?,?,?,?,?,?,?,?,?,?,'human',?,?,?,?,?)""",
                (decision_id,review_id,"assert" if head is None else "supersede",
                 head["decision_id"] if head else None,outcome,existing_update_id,
                 resolved_effective_time,resolved_time_precision,resolved_source_timezone,
                 resolved_transition_classification,resolved_transition_family_key,
                 resolved_transition_state_key,transition_instance_id,update_id if outcome == "approved_new" else None,self.actor_id,rationale,
                 json.dumps(evidence_article_ids),decided_at, self.db.ledger_seq),
            )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

    def relationship_projection(self, reaction_update_id: str) -> dict[str, Any] | None:
        rows = self.db.execute(
            "SELECT * FROM update_relationship_decision WHERE reaction_update_id = ?",
            (reaction_update_id,),
        ).fetchall()
        if not rows:
            return None
        by_id = {row["decision_id"]: dict(row) for row in rows}
        heads = [row for row in rows if not any(
            child["previous_decision_id"] == row["decision_id"] for child in rows
        )]
        if len(heads) != 1:
            raise RuntimeError("Relationship decision chain has no unique head")
        head = dict(heads[0])
        revoked = {
            row["revokes_decision_id"] for row in rows
            if row["decision_action"] == "revoke"
        }
        current = head
        visited: set[str] = set()
        if current["decision_action"] == "revoke":
            current_id = current["previous_decision_id"]
            while current_id is not None:
                if current_id in visited or current_id not in by_id:
                    raise RuntimeError("Relationship decision chain is corrupt")
                visited.add(current_id)
                candidate = by_id[current_id]
                if candidate["decision_action"] != "revoke" and candidate["decision_id"] not in revoked:
                    current = candidate
                    break
                current_id = candidate["previous_decision_id"]
            else:
                return None
        elif current["decision_id"] in revoked:
            raise RuntimeError("Relationship chain head is revoked without a revoke successor")
        target = current["related_update_id"]
        if target is not None and self._exists("update_record_status_decision", "update_id", target):
            raise RuntimeError("Effective relationship resolves to a voided update")
        return current

    @_coordinated_batch
    def create_reaction(
        self, *, update_id: str, event_id: str, reported_time: str,
        fact_delta: dict[str, Any], evidence_article_ids: list[str],
        confidence_band: str = "medium", verification_status: str = "unverified",
        related_update_id: str | None = None, actor_type: str = "human",
        rationale: str = "Human-reviewed reaction relationship",
        decided_at: str,
    ) -> None:
        actual_actor_type = self._require_actor_type({"human"})
        if actor_type != actual_actor_type:
            raise ValueError("Registered human ACTOR required; caller actor_type does not match registry")
        if verification_status != "unverified":
            raise ValueError("Reaction creation cannot self-assert verification status")
        if not rationale.strip():
            raise ValueError("Reaction relationship rationale is mandatory")
        reported_time = utc_timestamp(reported_time, "reported_time")
        if not evidence_article_ids or len(evidence_article_ids) != len(set(evidence_article_ids)):
            raise ValueError("Reaction requires a non-empty unique evidence list")
        self._begin()
        try:
            if not self._exists("event_identity", "event_id", event_id):
                raise ValueError("Unknown event")
            if related_update_id is not None:
                target=self.db.execute(
                    "SELECT event_id,update_type FROM event_update WHERE update_id=?",(related_update_id,)
                ).fetchone()
                if target is None or target["event_id"] != event_id:
                    raise ValueError("Reaction related_update_id must exist in the same event")
                if self._exists("update_record_status_decision", "update_id", related_update_id):
                    raise ValueError("Reaction cannot relate to a voided update")
                cursor = related_update_id
                visited = {update_id}
                while cursor is not None:
                    if cursor in visited:
                        raise ValueError("Reaction relationship dependency cycle rejected")
                    visited.add(cursor)
                    current = self.db.execute(
                        "SELECT update_type FROM event_update WHERE update_id=?", (cursor,)
                    ).fetchone()
                    if current is None:
                        raise ValueError("Reaction relationship target is missing")
                    if self._exists("update_record_status_decision", "update_id", cursor):
                        raise ValueError("Reaction relationship chain reaches a voided update")
                    if current["update_type"] != "reaction":
                        break
                    parent = self.relationship_projection(cursor)
                    cursor = parent["related_update_id"] if parent else None
            for article_id in evidence_article_ids:
                if not self.db.execute(
                    "SELECT 1 FROM event_article WHERE event_id=? AND article_id=?",
                    (event_id,article_id),
                ).fetchone():
                    raise ValueError("Reaction evidence article is not linked to event")
            self.db.execute(
                """INSERT INTO event_update
                (update_id,event_id,update_type,reported_time,fact_delta_json,
                 evidence_article_ids_json,confidence_band,verification_status,ledger_seq)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (update_id,event_id,"reaction",reported_time,
                 json.dumps(fact_delta,ensure_ascii=False,sort_keys=True),
                 json.dumps(evidence_article_ids,ensure_ascii=False),
                 confidence_band,verification_status, self.db.ledger_seq),
            )
            self.db.execute(
                """INSERT INTO event_update_t06_identity
                (update_id,time_precision,normalized_fact_delta_hash,
                 transition_classification,related_update_id,ledger_seq)
                VALUES (?,?,?,?,?,?)""",
                (update_id,"instant",self._normalized_fact_delta_hash(fact_delta),
                 "non_transition",related_update_id, self.db.ledger_seq),
            )
            for article_id in evidence_article_ids:
                self.db.execute(
                    "INSERT INTO update_evidence(update_id,article_id,created_at,ledger_seq) VALUES (?,?,?,?)",
                    (update_id,article_id,decided_at, self.db.ledger_seq),
                )
            # A NULL original parent is intentionally not a relationship assertion.
            if related_update_id is not None:
                self._record_decision(
                    table="update_relationship_decision", decision_id="RELDEC-" + update_id,
                    subject_id=update_id, action="assert", previous_decision_id=None,
                    revokes_decision_id=None, decided_at=decided_at, rationale=rationale,
                    payload={"action": "retain", "related_update_id": related_update_id,
                             "evidence_article_ids": evidence_article_ids},
                )
                self.db.execute(
                    """INSERT INTO update_relationship_decision
                    (decision_id,reaction_update_id,decision_action,previous_decision_id,
                     revokes_decision_id,action,related_update_id,decided_by_actor_type,decided_by_actor_id,
                     rationale,evidence_article_ids_json,decided_at,ledger_seq)
                    VALUES (?,?, 'assert',NULL,NULL,'retain',?,'human',?,?,?,?,?)""",
                    ("RELDEC-"+update_id,update_id,related_update_id,self.actor_id,rationale,
                     json.dumps(evidence_article_ids),decided_at, self.db.ledger_seq),
                )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

    @_coordinated_batch
    def decide_relationship(
        self, *, decision_id: str, reaction_update_id: str,
        decision_action: str, action: str, related_update_id: str | None,
        rationale: str, evidence_article_ids: list[str], decided_at: str,
        actor_type: str = "human",
    ) -> None:
        actual_actor_type = self._require_actor_type({"human"})
        if actor_type != actual_actor_type:
            raise ValueError("Registered human ACTOR required; caller actor_type does not match registry")
        if not rationale.strip():
            raise ValueError("Relationship decision rationale is mandatory")
        if not evidence_article_ids or len(evidence_article_ids) != len(set(evidence_article_ids)):
            raise ValueError("Relationship decision requires a non-empty unique evidence list")
        if decision_action not in {"assert", "supersede", "revoke"}:
            raise ValueError("Invalid decision_action")
        self._begin()
        try:
            if not self._exists("event_update", "update_id", reaction_update_id):
                raise ValueError("Unknown reaction update")
            reaction_row = self.db.execute(
                "SELECT update_type FROM event_update WHERE update_id=?",
                (reaction_update_id,),
            ).fetchone()
            if reaction_row is None or reaction_row["update_type"] != "reaction":
                raise ValueError("Relationship subject must be a reaction")
            if self._exists("update_record_status_decision", "update_id", reaction_update_id):
                raise ValueError("Voided reaction cannot receive relationship decisions")
            projection = self.relationship_projection(reaction_update_id)
            rows = self.db.execute(
                "SELECT * FROM update_relationship_decision WHERE reaction_update_id=?",
                (reaction_update_id,),
            ).fetchall()
            head = next((row for row in rows if not any(
                child["previous_decision_id"] == row["decision_id"] for child in rows
            )), None)
            reaction_event_row = self.db.execute(
                "SELECT event_id FROM event_update WHERE update_id=?", (reaction_update_id,)
            ).fetchone()
            if reaction_event_row is None:
                raise ValueError("Unknown reaction update")
            reaction_event = reaction_event_row["event_id"]
            for article_id in evidence_article_ids:
                if not self.db.execute(
                    "SELECT 1 FROM event_article WHERE event_id=? AND article_id=?",
                    (reaction_event,article_id),
                ).fetchone():
                    raise ValueError("Relationship evidence article is not linked to event")
            if decision_action == "assert":
                if head is not None:
                    raise ValueError("Relationship root already exists")
                if action not in {"retain","repoint"} or not related_update_id:
                    raise ValueError("First relationship assertion requires an explicit target")
                previous_id = None
            else:
                if head is None:
                    raise ValueError("No relationship chain exists to supersede or revoke")
                # The predecessor is always the chain head. The effective assertion
                # may be an earlier node restored by a later revoke, or absent when
                # every assertion has been withdrawn.
                previous_id = head["decision_id"]
                if decision_action == "supersede" and action not in {"detach","repoint"}:
                    raise ValueError("Successor action must be detach or repoint")
                if decision_action == "revoke":
                    if projection is None:
                        raise ValueError("No effective relationship assertion to revoke")
                    # Revoke the effective assertion, not necessarily the immediate
                    # predecessor: a prior assertion can be restored by a revoke.
                    action = projection["action"]
                    related_update_id = projection["related_update_id"]
            if action in {"retain","repoint"}:
                target=self.db.execute(
                    "SELECT event_id FROM event_update WHERE update_id=?",(related_update_id,)
                ).fetchone() if related_update_id else None
                if target is None or target["event_id"] != reaction_event or related_update_id is None:
                    raise ValueError("Relationship target must exist in the same event")
                if self._exists("update_record_status_decision","update_id",related_update_id):
                    raise ValueError("Relationship cannot point to a voided update")
                if related_update_id == reaction_update_id:
                    raise ValueError("Relationship cycle/self-reference rejected")
                cursor=related_update_id
                visited:set[str]=set()
                while cursor is not None:
                    if cursor == reaction_update_id or cursor in visited:
                        raise ValueError("Relationship dependency cycle rejected")
                    visited.add(cursor)
                    row=self.db.execute(
                        "SELECT update_type FROM event_update WHERE update_id=?",(cursor,)
                    ).fetchone()
                    if row is None or row["update_type"] != "reaction":
                        break
                    parent=self.relationship_projection(cursor)
                    cursor=parent["related_update_id"] if parent else None
            elif action == "detach":
                related_update_id = None
            self._record_decision(
                table="update_relationship_decision", decision_id=decision_id,
                subject_id=reaction_update_id, action=decision_action, previous_decision_id=previous_id,
                revokes_decision_id=projection["decision_id"] if decision_action == "revoke" and projection else None,
                decided_at=decided_at, rationale=rationale,
                payload={"action": action, "related_update_id": related_update_id,
                         "evidence_article_ids": evidence_article_ids},
            )
            self.db.execute(
                """INSERT INTO update_relationship_decision
                (decision_id,reaction_update_id,decision_action,previous_decision_id,
                 revokes_decision_id,action,related_update_id,decided_by_actor_type,decided_by_actor_id,
                 rationale,evidence_article_ids_json,decided_at,ledger_seq)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (decision_id,reaction_update_id,decision_action,previous_id,
                 projection["decision_id"] if decision_action=="revoke" and projection else None,
                 action,related_update_id,"human",self.actor_id,rationale,
                 json.dumps(evidence_article_ids),decided_at, self.db.ledger_seq),
            )
            # Validate the resulting projection before commit.
            resulting = self.relationship_projection(reaction_update_id)
            cursor = resulting["related_update_id"] if resulting else None
            visited = {reaction_update_id}
            while cursor is not None:
                if cursor in visited:
                    raise ValueError("Resulting relationship projection contains a cycle")
                visited.add(cursor)
                target_row = self.db.execute(
                    "SELECT update_type FROM event_update WHERE update_id=?", (cursor,)
                ).fetchone()
                if target_row is None:
                    raise ValueError("Resulting relationship projection has a missing target")
                if self._exists("update_record_status_decision", "update_id", cursor):
                    raise ValueError("Resulting relationship projection targets a voided update")
                if target_row["update_type"] != "reaction":
                    break
                parent_projection = self.relationship_projection(cursor)
                cursor = parent_projection["related_update_id"] if parent_projection else None
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

    def publication_projection(self, update_id: str) -> dict[str, Any] | None:
        rows=self.db.execute("SELECT * FROM update_decision WHERE update_id=?",(update_id,)).fetchall()
        if not rows:
            return None
        by_id={row["decision_id"]:dict(row) for row in rows}
        heads=[row for row in rows if not any(
            child["previous_decision_id"]==row["decision_id"] for child in rows
        )]
        if len(heads)!=1:
            raise RuntimeError("Publication decision chain has no unique head")
        head=dict(heads[0])
        revoked={row["revokes_decision_id"] for row in rows if row["decision_action"]=="revoke"}
        current=head
        visited:set[str]=set()
        if current["decision_action"]=="revoke":
            current_id=current["previous_decision_id"]
            while current_id is not None:
                if current_id in visited or current_id not in by_id:
                    raise RuntimeError("Publication decision chain is corrupt")
                visited.add(current_id)
                candidate=by_id[current_id]
                if candidate["decision_action"]!="revoke" and candidate["decision_id"] not in revoked:
                    current=candidate
                    break
                current_id=candidate["previous_decision_id"]
            else:
                return None
        elif current["decision_id"] in revoked:
            raise RuntimeError("Publication chain head is revoked without a revoke successor")
        return current

    @_coordinated_batch
    def revoke_publication(self, *, decision_id: str, update_id: str,
                           rationale: str, decided_at: str,
                           actor_type: str = "human") -> None:
        actual_actor_type = self._require_actor_type({"human", "system"})
        if actor_type != actual_actor_type:
            raise ValueError("Registered human ACTOR required; caller actor_type does not match registry")
        actor_type = actual_actor_type
        self._begin()
        try:
            rows=self.db.execute("SELECT * FROM update_decision WHERE update_id=?",(update_id,)).fetchall()
            if not rows:
                raise ValueError("No publication decision exists")
            heads=[row for row in rows if not any(
                child["previous_decision_id"]==row["decision_id"] for child in rows
            )]
            if len(heads)!=1:
                raise RuntimeError("Publication decision chain has no unique head")
            head=heads[0]
            effective=self.publication_projection(update_id)
            if effective is None:
                raise ValueError("No effective publication assertion to revoke")
            revoked_ids={
                row["revokes_decision_id"] for row in rows
                if row["decision_action"]=="revoke"
            }
            revoked_ids.add(effective["decision_id"])
            by_id={row["decision_id"]:row for row in rows}
            fallback_id=head["previous_decision_id"]
            fallback=None
            visited:set[str]=set()
            while fallback_id is not None:
                if fallback_id in visited or fallback_id not in by_id:
                    raise RuntimeError("Publication decision chain is corrupt")
                visited.add(fallback_id)
                candidate=by_id[fallback_id]
                if candidate["decision_action"]!="revoke" and candidate["decision_id"] not in revoked_ids:
                    fallback=candidate
                    break
                fallback_id=candidate["previous_decision_id"]
            if self._exists("update_record_status_decision","update_id",update_id) and fallback is not None and fallback["publication_status"]=="published":
                raise ValueError("Revoke would restore published status on a voided update")
            self._record_decision(
                table="update_decision", decision_id=decision_id, subject_id=update_id, action="revoke",
                previous_decision_id=head["decision_id"], revokes_decision_id=effective["decision_id"],
                decided_at=decided_at, rationale=rationale,
                payload={"publication_status": effective["publication_status"], "interpretation_status": None},
            )
            self.db.execute(
                """INSERT INTO update_decision
                (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id,
                 publication_status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at,ledger_seq)
                VALUES (?,?, 'revoke',?,?,?,?,?,?,?,?)""",
                (decision_id,update_id,head["decision_id"],effective["decision_id"],
                 effective["publication_status"],actor_type,self.actor_id,rationale,decided_at, self.db.ledger_seq),
            )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

    @_coordinated_batch
    def publish(self, *, decision_id: str, update_id: str, publication_status: str,
                rationale: str, decided_at: str, actor_type: str = "human") -> None:
        if publication_status not in {"published","withheld"}:
            raise ValueError("Invalid publication_status")
        actual_actor_type = self._require_actor_type({"human", "system"})
        if actor_type != actual_actor_type:
            raise ValueError("Registered human ACTOR required; caller actor_type does not match registry")
        actor_type = actual_actor_type
        self._begin()
        try:
            if not self._exists("event_update","update_id",update_id):
                raise ValueError("Unknown update")
            if self._exists("update_record_status_decision","update_id",update_id) and publication_status=="published":
                raise ValueError("Voided update cannot be published")
            rows=self.db.execute("SELECT * FROM update_decision WHERE update_id=?",(update_id,)).fetchall()
            head=next((row for row in rows if not any(
                child["previous_decision_id"]==row["decision_id"] for child in rows
            )),None)
            self._record_decision(
                table="update_decision", decision_id=decision_id, subject_id=update_id,
                action="assert" if head is None else "supersede",
                previous_decision_id=head["decision_id"] if head else None, revokes_decision_id=None,
                decided_at=decided_at, rationale=rationale,
                payload={"publication_status": publication_status, "interpretation_status": None},
            )
            self.db.execute(
                """INSERT INTO update_decision
                (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id,
                 publication_status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at,ledger_seq)
                VALUES (?,?,?, ?,NULL,?,?,?,?,?,?)""",
                (decision_id,update_id,"assert" if head is None else "supersede",
                 head["decision_id"] if head else None,publication_status,actor_type,self.actor_id,rationale,decided_at, self.db.ledger_seq),
            )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

    @_coordinated_batch
    def void_update(self, *, decision_id: str, update_id: str,
                    rationale: str, decided_at: str, actor_type: str = "human") -> None:
        actual_actor_type = self._require_actor_type({"human"})
        if actor_type != actual_actor_type:
            raise ValueError("Registered human ACTOR required; caller actor_type does not match registry")
        self._begin()
        try:
            if not self._exists("event_update","update_id",update_id):
                raise ValueError("Unknown update")
            pub=self.publication_projection(update_id)
            if pub is not None and pub["publication_status"]=="published":
                raise ValueError("Withdraw publication before voiding")
            correction_dependents=self.db.execute(
                """SELECT i.update_id FROM event_update_t06_identity i
                   WHERE i.target_update_id=?
                     AND NOT EXISTS (
                         SELECT 1 FROM update_record_status_decision v WHERE v.update_id=i.update_id
                     )""",
                (update_id,),
            ).fetchall()
            if correction_dependents:
                raise ValueError("Valid correction/retraction dependency blocks void")
            dependents=self.db.execute(
                """SELECT DISTINCT r.reaction_update_id FROM update_relationship_decision r
                   WHERE r.related_update_id=?
                     AND NOT EXISTS (SELECT 1 FROM update_record_status_decision v
                                     WHERE v.update_id=r.reaction_update_id)""",
                (update_id,),
            ).fetchall()
            for dep in dependents:
                projection=self.relationship_projection(dep["reaction_update_id"])
                if projection and projection["related_update_id"]==update_id:
                    raise ValueError("Valid reaction dependency blocks void; detach or repoint first")
            self._record_decision(
                table="update_record_status_decision", decision_id=decision_id, subject_id=update_id,
                action="assert", previous_decision_id=None, revokes_decision_id=None,
                decided_at=decided_at, rationale=rationale, payload={"status": "voided"},
            )
            self.db.execute(
                """INSERT INTO update_record_status_decision
                (decision_id,update_id,status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at,ledger_seq)
                VALUES (?,?,'voided','human',?,?,?,?)""",
                (decision_id,update_id,self.actor_id,rationale,decided_at, self.db.ledger_seq),
            )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

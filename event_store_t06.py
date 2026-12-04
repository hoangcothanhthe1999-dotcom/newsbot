"""T06 offline decision helpers for the EventStore v2 SQLite schema."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any


class T06Ledger:
    """Transactional helpers for reaction relationships and publication decisions."""

    def __init__(self, store: Any):
        self.store = store
        self.db: sqlite3.Connection = store.connection

    def _begin(self) -> None:
        if self.db.in_transaction:
            raise RuntimeError("T06 operation cannot be nested in an external transaction")
        self.db.execute("BEGIN IMMEDIATE")

    def _finish(self, error: BaseException | None = None) -> None:
        if error is None:
            self.db.commit()
        else:
            self.db.rollback()

    def _exists(self, table: str, key: str, value: str) -> bool:
        return self.db.execute(
            f"SELECT 1 FROM {table} WHERE {key} = ?", (value,)
        ).fetchone() is not None

    def submit_review(
        self, *, review_id: str, event_id: str, proposed_update_type: str,
        fact_delta: dict[str, Any], normalized_fact_delta_hash: str,
        evidence_article_ids: list[str], review_reason: str, time_issue: str,
        transition_classification: str = "unresolved",
        transition_family_key: str | None = None,
        transition_state_key: str | None = None,
        effective_time: str | None = None, time_precision: str | None = None,
        source_timezone: str | None = None, related_update_id: str | None = None,
        created_at: str,
    ) -> None:
        if not review_reason.strip():
            raise ValueError("review_reason is mandatory")
        if transition_classification == "transition":
            if not transition_family_key or not transition_state_key:
                raise ValueError("Mapped transition requires family and state keys")
        elif transition_family_key is not None or transition_state_key is not None:
            raise ValueError("Non-transition/unresolved review cannot carry transition keys")
        if time_issue == "transition_mapping_unresolved" and transition_classification != "unresolved":
            raise ValueError("Unmapped transition must remain unresolved until human review")
        self._begin()
        try:
            if not self._exists("event", "event_id", event_id):
                raise ValueError("Unknown event")
            if related_update_id is not None and not self._exists("event_update","update_id",related_update_id):
                raise ValueError("Unknown related_update_id")
            self.db.execute(
                """INSERT INTO event_update_review
                (review_id,event_id,proposed_update_type,effective_time,time_precision,source_timezone,
                 fact_delta_json,normalized_fact_delta_hash,transition_family_key,transition_state_key,
                 transition_classification,review_reason,time_issue,related_update_id,evidence_article_ids_json,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (review_id,event_id,proposed_update_type,effective_time,time_precision,source_timezone,
                 json.dumps(fact_delta,ensure_ascii=False,sort_keys=True),normalized_fact_delta_hash,
                 transition_family_key,transition_state_key,transition_classification,review_reason,
                 time_issue,related_update_id,json.dumps(evidence_article_ids),created_at),
            )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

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
        if actor_type != "human":
            raise ValueError("Review decisions are human-only")
        if outcome not in {"approved_new","merged_into_existing","rejected","needs_more_evidence"}:
            raise ValueError("Invalid review outcome")
        self._begin()
        try:
            review=self.db.execute("SELECT * FROM event_update_review WHERE review_id=?",(review_id,)).fetchone()
            if review is None:
                raise ValueError("Unknown review")
            decisions=self.db.execute(
                "SELECT * FROM event_update_review_decision WHERE review_id=?",(review_id,)
            ).fetchall()
            head=next((row for row in decisions if not any(
                child["previous_decision_id"]==row["decision_id"] for child in decisions
            )),None)
            if head is not None:
                if head["outcome"] != "needs_more_evidence":
                    raise ValueError("Terminal review outcome cannot be superseded or revoked")
                if not evidence_article_ids or set(evidence_article_ids) <= set(json.loads(head["evidence_article_ids_json"])):
                    raise ValueError("needs_more_evidence requires newly appended evidence")
            if outcome == "approved_new":
                if not update_id or not resolved_effective_time or resolved_time_precision not in {"instant","hour","day"}:
                    raise ValueError("approved_new requires update_id and resolved effective time/precision")
                if resolved_transition_classification == "transition":
                    if not resolved_transition_family_key or not resolved_transition_state_key:
                        raise ValueError("Resolved transition requires family and state keys")
                elif resolved_transition_classification == "non_transition":
                    if resolved_transition_family_key is not None or resolved_transition_state_key is not None:
                        raise ValueError("non_transition must not carry transition keys")
                else:
                    raise ValueError("Human must resolve transition or explicitly classify non_transition")
                if review["time_issue"] == "transition_mapping_unresolved" and not rationale.strip():
                    raise ValueError("Human rationale required to resolve unmappable transition")
                if review["proposed_update_type"] in {"correction","retraction"} and review["related_update_id"] is None:
                    raise ValueError("Correction/retraction target is required")
                self.db.execute(
                    """INSERT INTO event_update
                    (update_id,event_id,update_type,effective_time,reported_time,fact_delta_json,
                     evidence_article_ids_json,confidence_band,verification_status)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (update_id,review["event_id"],review["proposed_update_type"],resolved_effective_time,
                     review["effective_time"] or decided_at,review["fact_delta_json"],
                     json.dumps(evidence_article_ids), "medium","unverified"),
                )
                self.db.execute(
                    """INSERT INTO event_update_t06_identity
                    (update_id,time_precision,source_timezone,normalized_fact_delta_hash,
                     transition_family_key,transition_state_key,transition_instance_id,
                     transition_classification,target_update_id,related_update_id)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (update_id,resolved_time_precision,resolved_source_timezone,
                     review["normalized_fact_delta_hash"],resolved_transition_family_key,
                     resolved_transition_state_key,transition_instance_id,
                     resolved_transition_classification,
                     review["related_update_id"] if review["proposed_update_type"] in {"correction","retraction"} else None,
                     review["related_update_id"] if review["proposed_update_type"]=="reaction" else None),
                )
                self.db.execute(
                    """INSERT INTO update_decision
                    (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id,
                     publication_status,decided_by_actor_type,rationale,decided_at)
                    VALUES (?,?, 'assert',NULL,NULL,'withheld','human',?,?)""",
                    ("PUB-"+update_id,update_id,"Initial publication withheld pending policy gate",decided_at),
                )
            elif outcome == "merged_into_existing":
                if not existing_update_id or not self._exists("event_update","update_id",existing_update_id):
                    raise ValueError("merged_into_existing requires an existing update")
                if not evidence_article_ids:
                    raise ValueError("Merge decision must append evidence")
                for article_id in evidence_article_ids:
                    linked=self.db.execute(
                        "SELECT 1 FROM event_article WHERE event_id=? AND article_id=?",
                        (review["event_id"],article_id),
                    ).fetchone()
                    if linked is None:
                        raise ValueError("Review evidence is not linked to the event")
                    self.db.execute(
                        "INSERT INTO update_evidence(update_id,article_id,created_at) VALUES (?,?,?)",
                        (existing_update_id,article_id,decided_at),
                    )
            self.db.execute(
                """INSERT INTO event_update_review_decision
                (decision_id,review_id,decision_action,previous_decision_id,revokes_decision_id,
                 outcome,existing_update_id,resolved_effective_time,resolved_time_precision,
                 resolved_source_timezone,resolved_transition_classification,resolved_transition_family_key,
                 resolved_transition_state_key,transition_instance_id,decided_by_actor_type,rationale,
                 evidence_article_ids_json,decided_at)
                VALUES (?,?,?, ?,NULL,?,?,?,?,?,?,?,?,?,'human',?,?,?)""",
                (decision_id,review_id,"assert" if head is None else "supersede",
                 head["decision_id"] if head else None,outcome,existing_update_id,
                 resolved_effective_time,resolved_time_precision,resolved_source_timezone,
                 resolved_transition_classification,resolved_transition_family_key,
                 resolved_transition_state_key,transition_instance_id,rationale,
                 json.dumps(evidence_article_ids),decided_at),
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

    def create_reaction(
        self, *, update_id: str, event_id: str, reported_time: str,
        fact_delta: dict[str, Any], evidence_article_ids: list[str],
        confidence_band: str = "medium", verification_status: str = "unverified",
        related_update_id: str | None = None, actor_type: str = "human",
        rationale: str = "Human-reviewed reaction relationship",
        decided_at: str,
    ) -> None:
        if actor_type != "human":
            raise ValueError("Reaction relationship root requires a human actor")
        self._begin()
        try:
            if not self._exists("event", "event_id", event_id):
                raise ValueError("Unknown event")
            if related_update_id is not None:
                if not self._exists("event_update", "update_id", related_update_id):
                    raise ValueError("Reaction related_update_id does not exist")
                if self._exists("update_record_status_decision", "update_id", related_update_id):
                    raise ValueError("Reaction cannot relate to a voided update")
            self.db.execute(
                """INSERT INTO event_update
                (update_id,event_id,update_type,reported_time,fact_delta_json,
                 evidence_article_ids_json,confidence_band,verification_status)
                VALUES (?,?,?,?,?,?,?,?)""",
                (update_id,event_id,"reaction",reported_time,
                 json.dumps(fact_delta,ensure_ascii=False,sort_keys=True),
                 json.dumps(evidence_article_ids,ensure_ascii=False),
                 confidence_band,verification_status),
            )
            self.db.execute(
                """INSERT INTO event_update_t06_identity
                (update_id,time_precision,normalized_fact_delta_hash,
                 transition_classification,related_update_id)
                VALUES (?,?,?,?,?)""",
                (update_id,"instant",hashlib.sha256(json.dumps(fact_delta,ensure_ascii=False,sort_keys=True).encode("utf-8")).hexdigest(),
                 "non_transition",related_update_id),
            )
            # A NULL original parent is intentionally not a relationship assertion.
            if related_update_id is not None:
                self.db.execute(
                    """INSERT INTO update_relationship_decision
                    (decision_id,reaction_update_id,decision_action,previous_decision_id,
                     revokes_decision_id,action,related_update_id,decided_by_actor_type,
                     rationale,evidence_article_ids_json,decided_at)
                    VALUES (?,?, 'assert',NULL,NULL,'retain',?,'human',?,?,?)""",
                    ("RELDEC-"+update_id,update_id,related_update_id,rationale,
                     json.dumps(evidence_article_ids),decided_at),
                )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

    def decide_relationship(
        self, *, decision_id: str, reaction_update_id: str,
        decision_action: str, action: str, related_update_id: str | None,
        rationale: str, evidence_article_ids: list[str], decided_at: str,
        actor_type: str = "human",
    ) -> None:
        if actor_type != "human":
            raise ValueError("Relationship decisions are human-only")
        if decision_action not in {"assert", "supersede", "revoke"}:
            raise ValueError("Invalid decision_action")
        self._begin()
        try:
            if not self._exists("event_update", "update_id", reaction_update_id):
                raise ValueError("Unknown reaction update")
            if self.db.execute(
                "SELECT update_type FROM event_update WHERE update_id=?",
                (reaction_update_id,),
            ).fetchone()["update_type"] != "reaction":
                raise ValueError("Relationship subject must be a reaction")
            projection = self.relationship_projection(reaction_update_id)
            rows = self.db.execute(
                "SELECT * FROM update_relationship_decision WHERE reaction_update_id=?",
                (reaction_update_id,),
            ).fetchall()
            head = next((row for row in rows if not any(
                child["previous_decision_id"] == row["decision_id"] for child in rows
            )), None)
            if decision_action == "assert":
                if head is not None:
                    raise ValueError("Relationship root already exists")
                if action not in {"retain","repoint"} or not related_update_id:
                    raise ValueError("First relationship assertion requires an explicit target")
                previous_id = None
            else:
                if head is None:
                    raise ValueError("No relationship chain exists to supersede or revoke")
                previous_id = head["decision_id"]
                if decision_action == "supersede" and action not in {"detach","repoint"}:
                    raise ValueError("Successor action must be detach or repoint")
                if decision_action == "revoke":
                    if projection is None:
                        raise ValueError("No effective relationship assertion to revoke")
                    current_id = projection["decision_id"]
                    if current_id != head["decision_id"]:
                        raise ValueError("Only the current effective relationship may be revoked")
                    # Store the withdrawn value on the revoke node for auditable projection.
                    action = projection["action"]
                    related_update_id = projection["related_update_id"]
            if action in {"retain","repoint"}:
                if not related_update_id or not self._exists("event_update","update_id",related_update_id):
                    raise ValueError("Relationship target must exist")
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
            self.db.execute(
                """INSERT INTO update_relationship_decision
                (decision_id,reaction_update_id,decision_action,previous_decision_id,
                 revokes_decision_id,action,related_update_id,decided_by_actor_type,
                 rationale,evidence_article_ids_json,decided_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (decision_id,reaction_update_id,decision_action,previous_id,
                 projection["decision_id"] if decision_action=="revoke" and projection else None,
                 action,related_update_id,"human",rationale,
                 json.dumps(evidence_article_ids),decided_at),
            )
            # Validate the resulting projection before commit.
            self.relationship_projection(reaction_update_id)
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
        return current

    def revoke_publication(self, *, decision_id: str, update_id: str,
                           rationale: str, decided_at: str,
                           actor_type: str = "human") -> None:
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
            self.db.execute(
                """INSERT INTO update_decision
                (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id,
                 publication_status,decided_by_actor_type,rationale,decided_at)
                VALUES (?,?, 'revoke',?,?,?,?,?,?)""",
                (decision_id,update_id,head["decision_id"],effective["decision_id"],
                 effective["publication_status"],actor_type,rationale,decided_at),
            )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

    def publish(self, *, decision_id: str, update_id: str, publication_status: str,
                rationale: str, decided_at: str, actor_type: str = "human") -> None:
        if publication_status not in {"published","withheld"}:
            raise ValueError("Invalid publication_status")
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
            self.db.execute(
                """INSERT INTO update_decision
                (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id,
                 publication_status,decided_by_actor_type,rationale,decided_at)
                VALUES (?,?,?, ?,NULL,?,?,?,?)""",
                (decision_id,update_id,"assert" if head is None else "supersede",
                 head["decision_id"] if head else None,publication_status,actor_type,rationale,decided_at),
            )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

    def void_update(self, *, decision_id: str, update_id: str,
                    rationale: str, decided_at: str, actor_type: str = "human") -> None:
        if actor_type != "human":
            raise ValueError("Voiding is human-only")
        self._begin()
        try:
            if not self._exists("event_update","update_id",update_id):
                raise ValueError("Unknown update")
            pub=self.publication_projection(update_id)
            if pub is not None and pub["publication_status"]=="published":
                raise ValueError("Withdraw publication before voiding")
            correction_dependents=self.db.execute(
                "SELECT update_id FROM event_update_t06_identity WHERE target_update_id=?",
                (update_id,),
            ).fetchall()
            if correction_dependents:
                raise ValueError("Valid correction/retraction dependency blocks void")
            dependents=self.db.execute(
                "SELECT reaction_update_id FROM update_relationship_decision WHERE related_update_id=?",
                (update_id,),
            ).fetchall()
            for dep in dependents:
                projection=self.relationship_projection(dep["reaction_update_id"])
                if projection and projection["related_update_id"]==update_id:
                    raise ValueError("Valid reaction dependency blocks void; detach or repoint first")
            self.db.execute(
                """INSERT INTO update_record_status_decision
                (decision_id,update_id,status,decided_by_actor_type,rationale,decided_at)
                VALUES (?,?,'voided','human',?,?)""",
                (decision_id,update_id,rationale,decided_at),
            )
            self._finish()
        except BaseException as error:
            self._finish(error)
            raise

"""Offline tests for the append-only Event Update Engine store."""
import hashlib
import json
import sqlite3
import weakref
from pathlib import Path

import pytest
from event_store_test_support import TEST_HUMAN, open_store, raw_ledger_batch

from event_store import EventStore
from event_store_transition import TransitionRegistry

REPO_ROOT = Path(__file__).resolve().parents[1]   # tiến trình con import module repo: không phụ thuộc CWD

_EXTERNAL_CONNECTIONS: dict[int, sqlite3.Connection] = {}


def _close_external_connection(key: int, connection: sqlite3.Connection) -> None:
    _EXTERNAL_CONNECTIONS.pop(key, None)
    connection.close()


def _external_connection(store: EventStore) -> sqlite3.Connection:
    """Open a separate SQLite handle for tests that deliberately bypass the API."""
    key = id(store)
    connection = _EXTERNAL_CONNECTIONS.get(key)
    if connection is None:
        connection = sqlite3.connect(store.path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA recursive_triggers = ON")
        _EXTERNAL_CONNECTIONS[key] = connection
        weakref.finalize(store, _close_external_connection, key, connection)
    return connection


def _raw(db: sqlite3.Connection, sql: str, params=()):
    """Deliberate API bypass: one raw INSERT in its own valid ledger batch.

    The SQL lists ledger_seq last; the batch sequence is appended to params so
    that the trigger or constraint under test, not a missing ledger_seq, decides.
    """
    with raw_ledger_batch(db) as seq:
        return db.execute(sql, (*params, seq))


def article_record(article_id="ART-001", **overrides):
    record = {
        "article_id": article_id,
        "canonical_url": "https://example.org/story",
        "original_url": "https://example.org/story?utm=1",
        "title_original": "Cambodia and Thailand agree to resume ceasefire talks",
        "title_normalized": "cambodia thailand agree resume ceasefire talks",
        "source_id": "src-1",
        "source_name": "Example",
        "source_family": "example-wire",
        "language": "en",
        "published_at": "2026-12-01T08:00:00Z",
        "first_seen_at": "2026-12-01T08:01:00Z",
        "ingested_at": "2026-12-01T08:02:00Z",
        "content_hash": "sha256:article-1",
        "text_fingerprint": "fp-1",
        "syndication_parent_id": None,
        "provenance": "direct",
        "raw_metadata_json": {"synthetic": True},
    }
    record.update(overrides)
    return record


def event_record(event_id="EVT-001", **overrides):
    record = {
        "event_id": event_id,
        "canonical_title": "Cambodia-Thailand ceasefire talks",
        "topic": "border_security",
        "event_type": "negotiation",
        "initial_status": "ongoing",
        "first_seen_at": "2026-12-01T08:00:00Z",
        "created_at": "2026-12-01T08:02:00Z",
        "primary_actor_ids_json": ["cambodia", "thailand"],
        "location_ids_json": ["border"],
    }
    record.update(overrides)
    return record


def test_schema_creates_all_logical_tables_and_integrity_is_clean(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        expected = {
            "article", "event_identity", "event_article", "event_update", "claim",
            "entity", "entity_alias", "evidence", "assessment", "event_operation",
        }
        actual = {
            row["name"]
            for row in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert expected <= actual
        assert store.integrity_check() == "ok"
        assert store.foreign_key_check() == []


def test_t06_update_rows_are_appended_without_overwriting(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        _seed_candidate_event(store, "EVT-001", ("ART-001",))
        ledger = T06Ledger(store)
        first = ledger.record_candidate(
            update_id="UPD-001", review_id="REV-001", event_id="EVT-001",
            update_type="substantive_update", effective_time="2026-12-01T10:00:00Z",
            time_precision="instant", source_timezone="UTC", fact_delta={"meeting":"completed"},
            normalized_fact_delta_hash="caller-hash-ignored", evidence_article_ids=["ART-001"],
            reported_time="2026-12-01T10:05:00Z", created_at="2026-12-01T10:06:00Z",
            transition_classification="non_transition",
        )
        second = ledger.record_candidate(
            update_id="UPD-002", review_id="REV-002", event_id="EVT-001",
            update_type="correction", effective_time="2026-12-01T11:00:00Z",
            time_precision="instant", source_timezone="UTC",
            fact_delta={"meeting_date":{"old":"Dec 1","new":"Dec 2"}},
            normalized_fact_delta_hash="caller-hash-ignored", evidence_article_ids=["ART-001"],
            reported_time="2026-12-01T11:05:00Z", created_at="2026-12-01T11:06:00Z",
            transition_classification="non_transition", target_update_id="UPD-001",
        )
        assert first["action"] == second["action"] == "created"
        updates = store.rows("event_update")
        assert [row["update_id"] for row in updates] == ["UPD-001", "UPD-002"]
        assert updates[0]["fact_delta_json"] == '{"meeting": "completed"}'
        assert updates[1]["supersedes_update_id"] == "UPD-001"
        assert store.count("article") == 1
        assert store.count("event_article") == 1


def test_event_update_rejects_evidence_not_linked_to_same_event(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        _seed_candidate_event(store, "EVT-001", ("ART-001", "ART-002"))
        # ART-002 is linked to the event by this fixture; create a second event with no ART-002 link.
        store.append("event", event_record("EVT-002"))
        with pytest.raises(ValueError, match="not linked to event"):
            T06Ledger(store).record_candidate(
                update_id="UPD-ORPHAN", review_id="REV-ORPHAN", event_id="EVT-002",
                update_type="substantive_update", effective_time="2026-12-01T10:00:00Z",
                time_precision="instant", source_timezone="UTC", fact_delta={"status":"changed"},
                normalized_fact_delta_hash="caller-hash", evidence_article_ids=["ART-002"],
                reported_time="2026-12-01T10:00:00Z", created_at="2026-12-01T10:01:00Z",
                transition_classification="non_transition",
            )


def test_public_connection_is_read_only_and_external_writer_hits_database_guards(tmp_path):
    path = tmp_path / "readonly-public-connection.sqlite"
    with open_store(path) as store:
        store.append("article", article_record())
        public_connection = store.connection
        assert not hasattr(store, "_connection")
        assert not hasattr(public_connection, "connection")
        assert not hasattr(public_connection, "commit")
        assert not hasattr(public_connection, "rollback")
        with pytest.raises(sqlite3.DatabaseError):
            public_connection.execute(
                "UPDATE article SET title_original='public bypass' WHERE article_id='ART-001'"
            )

        external = sqlite3.connect(path)
        try:
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                external.execute(
                    "UPDATE article SET title_original='external bypass' WHERE article_id='ART-001'"
                )
            external.rollback()
        finally:
            external.close()
        assert store.rows("article")[0]["title_original"] == article_record()["title_original"]


def test_append_only_triggers_reject_update_and_delete(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        store.append("article", article_record())

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            _external_connection(store).execute("UPDATE article SET title_original = 'overwritten' WHERE article_id = 'ART-001'"
            )
        _external_connection(store).rollback()

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            _external_connection(store).execute("DELETE FROM article WHERE article_id = 'ART-001'")
        _external_connection(store).rollback()

        assert store.rows("article")[0]["title_original"].startswith("Cambodia and Thailand")


def test_foreign_keys_prevent_orphan_event_relations(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        store.append("article", article_record())
        with pytest.raises(sqlite3.IntegrityError):
            store.append(
                "event_article",
                {
                    "relation_id": "REL-ORPHAN",
                    "event_id": "EVT-MISSING",
                    "article_id": "ART-001",
                    "classification": "duplicate",
                    "match_confidence": "high",
                    "decision_rationale": "Must not create an orphan relation.",
                    "review_status": "needs_review",
                    "created_at": "2026-12-01T09:00:00Z",
                },
            )


def test_claims_and_evidence_keep_attribution_and_source_independence(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        store.append("article", article_record())
        store.append(
            "entity",
            {
                "entity_id": "ACTOR-CPC",
                "entity_type": "government",
                "canonical_name": "Cambodian Government",
                "created_at": "2026-12-01T08:00:00Z",
            },
        )
        store.append("event", event_record())
        store.append(
            "event_article",
            {
                "relation_id": "REL-CLAIM",
                "event_id": "EVT-001",
                "article_id": "ART-001",
                "classification": "new_event",
                "match_confidence": "high",
                "decision_rationale": "Article is linked to this event.",
                "review_status": "reviewed",
                "created_at": "2026-12-01T08:03:00Z",
            },
        )
        store.append(
            "claim",
            {
                "claim_id": "CLM-001",
                "event_id": "EVT-001",
                "article_id": "ART-001",
                "subject_id": "ACTOR-CPC",
                "predicate": "announced",
                "object_value": "ceasefire talks",
                "valid_time": "2026-12-01T08:00:00Z",
                "reported_time": "2026-12-01T08:02:00Z",
                "attribution": "Cambodian Government said",
                "verification_status": "unverified",
            },
        )
        store.append(
            "evidence",
            {
                "evidence_id": "EVD-001",
                "event_id": "EVT-001",
                "article_id": "ART-001",
                "claim_id": "CLM-001",
                "evidence_type": "official_statement",
                "source_family": "example-wire",
                "independence_group": "same-official-statement-001",
                "excerpt_or_locator": "paragraph 2",
                "captured_at": "2026-12-01T08:03:00Z",
            },
        )

        claim = store.rows("claim")[0]
        evidence = store.rows("evidence")[0]
        assert claim["attribution"] == "Cambodian Government said"
        assert claim["verification_status"] == "unverified"
        assert evidence["independence_group"] == "same-official-statement-001"


def test_claim_can_link_cross_article_evidence_only_within_same_event(tmp_path):
    with open_store(tmp_path / "cross-article-evidence.sqlite") as store:
        store.append("article", article_record("ART-CLAIM"))
        store.append("article", article_record("ART-EVIDENCE", source_family="independent-wire"))
        store.append("article", article_record("ART-OTHER"))
        store.append("entity", {
            "entity_id": "ACTOR-CPC", "entity_type": "government",
            "canonical_name": "Cambodian Government", "created_at": "2026-12-01T08:00:00Z",
        })
        store.append("event", event_record("EVT-001"))
        store.append("event", event_record("EVT-OTHER"))
        for relation_id, event_id, article_id in (
            ("REL-CLAIM", "EVT-001", "ART-CLAIM"),
            ("REL-EVIDENCE", "EVT-001", "ART-EVIDENCE"),
            ("REL-OTHER", "EVT-OTHER", "ART-OTHER"),
        ):
            store.append("event_article", {
                "relation_id": relation_id, "event_id": event_id, "article_id": article_id,
                "classification": "duplicate", "match_confidence": "high",
                "decision_rationale": "Membership explicitly linked to event.",
                "review_status": "reviewed", "created_at": "2026-12-01T08:03:00Z",
            })
        store.append("claim", {
            "claim_id": "CLM-CROSS", "event_id": "EVT-001", "article_id": "ART-CLAIM",
            "subject_id": "ACTOR-CPC", "predicate": "announced", "object_value": "ceasefire talks",
            "valid_time": "2026-12-01T08:00:00Z", "reported_time": "2026-12-01T08:02:00Z",
            "attribution": "Cambodian Government said", "verification_status": "unverified",
        })
        store.append("evidence", {
            "evidence_id": "EVD-CROSS", "event_id": "EVT-001", "article_id": "ART-EVIDENCE",
            "claim_id": "CLM-CROSS", "evidence_type": "independent_report",
            "source_family": "independent-wire", "independence_group": "wire-report-2",
            "excerpt_or_locator": "paragraph 4", "captured_at": "2026-12-01T08:04:00Z",
        })
        assert store.rows("evidence")[0]["article_id"] == "ART-EVIDENCE"

        with pytest.raises(sqlite3.IntegrityError):
            store.append("evidence", {
                "evidence_id": "EVD-WRONG-EVENT", "event_id": "EVT-OTHER",
                "article_id": "ART-OTHER", "claim_id": "CLM-CROSS",
                "evidence_type": "independent_report", "source_family": "other",
                "independence_group": "other-group", "excerpt_or_locator": "paragraph 1",
                "captured_at": "2026-12-01T08:05:00Z",
            })


def test_claim_verification_fails_closed_without_supported_scope_and_eligibility(tmp_path):
    with open_store(tmp_path / "verification-guard.sqlite") as store:
        store.append("article", article_record())
        store.append("entity", {
            "entity_id": "ACTOR-CPC", "entity_type": "government",
            "canonical_name": "Cambodian Government", "created_at": "2026-12-01T08:00:00Z",
        })
        store.append("event", event_record())
        store.append("event_article", {
            "relation_id": "REL-VERIFY", "event_id": "EVT-001", "article_id": "ART-001",
            "classification": "new_event", "match_confidence": "high",
            "decision_rationale": "Article is linked to this event.",
            "review_status": "reviewed", "created_at": "2026-12-01T08:03:00Z",
        })
        claim = {
            "claim_id": "CLM-VERIFY", "event_id": "EVT-001", "article_id": "ART-001",
            "subject_id": "ACTOR-CPC", "predicate": "announced", "object_value": "ceasefire talks",
            "valid_time": "2026-12-01T08:00:00Z", "reported_time": "2026-12-01T08:02:00Z",
            "attribution": "Cambodian Government said",
        }
        for status in ("verified", "partially_verified"):
            with pytest.raises(ValueError, match="supported scope"):
                store.append("claim", {
                    **claim, "claim_id": "CLM-" + status, "verification_status": status
                })

        with pytest.raises(sqlite3.IntegrityError, match="qualifying evidence"):
            _raw(_external_connection(store), "INSERT INTO claim(claim_id,event_id,article_id,subject_id,predicate,object_value,"
                "valid_time,reported_time,attribution,verification_status,ledger_seq) "
                "VALUES ('CLM-DIRECT','EVT-001','ART-001','ACTOR-CPC','announced','talks',"
                "'2026-12-01T08:00:00Z','2026-12-01T08:02:00Z','Cambodian Government said','verified',?)", ())
        _external_connection(store).rollback()

        with pytest.raises(sqlite3.IntegrityError, match="qualifying evidence"):
            _raw(_external_connection(store), "INSERT INTO event_update(update_id,event_id,update_type,effective_time,reported_time,"
                "fact_delta_json,evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id,ledger_seq) "
                "VALUES ('UPD-DIRECT','EVT-001','substantive_update','2026-12-01',"
                "'2026-12-01T08:04:00Z','{}','[]','high','partially_verified',NULL,?)", ())
        _external_connection(store).rollback()


def test_merge_and_split_are_rejected_in_a1_before_writes(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        for event_id in ("EVT-OLD-1", "EVT-OLD-2", "EVT-MERGED", "EVT-NEW-1", "EVT-NEW-2"):
            store.append("event", event_record(event_id))
        for operation_type, sources, targets in (
            ("merge", ["EVT-OLD-1", "EVT-OLD-2"], ["EVT-MERGED"]),
            ("split", ["EVT-MERGED"], ["EVT-NEW-1", "EVT-NEW-2"]),
            ("undo", ["EVT-MERGED"], ["EVT-OLD-1", "EVT-OLD-2"]),
        ):
            with pytest.raises(ValueError, match="controlled by T06/A1"):
                store.append("event_operation", {
                    "operation_id": f"OP-{operation_type}", "operation_type": operation_type,
                    "source_event_ids_json": sources, "resulting_event_ids_json": targets,
                    "rationale": "A1 must reject operations before writes.",
                    "created_at": "2026-12-01T12:00:00Z",
                })
        assert store.count("event_operation") == 0


def test_event_operation_rejects_all_generic_writes_in_a1(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        with pytest.raises(ValueError, match="controlled by T06/A1"):
            store.append("event_operation", {
                "operation_id": "OP-BAD", "operation_type": "merge",
                "source_event_ids_json": ["EVT-MISSING"],
                "resulting_event_ids_json": ["EVT-ALSO-MISSING"],
                "rationale": "A1 rejects before object validation or writes.",
                "created_at": "2026-12-01T12:00:00Z",
            })
        assert store.count("event_operation") == 0


def test_invalid_enum_unknown_column_and_unknown_table_fail_closed(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        with pytest.raises(ValueError, match="Unsupported"):
            store.append("arbitrary_table", {})
        with pytest.raises(ValueError, match="Unknown"):
            store.append("article", {**article_record(), "secret": "not allowed"})
        with pytest.raises(ValueError, match="Invalid"):
            store.append("event", event_record(initial_status="probably_true"))
        with pytest.raises(ValueError, match="Missing required"):
            store.append("event", {"event_id": "EVT-EMPTY"})


def test_event_store_rejects_remote_database_urls(tmp_path):
    with pytest.raises(ValueError, match="SQLite"):
        open_store("https://database.example/events.sqlite")


@pytest.mark.parametrize("unsupported_version", ["4", "5", "6", "999"])
def test_event_store_rejects_unsupported_schema_version(tmp_path, unsupported_version):
    path = tmp_path / "old.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    connection.execute(
        "INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?)", (unsupported_version,)
    )
    connection.commit()
    connection.close()
    with pytest.raises(RuntimeError, match="Unsupported EventStore schema version"):
        open_store(path)


def test_correction_cannot_supersede_an_update_from_another_event(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        _seed_candidate_event(store, "EVT-001", ("ART-001",))
        _seed_candidate_event(store, "EVT-002", ("ART-002",))
        ledger = T06Ledger(store)
        ledger.record_candidate(
            update_id="UPD-001", review_id="REV-001", event_id="EVT-001",
            update_type="substantive_update", effective_time="2026-12-01T10:00:00Z",
            time_precision="instant", source_timezone="UTC", fact_delta={"status":"ongoing"},
            normalized_fact_delta_hash="caller-hash", evidence_article_ids=["ART-001"],
            reported_time="2026-12-01T10:00:00Z", created_at="2026-12-01T10:01:00Z",
            transition_classification="non_transition",
        )
        with pytest.raises(ValueError, match="same event"):
            ledger.record_candidate(
                update_id="UPD-002", review_id="REV-002", event_id="EVT-002",
                update_type="correction", effective_time="2026-12-01T11:00:00Z",
                time_precision="instant", source_timezone="UTC",
                fact_delta={"date":{"old":"Dec 1","new":"Dec 2"}},
                normalized_fact_delta_hash="caller-hash", evidence_article_ids=["ART-002"],
                reported_time="2026-12-01T11:00:00Z", created_at="2026-12-01T11:01:00Z",
                transition_classification="non_transition", target_update_id="UPD-001",
            )


def test_invalid_json_payload_is_rejected(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        record = article_record(raw_metadata_json="{not-json")
        with pytest.raises(ValueError, match="Invalid JSON"):
            store.append("article", record)


def test_claim_and_evidence_must_match_the_same_event_article(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        store.append("article", article_record("ART-001"))
        store.append("article", article_record("ART-002", original_url="https://example.org/other"))
        store.append("event", event_record())
        store.append(
            "event_article",
            {
                "relation_id": "REL-001",
                "event_id": "EVT-001",
                "article_id": "ART-001",
                "classification": "new_event",
                "match_confidence": "high",
                "decision_rationale": "Article belongs to event.",
                "review_status": "reviewed",
                "created_at": "2026-12-01T08:03:00Z",
            },
        )
        store.append(
            "entity",
            {
                "entity_id": "ACTOR-CPC",
                "entity_type": "government",
                "canonical_name": "Cambodian Government",
                "created_at": "2026-12-01T08:00:00Z",
            },
        )
        store.append(
            "claim",
            {
                "claim_id": "CLM-001",
                "event_id": "EVT-001",
                "article_id": "ART-001",
                "subject_id": "ACTOR-CPC",
                "predicate": "announced",
                "object_value": "ceasefire talks",
                "reported_time": "2026-12-01T08:02:00Z",
                "attribution": "Cambodian Government said",
                "verification_status": "unverified",
            },
        )
        with pytest.raises(sqlite3.IntegrityError):
            store.append(
                "evidence",
                {
                    "evidence_id": "EVD-WRONG-ARTICLE",
                    "event_id": "EVT-001",
                    "article_id": "ART-002",
                    "claim_id": "CLM-001",
                    "evidence_type": "official_statement",
                    "source_family": "example-wire",
                    "independence_group": "wire-1",
                    "excerpt_or_locator": "paragraph 2",
                    "captured_at": "2026-12-01T08:03:00Z",
                },
            )

def test_event_update_golden_matrix_has_16_unique_cases_and_explicit_expectations():
    path = Path(__file__).resolve().parents[1] / "golden" / "event_update_golden_16.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(cases) == 16
    assert len({case["id"] for case in cases}) == 16
    required = {
        "id", "scenario", "title", "facts", "expected_classification",
        "expected_policy_action", "expected_verification_status", "must_preserve",
    }
    assert all(required <= set(case) for case in cases)
    assert all(case["facts"] and case["must_preserve"] for case in cases)
    classifications = {
        "new_event", "duplicate", "substantive_update", "correction", "reaction",
    }
    policy_actions = {
        "eligible_for_existing_send_gate", "record_only", "manual_review", "hold_unverified",
    }
    verification_statuses = {"unverified", "partially_verified", "verified", "disputed", "retracted"}
    assert all(case["expected_classification"] in classifications for case in cases)
    assert all(case["expected_policy_action"] in policy_actions for case in cases)
    assert all(case["expected_verification_status"] in verification_statuses for case in cases)
    by_id = {case["id"]: case for case in cases}
    assert by_id["EU06"]["expected_classification"] == "duplicate"
    assert by_id["EU06"]["expected_policy_action"] == "record_only"
    assert by_id["EU15"]["expected_policy_action"] == "manual_review"
    assert by_id["EU15"]["expected_verification_status"] == "disputed"
    assert by_id["EU16"]["expected_policy_action"] == "hold_unverified"
    assert by_id["EU16"]["expected_verification_status"] == "unverified"


def test_append_batch_commits_all_rows_together(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        store.append_batch([
            ("article", article_record()),
            ("event", event_record()),
        ])
        assert store.count("article") == 1
        assert store.count("event") == 1


def test_append_batch_rolls_back_all_rows_when_later_insert_fails(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        with pytest.raises(ValueError, match="Missing required"):
            store.append_batch([
                ("article", article_record()),
                ("event", {"event_id": "EVT-INCOMPLETE"}),
            ])
        assert store.count("article") == 0
        assert store.count("event") == 0
        assert store.connection.in_transaction is False


def test_append_batch_rejects_nested_transaction_without_writing(tmp_path):
    with open_store(tmp_path / "events.sqlite") as store:
        store._writer.begin()
        with pytest.raises(RuntimeError, match="existing transaction"):
            store.append_batch([("article", article_record())])
        store._writer.rollback_batch()
        assert store.count("article") == 0

def test_v2_schema_has_t06_review_relationship_and_decision_ledgers(tmp_path):
    with open_store(tmp_path / "v2.sqlite") as store:
        tables = {
            row["name"]
            for row in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert {
            "event_update_t06_identity",
            "event_update_review",
            "event_update_review_decision",
            "update_decision",
            "update_record_status_decision",
            "update_relationship_decision",
            "update_evidence",
        } <= tables
        review_columns = {
            row["name"]
            for row in store.connection.execute("PRAGMA table_info(event_update_review)")
        }
        assert {"review_reason", "time_issue", "transition_classification"} <= review_columns
        assert store.connection.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()["value"] == "8"


def test_schema_meta_is_immutable(tmp_path):
    with open_store(tmp_path / "schema-meta.sqlite") as store:
        with pytest.raises(sqlite3.IntegrityError, match="append-only table: schema_meta"):
            _external_connection(store).execute("UPDATE schema_meta SET value='999' WHERE key='schema_version'")
        _external_connection(store).rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only table: schema_meta"):
            _external_connection(store).execute("DELETE FROM schema_meta WHERE key='schema_version'")
        _external_connection(store).rollback()
        assert store.connection.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()["value"] == "8"


def test_unversioned_nonempty_database_is_rejected_before_ddl(tmp_path):
    path = tmp_path / "unversioned.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE legacy_data (id TEXT PRIMARY KEY)")
    connection.commit()
    before = connection.execute(
        "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
    ).fetchall()
    connection.close()

    with pytest.raises(RuntimeError, match="Unversioned non-empty"):
        open_store(path)

    connection = sqlite3.connect(path)
    after = connection.execute(
        "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
    ).fetchall()
    connection.close()
    assert after == before


def test_t06_append_only_triggers_protect_review_and_relationship_ledgers(tmp_path):
    with open_store(tmp_path / "v2.sqlite") as store:
        trigger_names = {
            row["name"]
            for row in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            )
        }
        assert "event_update_review_no_update" in trigger_names
        assert "update_relationship_decision_no_delete" in trigger_names

from event_store_t06 import T06Ledger as _T06Ledger


class T06Ledger(_T06Ledger):
    """Test adapter maps legacy fixture labels through the production registry API."""
    def __init__(self, store):
        self._fixture_store = store
        super().__init__(store, actor_id=TEST_HUMAN)

    def _fixture_transition_keys(self, event_id, family_label, state_label, created_at):
        path_hash = hashlib.sha256(family_label.encode("utf-8")).hexdigest()[:16]
        path_id = "test-path-" + path_hash
        registry = TransitionRegistry(self._fixture_store)
        registry.register_path(
            path_id=path_id, subject_type="test_subject", canonical_fact_path=family_label,
            normalization_version="test-path-v1", rationale="Synthetic test fixture path",
            actor_id="test:human", created_at="2026-12-05T00:00:00Z",
        )
        return registry.derive_keys(
            event_id=event_id, path_id=path_id, subject_id="test-subject:" + family_label,
            state_value=state_label, actor_id="test:human", created_at=created_at,
        )

    def record_candidate(self, **kwargs):
        if kwargs.get("transition_classification") == "transition" and kwargs.get("transition_family_key") and kwargs.get("transition_state_key"):
            keys = self._fixture_transition_keys(
                kwargs["event_id"], kwargs["transition_family_key"], kwargs["transition_state_key"], kwargs["created_at"]
            )
            kwargs["transition_family_key"], kwargs["transition_state_key"] = keys.family_key, keys.state_key
        return super().record_candidate(**kwargs)

    def decide_review(self, **kwargs):
        if kwargs.get("resolved_transition_classification") == "transition" and kwargs.get("resolved_transition_family_key") and kwargs.get("resolved_transition_state_key"):
            review = self.db.execute("SELECT event_id FROM event_update_review WHERE review_id=?", (kwargs["review_id"],)).fetchone()
            if review is not None:
                keys = self._fixture_transition_keys(
                    review["event_id"], kwargs["resolved_transition_family_key"],
                    kwargs["resolved_transition_state_key"], kwargs["decided_at"],
                )
                kwargs["resolved_transition_family_key"], kwargs["resolved_transition_state_key"] = keys.family_key, keys.state_key
        return super().decide_review(**kwargs)


def _seed_t06_events(store):
    _seed_candidate_event(store, "EVT-T06", ("ART-T06",))
    _raw(_external_connection(store), """INSERT INTO event_update
        (update_id,event_id,update_type,reported_time,fact_delta_json,
         evidence_article_ids_json,confidence_band,verification_status,ledger_seq)
        VALUES ('UPD-PARENT','EVT-T06','substantive_update','2026-12-04T08:00:00Z',
                '{}','[]','medium','unverified',?)""", ())
    _external_connection(store).commit()


def test_t06_reaction_cannot_self_assert_verified_status(tmp_path):
    with open_store(tmp_path / "t06-reaction-verification-gate.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1",))
        with pytest.raises(ValueError, match="cannot self-assert verification status"):
            T06Ledger(store).create_reaction(
                update_id="REACTION-VERIFIED", event_id="EVT-CANDIDATE",
                reported_time="2026-12-05T00:00:00Z", fact_delta={"reaction":"confirmed"},
                evidence_article_ids=["ART-C1"], verification_status="verified",
                rationale="Synthetic test", decided_at="2026-12-05T00:01:00Z",
            )
        assert store.count("event_update") == 0


def test_reaction_with_null_related_update_creates_no_relationship_root(tmp_path):
    with open_store(tmp_path / "t06.sqlite") as store:
        _seed_t06_events(store)
        ledger = T06Ledger(store)
        ledger.create_reaction(
            update_id="REACTION-NULL", event_id="EVT-T06",
            reported_time="2026-12-04T09:00:00Z", fact_delta={"stance": "deny"},
            evidence_article_ids=["ART-T06"], related_update_id=None, decided_at="2026-12-04T09:01:00Z",
        )
        assert ledger.relationship_projection("REACTION-NULL") is None
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_evidence WHERE update_id='REACTION-NULL' AND article_id='ART-T06'"
        ).fetchone()[0] == 1
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_relationship_decision WHERE reaction_update_id='REACTION-NULL'"
        ).fetchone()[0] == 0


def test_reaction_root_can_be_explicitly_created_later_then_revoked_to_none(tmp_path):
    with open_store(tmp_path / "t06.sqlite") as store:
        _seed_t06_events(store)
        ledger = T06Ledger(store)
        ledger.create_reaction(
            update_id="REACTION-LATE", event_id="EVT-T06",
            reported_time="2026-12-04T09:00:00Z", fact_delta={"stance": "deny"},
            evidence_article_ids=["ART-T06"], related_update_id=None, decided_at="2026-12-04T09:01:00Z",
        )
        ledger.decide_relationship(
            decision_id="ROOT-LATE", reaction_update_id="REACTION-LATE",
            decision_action="assert", action="retain", related_update_id="UPD-PARENT",
            rationale="Human explicitly establishes context", evidence_article_ids=["ART-T06"],
            decided_at="2026-12-04T09:02:00Z",
        )
        root_projection = ledger.relationship_projection("REACTION-LATE")
        assert root_projection is not None
        assert root_projection["related_update_id"] == "UPD-PARENT"
        ledger.decide_relationship(
            decision_id="REVOKE-ROOT", reaction_update_id="REACTION-LATE",
            decision_action="revoke", action="retain", related_update_id="UPD-PARENT",
            rationale="Withdraw mistaken root", evidence_article_ids=["ART-T06"],
            decided_at="2026-12-04T09:03:00Z",
        )
        assert ledger.relationship_projection("REACTION-LATE") is None


def test_revoke_detach_cannot_resurrect_a_voided_parent(tmp_path):
    with open_store(tmp_path / "t06.sqlite") as store:
        _seed_t06_events(store)
        ledger = T06Ledger(store)
        ledger.create_reaction(
            update_id="REACTION-DETACH", event_id="EVT-T06",
            reported_time="2026-12-04T09:00:00Z", fact_delta={"stance": "deny"},
            evidence_article_ids=["ART-T06"], related_update_id="UPD-PARENT", decided_at="2026-12-04T09:01:00Z",
        )
        ledger.decide_relationship(
            decision_id="DETACH-1", reaction_update_id="REACTION-DETACH",
            decision_action="supersede", action="detach", related_update_id=None,
            rationale="No longer relies on parent", evidence_article_ids=["ART-T06"],
            decided_at="2026-12-04T09:02:00Z",
        )
        ledger.void_update(
            decision_id="VOID-PARENT", update_id="UPD-PARENT",
            rationale="Synthetic system recording error", decided_at="2026-12-04T09:03:00Z",
        )
        with pytest.raises(RuntimeError, match="voided update"):
            ledger.decide_relationship(
                decision_id="REVOKE-DETACH", reaction_update_id="REACTION-DETACH",
                decision_action="revoke", action="detach", related_update_id=None,
                rationale="Must not reconnect", evidence_article_ids=["ART-T06"],
                decided_at="2026-12-04T09:04:00Z",
            )
        detached_projection = ledger.relationship_projection("REACTION-DETACH")
        assert detached_projection is not None
        assert detached_projection["action"] == "detach"
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_relationship_decision WHERE decision_id='REVOKE-DETACH'"
        ).fetchone()[0] == 0


def test_non_human_cannot_create_reaction_relationship_root(tmp_path):
    with open_store(tmp_path / "t06.sqlite") as store:
        _seed_t06_events(store)
        with pytest.raises(ValueError, match="human"):
            T06Ledger(store).create_reaction(
                update_id="REACTION-AI", event_id="EVT-T06",
                reported_time="2026-12-04T09:00:00Z", fact_delta={"stance": "deny"},
                evidence_article_ids=["ART-T06"], related_update_id="UPD-PARENT",
                actor_type="model", decided_at="2026-12-04T09:01:00Z",
            )
        assert store.count("event_update") == 1

def _seed_review_event(store, event_id, article_id):
    store.append("article", article_record(
        article_id,
        canonical_url=f"https://example.org/{article_id}",
        original_url=f"https://example.org/{article_id}",
        content_hash=f"sha256:{article_id}",
        text_fingerprint=f"fp-{article_id}",
    ))
    store.append("event", event_record(event_id))
    store.append("event_article", {
        "relation_id": f"REL-{article_id}",
        "event_id": event_id,
        "article_id": article_id,
        "classification": "new_event",
        "match_confidence": "high",
        "decision_rationale": "Synthetic review evidence linked to this event.",
        "review_status": "reviewed",
        "created_at": "2026-12-04T09:59:00Z",
    })


def test_unmappable_transition_review_requires_reason_and_human_resolution(tmp_path):
    with open_store(tmp_path / "t06-review.sqlite") as store:
        _seed_review_event(store, "EVT-REVIEW", "ART-REVIEW")
        ledger = T06Ledger(store)
        with pytest.raises(ValueError, match="review_reason"):
            ledger.submit_review(
                review_id="REV-BAD", event_id="EVT-REVIEW",
                proposed_update_type="substantive_update", fact_delta={"status":"closed"},
                normalized_fact_delta_hash="hash-close", evidence_article_ids=["ART-REVIEW"],
                review_reason=" ", time_issue="transition_mapping_unresolved",
                created_at="2026-12-04T10:00:00Z",
            )
        ledger.submit_review(
            review_id="REV-1", event_id="EVT-REVIEW",
            proposed_update_type="substantive_update", fact_delta={"status":"closed"},
            normalized_fact_delta_hash="hash-close", evidence_article_ids=["ART-REVIEW"],
            review_reason="Could not resolve canonical checkpoint/fact path",
            time_issue="transition_mapping_unresolved", created_at="2026-12-04T10:00:00Z",
        )
        ledger.decide_review(
            decision_id="REVDEC-1", review_id="REV-1", outcome="approved_new",
            update_id="UPD-REVIEWED", rationale="Human mapped checkpoint X access status",
            evidence_article_ids=["ART-REVIEW"], decided_at="2026-12-04T10:05:00Z",
            resolved_effective_time="2026-12-04", resolved_time_precision="day",
                resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="transition",
            resolved_transition_family_key="EVT-REVIEW|checkpoint-X|access-status",
            resolved_transition_state_key="closed", transition_instance_id=None,
        )
        identity = store.connection.execute(
            "SELECT * FROM event_update_t06_identity WHERE update_id='UPD-REVIEWED'"
        ).fetchone()
        assert identity["transition_family_key"].startswith("tf1:")
        assert identity["transition_state_key"].startswith("ts1:")
        publication = store.connection.execute(
            "SELECT publication_status FROM update_decision WHERE update_id='UPD-REVIEWED'"
        ).fetchone()
        assert publication["publication_status"] == "withheld"


def test_non_transition_review_persists_explicit_classification_and_null_keys(tmp_path):
    with open_store(tmp_path / "t06-review.sqlite") as store:
        _seed_review_event(store, "EVT-NONTRANS", "ART-NONTRANS")
        ledger = T06Ledger(store)
        ledger.submit_review(
            review_id="REV-NON", event_id="EVT-NONTRANS",
            proposed_update_type="substantive_update", fact_delta={"meeting":"held"},
            normalized_fact_delta_hash="hash-meeting", evidence_article_ids=["ART-NONTRANS"],
            review_reason="Human classified this as an ordinary non-transition fact",
            time_issue="other", transition_classification="non_transition",
            created_at="2026-12-04T10:00:00Z",
        )
        ledger.decide_review(
            decision_id="REVDEC-NON", review_id="REV-NON", outcome="approved_new",
            update_id="UPD-NONTRANS", rationale="Not a state transition",
            evidence_article_ids=["ART-NONTRANS"], decided_at="2026-12-04T10:05:00Z",
            resolved_effective_time="2026-12-04", resolved_time_precision="day",
                resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="non_transition",
        )
        row = store.connection.execute(
            "SELECT * FROM event_update_t06_identity WHERE update_id='UPD-NONTRANS'"
        ).fetchone()
        assert row["transition_classification"] == "non_transition"
        assert row["transition_family_key"] is None
        assert row["transition_state_key"] is None


def test_terminal_review_outcome_cannot_be_superseded(tmp_path):
    with open_store(tmp_path / "t06-review.sqlite") as store:
        _seed_review_event(store, "EVT-TERM", "ART-TERM")
        ledger = T06Ledger(store)
        ledger.submit_review(
            review_id="REV-TERM", event_id="EVT-TERM",
            proposed_update_type="substantive_update", fact_delta={"status":"closed"},
            normalized_fact_delta_hash="hash-1", evidence_article_ids=["ART-TERM"],
            review_reason="Need review", time_issue="missing",
            created_at="2026-12-04T10:00:00Z",
        )
        ledger.decide_review(
            decision_id="REVDEC-TERM-1", review_id="REV-TERM", outcome="rejected",
            rationale="Insufficient evidence", evidence_article_ids=["ART-TERM"],
            decided_at="2026-12-04T10:05:00Z",
        )
        with pytest.raises(ValueError, match="Terminal"):
            ledger.decide_review(
                decision_id="REVDEC-TERM-2", review_id="REV-TERM", outcome="needs_more_evidence",
                rationale="Try again", evidence_article_ids=["ART-TERM"],
                decided_at="2026-12-04T10:06:00Z",
            )

def test_publication_revoke_rejected_when_it_would_restore_published_voided_record(tmp_path):
    with open_store(tmp_path / "t06-publication.sqlite") as store:
        _seed_t06_events(store)
        ledger = T06Ledger(store)
        ledger.publish(
            decision_id="PUB-1", update_id="UPD-PARENT", publication_status="published",
            rationale="First publication", decided_at="2026-12-04T10:00:00Z",
        )
        ledger.publish(
            decision_id="PUB-2", update_id="UPD-PARENT", publication_status="withheld",
            rationale="Temporarily withhold", decided_at="2026-12-04T10:01:00Z",
        )
        ledger.void_update(
            decision_id="VOID-1", update_id="UPD-PARENT",
            rationale="Synthetic recording error", decided_at="2026-12-04T10:02:00Z",
        )
        with pytest.raises(ValueError, match="restore published"):
            ledger.revoke_publication(
                decision_id="PUB-REVOKE", update_id="UPD-PARENT",
                rationale="Would restore prior published assertion",
                decided_at="2026-12-04T10:03:00Z",
            )
        publication_projection = ledger.publication_projection("UPD-PARENT")
        assert publication_projection is not None
        assert publication_projection["publication_status"] == "withheld"
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_decision WHERE decision_id='PUB-REVOKE'"
        ).fetchone()[0] == 0


def test_void_rejected_while_valid_correction_dependency_exists(tmp_path):
    with open_store(tmp_path / "t06-void.sqlite") as store:
        _seed_t06_events(store)
        _raw(_external_connection(store), """INSERT INTO event_update
            (update_id,event_id,update_type,reported_time,fact_delta_json,evidence_article_ids_json,
             confidence_band,verification_status,ledger_seq)
            VALUES ('UPD-CORRECTION','EVT-T06','correction','2026-12-04T10:00:00Z',
                    '{"corrected":true}','[]','high','unverified',?)""", ())
        _raw(_external_connection(store), """INSERT INTO event_update_t06_identity
            (update_id,time_precision,normalized_fact_delta_hash,transition_classification,target_update_id,ledger_seq)
            VALUES ('UPD-CORRECTION','day','correction-hash','non_transition','UPD-PARENT',?)""", ())
        _external_connection(store).commit()
        with pytest.raises(ValueError, match="correction/retraction dependency"):
            T06Ledger(store).void_update(
                decision_id="VOID-PARENT", update_id="UPD-PARENT",
                rationale="Must be blocked", decided_at="2026-12-04T10:05:00Z",
            )
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_record_status_decision WHERE update_id='UPD-PARENT'"
        ).fetchone()[0] == 0

def test_generic_append_cannot_bypass_t06_or_a1_operation_gates(tmp_path):
    with open_store(tmp_path / "generic-write-guard.sqlite") as store:
        for table in (
            "event_update", "event_update_t06_identity", "event_update_review",
            "event_update_review_evidence", "event_update_review_decision",
            "update_decision", "update_record_status_decision",
            "update_relationship_decision", "update_evidence", "event_operation",
        ):
            with pytest.raises(ValueError, match="controlled by T06/A1"):
                store.append(table, {})
        with pytest.raises(ValueError, match="generic append_batch"):
            store.append_batch([("event_operation", {})])
        assert not store.connection.in_transaction
        assert store.count("event_update") == 0
        assert store.connection.execute("SELECT COUNT(*) FROM event_operation").fetchone()[0] == 0


def test_v2_database_reopen_validates_schema_without_changing_version(tmp_path):
    path = tmp_path / "reopen.sqlite"
    with open_store(path) as first:
        assert first.connection.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()["value"] == "8"
    with open_store(path) as second:
        assert second.integrity_check() == "ok"
        assert second.foreign_key_check() == []
        assert second.connection.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()["value"] == "8"


def test_malformed_v8_schema_is_rejected_before_repair_ddl(tmp_path):
    path = tmp_path / "malformed.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    connection.execute("INSERT INTO schema_meta(key,value) VALUES ('schema_version','8')")
    connection.execute("CREATE TABLE article (article_id TEXT PRIMARY KEY)")
    connection.commit()
    before = connection.execute(
        "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
    ).fetchall()
    connection.close()
    with pytest.raises(RuntimeError, match="Malformed schema v8"):
        open_store(path)
    connection = sqlite3.connect(path)
    after = connection.execute(
        "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
    ).fetchall()
    connection.close()
    assert after == before

def _seed_candidate_event(store, event_id="EVT-CANDIDATE", article_ids=("ART-C1","ART-C2","ART-C3","ART-C4")):
    if store.connection.execute("SELECT 1 FROM actor WHERE actor_id='test:bootstrap'").fetchone() is None:
        store.register_actor(actor_id="test:bootstrap", actor_type="system", display_label="Synthetic test bootstrap", created_at="2026-12-05T00:00:00Z")
    if store.connection.execute("SELECT 1 FROM actor WHERE actor_id='test:human'").fetchone() is None:
        store.register_actor(actor_id="test:human", actor_type="human", display_label="Synthetic test reviewer", created_at="2026-12-05T00:00:00Z", created_by_actor_id="test:bootstrap")
    store.append("event", event_record(event_id))
    for index, article_id in enumerate(article_ids):
        store.append("article", article_record(
            article_id,
            canonical_url=f"https://example.org/{article_id}",
            original_url=f"https://example.org/{article_id}",
            content_hash=f"sha256:{article_id}",
            text_fingerprint=f"fp-{article_id}",
        ))
        store.append("event_article", {
            "relation_id": f"REL-{article_id}",
            "event_id": event_id,
            "article_id": article_id,
            "classification": "new_event",
            "match_confidence": "high",
            "decision_rationale": "Synthetic candidate evidence linked to event.",
            "review_status": "reviewed",
            "created_at": f"2026-12-04T08:0{index}:00Z",
        })


def _record_transition(ledger, *, update_id, review_id, state, day, article_id,
                       instance_id=None):
    return ledger.record_candidate(
        update_id=update_id, review_id=review_id, event_id="EVT-CANDIDATE",
        update_type="substantive_update", effective_time=day, time_precision="day",
        source_timezone="Asia/Phnom_Penh",
        fact_delta={"checkpoint":"X","status":state},
        normalized_fact_delta_hash=f"hash-{state}-{day}",
        evidence_article_ids=[article_id], reported_time=f"{day}T10:00:00Z",
        created_at=f"{day}T10:05:00Z", transition_classification="transition",
        transition_family_key="EVT-CANDIDATE|checkpoint-X|access-status",
        transition_state_key=state, transition_instance_id=instance_id,
    )


def test_t06_caller_cannot_mint_transition_instance_id(tmp_path):
    with open_store(tmp_path / "t06-no-forged-instance.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        with pytest.raises(ValueError, match="existing human-approved occurrence"):
            _record_transition(
                ledger, update_id="UPD-FORGED", review_id="REV-FORGED",
                state="closed", day="2026-12-01", article_id="ART-C1",
                instance_id="CALLER-INVENTED-ID",
            )
        assert store.count("event_update") == 0
        assert store.connection.execute("SELECT COUNT(*) FROM event_update_review").fetchone()[0] == 0


def test_t06_rejects_ambiguous_and_nonexistent_local_hours():
    with pytest.raises(ValueError, match="ambiguous"):
        T06Ledger._time_interval("2026-11-01T01", "hour", "America/New_York")
    with pytest.raises(ValueError, match="nonexistent"):
        T06Ledger._time_interval("2026-03-08T02", "hour", "America/New_York")


def test_t06_close_open_close_day_precision_routes_third_transition_to_review(tmp_path):
    with open_store(tmp_path / "t06-transition.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        first = _record_transition(
            ledger, update_id="UPD-CLOSE-1", review_id="REV-CLOSE-1",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )
        second = _record_transition(
            ledger, update_id="UPD-OPEN", review_id="REV-OPEN",
            state="open", day="2026-12-02", article_id="ART-C2",
        )
        third = _record_transition(
            ledger, update_id="UPD-CLOSE-2", review_id="REV-CLOSE-2",
            state="closed", day="2026-12-03", article_id="ART-C3",
        )
        assert first["action"] == "created"
        assert second["action"] == "created"
        assert third == {
            "action":"manual_review", "review_id":"REV-CLOSE-2",
            "reason":"insufficient_time_to_distinguish_transitions",
        }
        assert store.count("event_update") == 2
        review = store.connection.execute(
            "SELECT * FROM event_update_review WHERE review_id='REV-CLOSE-2'"
        ).fetchone()
        assert review["transition_family_key"].startswith("tf1:")
        assert review["transition_state_key"].startswith("ts1:")
        assert review["time_precision"] == "day"


def test_t06_caller_hash_cannot_alias_different_fact_deltas(tmp_path):
    with open_store(tmp_path / "t06-caller-hash.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        common = {
            "event_id": "EVT-CANDIDATE", "update_type": "substantive_update",
            "effective_time": "2026-12-01", "time_precision": "day",
            "source_timezone": "Asia/Phnom_Penh", "normalized_fact_delta_hash": "same-caller-hash",
            "evidence_article_ids": ["ART-C1"], "reported_time": "2026-12-01T10:00:00Z",
            "created_at": "2026-12-01T10:05:00Z", "transition_classification": "non_transition",
        }
        first = ledger.record_candidate(
            update_id="UPD-HASH-A", review_id="REV-HASH-A", fact_delta={"status":"closed"}, **common
        )
        second = ledger.record_candidate(
            update_id="UPD-HASH-B", review_id="REV-HASH-B", fact_delta={"status":"open"},
            **{**common, "evidence_article_ids": ["ART-C2"]},
        )
        assert first["action"] == "created"
        assert second["action"] == "created"
        hashes = store.connection.execute(
            "SELECT normalized_fact_delta_hash FROM event_update_t06_identity "
            "WHERE update_id IN ('UPD-HASH-A','UPD-HASH-B') ORDER BY update_id"
        ).fetchall()
        assert hashes[0][0] != hashes[1][0]


def test_t06_exact_transition_duplicate_adds_evidence_without_new_update(tmp_path):
    with open_store(tmp_path / "t06-exact.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        first = _record_transition(
            ledger, update_id="UPD-CLOSE", review_id="REV-CLOSE",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )
        duplicate = _record_transition(
            ledger, update_id="UPD-DUPLICATE", review_id="REV-DUPLICATE",
            state="closed", day="2026-12-01", article_id="ART-C2",
        )
        assert first["action"] == "created"
        assert duplicate == {"action":"merged_evidence","update_id":"UPD-CLOSE"}
        assert store.count("event_update") == 1
        evidence = store.connection.execute(
            "SELECT article_id FROM update_evidence WHERE update_id='UPD-CLOSE' ORDER BY article_id"
        ).fetchall()
        assert [row["article_id"] for row in evidence] == ["ART-C1","ART-C2"]


def test_t06_approved_recurrence_requires_instance_id_and_later_evidence_attaches(tmp_path):
    with open_store(tmp_path / "t06-recurrence.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        _record_transition(
            ledger, update_id="UPD-CLOSE-1", review_id="REV-CLOSE-1",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )
        _record_transition(
            ledger, update_id="UPD-OPEN", review_id="REV-OPEN",
            state="open", day="2026-12-02", article_id="ART-C2",
        )
        routed = _record_transition(
            ledger, update_id="UPD-CLOSE-2", review_id="REV-CLOSE-2",
            state="closed", day="2026-12-03", article_id="ART-C3",
        )
        assert routed["action"] == "manual_review"
        with pytest.raises(ValueError, match="unique transition_instance_id"):
            ledger.decide_review(
                decision_id="REVDEC-NO-INSTANCE", review_id="REV-CLOSE-2",
                outcome="approved_new", update_id="UPD-CLOSE-2",
                rationale="A distinct later closure", evidence_article_ids=["ART-C3"],
                decided_at="2026-12-04T10:00:00Z",
                resolved_effective_time="2026-12-03", resolved_time_precision="day",
                resolved_source_timezone="Asia/Phnom_Penh",
                resolved_transition_classification="transition",
                resolved_transition_family_key="EVT-CANDIDATE|checkpoint-X|access-status",
                resolved_transition_state_key="closed",
            )
        ledger.decide_review(
            decision_id="REVDEC-INSTANCE", review_id="REV-CLOSE-2",
            outcome="approved_new", update_id="UPD-CLOSE-2",
            rationale="Evidence establishes a distinct recurrence",
            evidence_article_ids=["ART-C3"], decided_at="2026-12-04T10:01:00Z",
            resolved_effective_time="2026-12-03", resolved_time_precision="day",
            resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="transition",
            resolved_transition_family_key="EVT-CANDIDATE|checkpoint-X|access-status",
            resolved_transition_state_key="closed",
            transition_instance_id="INSTANCE-CLOSE-2",
        )
        later = _record_transition(
            ledger, update_id="UPD-LATER", review_id="REV-LATER",
            state="closed", day="2026-12-03", article_id="ART-C4",
            instance_id="INSTANCE-CLOSE-2",
        )
        assert later == {"action":"merged_evidence","update_id":"UPD-CLOSE-2"}
        assert store.count("event_update") == 3
        evidence = store.connection.execute(
            "SELECT article_id FROM update_evidence WHERE update_id='UPD-CLOSE-2'"
        ).fetchall()
        assert {row["article_id"] for row in evidence} == {"ART-C3","ART-C4"}


def test_t06_unmappable_transition_is_held_for_review_not_exact_merged(tmp_path):
    with open_store(tmp_path / "t06-unmapped.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        result = ledger.record_candidate(
            update_id="UPD-UNMAPPED", review_id="REV-UNMAPPED",
            event_id="EVT-CANDIDATE", update_type="substantive_update",
            effective_time="2026-12-01", time_precision="day",
            source_timezone="Asia/Phnom_Penh", fact_delta={"status":"closed"},
            normalized_fact_delta_hash="same-hash", evidence_article_ids=["ART-C1"],
            reported_time="2026-12-01T10:00:00Z", created_at="2026-12-01T10:05:00Z",
            transition_classification="transition",
        )
        assert result["action"] == "manual_review"
        assert store.count("event_update") == 0
        row = store.connection.execute(
            "SELECT transition_classification,time_issue,review_reason FROM event_update_review"
        ).fetchone()
        assert row["transition_classification"] == "unresolved"
        assert row["time_issue"] == "transition_mapping_unresolved"
        assert row["review_reason"]


def test_t06_non_transition_exact_match_uses_explicit_null_transition_keys(tmp_path):
    with open_store(tmp_path / "t06-non-transition.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        kwargs = {
            "event_id":"EVT-CANDIDATE", "update_type":"substantive_update",
            "effective_time":"2026-12-01", "time_precision":"day",
            "source_timezone":"Asia/Phnom_Penh", "fact_delta":{"meeting":"held"},
            "normalized_fact_delta_hash":"meeting-held", "reported_time":"2026-12-01T10:00:00Z",
            "created_at":"2026-12-01T10:05:00Z", "transition_classification":"non_transition",
        }
        first = ledger.record_candidate(
            update_id="UPD-MEETING-1", review_id="REV-MEETING-1",
            evidence_article_ids=["ART-C1"], **kwargs,
        )
        duplicate = ledger.record_candidate(
            update_id="UPD-MEETING-2", review_id="REV-MEETING-2",
            evidence_article_ids=["ART-C2"], **kwargs,
        )
        assert first["action"] == "created"
        assert duplicate == {"action":"merged_evidence","update_id":"UPD-MEETING-1"}
        identity = store.connection.execute(
            "SELECT transition_classification,transition_family_key,transition_state_key "
            "FROM event_update_t06_identity WHERE update_id='UPD-MEETING-1'"
        ).fetchone()
        assert identity["transition_classification"] == "non_transition"
        assert identity["transition_family_key"] is None
        assert identity["transition_state_key"] is None

def test_t06_candidate_exact_identity_keeps_different_source_timezones_separate(tmp_path):
    with open_store(tmp_path / "t06-timezone-candidate-identity.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2", "ART-C3"))
        ledger = T06Ledger(store)
        common = {
            "event_id": "EVT-CANDIDATE", "update_type": "substantive_update",
            "effective_time": "2026-12-01", "time_precision": "day",
            "fact_delta": {"status": "held"}, "normalized_fact_delta_hash": "caller-hash",
            "reported_time": "2026-12-01T10:00:00Z", "created_at": "2026-12-01T10:05:00Z",
            "transition_classification": "non_transition",
        }
        first = ledger.record_candidate(
            update_id="UPD-TZ-PNH", review_id="REV-TZ-PNH",
            source_timezone="Asia/Phnom_Penh", evidence_article_ids=["ART-C1"], **common,
        )
        distinct_timezone = ledger.record_candidate(
            update_id="UPD-TZ-UTC", review_id="REV-TZ-UTC",
            source_timezone="UTC", evidence_article_ids=["ART-C2"], **common,
        )
        same_timezone = ledger.record_candidate(
            update_id="UPD-TZ-PNH-DUP", review_id="REV-TZ-PNH-DUP",
            source_timezone="Asia/Phnom_Penh", evidence_article_ids=["ART-C3"], **common,
        )
        assert first["action"] == "created"
        assert distinct_timezone["action"] == "created"
        assert same_timezone == {"action": "merged_evidence", "update_id": "UPD-TZ-PNH"}
        assert store.count("event_update") == 2
        rows = store.connection.execute(
            "SELECT update_id,source_timezone FROM event_update_t06_identity ORDER BY update_id"
        ).fetchall()
        assert [(row["update_id"], row["source_timezone"]) for row in rows] == [
            ("UPD-TZ-PNH", "Asia/Phnom_Penh"), ("UPD-TZ-UTC", "UTC")
        ]


def test_t06_review_approval_duplicate_guard_includes_resolved_timezone(tmp_path):
    with open_store(tmp_path / "t06-timezone-approval-identity.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        common = {
            "event_id": "EVT-CANDIDATE", "proposed_update_type": "substantive_update",
            "fact_delta": {"status": "held"}, "normalized_fact_delta_hash": "same-fact",
            "review_reason": "Timezone identity regression", "time_issue": "other",
            "effective_time": "2026-12-01", "time_precision": "day",
            "transition_classification": "non_transition", "created_at": "2026-12-01T08:00:00Z",
        }
        ledger.submit_review(
            review_id="REV-TZ-APPROVE-PNH", source_timezone="Asia/Phnom_Penh",
            evidence_article_ids=["ART-C1"], **common,
        )
        ledger.submit_review(
            review_id="REV-TZ-APPROVE-UTC", source_timezone="UTC",
            evidence_article_ids=["ART-C2"], **common,
        )
        for review_id, decision_id, update_id, article_id, zone in (
            ("REV-TZ-APPROVE-PNH", "DEC-TZ-PNH", "UPD-TZ-PNH", "ART-C1", "Asia/Phnom_Penh"),
            ("REV-TZ-APPROVE-UTC", "DEC-TZ-UTC", "UPD-TZ-UTC", "ART-C2", "UTC"),
        ):
            ledger.decide_review(
                decision_id=decision_id, review_id=review_id, outcome="approved_new",
                update_id=update_id, rationale="Distinct source timezone is part of the identity",
                evidence_article_ids=[article_id], decided_at="2026-12-02T08:00:00Z",
                resolved_effective_time="2026-12-01", resolved_time_precision="day",
                resolved_source_timezone=zone, resolved_transition_classification="non_transition",
            )
        assert store.count("event_update") == 2
        rows = store.connection.execute(
            "SELECT update_id,source_timezone FROM event_update_t06_identity ORDER BY update_id"
        ).fetchall()
        assert [(row["update_id"], row["source_timezone"]) for row in rows] == [
            ("UPD-TZ-PNH", "Asia/Phnom_Penh"), ("UPD-TZ-UTC", "UTC")
        ]


def test_t06_transition_instance_id_requires_matching_source_timezone(tmp_path):
    with open_store(tmp_path / "t06-timezone-instance-identity.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        _record_transition(
            ledger, update_id="UPD-TZ-CLOSE-1", review_id="REV-TZ-CLOSE-1",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )
        _record_transition(
            ledger, update_id="UPD-TZ-OPEN", review_id="REV-TZ-OPEN",
            state="open", day="2026-12-02", article_id="ART-C2",
        )
        routed = _record_transition(
            ledger, update_id="UPD-TZ-CLOSE-2", review_id="REV-TZ-CLOSE-2",
            state="closed", day="2026-12-03", article_id="ART-C3",
        )
        assert routed["action"] == "manual_review"
        ledger.decide_review(
            decision_id="DEC-TZ-CLOSE-2", review_id="REV-TZ-CLOSE-2",
            outcome="approved_new", update_id="UPD-TZ-CLOSE-2",
            rationale="A distinct later recurrence", evidence_article_ids=["ART-C3"],
            decided_at="2026-12-04T10:00:00Z",
            resolved_effective_time="2026-12-03", resolved_time_precision="day",
            resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="transition",
            resolved_transition_family_key="EVT-CANDIDATE|checkpoint-X|access-status",
            resolved_transition_state_key="closed",
            transition_instance_id="INSTANCE-CLOSE-2",
        )
        with pytest.raises(ValueError, match="exact approved recurrence key"):
            ledger.record_candidate(
                update_id="UPD-TZ-CLOSE-2-WRONG-ZONE", review_id="REV-TZ-CLOSE-2-WRONG-ZONE",
                event_id="EVT-CANDIDATE", update_type="substantive_update",
                effective_time="2026-12-03", time_precision="day", source_timezone="UTC",
                fact_delta={"checkpoint": "X", "status": "closed"}, normalized_fact_delta_hash="ignored",
                evidence_article_ids=["ART-C4"], reported_time="2026-12-03T10:00:00Z",
                created_at="2026-12-03T10:05:00Z", transition_classification="transition",
                transition_family_key="EVT-CANDIDATE|checkpoint-X|access-status",
                transition_state_key="closed", transition_instance_id="INSTANCE-CLOSE-2",
            )
        assert store.count("event_update") == 3


def test_t06_needs_more_evidence_can_only_advance_with_new_linked_evidence(tmp_path):
    with open_store(tmp_path / "t06-more-evidence.sqlite") as store:
        _seed_review_event(store, "EVT-MORE", "ART-MORE-1")
        store.append("article", article_record(
            "ART-MORE-2", canonical_url="https://example.org/ART-MORE-2",
            original_url="https://example.org/ART-MORE-2",
            content_hash="sha256:ART-MORE-2", text_fingerprint="fp-ART-MORE-2",
        ))
        store.append("event_article", {
            "relation_id":"REL-ART-MORE-2", "event_id":"EVT-MORE",
            "article_id":"ART-MORE-2", "classification":"duplicate",
            "match_confidence":"high", "decision_rationale":"Second synthetic source",
            "review_status":"reviewed", "created_at":"2026-12-04T10:00:00Z",
        })
        ledger = T06Ledger(store)
        ledger.submit_review(
            review_id="REV-MORE", event_id="EVT-MORE",
            proposed_update_type="substantive_update", fact_delta={"status":"closed"},
            normalized_fact_delta_hash="hash-more", evidence_article_ids=["ART-MORE-1"],
            review_reason="Need an additional independent source", time_issue="other",
            transition_classification="non_transition", created_at="2026-12-04T10:01:00Z",
        )
        ledger.decide_review(
            decision_id="REVDEC-MORE-1", review_id="REV-MORE",
            outcome="needs_more_evidence", rationale="One source is insufficient",
            evidence_article_ids=["ART-MORE-1"], decided_at="2026-12-04T10:02:00Z",
        )
        with pytest.raises(ValueError, match="newly appended evidence"):
            ledger.decide_review(
                decision_id="REVDEC-MORE-2-BAD", review_id="REV-MORE",
                outcome="approved_new", update_id="UPD-MORE",
                rationale="No new evidence", evidence_article_ids=["ART-MORE-1"],
                decided_at="2026-12-04T10:03:00Z",
                resolved_effective_time="2026-12-04", resolved_time_precision="day",
                resolved_source_timezone="Asia/Phnom_Penh",
                resolved_transition_classification="non_transition",
            )
        ledger.submit_review(
            review_id="REV-MORE-RESCAN", event_id="EVT-MORE",
            proposed_update_type="substantive_update", fact_delta={"status":"closed"},
            normalized_fact_delta_hash="hash-more", evidence_article_ids=["ART-MORE-2"],
            review_reason="Need an additional independent source", time_issue="other",
            transition_classification="non_transition", created_at="2026-12-04T10:03:30Z",
        )
        ledger.decide_review(
            decision_id="REVDEC-MORE-2", review_id="REV-MORE",
            outcome="approved_new", update_id="UPD-MORE",
            rationale="Second linked source now available", evidence_article_ids=["ART-MORE-1", "ART-MORE-2"],
            decided_at="2026-12-04T10:04:00Z",
            resolved_effective_time="2026-12-04", resolved_time_precision="day",
            resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="non_transition",
        )
        chain = store.connection.execute(
            "SELECT decision_action,outcome,previous_decision_id FROM event_update_review_decision "
            "WHERE review_id='REV-MORE' ORDER BY rowid"
        ).fetchall()
        assert [row["outcome"] for row in chain] == ["needs_more_evidence","approved_new"]
        assert chain[1]["decision_action"] == "supersede"
        assert chain[1]["previous_decision_id"] == "REVDEC-MORE-1"


def test_t06_merge_into_existing_requires_same_event_and_appends_evidence(tmp_path):
    with open_store(tmp_path / "t06-review-merge.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1","ART-C2"))
        ledger = T06Ledger(store)
        created = ledger.record_candidate(
            update_id="UPD-EXISTING", review_id="REV-EXISTING",
            event_id="EVT-CANDIDATE", update_type="substantive_update",
            effective_time="2026-12-01", time_precision="day",
            source_timezone="Asia/Phnom_Penh", fact_delta={"meeting":"held"},
            normalized_fact_delta_hash="hash-existing", evidence_article_ids=["ART-C1"],
            reported_time="2026-12-01T10:00:00Z", created_at="2026-12-01T10:05:00Z",
            transition_classification="non_transition",
        )
        assert created["action"] == "created"
        ledger.submit_review(
            review_id="REV-MERGE", event_id="EVT-CANDIDATE",
            proposed_update_type="substantive_update", fact_delta={"meeting":"held"},
            normalized_fact_delta_hash="hash-existing", evidence_article_ids=["ART-C2"],
            review_reason="Candidate may be same occurrence", time_issue="other",
            transition_classification="non_transition", created_at="2026-12-02T10:00:00Z",
        )
        ledger.decide_review(
            decision_id="REVDEC-MERGE", review_id="REV-MERGE",
            outcome="merged_into_existing", existing_update_id="UPD-EXISTING",
            rationale="Same occurrence; append source provenance",
            evidence_article_ids=["ART-C2"], decided_at="2026-12-02T10:05:00Z",
            resolved_transition_classification="non_transition",
        )
        evidence = store.connection.execute(
            "SELECT article_id FROM update_evidence WHERE update_id='UPD-EXISTING' ORDER BY article_id"
        ).fetchall()
        assert [row["article_id"] for row in evidence] == ["ART-C1","ART-C2"]
        # event_update is append-only: its JSON is the creation-time snapshot.
        # The canonical accumulated provenance is update_evidence.
        legacy_evidence = store.connection.execute(
            "SELECT evidence_article_ids_json FROM event_update WHERE update_id='UPD-EXISTING'"
        ).fetchone()[0]
        assert json.loads(legacy_evidence) == ["ART-C1"]
        decision_evidence = store.connection.execute(
            "SELECT evidence_article_ids_json FROM event_update_review_decision WHERE decision_id='REVDEC-MERGE'"
        ).fetchone()[0]
        assert json.loads(decision_evidence) == ["ART-C2"]


def test_t06_publisher_retraction_is_an_update_with_target_not_publication_revoke(tmp_path):
    with open_store(tmp_path / "t06-retraction.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1","ART-C2"))
        ledger = T06Ledger(store)
        ledger.record_candidate(
            update_id="UPD-ORIGINAL", review_id="REV-ORIGINAL",
            event_id="EVT-CANDIDATE", update_type="substantive_update",
            effective_time="2026-12-01", time_precision="day",
            source_timezone="Asia/Phnom_Penh", fact_delta={"announcement":"made"},
            normalized_fact_delta_hash="hash-original", evidence_article_ids=["ART-C1"],
            reported_time="2026-12-01T10:00:00Z", created_at="2026-12-01T10:05:00Z",
            transition_classification="non_transition",
        )
        ledger.record_candidate(
            update_id="UPD-RETRACTION", review_id="REV-RETRACTION",
            event_id="EVT-CANDIDATE", update_type="retraction",
            effective_time="2026-12-02", time_precision="day",
            source_timezone="Asia/Phnom_Penh", fact_delta={"publisher":"withdraws"},
            normalized_fact_delta_hash="hash-retraction", evidence_article_ids=["ART-C2"],
            reported_time="2026-12-02T10:00:00Z", created_at="2026-12-02T10:05:00Z",
            transition_classification="non_transition", target_update_id="UPD-ORIGINAL",
        )
        retraction = store.connection.execute(
            "SELECT update_type,supersedes_update_id FROM event_update WHERE update_id='UPD-RETRACTION'"
        ).fetchone()
        assert retraction["update_type"] == "retraction"
        assert retraction["supersedes_update_id"] == "UPD-ORIGINAL"
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_decision WHERE update_id='UPD-RETRACTION'"
        ).fetchone()[0] == 1
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_record_status_decision WHERE update_id='UPD-ORIGINAL'"
        ).fetchone()[0] == 0

def test_t06_revoked_relationship_can_only_be_reestablished_by_explicit_successor(tmp_path):
    with open_store(tmp_path / "t06-root-revoke.sqlite") as store:
        _seed_t06_events(store)
        ledger = T06Ledger(store)
        ledger.create_reaction(
            update_id="REACTION-ROOT-REVOKE", event_id="EVT-T06",
            reported_time="2026-12-04T09:00:00Z", fact_delta={"stance":"deny"},
            evidence_article_ids=["ART-T06"], related_update_id="UPD-PARENT",
            decided_at="2026-12-04T09:01:00Z",
        )
        ledger.decide_relationship(
            decision_id="ROOT-REVOKED", reaction_update_id="REACTION-ROOT-REVOKE",
            decision_action="revoke", action="retain", related_update_id="UPD-PARENT",
            rationale="Withdraw mistaken relationship", evidence_article_ids=["ART-T06"],
            decided_at="2026-12-04T09:02:00Z",
        )
        assert ledger.relationship_projection("REACTION-ROOT-REVOKE") is None
        ledger.decide_relationship(
            decision_id="EXPLICIT-REASSERT", reaction_update_id="REACTION-ROOT-REVOKE",
            decision_action="supersede", action="repoint", related_update_id="UPD-PARENT",
            rationale="Explicitly re-establish after prior root was revoked",
            evidence_article_ids=["ART-T06"], decided_at="2026-12-04T09:03:00Z",
        )
        projection = ledger.relationship_projection("REACTION-ROOT-REVOKE")
        assert projection is not None
        assert projection["decision_id"] == "EXPLICIT-REASSERT"

def test_schema_initialization_rolls_back_all_ddl_when_integrity_check_fails(tmp_path, monkeypatch):
    database = tmp_path / "schema-rollback.sqlite"
    monkeypatch.setattr(EventStore, "_integrity_checks_ok", lambda self, connection: False)
    with pytest.raises(RuntimeError, match="integrity checks"):
        open_store(database)
    connection = sqlite3.connect(database)
    objects = connection.execute(
        "SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
    ).fetchall()
    connection.close()
    assert objects == []

def test_relationship_revoke_chain_can_revoke_restored_assertion_and_reassert(tmp_path):
    with open_store(tmp_path / "t06-relationship-revoke-chain.sqlite") as store:
        _seed_t06_events(store)
        ledger = T06Ledger(store)
        ledger.create_reaction(
            update_id="REACTION-CHAIN", event_id="EVT-T06",
            reported_time="2026-12-04T09:00:00Z", fact_delta={"stance": "deny"},
            evidence_article_ids=["ART-T06"], related_update_id="UPD-PARENT",
            decided_at="2026-12-04T09:01:00Z",
        )
        ledger.decide_relationship(
            decision_id="D2-REL", reaction_update_id="REACTION-CHAIN",
            decision_action="supersede", action="detach", related_update_id=None,
            rationale="Detach", evidence_article_ids=["ART-T06"], decided_at="2026-12-04T09:02:00Z",
        )
        ledger.decide_relationship(
            decision_id="D3-REL", reaction_update_id="REACTION-CHAIN",
            decision_action="revoke", action="detach", related_update_id=None,
            rationale="Revoke detach; restore original", evidence_article_ids=["ART-T06"],
            decided_at="2026-12-04T09:03:00Z",
        )
        restored = ledger.relationship_projection("REACTION-CHAIN")
        assert restored is not None and restored["decision_id"] == "RELDEC-REACTION-CHAIN"
        ledger.decide_relationship(
            decision_id="D4-REL", reaction_update_id="REACTION-CHAIN",
            decision_action="revoke", action="retain", related_update_id="UPD-PARENT",
            rationale="Withdraw restored root", evidence_article_ids=["ART-T06"],
            decided_at="2026-12-04T09:04:00Z",
        )
        assert ledger.relationship_projection("REACTION-CHAIN") is None
        ledger.decide_relationship(
            decision_id="D5-REL", reaction_update_id="REACTION-CHAIN",
            decision_action="supersede", action="repoint", related_update_id="UPD-PARENT",
            rationale="Establish a new relationship after full withdrawal",
            evidence_article_ids=["ART-T06"], decided_at="2026-12-04T09:05:00Z",
        )
        current = ledger.relationship_projection("REACTION-CHAIN")
        assert current is not None and current["decision_id"] == "D5-REL"

def test_review_approved_reaction_creates_relationship_root_and_blocks_void_parent(tmp_path):
    with open_store(tmp_path / "t06-review-reaction-root.sqlite") as store:
        _seed_candidate_event(store, "EVT-T06", ("ART-C1",))
        _raw(_external_connection(store), "INSERT INTO event_update (update_id,event_id,update_type,reported_time,fact_delta_json,evidence_article_ids_json,confidence_band,verification_status,ledger_seq) VALUES ('UPD-PARENT','EVT-T06','substantive_update','2026-12-04T08:00:00Z','{}','[]','medium','unverified',?)", ())
        _external_connection(store).commit()
        ledger = T06Ledger(store)
        ledger.submit_review(
            review_id="REV-REACTION", event_id="EVT-T06",
            proposed_update_type="reaction", fact_delta={"stance": "deny"},
            normalized_fact_delta_hash="reaction-hash", evidence_article_ids=["ART-C1"],
            review_reason="Reaction requires human relationship decision",
            time_issue="other", transition_classification="non_transition",
            related_update_id="UPD-PARENT", created_at="2026-12-04T09:00:00Z",
        )
        ledger.decide_review(
            decision_id="REVDEC-REACTION", review_id="REV-REACTION",
            outcome="approved_new", update_id="REACTION-REVIEWED",
            rationale="Approve reaction and its parent relationship",
            evidence_article_ids=["ART-C1"], decided_at="2026-12-04T09:01:00Z",
            resolved_effective_time="2026-12-04T09:00:00Z",
            resolved_time_precision="instant",
            resolved_transition_classification="non_transition",
        )
        projection = ledger.relationship_projection("REACTION-REVIEWED")
        assert projection is not None
        assert projection["related_update_id"] == "UPD-PARENT"
        with pytest.raises(ValueError, match="dependency blocks void"):
            ledger.void_update(
                decision_id="VOID-PARENT-REVIEWED", update_id="UPD-PARENT",
                rationale="Cannot void a valid reaction parent", decided_at="2026-12-04T09:02:00Z",
            )


def test_review_approved_reaction_rejects_void_parent(tmp_path):
    with open_store(tmp_path / "t06-review-reaction-void-parent.sqlite") as store:
        _seed_candidate_event(store, "EVT-T06", ("ART-C1",))
        _raw(_external_connection(store), "INSERT INTO event_update (update_id,event_id,update_type,reported_time,fact_delta_json,evidence_article_ids_json,confidence_band,verification_status,ledger_seq) VALUES ('UPD-PARENT','EVT-T06','substantive_update','2026-12-04T08:00:00Z','{}','[]','medium','unverified',?)", ())
        _external_connection(store).commit()
        ledger = T06Ledger(store)
        ledger.void_update(
            decision_id="VOID-PARENT-FIRST", update_id="UPD-PARENT",
            rationale="Void before review", decided_at="2026-12-04T09:00:00Z",
        )
        ledger.submit_review(
            review_id="REV-REACTION-VOID", event_id="EVT-T06",
            proposed_update_type="reaction", fact_delta={"stance": "deny"},
            normalized_fact_delta_hash="reaction-hash", evidence_article_ids=["ART-C1"],
            review_reason="Reaction review", time_issue="other",
            transition_classification="non_transition", related_update_id="UPD-PARENT",
            created_at="2026-12-04T09:01:00Z",
        )
        with pytest.raises(ValueError, match="voided update"):
            ledger.decide_review(
                decision_id="REVDEC-REACTION-VOID", review_id="REV-REACTION-VOID",
                outcome="approved_new", update_id="REACTION-REVIEWED-VOID",
                rationale="Must reject void parent", evidence_article_ids=["ART-C1"],
                decided_at="2026-12-04T09:02:00Z",
                resolved_effective_time="2026-12-04T09:00:00Z",
                resolved_time_precision="instant",
                resolved_transition_classification="non_transition",
            )


def test_t06_concurrent_exact_candidate_is_serialized_across_200_calls(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    database = tmp_path / "t06-concurrent-candidate.sqlite"
    with open_store(database) as seed:
        _seed_candidate_event(seed, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))

    kwargs = {
        "event_id": "EVT-CANDIDATE",
        "update_type": "substantive_update",
        "effective_time": "2026-12-01",
        "time_precision": "day",
        "source_timezone": "Asia/Phnom_Penh",
        "fact_delta": {"meeting": "held"},
        "normalized_fact_delta_hash": "concurrent-meeting-held",
        "reported_time": "2026-12-01T10:00:00Z",
        "created_at": "2026-12-01T10:05:00Z",
        "transition_classification": "non_transition",
    }

    def worker(worker_id):
        results = []
        with open_store(database) as store:
            ledger = T06Ledger(store)
            for index in range(25):
                result = ledger.record_candidate(
                    update_id=f"UPD-CONCURRENT-{worker_id}-{index}",
                    review_id=f"REV-CONCURRENT-{worker_id}-{index}",
                    evidence_article_ids=[f"ART-C{(index % 2) + 1}"],
                    **kwargs,
                )
                results.append(result["action"])
        return results

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = [action for batch in executor.map(worker, range(8)) for action in batch]

    assert len(results) == 200
    assert results.count("created") == 1
    assert results.count("merged_evidence") == 199
    with open_store(database) as verify:
        updates = verify.connection.execute(
            "SELECT update_id FROM event_update WHERE event_id='EVT-CANDIDATE'"
        ).fetchall()
        assert len(updates) == 1
        evidence = verify.connection.execute(
            "SELECT COUNT(*) FROM update_evidence WHERE update_id=?",
            (updates[0]["update_id"],),
        ).fetchone()[0]
        assert evidence == 2


def test_t06_correction_rejects_voided_target(tmp_path):
    with open_store(tmp_path / "t06-correction-void-target.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        ledger.record_candidate(
            update_id="UPD-ORIGINAL", review_id="REV-ORIGINAL",
            event_id="EVT-CANDIDATE", update_type="substantive_update",
            effective_time="2026-12-01", time_precision="day",
            source_timezone="Asia/Phnom_Penh", fact_delta={"claim": "original"},
            normalized_fact_delta_hash="hash-original", evidence_article_ids=["ART-C1"],
            reported_time="2026-12-01T10:00:00Z", created_at="2026-12-01T10:05:00Z",
            transition_classification="non_transition",
        )
        ledger.void_update(
            decision_id="VOID-ORIGINAL", update_id="UPD-ORIGINAL",
            rationale="Original record invalid", decided_at="2026-12-02T10:00:00Z",
        )
        with pytest.raises(ValueError, match="target is voided"):
            ledger.record_candidate(
                update_id="UPD-CORRECTION", review_id="REV-CORRECTION",
                event_id="EVT-CANDIDATE", update_type="correction",
                effective_time="2026-12-03", time_precision="day",
                source_timezone="Asia/Phnom_Penh", fact_delta={"claim": "corrected"},
                normalized_fact_delta_hash="hash-corrected", evidence_article_ids=["ART-C2"],
                reported_time="2026-12-03T10:00:00Z", created_at="2026-12-03T10:05:00Z",
                transition_classification="non_transition", target_update_id="UPD-ORIGINAL",
            )


def test_t06_only_one_active_correction_or_retraction_per_target(tmp_path):
    with open_store(tmp_path / "t06-single-active-revision.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        ledger.record_candidate(
            update_id="UPD-ORIGINAL", review_id="REV-ORIGINAL",
            event_id="EVT-CANDIDATE", update_type="substantive_update",
            effective_time="2026-12-01", time_precision="day",
            source_timezone="Asia/Phnom_Penh", fact_delta={"claim": "original"},
            normalized_fact_delta_hash="hash-original", evidence_article_ids=["ART-C1"],
            reported_time="2026-12-01T10:00:00Z", created_at="2026-12-01T10:05:00Z",
            transition_classification="non_transition",
        )
        ledger.record_candidate(
            update_id="UPD-CORRECTION-1", review_id="REV-CORRECTION-1",
            event_id="EVT-CANDIDATE", update_type="correction",
            effective_time="2026-12-02", time_precision="day",
            source_timezone="Asia/Phnom_Penh", fact_delta={"claim": "corrected once"},
            normalized_fact_delta_hash="hash-corrected-1", evidence_article_ids=["ART-C2"],
            reported_time="2026-12-02T10:00:00Z", created_at="2026-12-02T10:05:00Z",
            transition_classification="non_transition", target_update_id="UPD-ORIGINAL",
        )
        with pytest.raises(ValueError, match="active correction/retraction"):
            ledger.record_candidate(
                update_id="UPD-CORRECTION-2", review_id="REV-CORRECTION-2",
                event_id="EVT-CANDIDATE", update_type="correction",
                effective_time="2026-12-03", time_precision="day",
                source_timezone="Asia/Phnom_Penh", fact_delta={"claim": "corrected twice"},
                normalized_fact_delta_hash="hash-corrected-2", evidence_article_ids=["ART-C2"],
                reported_time="2026-12-03T10:00:00Z", created_at="2026-12-03T10:05:00Z",
                transition_classification="non_transition", target_update_id="UPD-ORIGINAL",
            )


def test_t06_exact_match_of_voided_update_routes_to_review_not_evidence_merge(tmp_path):
    with open_store(tmp_path / "t06-voided-exact-match.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        kwargs = {
            "event_id": "EVT-CANDIDATE",
            "update_type": "substantive_update",
            "effective_time": "2026-12-01",
            "time_precision": "day",
            "source_timezone": "Asia/Phnom_Penh",
            "fact_delta": {"meeting": "held"},
            "normalized_fact_delta_hash": "hash-voided-exact",
            "reported_time": "2026-12-01T10:00:00Z",
            "created_at": "2026-12-01T10:05:00Z",
            "transition_classification": "non_transition",
        }
        ledger.record_candidate(
            update_id="UPD-VOIDED-ORIGINAL", review_id="REV-ORIGINAL",
            evidence_article_ids=["ART-C1"], **kwargs,
        )
        ledger.void_update(
            decision_id="VOID-EXACT", update_id="UPD-VOIDED-ORIGINAL",
            rationale="Void duplicate source record", decided_at="2026-12-02T10:00:00Z",
        )
        result = ledger.record_candidate(
            update_id="UPD-REPLACEMENT-CANDIDATE", review_id="REV-REPLACEMENT",
            evidence_article_ids=["ART-C2"], **kwargs,
        )
        assert result["action"] == "manual_review"
        assert result["reason"] == "other"
        assert store.connection.execute(
            "SELECT COUNT(*) FROM event_update WHERE event_id='EVT-CANDIDATE'"
        ).fetchone()[0] == 1
        review = store.connection.execute(
            "SELECT related_update_id,replaces_voided_update_id FROM event_update_review WHERE review_id='REV-REPLACEMENT'"
        ).fetchone()
        assert review["related_update_id"] is None
        assert review["replaces_voided_update_id"] == "UPD-VOIDED-ORIGINAL"
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_evidence WHERE update_id='UPD-VOIDED-ORIGINAL' AND article_id='ART-C2'"
        ).fetchone()[0] == 0


def test_t06_repeated_scans_group_review_and_deduplicate_evidence(tmp_path):
    with open_store(tmp_path / "t06-review-grouping.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        first = ledger.submit_review(
            review_id="REV-GROUP-1", event_id="EVT-CANDIDATE",
            proposed_update_type="substantive_update", fact_delta={"status":"held"},
            normalized_fact_delta_hash="hash-review-group", evidence_article_ids=["ART-C1"],
            review_reason="Repeated candidate scan", time_issue="other",
            transition_classification="non_transition", effective_time="2026-12-01",
            time_precision="day", source_timezone="Asia/Phnom_Penh",
            created_at="2026-12-04T10:00:00Z",
        )
        for index in range(100):
            found = ledger.submit_review(
                review_id=f"REV-GROUP-RESCAN-{index}", event_id="EVT-CANDIDATE",
                proposed_update_type="substantive_update", fact_delta={"status":"held"},
                normalized_fact_delta_hash="hash-review-group",
                evidence_article_ids=["ART-C1" if index % 2 == 0 else "ART-C2"],
                review_reason="Repeated candidate scan", time_issue="other",
                transition_classification="non_transition", effective_time="2026-12-01",
                time_precision="day", source_timezone="Asia/Phnom_Penh",
                created_at=f"2026-12-04T10:{index % 60:02d}:00Z",
            )
            assert found == first
        reviews = store.connection.execute(
            "SELECT COUNT(*) FROM event_update_review WHERE event_id='EVT-CANDIDATE'"
        ).fetchone()[0]
        evidence = store.connection.execute(
            "SELECT article_id FROM event_update_review_evidence WHERE review_id=? ORDER BY article_id",
            (first,),
        ).fetchall()
        assert reviews == 1
        assert [row["article_id"] for row in evidence] == ["ART-C1", "ART-C2"]


def test_t06_approval_requires_and_attaches_all_grouped_review_evidence(tmp_path):
    with open_store(tmp_path / "t06-canonical-review-evidence.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        review_id = ledger.submit_review(
            review_id="REV-EVIDENCE-1", event_id="EVT-CANDIDATE",
            proposed_update_type="substantive_update", fact_delta={"status":"held"},
            normalized_fact_delta_hash="hash-canonical-evidence", evidence_article_ids=["ART-C1"],
            review_reason="Evidence completeness regression", time_issue="other",
            transition_classification="non_transition", effective_time="2026-12-01",
            time_precision="day", source_timezone="Asia/Phnom_Penh",
            created_at="2026-12-04T10:00:00Z",
        )
        assert ledger.submit_review(
            review_id="REV-EVIDENCE-RESCAN", event_id="EVT-CANDIDATE",
            proposed_update_type="substantive_update", fact_delta={"status":"held"},
            normalized_fact_delta_hash="hash-canonical-evidence", evidence_article_ids=["ART-C2"],
            review_reason="Evidence completeness regression", time_issue="other",
            transition_classification="non_transition", effective_time="2026-12-01",
            time_precision="day", source_timezone="Asia/Phnom_Penh",
            created_at="2026-12-04T10:01:00Z",
        ) == review_id
        with pytest.raises(ValueError, match="all accumulated review evidence"):
            ledger.decide_review(
                decision_id="REV-EVIDENCE-INCOMPLETE", review_id=review_id,
                outcome="approved_new", update_id="UPD-EVIDENCE", rationale="Incomplete approval",
                evidence_article_ids=["ART-C1"], decided_at="2026-12-04T10:02:00Z",
                resolved_effective_time="2026-12-01", resolved_time_precision="day",
                resolved_source_timezone="Asia/Phnom_Penh",
                resolved_transition_classification="non_transition",
            )
        assert store.connection.execute(
            "SELECT COUNT(*) FROM event_update WHERE update_id='UPD-EVIDENCE'"
        ).fetchone()[0] == 0
        ledger.decide_review(
            decision_id="REV-EVIDENCE-COMPLETE", review_id=review_id,
            outcome="approved_new", update_id="UPD-EVIDENCE", rationale="Complete approval",
            evidence_article_ids=["ART-C1", "ART-C2"], decided_at="2026-12-04T10:03:00Z",
            resolved_effective_time="2026-12-01", resolved_time_precision="day",
            resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="non_transition",
        )
        attached = store.connection.execute(
            "SELECT article_id FROM update_evidence WHERE update_id='UPD-EVIDENCE' ORDER BY article_id"
        ).fetchall()
        assert [row["article_id"] for row in attached] == ["ART-C1", "ART-C2"]
        legacy_json = store.connection.execute(
            "SELECT evidence_article_ids_json FROM event_update WHERE update_id='UPD-EVIDENCE'"
        ).fetchone()[0]
        assert sorted(json.loads(legacy_json)) == ["ART-C1", "ART-C2"]
        decision_json = store.connection.execute(
            "SELECT evidence_article_ids_json FROM event_update_review_decision WHERE decision_id='REV-EVIDENCE-COMPLETE'"
        ).fetchone()[0]
        assert sorted(json.loads(decision_json)) == ["ART-C1", "ART-C2"]


def test_t06_sql_triggers_reject_active_duplicate_identity_and_nonvoided_replacement(tmp_path):
    with open_store(tmp_path / "t06-sql-trigger-guards.sqlite") as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        created = _record_transition(
            ledger, update_id="UPD-SQL-BASE", review_id="REV-SQL-BASE",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )
        assert created["action"] == "created"
        db = _external_connection(store)
        identity = db.execute(
            "SELECT * FROM event_update_t06_identity WHERE update_id='UPD-SQL-BASE'"
        ).fetchone()
        _raw(db, "INSERT INTO event_update(update_id,event_id,update_type,effective_time,reported_time,"
            "fact_delta_json,evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id,ledger_seq) "
            "VALUES ('UPD-SQL-DUP','EVT-CANDIDATE','substantive_update','2026-12-01','2026-12-01T10:00:00Z',"
            "'{\"checkpoint\":\"X\",\"status\":\"closed\"}','[\"ART-C2\"]',"
            "'high','unverified',NULL,?)", ())
        with pytest.raises(sqlite3.IntegrityError, match="active T06 identity already exists"):
            _raw(db, "INSERT INTO event_update_t06_identity(update_id,time_precision,source_timezone,"
                "normalized_fact_delta_hash,transition_family_key,transition_state_key,transition_instance_id,"
                "transition_classification,target_update_id,related_update_id,replaces_voided_update_id,ledger_seq) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,NULL,?)", ("UPD-SQL-DUP",identity["time_precision"],identity["source_timezone"],
                 identity["normalized_fact_delta_hash"],identity["transition_family_key"],
                 identity["transition_state_key"],identity["transition_instance_id"],
                 identity["transition_classification"],identity["target_update_id"],identity["related_update_id"]))
        with pytest.raises(sqlite3.IntegrityError, match="replaced record is not voided"):
            _raw(db, "INSERT INTO event_update_t06_identity(update_id,time_precision,source_timezone,"
                "normalized_fact_delta_hash,transition_family_key,transition_state_key,transition_instance_id,"
                "transition_classification,target_update_id,related_update_id,replaces_voided_update_id,ledger_seq) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ("UPD-SQL-DUP",identity["time_precision"],identity["source_timezone"],
                 "different-hash",identity["transition_family_key"],
                 ledger._fixture_transition_keys("EVT-CANDIDATE", "EVT-CANDIDATE|checkpoint-X|access-status", "reopened", "2026-12-05T00:00:00Z").state_key,None,
                 identity["transition_classification"],identity["target_update_id"],
                 identity["related_update_id"],"UPD-SQL-BASE"))
        assert db.execute(
            "SELECT COUNT(*) FROM event_update_t06_identity WHERE update_id='UPD-SQL-DUP'"
        ).fetchone()[0] == 0


def test_t06_process_exit_before_commit_rolls_back_partial_evidence_write(tmp_path):
    import subprocess
    import sys

    db_path = tmp_path / "t06-crash-rollback.sqlite"
    with open_store(db_path) as store:
        _seed_candidate_event(store)
        ledger = T06Ledger(store)
        created = _record_transition(
            ledger, update_id="UPD-CRASH-BASE", review_id="REV-CRASH-BASE",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )
        assert created["action"] == "created"
    child_code = (
        "import os,sqlite3,sys; "
        "db=sqlite3.connect(sys.argv[1],isolation_level=None); "
        "db.execute('PRAGMA foreign_keys=ON'); "
        "import event_store_ledger as L; "
        "db.execute('BEGIN IMMEDIATE'); "
        "seq=L.allocate_entry(db,batch_id='crash-batch',entry_type='test.crash',"
        "recorded_at='2026-12-04T12:00:00Z',actor_id='test:human'); "
        "db.execute(\"INSERT INTO update_evidence(update_id,article_id,created_at,ledger_seq) VALUES ('UPD-CRASH-BASE','ART-C2','2026-12-04T12:00:00Z',?)\",(seq,)); "
        "os._exit(73)"
    )
    crashed = subprocess.run([sys.executable, "-c", child_code, str(db_path)], cwd=str(REPO_ROOT), check=False)
    assert crashed.returncode == 73
    with open_store(db_path) as reopened:
        rows = reopened.connection.execute(
            "SELECT article_id FROM update_evidence WHERE update_id='UPD-CRASH-BASE' ORDER BY article_id"
        ).fetchall()
        assert [row["article_id"] for row in rows] == ["ART-C1"]
        # The crashed batch's sequence allocation rolled back with its rows.
        assert reopened.connection.execute(
            "SELECT COUNT(*) FROM ledger_entry WHERE batch_id='crash-batch'"
        ).fetchone()[0] == 0
        assert reopened.connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0] == \
            reopened.connection.execute("SELECT MAX(ledger_seq) FROM ledger_entry").fetchone()[0]
        assert reopened.integrity_check() == "ok"
        assert reopened.foreign_key_check() == []


def test_t06_replacement_chain_uses_voided_tail_and_preserves_audit_links(tmp_path):
    with open_store(tmp_path / "t06-replacement-chain.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2", "ART-C3", "ART-C4"))
        ledger = T06Ledger(store)
        common = {
            "event_id":"EVT-CANDIDATE", "update_type":"substantive_update",
            "effective_time":"2026-12-01", "time_precision":"day",
            "source_timezone":"Asia/Phnom_Penh", "fact_delta":{"meeting":"held"},
            "normalized_fact_delta_hash":"hash-replacement-chain",
            "reported_time":"2026-12-01T10:00:00Z", "created_at":"2026-12-01T10:05:00Z",
            "transition_classification":"non_transition",
        }
        assert ledger.record_candidate(
            update_id="UPD-CHAIN-1", review_id="REV-CHAIN-1",
            evidence_article_ids=["ART-C1"], **common,
        )["action"] == "created"
        ledger.void_update(
            decision_id="VOID-CHAIN-1", update_id="UPD-CHAIN-1",
            rationale="Bad original extraction", decided_at="2026-12-02T10:00:00Z",
        )
        routed = ledger.record_candidate(
            update_id="UPD-CHAIN-2-CANDIDATE", review_id="REV-CHAIN-2",
            evidence_article_ids=["ART-C2"], **common,
        )
        assert routed["action"] == "manual_review"
        review = store.connection.execute(
            "SELECT related_update_id,replaces_voided_update_id FROM event_update_review WHERE review_id=?",
            (routed["review_id"],),
        ).fetchone()
        assert review["related_update_id"] is None
        assert review["replaces_voided_update_id"] == "UPD-CHAIN-1"
        ledger.decide_review(
            decision_id="REVDEC-CHAIN-2", review_id=routed["review_id"],
            outcome="approved_new", update_id="UPD-CHAIN-2",
            rationale="Human approves corrected replacement", evidence_article_ids=["ART-C2"],
            decided_at="2026-12-03T10:00:00Z", resolved_effective_time="2026-12-01",
            resolved_time_precision="day", resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="non_transition",
        )
        ident2 = store.connection.execute(
            "SELECT replaces_voided_update_id FROM event_update_t06_identity WHERE update_id='UPD-CHAIN-2'"
        ).fetchone()[0]
        assert ident2 == "UPD-CHAIN-1"
        decision2 = store.connection.execute(
            "SELECT created_update_id FROM event_update_review_decision WHERE decision_id='REVDEC-CHAIN-2'"
        ).fetchone()[0]
        assert decision2 == "UPD-CHAIN-2"
        assert store.connection.execute(
            "SELECT reported_time FROM event_update WHERE update_id='UPD-CHAIN-2'"
        ).fetchone()[0] == "2026-12-03T10:00:00Z"
        ledger.void_update(
            decision_id="VOID-CHAIN-2", update_id="UPD-CHAIN-2",
            rationale="Second extraction also invalid", decided_at="2026-12-04T10:00:00Z",
        )
        routed3 = ledger.record_candidate(
            update_id="UPD-CHAIN-3-CANDIDATE", review_id="REV-CHAIN-3",
            evidence_article_ids=["ART-C3"], **common,
        )
        assert routed3["action"] == "manual_review"
        tail3 = store.connection.execute(
            "SELECT replaces_voided_update_id FROM event_update_review WHERE review_id=?",
            (routed3["review_id"],),
        ).fetchone()[0]
        assert tail3 == "UPD-CHAIN-2"
        ledger.decide_review(
            decision_id="REVDEC-CHAIN-3", review_id=routed3["review_id"],
            outcome="approved_new", update_id="UPD-CHAIN-3",
            rationale="Human approves next replacement", evidence_article_ids=["ART-C3"],
            decided_at="2026-12-05T10:00:00Z", resolved_effective_time="2026-12-01",
            resolved_time_precision="day", resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="non_transition",
        )
        links = store.connection.execute(
            "SELECT update_id,replaces_voided_update_id FROM event_update_t06_identity WHERE update_id IN ('UPD-CHAIN-1','UPD-CHAIN-2','UPD-CHAIN-3') ORDER BY update_id"
        ).fetchall()
        assert {row["update_id"]:row["replaces_voided_update_id"] for row in links} == {
            "UPD-CHAIN-1":None, "UPD-CHAIN-2":"UPD-CHAIN-1", "UPD-CHAIN-3":"UPD-CHAIN-2"
        }
        # Direct SQL must not be able to create a second successor to the same voided row.
        _raw(_external_connection(store), """INSERT INTO event_update(update_id,event_id,update_type,effective_time,reported_time,
               fact_delta_json,evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id,ledger_seq)
               VALUES ('UPD-CHAIN-DUP-SUCCESSOR','EVT-CANDIDATE','substantive_update','2026-12-01',
               '2026-12-06T10:00:00Z','{\"meeting\":\"held\"}','[\"ART-C4\"]','medium','unverified',NULL,?)""", ())
        approved_identity = store.connection.execute(
            "SELECT * FROM event_update_t06_identity WHERE update_id='UPD-CHAIN-2'"
        ).fetchone()
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed"):
            _raw(_external_connection(store), """INSERT INTO event_update_t06_identity
                   (update_id,time_precision,source_timezone,normalized_fact_delta_hash,
                    transition_family_key,transition_state_key,transition_instance_id,
                    transition_classification,target_update_id,related_update_id,replaces_voided_update_id,ledger_seq)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", ("UPD-CHAIN-DUP-SUCCESSOR",approved_identity["time_precision"],
                 approved_identity["source_timezone"],"different-successor-hash",
                 approved_identity["transition_family_key"],approved_identity["transition_state_key"],
                 approved_identity["transition_instance_id"],approved_identity["transition_classification"],
                 approved_identity["target_update_id"],approved_identity["related_update_id"],"UPD-CHAIN-1"))
        assert store.connection.execute(
            "SELECT COUNT(*) FROM event_update_t06_identity WHERE update_id='UPD-CHAIN-DUP-SUCCESSOR'"
        ).fetchone()[0] == 0


def test_t06_replacement_inherits_transition_instance_after_void_without_collision(tmp_path):
    with open_store(tmp_path / "t06-transition-replacement.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2", "ART-C3", "ART-C4"))
        ledger = T06Ledger(store)
        _record_transition(
            ledger, update_id="UPD-TRANS-CLOSE-1", review_id="REV-TRANS-CLOSE-1",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )
        _record_transition(
            ledger, update_id="UPD-TRANS-OPEN", review_id="REV-TRANS-OPEN",
            state="open", day="2026-12-02", article_id="ART-C2",
        )
        recurrence = _record_transition(
            ledger, update_id="UPD-TRANS-OLD", review_id="REV-TRANS-OLD",
            state="closed", day="2026-12-03", article_id="ART-C3",
        )
        assert recurrence["action"] == "manual_review"
        ledger.decide_review(
            decision_id="REVDEC-TRANS-OLD", review_id=recurrence["review_id"],
            outcome="approved_new", update_id="UPD-TRANS-OLD",
            rationale="Human approves a distinct recurrence",
            evidence_article_ids=["ART-C3"], decided_at="2026-12-03T10:00:00Z",
            resolved_effective_time="2026-12-03", resolved_time_precision="day",
            resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="transition",
            resolved_transition_family_key="EVT-CANDIDATE|checkpoint-X|access-status",
            resolved_transition_state_key="closed", transition_instance_id="INSTANCE-CLOSE-1",
        )
        ledger.void_update(
            decision_id="VOID-TRANS-OLD", update_id="UPD-TRANS-OLD",
            rationale="Invalid original transition", decided_at="2026-12-04T10:00:00Z",
        )
        candidate = _record_transition(
            ledger, update_id="UPD-TRANS-NEW-CANDIDATE", review_id="REV-TRANS-NEW",
            state="closed", day="2026-12-03", article_id="ART-C4",
            instance_id="INSTANCE-CLOSE-1",
        )
        assert candidate["action"] == "manual_review"
        ledger.decide_review(
            decision_id="REVDEC-TRANS-NEW", review_id=candidate["review_id"],
            outcome="approved_new", update_id="UPD-TRANS-NEW",
            rationale="Human approves replacement of the voided recurrence",
            evidence_article_ids=["ART-C4"], decided_at="2026-12-04T10:00:00Z",
            resolved_effective_time="2026-12-03", resolved_time_precision="day",
            resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="transition",
            resolved_transition_family_key="EVT-CANDIDATE|checkpoint-X|access-status",
            resolved_transition_state_key="closed",
        )
        row = store.connection.execute(
            "SELECT transition_instance_id,replaces_voided_update_id FROM event_update_t06_identity WHERE update_id='UPD-TRANS-NEW'"
        ).fetchone()
        assert row["transition_instance_id"] == "INSTANCE-CLOSE-1"
        assert row["replaces_voided_update_id"] == "UPD-TRANS-OLD"


def test_t06_two_concurrent_review_approvals_cannot_create_duplicate_identity(tmp_path):
    from concurrent.futures import ThreadPoolExecutor


    database = tmp_path / "t06-review-approval-race.sqlite"
    with open_store(database) as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        ledger.submit_review(
            review_id="REV-RACE-1", event_id="EVT-CANDIDATE",
            proposed_update_type="substantive_update", fact_delta={"status":"held"},
            normalized_fact_delta_hash="hash-review-race", evidence_article_ids=["ART-C1"],
            review_reason="Concurrent approval regression", time_issue="other",
            transition_classification="non_transition", effective_time="2026-12-01",
            time_precision="day", source_timezone="Asia/Phnom_Penh", created_at="2026-12-04T08:00:00Z",
        )
        _raw(_external_connection(store), """INSERT INTO event_update_review
               (review_id,event_id,proposed_update_type,effective_time,time_precision,source_timezone,
                fact_delta_json,normalized_fact_delta_hash,transition_family_key,transition_state_key,
                transition_classification,review_reason,time_issue,related_update_id,
                replaces_voided_update_id,evidence_article_ids_json,created_at,ledger_seq)
               SELECT 'REV-RACE-2',event_id,proposed_update_type,effective_time,time_precision,source_timezone,
                fact_delta_json,normalized_fact_delta_hash,transition_family_key,transition_state_key,
                transition_classification,review_reason,time_issue,related_update_id,
                replaces_voided_update_id,'["ART-C2"]',created_at,?
               FROM event_update_review WHERE review_id='REV-RACE-1'""", ())
        _raw(_external_connection(store), "INSERT INTO event_update_review_evidence(review_id,article_id,created_at,ledger_seq) VALUES ('REV-RACE-2','ART-C2','2026-12-04T08:00:00Z',?)", ())
        _external_connection(store).commit()

    def approve(review_id, decision_id, update_id, article_id):
        with open_store(database) as local_store:
            local_ledger = T06Ledger(local_store)
            try:
                local_ledger.decide_review(
                    decision_id=decision_id, review_id=review_id, outcome="approved_new",
                    update_id=update_id, rationale="Concurrent approval race test",
                    evidence_article_ids=[article_id], decided_at="2026-12-04T09:00:00Z",
                    resolved_effective_time="2026-12-01", resolved_time_precision="day",
                    resolved_source_timezone="Asia/Phnom_Penh",
                    resolved_transition_classification="non_transition",
                )
                return "approved"
            except ValueError as exc:
                if "Exact active identity already exists" in str(exc):
                    return "rejected_duplicate"
                raise

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda args: approve(*args), [
            ("REV-RACE-1", "REVDEC-RACE-1", "UPD-RACE-1", "ART-C1"),
            ("REV-RACE-2", "REVDEC-RACE-2", "UPD-RACE-2", "ART-C2"),
        ]))
    assert sorted(outcomes) == ["approved", "rejected_duplicate"]
    with open_store(database) as verify:
        assert verify.connection.execute(
            "SELECT COUNT(*) FROM event_update WHERE event_id='EVT-CANDIDATE'"
        ).fetchone()[0] == 1
        assert verify.connection.execute(
            "SELECT COUNT(*) FROM event_update_review_decision WHERE outcome='approved_new'"
        ).fetchone()[0] == 1


def test_t06_separate_process_review_approvals_serialize_duplicate_identity(tmp_path):
    import subprocess
    import sys
    import time

    database = tmp_path / "t06-review-approval-process-race.sqlite"
    go_file = tmp_path / "start-approvals.signal"
    with open_store(database) as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        ledger.submit_review(
            review_id="REV-PROC-1", event_id="EVT-CANDIDATE",
            proposed_update_type="substantive_update", fact_delta={"status":"held"},
            normalized_fact_delta_hash="hash-process-review-race",
            evidence_article_ids=["ART-C1"], review_reason="Separate process race test",
            time_issue="other", transition_classification="non_transition",
            effective_time="2026-12-01", time_precision="day",
            source_timezone="Asia/Phnom_Penh", created_at="2026-12-04T08:00:00Z",
        )
        _raw(_external_connection(store), """INSERT INTO event_update_review
               (review_id,event_id,proposed_update_type,effective_time,time_precision,source_timezone,
                fact_delta_json,normalized_fact_delta_hash,transition_family_key,transition_state_key,
                transition_classification,review_reason,time_issue,related_update_id,
                replaces_voided_update_id,evidence_article_ids_json,created_at,ledger_seq)
               SELECT 'REV-PROC-2',event_id,proposed_update_type,effective_time,time_precision,source_timezone,
                fact_delta_json,normalized_fact_delta_hash,transition_family_key,transition_state_key,
                transition_classification,review_reason,time_issue,related_update_id,
                replaces_voided_update_id,'[\"ART-C2\"]',created_at,?
               FROM event_update_review WHERE review_id='REV-PROC-1'""", ())
        _raw(_external_connection(store), "INSERT INTO event_update_review_evidence(review_id,article_id,created_at,ledger_seq) VALUES ('REV-PROC-2','ART-C2','2026-12-04T08:00:00Z',?)", ())
        _external_connection(store).commit()

    worker = '''
import sys, time
from pathlib import Path
from event_store import EventStore
from event_store_write import TrustedActorContext
from event_store_t06 import T06Ledger as _T06Ledger

db_path, go_path, ready_path, review_id, decision_id, update_id, article_id = sys.argv[1:]
Path(ready_path).write_text("ready", encoding="utf-8")
while not Path(go_path).exists():
    time.sleep(0.005)
try:
    with EventStore(db_path, actor_context=TrustedActorContext(
            "test:human", "synthetic-test-fixture", "test-subject:test:human")) as store:
        _T06Ledger(store, actor_id="test:human").decide_review(
            decision_id=decision_id, review_id=review_id, outcome="approved_new",
            update_id=update_id, rationale="Independent process approval race",
            evidence_article_ids=[article_id], decided_at="2026-12-04T09:00:00Z",
            resolved_effective_time="2026-12-01", resolved_time_precision="day",
            resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="non_transition",
        )
    print("approved")
except ValueError as exc:
    if "Exact active identity already exists" in str(exc):
        print("rejected_duplicate")
    else:
        raise
'''
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", worker, str(database), str(go_file),
             str(tmp_path / f"{review_id}.ready"), review_id,
             decision_id, update_id, article_id],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=str(REPO_ROOT),
        )
        for review_id, decision_id, update_id, article_id in (
            ("REV-PROC-1", "REVDEC-PROC-1", "UPD-PROC-1", "ART-C1"),
            ("REV-PROC-2", "REVDEC-PROC-2", "UPD-PROC-2", "ART-C2"),
        )
    ]
    ready_files = [tmp_path / "REV-PROC-1.ready", tmp_path / "REV-PROC-2.ready"]
    deadline = time.monotonic() + 15
    while not all(path.exists() for path in ready_files):
        if time.monotonic() >= deadline:
            for process in processes:
                process.kill()
            raise AssertionError("Approval worker processes did not reach the barrier")
        time.sleep(0.01)
    go_file.write_text("go", encoding="utf-8")
    results = []
    for process in processes:
        stdout, stderr = process.communicate(timeout=20)
        assert process.returncode == 0, stderr
        results.append(stdout.strip())
    assert sorted(results) == ["approved", "rejected_duplicate"]
    with open_store(database) as verify:
        assert verify.connection.execute(
            "SELECT COUNT(*) FROM event_update WHERE event_id='EVT-CANDIDATE'"
        ).fetchone()[0] == 1
        assert verify.connection.execute(
            "SELECT COUNT(*) FROM event_update_review_decision WHERE outcome='approved_new'"
        ).fetchone()[0] == 1
        assert verify.integrity_check() == "ok"
        assert verify.foreign_key_check() == []


def test_t06_relationship_cycle_is_rejected_without_appending_decision(tmp_path):

    with open_store(tmp_path / "t06-relationship-cycle.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        ledger.create_reaction(
            update_id="REACTION-A", event_id="EVT-CANDIDATE", reported_time="2026-12-04T08:00:00Z",
            fact_delta={"reaction":"A"}, evidence_article_ids=["ART-C1"],
            related_update_id=None, decided_at="2026-12-04T08:01:00Z",
        )
        ledger.create_reaction(
            update_id="REACTION-B", event_id="EVT-CANDIDATE", reported_time="2026-12-04T08:02:00Z",
            fact_delta={"reaction":"B"}, evidence_article_ids=["ART-C2"],
            related_update_id="REACTION-A", decided_at="2026-12-04T08:03:00Z",
        )
        with pytest.raises(ValueError, match="cycle"):
            ledger.decide_relationship(
                decision_id="REL-A-TO-B", reaction_update_id="REACTION-A",
                decision_action="assert", action="repoint", related_update_id="REACTION-B",
                rationale="Attempted cycle regression", evidence_article_ids=["ART-C1"],
                decided_at="2026-12-04T08:04:00Z",
            )
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_relationship_decision WHERE decision_id='REL-A-TO-B'"
        ).fetchone()[0] == 0
        assert ledger.relationship_projection("REACTION-A") is None
        projection_b = ledger.relationship_projection("REACTION-B")
        assert projection_b is not None
        assert projection_b["related_update_id"] == "REACTION-A"

def test_t06_changed_correction_after_void_routes_to_human_replacement_review(tmp_path):

    with open_store(tmp_path / "t06-correction-replacement.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2", "ART-C3"))
        ledger = T06Ledger(store)
        ledger.record_candidate(
            update_id="UPD-CORR-BASE", review_id="REV-CORR-BASE",
            event_id="EVT-CANDIDATE", update_type="substantive_update",
            effective_time="2026-12-01", time_precision="day", source_timezone="Asia/Phnom_Penh",
            fact_delta={"claim":"base"}, normalized_fact_delta_hash="hash-base",
            evidence_article_ids=["ART-C1"], reported_time="2026-12-01T10:00:00Z",
            created_at="2026-12-01T10:05:00Z", transition_classification="non_transition",
        )
        ledger.record_candidate(
            update_id="UPD-CORR-1", review_id="REV-CORR-1",
            event_id="EVT-CANDIDATE", update_type="correction",
            effective_time="2026-12-02", time_precision="day", source_timezone="Asia/Phnom_Penh",
            fact_delta={"claim":"corrected version one"}, normalized_fact_delta_hash="hash-corr-1",
            evidence_article_ids=["ART-C2"], reported_time="2026-12-02T10:00:00Z",
            created_at="2026-12-02T10:05:00Z", transition_classification="non_transition",
            target_update_id="UPD-CORR-BASE",
        )
        ledger.void_update(
            decision_id="VOID-CORR-1", update_id="UPD-CORR-1",
            rationale="Correction content was invalid", decided_at="2026-12-03T10:00:00Z",
        )
        routed = ledger.record_candidate(
            update_id="UPD-CORR-2-CANDIDATE", review_id="REV-CORR-2",
            event_id="EVT-CANDIDATE", update_type="correction",
            effective_time="2026-12-04", time_precision="day", source_timezone="Asia/Phnom_Penh",
            fact_delta={"claim":"corrected version two"}, normalized_fact_delta_hash="hash-corr-2",
            evidence_article_ids=["ART-C3"], reported_time="2026-12-04T10:00:00Z",
            created_at="2026-12-04T10:05:00Z", transition_classification="non_transition",
            target_update_id="UPD-CORR-BASE",
        )
        assert routed["action"] == "manual_review"
        review = store.connection.execute(
            "SELECT related_update_id,replaces_voided_update_id FROM event_update_review WHERE review_id=?",
            (routed["review_id"],),
        ).fetchone()
        assert review["related_update_id"] == "UPD-CORR-BASE"
        assert review["replaces_voided_update_id"] == "UPD-CORR-1"
        ledger.decide_review(
            decision_id="REVDEC-CORR-2", review_id=routed["review_id"],
            outcome="approved_new", update_id="UPD-CORR-2",
            rationale="Human approves changed correction after reviewing evidence",
            evidence_article_ids=["ART-C3"], decided_at="2026-12-05T10:00:00Z",
            resolved_effective_time="2026-12-04", resolved_time_precision="day",
            resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="non_transition",
        )
        identity = store.connection.execute(
            "SELECT target_update_id,replaces_voided_update_id FROM event_update_t06_identity WHERE update_id='UPD-CORR-2'"
        ).fetchone()
        assert identity["target_update_id"] == "UPD-CORR-BASE"
        assert identity["replaces_voided_update_id"] == "UPD-CORR-1"


def test_t06_voided_reaction_no_longer_blocks_parent_void_and_cannot_be_relinked(tmp_path):

    with open_store(tmp_path / "t06-voided-reaction-dependency.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        ledger.record_candidate(
            update_id="UPD-PARENT", review_id="REV-PARENT",
            event_id="EVT-CANDIDATE", update_type="substantive_update",
            effective_time="2026-12-01", time_precision="day", source_timezone="Asia/Phnom_Penh",
            fact_delta={"status":"opened"}, normalized_fact_delta_hash="hash-parent",
            evidence_article_ids=["ART-C1"], reported_time="2026-12-01T10:00:00Z",
            created_at="2026-12-01T10:05:00Z", transition_classification="non_transition",
        )
        ledger.create_reaction(
            update_id="REACTION-CHILD", event_id="EVT-CANDIDATE", reported_time="2026-12-02T10:00:00Z",
            fact_delta={"reaction":"responded"}, evidence_article_ids=["ART-C2"],
            related_update_id="UPD-PARENT", decided_at="2026-12-02T10:01:00Z",
        )
        ledger.void_update(
            decision_id="VOID-REACTION-CHILD", update_id="REACTION-CHILD",
            rationale="Reaction was misclassified", decided_at="2026-12-03T10:00:00Z",
        )
        with pytest.raises(ValueError, match="Voided reaction"):
            ledger.decide_relationship(
                decision_id="REL-VOIDED-REACTION", reaction_update_id="REACTION-CHILD",
                decision_action="assert", action="repoint", related_update_id="UPD-PARENT",
                rationale="Must not relink voided reaction", evidence_article_ids=["ART-C2"],
                decided_at="2026-12-03T10:01:00Z",
            )
        ledger.void_update(
            decision_id="VOID-PARENT", update_id="UPD-PARENT",
            rationale="Parent can be voided after dependent reaction is voided", decided_at="2026-12-03T10:02:00Z",
        )
        assert store.connection.execute(
            "SELECT COUNT(*) FROM update_record_status_decision WHERE update_id IN ('UPD-PARENT','REACTION-CHILD')"
        ).fetchone()[0] == 2


def test_t06_candidate_to_review_keeps_write_lock_until_review_is_committed(tmp_path):
    db_path = tmp_path / "t06-atomic-review-route.sqlite"
    with open_store(db_path) as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        first = _record_transition(
            ledger, update_id="UPD-ATOMIC-CLOSE", review_id="REV-ATOMIC-CLOSE",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )
        assert first["action"] == "created"
        contender = sqlite3.connect(db_path, timeout=0, isolation_level=None)
        original_submit = ledger.submit_review
        observed_lock = {"blocked": False}

        def competing_writer_must_wait(**kwargs):
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                contender.execute("BEGIN IMMEDIATE")
            observed_lock["blocked"] = True
            return original_submit(**kwargs)

        ledger.submit_review = competing_writer_must_wait
        try:
            routed = _record_transition(
                ledger, update_id="UPD-ATOMIC-OPEN", review_id="REV-ATOMIC-OPEN",
                state="open", day="2026-12-01", article_id="ART-C2",
            )
            assert routed["action"] == "manual_review"
            assert observed_lock["blocked"] is True
            contender.execute("BEGIN IMMEDIATE")
            persisted = contender.execute(
                "SELECT COUNT(*) FROM event_update_review WHERE review_id=?",
                (routed["review_id"],),
            ).fetchone()[0]
            assert persisted == 1
            contender.rollback()
        finally:
            contender.close()


def test_t06_replacement_review_stale_predecessor_is_rejected(tmp_path):

    with open_store(tmp_path / "t06-stale-replacement.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2", "ART-C3"))
        ledger = T06Ledger(store)
        common = {
            "event_id":"EVT-CANDIDATE", "update_type":"substantive_update",
            "effective_time":"2026-12-01", "time_precision":"day",
            "source_timezone":"Asia/Phnom_Penh", "fact_delta":{"status":"held"},
            "normalized_fact_delta_hash":"hash-stale-chain", "reported_time":"2026-12-01T10:00:00Z",
            "created_at":"2026-12-01T10:05:00Z", "transition_classification":"non_transition",
        }
        ledger.record_candidate(update_id="UPD-STALE-1", review_id="REV-STALE-1", evidence_article_ids=["ART-C1"], **common)
        ledger.void_update(decision_id="VOID-STALE-1", update_id="UPD-STALE-1", rationale="Void first", decided_at="2026-12-02T10:00:00Z")
        r2=ledger.record_candidate(update_id="CAND-STALE-2", review_id="REV-STALE-2", evidence_article_ids=["ART-C2"], **common)
        ledger.decide_review(
            decision_id="DEC-STALE-2", review_id=r2["review_id"], outcome="approved_new",
            update_id="UPD-STALE-2", rationale="Approve replacement 2", evidence_article_ids=["ART-C2"],
            decided_at="2026-12-03T10:00:00Z", resolved_effective_time="2026-12-01",
            resolved_time_precision="day", resolved_source_timezone="Asia/Phnom_Penh",
            resolved_transition_classification="non_transition",
        )
        ledger.void_update(decision_id="VOID-STALE-2", update_id="UPD-STALE-2", rationale="Void second", decided_at="2026-12-04T10:00:00Z")
        stale=ledger.submit_review(
            review_id="REV-STALE-OLD", event_id="EVT-CANDIDATE", proposed_update_type="substantive_update",
            fact_delta={"status":"held"}, normalized_fact_delta_hash="hash-stale-review",
            evidence_article_ids=["ART-C3"], review_reason="Stale replacement predecessor", time_issue="other",
            transition_classification="non_transition", effective_time="2026-12-01", time_precision="day",
            source_timezone="Asia/Phnom_Penh", created_at="2026-12-04T11:00:00Z",
            replaces_voided_update_id="UPD-STALE-1",
        )
        with pytest.raises(ValueError, match="(?i)replacement|successor|voided"):
            ledger.decide_review(
                decision_id="DEC-STALE-OLD", review_id=stale, outcome="approved_new",
                update_id="UPD-STALE-3", rationale="Stale review must not fork chain",
                evidence_article_ids=["ART-C3"], decided_at="2026-12-05T10:00:00Z",
                resolved_effective_time="2026-12-01", resolved_time_precision="day",
                resolved_source_timezone="Asia/Phnom_Penh",
                resolved_transition_classification="non_transition",
            )
        assert store.connection.execute("SELECT COUNT(*) FROM event_update WHERE update_id='UPD-STALE-3'").fetchone()[0] == 0



def test_t06_sql_replacement_guard_accepts_valid_voided_successor_and_rejects_mismatches(tmp_path):
    with open_store(tmp_path / "t06-sql-replacement-guard.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        store.append("event", event_record("EVT-OTHER"))
        ledger = T06Ledger(store)
        assert _record_transition(
            ledger, update_id="UPD-GUARD-OLD", review_id="REV-GUARD-OLD",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )["action"] == "created"
        ledger.void_update(
            decision_id="VOID-GUARD-OLD", update_id="UPD-GUARD-OLD",
            rationale="Synthetic invalid source", decided_at="2026-12-02T10:00:00Z",
        )
        db = _external_connection(store)
        old = db.execute(
            "SELECT * FROM event_update_t06_identity WHERE update_id='UPD-GUARD-OLD'"
        ).fetchone()

        def add_update(update_id, event_id="EVT-CANDIDATE", update_type="substantive_update"):
            _raw(db, "INSERT INTO event_update(update_id,event_id,update_type,effective_time,reported_time,"
                "fact_delta_json,evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id,ledger_seq) "
                "VALUES (?,?,?,'2026-12-01','2026-12-04T10:00:00Z','{}','[]','medium','unverified',NULL,?)", (update_id, event_id, update_type))

        def add_identity(update_id, *, target_update_id=None, replaces="UPD-GUARD-OLD"):
            _raw(db, "INSERT INTO event_update_t06_identity(update_id,time_precision,source_timezone,"
                "normalized_fact_delta_hash,transition_family_key,transition_state_key,transition_instance_id,"
                "transition_classification,target_update_id,related_update_id,replaces_voided_update_id,ledger_seq) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (update_id, old["time_precision"], old["source_timezone"],
                 f"hash-{update_id}", old["transition_family_key"], old["transition_state_key"],
                 old["transition_instance_id"], old["transition_classification"],
                 target_update_id, None, replaces))

        # Mismatches are checked while UPD-GUARD-OLD has no successor yet, so no unique key is hit and
        # each row is refused by the guard it targets (the valid successor follows below).
        # Event, update type, and original target must all remain identical.
        add_update("UPD-GUARD-WRONG-EVENT", event_id="EVT-OTHER")
        with pytest.raises(sqlite3.IntegrityError, match="T06 transition keys must resolve through the human-approved registry"):
            add_identity("UPD-GUARD-WRONG-EVENT")

        add_update("UPD-GUARD-WRONG-TYPE", update_type="correction")
        with pytest.raises(sqlite3.IntegrityError, match="replacement must keep event, type and target"):
            add_identity("UPD-GUARD-WRONG-TYPE")

        add_update("UPD-GUARD-TARGET-ROW")
        add_update("UPD-GUARD-WRONG-TARGET")
        with pytest.raises(sqlite3.IntegrityError, match="replacement must keep event, type and target"):
            add_identity("UPD-GUARD-WRONG-TARGET", target_update_id="UPD-GUARD-TARGET-ROW")

        add_update("UPD-GUARD-MISSING-REPLACED")
        with pytest.raises(sqlite3.IntegrityError, match="replaced record is not voided"):
            add_identity("UPD-GUARD-MISSING-REPLACED", replaces="MISSING-VOIDED-ROW")

        # A valid successor is accepted, and the old identity is no longer active.
        add_update("UPD-GUARD-VALID")
        add_identity("UPD-GUARD-VALID")
        assert db.execute(
            "SELECT replaces_voided_update_id FROM event_update_t06_identity WHERE update_id='UPD-GUARD-VALID'"
        ).fetchone()[0] == "UPD-GUARD-OLD"

        # A second successor is blocked by the one-successor partial unique index.
        add_update("UPD-GUARD-SECOND")
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed"):
            add_identity("UPD-GUARD-SECOND")

        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert store.integrity_check() == "ok"


def test_t06_sql_identity_guard_ignores_voided_rows_but_preserves_reaction_exception(tmp_path):
    with open_store(tmp_path / "t06-sql-identity-guard.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2"))
        ledger = T06Ledger(store)
        assert _record_transition(
            ledger, update_id="UPD-IDENTITY-OLD", review_id="REV-IDENTITY-OLD",
            state="closed", day="2026-12-01", article_id="ART-C1",
        )["action"] == "created"
        ledger.void_update(
            decision_id="VOID-IDENTITY-OLD", update_id="UPD-IDENTITY-OLD",
            rationale="Synthetic invalid source", decided_at="2026-12-02T10:00:00Z",
        )
        db = _external_connection(store)
        old = db.execute(
            "SELECT * FROM event_update_t06_identity WHERE update_id='UPD-IDENTITY-OLD'"
        ).fetchone()
        _raw(db, "INSERT INTO event_update(update_id,event_id,update_type,effective_time,reported_time,"
            "fact_delta_json,evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id,ledger_seq) "
            "VALUES ('UPD-IDENTITY-REPLACEMENT','EVT-CANDIDATE','substantive_update','2026-12-01',"
            "'2026-12-04T10:00:00Z','{}','[]','medium','unverified',NULL,?)", ())
        # Same identity is legal only because the previous matching row is voided.
        _raw(db, "INSERT INTO event_update_t06_identity(update_id,time_precision,source_timezone,"
            "normalized_fact_delta_hash,transition_family_key,transition_state_key,transition_instance_id,"
            "transition_classification,target_update_id,related_update_id,replaces_voided_update_id,ledger_seq) "
            "VALUES ('UPD-IDENTITY-REPLACEMENT',?,?,?,?,?,?,?,?,?,?,?)", (old["time_precision"], old["source_timezone"], old["normalized_fact_delta_hash"],
             old["transition_family_key"], old["transition_state_key"], old["transition_instance_id"],
             old["transition_classification"], old["target_update_id"], old["related_update_id"],
             "UPD-IDENTITY-OLD"))
        assert db.execute(
            "SELECT COUNT(*) FROM event_update_t06_identity WHERE update_id IN ('UPD-IDENTITY-OLD','UPD-IDENTITY-REPLACEMENT')"
        ).fetchone()[0] == 2
        # Reaction records are exempt from the non-reaction identity uniqueness guard.
        for reaction_id in ("REACTION-IDENTITY-1", "REACTION-IDENTITY-2"):
            _raw(db, "INSERT INTO event_update(update_id,event_id,update_type,effective_time,reported_time,"
                "fact_delta_json,evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id,ledger_seq) "
                "VALUES (?, 'EVT-CANDIDATE','reaction','2026-12-01','2026-12-04T10:00:00Z','{}','[]','medium','unverified',NULL,?)", (reaction_id,))
            _raw(db, "INSERT INTO event_update_t06_identity(update_id,time_precision,source_timezone,"
                "normalized_fact_delta_hash,transition_family_key,transition_state_key,transition_instance_id,"
                "transition_classification,target_update_id,related_update_id,replaces_voided_update_id,ledger_seq) "
                "VALUES (?,'day','Asia/Phnom_Penh','same-reaction-hash',NULL,NULL,NULL,'non_transition',NULL,NULL,NULL,?)", (reaction_id,))
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert store.integrity_check() == "ok"


def test_t06_review_fingerprint_preserves_timezone_and_transition_classification(tmp_path):
    with open_store(tmp_path / "t06-review-fingerprint.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1", "ART-C2", "ART-C3"))
        ledger = T06Ledger(store)
        common = {
            "event_id": "EVT-CANDIDATE",
            "proposed_update_type": "substantive_update",
            "fact_delta": {"status": "held"},
            "normalized_fact_delta_hash": "same-hash",
            "evidence_article_ids": ["ART-C1"],
            "review_reason": "Ambiguous candidate context",
            "time_issue": "other",
            "effective_time": "2026-12-01",
            "time_precision": "day",
            "created_at": "2026-12-04T08:00:00Z",
        }
        first = ledger.submit_review(
            review_id="REV-FP-1", source_timezone="Asia/Phnom_Penh",
            transition_classification="non_transition", **common,
        )
        second = ledger.submit_review(
            review_id="REV-FP-2", source_timezone="UTC",
            transition_classification="non_transition", **{**common, "evidence_article_ids": ["ART-C2"]},
        )
        third = ledger.submit_review(
            review_id="REV-FP-3", source_timezone="Asia/Phnom_Penh",
            transition_classification="unresolved", time_issue="transition_mapping_unresolved",
            review_reason="Transition mapping unresolved",
            **{k:v for k,v in common.items() if k not in {"time_issue","review_reason"}},
        )
        assert len({first, second, third}) == 3
        assert store.connection.execute("SELECT COUNT(*) FROM event_update_review").fetchone()[0] == 3


def test_t06_submit_review_rejects_joining_active_coordinator_batch(tmp_path):
    with open_store(tmp_path / "t06-review-external-transaction.sqlite") as store:
        _seed_candidate_event(store, "EVT-CANDIDATE", ("ART-C1",))
        ledger = T06Ledger(store)
        store._writer.begin()
        try:
            with pytest.raises(RuntimeError, match="externally opened transaction"):
                ledger.submit_review(
                    review_id="REV-EXTERNAL", event_id="EVT-CANDIDATE",
                    proposed_update_type="substantive_update", fact_delta={"status":"held"},
                    normalized_fact_delta_hash="external-tx", evidence_article_ids=["ART-C1"],
                    review_reason="External transaction must not bypass BEGIN IMMEDIATE",
                    time_issue="other", transition_classification="non_transition",
                    effective_time="2026-12-01", time_precision="day",
                    source_timezone="Asia/Phnom_Penh", created_at="2026-12-04T08:00:00Z",
                )
        finally:
            store._writer.rollback_batch()
        assert store.connection.execute("SELECT COUNT(*) FROM event_update_review").fetchone()[0] == 0

"""Offline tests for the append-only Event Update Engine store."""
import json
import sqlite3
from pathlib import Path

import pytest

from event_store import EventStore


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
    with EventStore(tmp_path / "events.sqlite") as store:
        expected = {
            "article", "event", "event_article", "event_update", "claim",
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


def test_article_event_and_update_rows_are_appended_without_overwriting(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        store.append("article", article_record())
        store.append("event", event_record())
        store.append(
            "event_article",
            {
                "relation_id": "REL-001",
                "event_id": "EVT-001",
                "article_id": "ART-001",
                "classification": "new_event",
                "match_confidence": "high",
                "decision_rationale": "First event record.",
                "review_status": "reviewed",
                "created_at": "2026-12-01T08:03:00Z",
            },
        )
        store.append(
            "event_update",
            {
                "update_id": "UPD-001",
                "event_id": "EVT-001",
                "update_type": "substantive_update",
                "effective_time": "2026-12-01T10:00:00Z",
                "reported_time": "2026-12-01T10:05:00Z",
                "fact_delta_json": {"meeting": "completed"},
                "evidence_article_ids_json": ["ART-001"],
                "confidence_band": "high",
                "verification_status": "partially_verified",
            },
        )
        store.append(
            "event_update",
            {
                "update_id": "UPD-002",
                "event_id": "EVT-001",
                "update_type": "correction",
                "effective_time": "2026-12-01T10:00:00Z",
                "reported_time": "2026-12-01T11:00:00Z",
                "fact_delta_json": {"meeting_date": {"old": "Dec 1", "new": "Dec 2"}},
                "evidence_article_ids_json": ["ART-001"],
                "confidence_band": "high",
                "verification_status": "verified",
                "supersedes_update_id": "UPD-001",
            },
        )

        updates = store.rows("event_update")
        assert [row["update_id"] for row in updates] == ["UPD-001", "UPD-002"]
        assert updates[0]["fact_delta_json"] == '{"meeting": "completed"}'
        assert updates[1]["supersedes_update_id"] == "UPD-001"
        assert store.count("article") == 1
        assert store.count("event_article") == 1


def test_event_update_rejects_evidence_not_linked_to_same_event(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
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
                "decision_rationale": "Linked source.",
                "review_status": "reviewed",
                "created_at": "2026-12-01T08:03:00Z",
            },
        )
        with pytest.raises(ValueError, match="not linked to event"):
            store.append(
                "event_update",
                {
                    "update_id": "UPD-ORPHAN",
                    "event_id": "EVT-001",
                    "update_type": "substantive_update",
                    "reported_time": "2026-12-01T10:00:00Z",
                    "fact_delta_json": {"status": "changed"},
                    "evidence_article_ids_json": ["ART-002"],
                    "confidence_band": "medium",
                    "verification_status": "unverified",
                },
            )


def test_append_only_triggers_reject_update_and_delete(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        store.append("article", article_record())

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store.connection.execute(
                "UPDATE article SET title_original = 'overwritten' WHERE article_id = 'ART-001'"
            )
        store.connection.rollback()

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store.connection.execute("DELETE FROM article WHERE article_id = 'ART-001'")
        store.connection.rollback()

        assert store.rows("article")[0]["title_original"].startswith("Cambodia and Thailand")


def test_foreign_keys_prevent_orphan_event_relations(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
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
    with EventStore(tmp_path / "events.sqlite") as store:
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


def test_merge_and_split_are_explicit_audited_operations(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        for event_id in ("EVT-OLD-1", "EVT-OLD-2", "EVT-MERGED", "EVT-NEW-1", "EVT-NEW-2"):
            store.append("event", event_record(event_id))
        store.append(
            "event_operation",
            {
                "operation_id": "OP-001",
                "operation_type": "merge",
                "source_event_ids_json": ["EVT-OLD-1", "EVT-OLD-2"],
                "resulting_event_ids_json": ["EVT-MERGED"],
                "rationale": "Reviewed duplicate event records.",
                "created_at": "2026-12-01T12:00:00Z",
            },
        )
        store.append(
            "event_operation",
            {
                "operation_id": "OP-002",
                "operation_type": "split",
                "source_event_ids_json": ["EVT-MERGED"],
                "resulting_event_ids_json": ["EVT-NEW-1", "EVT-NEW-2"],
                "rationale": "Two distinct operations were previously conflated.",
                "created_at": "2026-12-01T13:00:00Z",
            },
        )

        operations = store.rows("event_operation")
        assert len(operations) == 2
        assert operations[0]["operation_type"] == "merge"
        assert operations[1]["operation_type"] == "split"


def test_event_operation_rejects_unknown_event_references(tmp_path):
    with (
        EventStore(tmp_path / "events.sqlite") as store,
        pytest.raises(ValueError, match="unknown event ID"),
    ):
        store.append(
            "event_operation",
            {
                "operation_id": "OP-BAD",
                "operation_type": "merge",
                "source_event_ids_json": ["EVT-MISSING"],
                "resulting_event_ids_json": ["EVT-ALSO-MISSING"],
                "rationale": "Must fail closed.",
                "created_at": "2026-12-01T12:00:00Z",
            },
        )


def test_invalid_enum_unknown_column_and_unknown_table_fail_closed(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        with pytest.raises(ValueError, match="Unsupported"):
            store.append("arbitrary_table", {})
        with pytest.raises(ValueError, match="Unknown"):
            store.append("article", {**article_record(), "secret": "not allowed"})
        with pytest.raises(ValueError, match="Invalid"):
            store.append("event", event_record(initial_status="probably_true"))
        with pytest.raises(ValueError, match="Missing required"):
            store.append("event", {"event_id": "EVT-EMPTY"})


def test_event_store_rejects_remote_database_urls(tmp_path):
    with pytest.raises(ValueError, match="cục bộ"):
        EventStore("https://database.example/events.sqlite")


def test_event_store_rejects_unsupported_schema_version(tmp_path):
    path = tmp_path / "old.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    connection.execute(
        "INSERT INTO schema_meta(key, value) VALUES ('schema_version', '999')"
    )
    connection.commit()
    connection.close()
    with pytest.raises(RuntimeError, match="Unsupported EventStore schema version"):
        EventStore(path)


def test_correction_cannot_supersede_an_update_from_another_event(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        store.append("event", event_record("EVT-001"))
        store.append("event", event_record("EVT-002"))
        store.append(
            "event_update",
            {
                "update_id": "UPD-001",
                "event_id": "EVT-001",
                "update_type": "substantive_update",
                "reported_time": "2026-12-01T10:00:00Z",
                "fact_delta_json": {"status": "ongoing"},
                "evidence_article_ids_json": [],
                "confidence_band": "medium",
                "verification_status": "unverified",
            },
        )
        with pytest.raises(sqlite3.IntegrityError, match="same event"):
            store.append(
                "event_update",
                {
                    "update_id": "UPD-002",
                    "event_id": "EVT-002",
                    "update_type": "correction",
                    "reported_time": "2026-12-01T11:00:00Z",
                    "fact_delta_json": {"date": {"old": "Dec 1", "new": "Dec 2"}},
                    "evidence_article_ids_json": [],
                    "confidence_band": "high",
                    "verification_status": "verified",
                    "supersedes_update_id": "UPD-001",
                },
            )


def test_invalid_json_payload_is_rejected(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        record = article_record(raw_metadata_json="{not-json")
        with pytest.raises(ValueError, match="Invalid JSON"):
            store.append("article", record)


def test_claim_and_evidence_must_match_the_same_event_article(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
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
    required = {"id", "scenario", "title", "facts", "expected", "must_preserve"}
    assert all(required <= set(case) for case in cases)
    assert all(case["facts"] and case["must_preserve"] for case in cases)


def test_append_batch_commits_all_rows_together(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        store.append_batch([
            ("article", article_record()),
            ("event", event_record()),
        ])
        assert store.count("article") == 1
        assert store.count("event") == 1


def test_append_batch_rolls_back_all_rows_when_later_insert_fails(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        with pytest.raises(ValueError, match="Missing required"):
            store.append_batch([
                ("article", article_record()),
                ("event", {"event_id": "EVT-INCOMPLETE"}),
            ])
        assert store.count("article") == 0
        assert store.count("event") == 0
        assert store.connection.in_transaction is False


def test_append_batch_rejects_nested_transaction_without_writing(tmp_path):
    with EventStore(tmp_path / "events.sqlite") as store:
        store.connection.execute("BEGIN")
        with pytest.raises(RuntimeError, match="existing transaction"):
            store.append_batch([("article", article_record())])
        store.connection.rollback()
        assert store.count("article") == 0

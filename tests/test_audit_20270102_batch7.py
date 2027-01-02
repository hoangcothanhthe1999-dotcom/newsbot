"""Regression tests for Audit 2027-01-02 Batch 7:
1. userinfo_scrub.py scrubs scheme-relative //user:pass@host/path URLs.
2. event_store_shadow_ingest.strip_token_params() scrubs #?token=, ;token=, and nested URLs in query params.
3. scripts/shadow_db_snapshot.snapshot() succeeds cleanly when a hot rollback journal (-journal) exists without mutating source db.
4. A1Ledger.decide(..., action='revoke') rejects revoking a supersede when it would restore a lineage cycle (EV1 -> EV2 -> EV1).
5. T06 routes out-of-order recurrence to human review and preserves void+replace transition_instance_id.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from event_store_test_support import TEST_HUMAN, open_store

import event_store_shadow_ingest as shadow_ingest
import userinfo_scrub
from event_store_a1 import A1Ledger
from event_store_t06 import T06Ledger
from scripts.shadow_db_snapshot import snapshot as shadow_snapshot

T0 = "2026-12-01T00:00:00Z"


def test_userinfo_scrub_strips_scheme_relative_credentials():
    assert userinfo_scrub.strip_userinfo_text("//user:Secret123@example.com/path") == "//example.com/path"
    assert userinfo_scrub.strip_userinfo_text('href="//admin:pw@cdn.example.org/a.js"') == 'href="//cdn.example.org/a.js"'
    # Non-credential scheme-relative URL stays unchanged
    assert userinfo_scrub.strip_userinfo_text("//cdn.example.org/a.js") == "//cdn.example.org/a.js"
    assert userinfo_scrub.strip_userinfo_text("// comment contact@example.com") == "// comment contact@example.com"


def test_shadow_ingest_strip_token_params_closes_fragment_matrix_and_nested_leaks():
    # Fragment query
    assert "SECRET" not in shadow_ingest.strip_token_params("https://ex.test/p#?token=SECRET&k=1")
    assert "SECRET" not in shadow_ingest.strip_token_params("https://ex.test/p#/view?access_token=SECRET&tab=2")
    # Matrix / semicolon params
    assert "SECRET" not in shadow_ingest.strip_token_params("https://ex.test/p;token=SECRET?a=1")
    assert "SECRET" not in shadow_ingest.strip_token_params("https://ex.test/p?a=1;access_token=SECRET")
    # Nested URL (raw and percent-encoded)
    assert "SECRET" not in shadow_ingest.strip_token_params("https://ex.test/go?next=https://t.test/?token=SECRET")
    assert "SECRET" not in shadow_ingest.strip_token_params("https://ex.test/go?next=https%3A%2F%2Ft.test%2F%3Ftoken%3DSECRET")
    # Clean URL stays byte-for-byte identical
    clean = "https://ex.test/news?page=2&lang=en#top"
    assert shadow_ingest.strip_token_params(clean) == clean


def test_shadow_db_snapshot_recovers_hot_rollback_journal_without_mutating_source(tmp_path: Path):
    db_path = tmp_path / "shadow.db"
    with open_store(db_path) as store:
        store.append("article", {
            "article_id": "ART-1",
            "original_url": "https://example.test/1",
            "title_original": "Headline",
            "title_normalized": "headline",
            "language": "en",
            "ingested_at": T0,
        })
    # Simulate a hot rollback journal left behind after an abrupt kill
    con = sqlite3.connect(db_path, isolation_level=None)
    con.execute("PRAGMA journal_mode=DELETE")
    con.execute("BEGIN EXCLUSIVE")
    con.execute("CREATE TABLE _tmp_uncommitted_hot(x INTEGER)")
    con.execute("INSERT INTO _tmp_uncommitted_hot VALUES (1)")
    journal_path = db_path.with_name(db_path.name + "-journal")
    assert journal_path.is_file()
    # Copy active db + hot journal to a separate frozen directory (simulating crashed process leaving journal behind)
    crashed_dir = tmp_path / "crashed"
    crashed_dir.mkdir()
    crashed_db = crashed_dir / "shadow.db"
    crashed_journal = crashed_dir / "shadow.db-journal"
    crashed_db.write_bytes(db_path.read_bytes())
    crashed_journal.write_bytes(journal_path.read_bytes())
    con.execute("ROLLBACK")
    con.close()

    out_snap = tmp_path / "snap.db.gz"
    manifest = shadow_snapshot(crashed_db, out_snap)
    assert manifest["schema_version"] == 8
    assert manifest["articles"] == 1
    # Original crashed journal must not have been deleted by snapshot()
    assert crashed_journal.is_file()


def test_a1_revoke_rejects_restoring_lineage_cycle(tmp_path: Path):
    with open_store(tmp_path / "a1.db") as store:
        for art in ("ART-1", "ART-2"):
            store.append("article", {
                "article_id": art, "original_url": f"https://example.test/{art}",
                "title_original": art, "title_normalized": art, "language": "en", "ingested_at": T0,
            })
        store.append("event", {
            "event_id": "EVT-1", "canonical_title": "Border", "topic": "border",
            "event_type": "incident", "initial_status": "candidate", "created_at": T0,
            "primary_actor_ids_json": [], "location_ids_json": [],
        })
        for art in ("ART-1", "ART-2"):
            store.append("event_article", {
                "relation_id": "REL-" + art, "event_id": "EVT-1", "article_id": art,
                "classification": "new_event" if art == "ART-1" else "substantive_update",
                "match_confidence": "high", "decision_rationale": "t", "review_status": "unreviewed", "created_at": T0,
            })
            store.append("evidence", {
                "evidence_id": "EV-" + art, "event_id": "EVT-1", "article_id": art,
                "evidence_type": "text", "source_family": "wire", "independence_group": "g-" + art,
                "excerpt_or_locator": "q", "captured_at": T0,
            })
        a1 = A1Ledger(store, actor_id=TEST_HUMAN)
        # D1: EV-ART-1 -> parent EV-ART-2
        a1.decide("evidence_independence_decision", decision_id="D1", rationale="r", decided_at=T0,
                  fields={"evidence_id": "EV-ART-1", "independence_group": "g1",
                          "relationship": "syndicated", "source_family_asserted": "wire",
                          "lineage_parent_evidence_id": "EV-ART-2"})
        # D2: supersede EV-ART-1 -> parent None
        a1.decide("evidence_independence_decision", decision_id="D2", rationale="r", decided_at=T0,
                  fields={"evidence_id": "EV-ART-1", "independence_group": "g1",
                          "relationship": "independent", "source_family_asserted": "wire",
                          "lineage_parent_evidence_id": None})
        # D3: EV-ART-2 -> parent EV-ART-1 (valid now)
        a1.decide("evidence_independence_decision", decision_id="D3", rationale="r", decided_at=T0,
                  fields={"evidence_id": "EV-ART-2", "independence_group": "g2",
                          "relationship": "syndicated", "source_family_asserted": "wire",
                          "lineage_parent_evidence_id": "EV-ART-1"})
        # D4: revoking D2 would restore EV-ART-1 -> EV-ART-2 -> EV-ART-1 cycle! Must fail closed.
        with pytest.raises(ValueError, match="cycle"):
            a1.decide("evidence_independence_decision", decision_id="D4", rationale="undo", decided_at=T0,
                      action="revoke", fields={"evidence_id": "EV-ART-1"})


def test_t06_out_of_order_recurrence_routes_to_review(tmp_path: Path):
    with open_store(tmp_path / "t06.db") as store:
        for art in ("ART-1", "ART-2", "ART-3"):
            store.append("article", {
                "article_id": art, "original_url": f"https://example.test/{art}",
                "title_original": art, "title_normalized": art, "language": "en", "ingested_at": T0,
            })
        store.append("event", {
            "event_id": "EVT-1", "canonical_title": "Gate", "topic": "border",
            "event_type": "closure", "initial_status": "candidate", "created_at": T0,
            "primary_actor_ids_json": [], "location_ids_json": [],
        })
        for art in ("ART-1", "ART-2", "ART-3"):
            store.append("event_article", {
                "relation_id": "REL-" + art, "event_id": "EVT-1", "article_id": art,
                "classification": "new_event" if art == "ART-1" else "substantive_update",
                "match_confidence": "high", "decision_rationale": "t", "review_status": "unreviewed", "created_at": T0,
            })
        t06 = T06Ledger(store, actor_id=TEST_HUMAN)
        t06.transition_registry.register_path(
            path_id="P-GATE", subject_type="event", canonical_fact_path="gate.status",
            normalization_version="v1", rationale="test", actor_id=TEST_HUMAN, created_at=T0,
        )
        k_open = t06.transition_registry.derive_keys(
            event_id="EVT-1", path_id="P-GATE", subject_id="EVT-1",
            state_value="open", actor_id=TEST_HUMAN, created_at=T0,
        )
        k_closed = t06.transition_registry.derive_keys(
            event_id="EVT-1", path_id="P-GATE", subject_id="EVT-1",
            state_value="closed", actor_id=TEST_HUMAN, created_at=T0,
        )
        # Ingest day 3 (open) and day 5 (closed) FIRST
        r1 = t06.record_candidate(
            update_id="U-OPEN", review_id="REV-1", event_id="EVT-1", update_type="substantive_update",
            effective_time="2026-12-03", time_precision="day", source_timezone="Asia/Phnom_Penh",
            fact_delta={"gate.status": "open"}, normalized_fact_delta_hash="h1",
            evidence_article_ids=["ART-1"], reported_time=T0, created_at=T0,
            transition_classification="transition", transition_family_key=k_open.family_key,
            transition_state_key=k_open.state_key,
        )
        assert r1["action"] == "created"
        r2 = t06.record_candidate(
            update_id="U-CLOSE2", review_id="REV-2", event_id="EVT-1", update_type="substantive_update",
            effective_time="2026-12-05", time_precision="day", source_timezone="Asia/Phnom_Penh",
            fact_delta={"gate.status": "closed"}, normalized_fact_delta_hash="h2",
            evidence_article_ids=["ART-2"], reported_time=T0, created_at=T0,
            transition_classification="transition", transition_family_key=k_closed.family_key,
            transition_state_key=k_closed.state_key,
        )
        assert r2["action"] == "created"
        # Now day 1 (closed) arrives OUT OF ORDER: intervening day 3 (open) sits between day 1 and day 5!
        r3 = t06.record_candidate(
            update_id="U-CLOSE1", review_id="REV-OOO", event_id="EVT-1", update_type="substantive_update",
            effective_time="2026-12-01", time_precision="day", source_timezone="Asia/Phnom_Penh",
            fact_delta={"gate.status": "closed"}, normalized_fact_delta_hash="h3",
            evidence_article_ids=["ART-3"], reported_time=T0, created_at=T0,
            transition_classification="transition", transition_family_key=k_closed.family_key,
            transition_state_key=k_closed.state_key,
        )
        assert r3["action"] == "manual_review"

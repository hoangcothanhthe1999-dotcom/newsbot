"""evidence.source_family / evidence.independence_group are creation-time snapshots, never authority.

Both columns predate A1 (base ade9317) and stay required by the EventStore evidence API. The only
authority for independence is the evidence_independence_decision chain read by
Projector.independence(); evidence without a decision is "unclear". These tests pin that contract.
Synthetic data on temporary SQLite files only.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from event_store_test_support import open_store
from test_event_store_a1 import (
    T0,
    accept_and_make_eligible,
    at,
    link_supports,
    seed,
    verify_claim,
)

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_COLUMNS = re.compile(r"\b(independence_group|source_family)\b")


def test_snapshot_columns_appear_only_in_schema_definitions():
    users = {m.name for m in ROOT.glob("event_store*.py") if SNAPSHOT_COLUMNS.search(m.read_text(encoding="utf-8"))}
    # event_store.py: evidence/article column lists + DDL; event_store_a1_schema.py: the decision table's own fields.
    assert users == {"event_store.py", "event_store_a1_schema.py"}
    store_lines = [
        line.strip() for line in (ROOT / "event_store.py").read_text(encoding="utf-8").splitlines()
        if SNAPSHOT_COLUMNS.search(line)
    ]
    assert all(
        line.startswith(('"', "source_family TEXT", "independence_group TEXT", "CREATE INDEX IF NOT EXISTS idx_evidence_independence"))
        for line in store_lines
    ), store_lines


def test_decisions_override_the_snapshot_in_both_directions(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store, relations=("ART-1", "ART-2"))  # snapshots: both source_family 'wire', groups g-ART-1 / g-ART-2
        snap = {r["evidence_id"]: (r["source_family"], r["independence_group"])
                for r in store.connection.execute("SELECT * FROM evidence")}
        assert snap == {"EV-ART-1": ("wire", "g-ART-1"), "EV-ART-2": ("wire", "g-ART-2")}
        for rel in ("REL-ART-1", "REL-ART-2"):
            accept_and_make_eligible(a1, rel)
        link_supports(a1, "EV-ART-2")
        # Distinct snapshot groups do not make EV-ART-2 independent: no decision means "unclear".
        assert at(store).independence("EV-ART-2")["relationship"] == "unclear"
        with pytest.raises(PermissionError, match="independent evidence"):
            verify_claim(a1, "V-T", "verified", ["EV-ART-2"], scope="underlying_truth")
        # A same_origin decision wins over the distinct snapshot group.
        a1.decide("evidence_independence_decision", decision_id="I1", rationale="same wire copy", decided_at=T0,
                  fields={"evidence_id": "EV-ART-2", "source_family_asserted": "wire", "independence_group": "g-ART-1",
                          "lineage_parent_evidence_id": "EV-ART-1", "relationship": "same_origin"})
        with pytest.raises(PermissionError, match="independent evidence"):
            verify_claim(a1, "V-T", "verified", ["EV-ART-2"], scope="underlying_truth")
        # An independent decision wins over the shared 'wire' snapshot family.
        a1.decide("evidence_independence_decision", decision_id="I2", rationale="own reporting", decided_at=T0,
                  fields={"evidence_id": "EV-ART-2", "source_family_asserted": "agency", "independence_group": "g-2",
                          "lineage_parent_evidence_id": None, "relationship": "independent"})
        verify_claim(a1, "V-T", "verified", ["EV-ART-2"], scope="underlying_truth")
        assert at(store).verification("claim", "CLM-1", "underlying_truth")["current_status"] == "verified"
        # The snapshot itself never changes (append-only).
        assert tuple(store.connection.execute(
            "SELECT source_family, independence_group FROM evidence WHERE evidence_id='EV-ART-2'"
        ).fetchone()) == ("wire", "g-ART-2")

"""A1 recovery, atomicity and concurrency tests (H7) plus the consistency audit (H1).

Real SQLite files, real threads and real separate processes. TrustedActorContext is a test double and
all data is synthetic; these are local-storage tests, not production evidence.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from event_store_test_support import TEST_HUMAN, context, open_store
from test_event_store_a1 import (
    T0,
    accept_and_make_eligible,
    article,
    at,
    head,
    link_supports,
    make_update,
    seed,
)

from event_store import EventStore
from event_store_a1 import A1Ledger
from event_store_audit import audit

ROOT = Path(__file__).resolve().parents[1]


def audit_file(path: Path) -> list[str]:
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA foreign_keys=ON")
    try:
        return audit(raw)
    finally:
        raw.close()


def rich(store: EventStore) -> A1Ledger:
    a1 = seed(store, relations=("ART-1", "ART-2"))
    accept_and_make_eligible(a1, "REL-ART-1")
    link_supports(a1, "EV-ART-1")
    make_update(store, a1)
    store.append("entity_alias", {"alias_id": "AL-1", "entity_id": "ENT-1", "alias": "ស្ពាន", "language": "km",
                                  "script": "Khmr", "source_article_id": "ART-1", "created_at": T0})
    a1.link_claim_evidence(link_id="L-OPEN", claim_id="CLM-1", evidence_id="EV-ART-2", created_at=T0, linker_version="t")
    article(store, "ART-9")
    store.append("evidence", {"evidence_id": "EV-NEW", "event_id": "EVT-1", "article_id": "ART-2", "evidence_type": "t",
                              "source_family": "f", "independence_group": "g", "excerpt_or_locator": "q", "captured_at": T0})
    return a1


def test_audit_is_clean_on_a_rich_store_and_after_restart(tmp_path):
    path = tmp_path / "a.sqlite"
    with open_store(path) as store:
        rich(store)
        before = head(store)
    assert audit_file(path) == []
    with open_store(path) as store:      # restart: same file, new process-level connection
        assert head(store) == before
        a1 = A1Ledger(store, actor_id=TEST_HUMAN)
        a1.decide("event_attribute_decision", decision_id="R1", rationale="after restart", decided_at=T0,
                  fields={"event_id": "EVT-1", "attribute_name": "topic", "attribute_value_json": '"x"'})
        assert head(store) == before + 1
    assert audit_file(path) == []


@pytest.mark.parametrize("tamper, expected", [
    ("UPDATE claim SET predicate='forged'", "payload_hash does not match"),
    ("DELETE FROM ledger_entry_object WHERE rowid=(SELECT MIN(rowid) FROM ledger_entry_object WHERE object_type='claim')", "manifest differs"),
])
def test_audit_detects_out_of_band_edits_even_when_immutability_triggers_are_removed(tmp_path, tamper, expected):
    path = tmp_path / "a.sqlite"
    with open_store(path) as store:
        rich(store)
    raw = sqlite3.connect(path)
    for (name,) in raw.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE '%_no_update' OR name LIKE '%_no_delete'").fetchall():
        raw.execute(f"DROP TRIGGER {name}")
    raw.execute(tamper)
    raw.commit()
    raw.close()
    assert any(expected in problem for problem in audit_file(path))


def test_audit_detects_a_forged_decision_branch(tmp_path):
    path = tmp_path / "a.sqlite"
    with open_store(path) as store:
        a1 = rich(store)
        a1.decide("event_attribute_decision", decision_id="D1", rationale="r", decided_at=T0,
                  fields={"event_id": "EVT-1", "attribute_name": "topic", "attribute_value_json": '"a"'})
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA foreign_keys=OFF")
    for (name,) in raw.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='decision_record'").fetchall():
        raw.execute(f"DROP TRIGGER {name}")
    raw.execute("UPDATE decision_record SET decision_action='supersede', previous_decision_id='NOPE' WHERE decision_id='D1'")
    raw.commit()
    raw.close()
    assert any("chain event_attribute/EVT-1:topic" in problem for problem in audit_file(path))


# -- failure injection at every integrated write boundary (H7) ---------------------------------------

def _decide(table, fields, **kw):
    def run(store, a1):
        a1.decide(table, decision_id="INJ-" + table, rationale="r", decided_at=T0, fields=fields, **kw)
    return run


OPERATIONS = {
    "event_attribute_decision": _decide("event_attribute_decision", {"event_id": "EVT-1", "attribute_name": "topic", "attribute_value_json": '"x"'}),
    "event_article_decision": _decide("event_article_decision", {"relation_id": "REL-ART-2", "classification": "duplicate",
                                       "match_confidence": "low", "review_status": "needs_review", "membership_status": "candidate"}),
    "event_evidence_eligibility_decision": _decide("event_evidence_eligibility_decision",
                                                  {"eligibility_id": "ELIG:REL-ART-2", "status": "ineligible", "exception_reason": None}),
    "evidence_independence_decision": _decide("evidence_independence_decision", {"evidence_id": "EV-ART-1", "source_family_asserted": "w",
                                              "independence_group": "g", "lineage_parent_evidence_id": None, "relationship": "unclear"}),
    "claim_evidence_link_decision": _decide("claim_evidence_link_decision", {"link_id": "L-OPEN", "stance": "mentions",
                                            "link_status": "inactive", "error_type": "none"}),
    "claim_verification_decision": _decide("claim_verification_decision", {"claim_id": "CLM-1", "verification_scope": "attribution",
                                           "status": "unverified", "qualifying_evidence_ids_json": "[]"}),
    "event_update_verification_decision": _decide("event_update_verification_decision", {"update_id": "UPD-1", "verification_scope": "attribution",
                                                  "status": "unverified", "qualifying_evidence_ids_json": "[]"}),
    "update_evidence_decision": _decide("update_evidence_decision", {"update_evidence_id": "UEV:UPD-1:ART-1", "stance": "mentions",
                                        "link_status": "inactive", "error_type": "none"}),
    "entity_alias_decision": _decide("entity_alias_decision", {"alias_id": "AL-1", "alias_status": "active", "provenance": "ART-1"}),
    "article_identity": lambda store, a1: a1.record_article_identity(
        identity_id="INJ-ID", article_id="ART-9", identity_type="content_hash", identity_value="h", normalization_version="n", observed_at=T0),
    "event_candidate_decision": lambda store, a1: a1.record_candidate(
        candidate_record_id="INJ-C", input_article_id="ART-9", candidate_event_id="EVT-1", retrieval_method="m", retrieval_version="1",
        matching_dimensions={"k": 1}, score=0.5, rationale="r", created_at=T0),
    "claim_evidence_link": lambda store, a1: a1.link_claim_evidence(
        link_id="INJ-L", claim_id="CLM-1", evidence_id="EV-NEW", created_at=T0, linker_version="t"),
    "assessment_input": lambda store, a1: a1.record_assessment(
        assessment_id="INJ-AS", event_id="EVT-1", summary_of_known_facts="s", uncertainties=[], conflicts=[], confidence_band="low",
        assessed_at=T0, method_version="m", inputs=[("claim", "CLM-1")]),
    "event_evidence_eligibility": lambda store, a1: store.append("event_article", {
        "relation_id": "REL-NEW", "event_id": "EVT-1", "article_id": "ART-9", "classification": "duplicate", "match_confidence": "low",
        "decision_rationale": "r", "review_status": "unreviewed", "created_at": T0}),
    "event_object_assignment": lambda store, a1: store.append("claim", {
        "claim_id": "CLM-NEW", "event_id": "EVT-1", "article_id": "ART-1", "subject_id": "ENT-1", "predicate": "p", "object_value": "v",
        "reported_time": T0, "attribution": "a", "verification_status": "unverified"}),
    # decision-only batches write no manifest rows, so the manifest boundary needs a fact batch
    "ledger_entry_object": lambda store, a1: a1.record_article_identity(
        identity_id="INJ-M", article_id="ART-9", identity_type="content_hash", identity_value="m", normalization_version="n", observed_at=T0),
    "decision_record": _decide("event_attribute_decision", {"event_id": "EVT-1", "attribute_name": "status", "attribute_value_json": '"paused"'}),
}


@pytest.mark.parametrize("failing_table", sorted(OPERATIONS))
def test_failure_at_every_write_boundary_rolls_everything_back_and_the_connection_stays_usable(tmp_path, failing_table):
    path = tmp_path / "a.sqlite"
    store = open_store(path)
    try:
        a1 = rich(store)
        before = head(store)
        counts_before = {
            name: store.connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in ("decision_record", "ledger_entry_object", "event_object_assignment", "relation_identity", "assessment")
        }
        injector = sqlite3.connect(path)
        injector.execute(f"CREATE TRIGGER inject_fail BEFORE INSERT ON {failing_table} BEGIN SELECT RAISE(ABORT,'injected failure'); END")
        injector.commit()
        with pytest.raises((sqlite3.DatabaseError, sqlite3.IntegrityError), match="injected failure"):
            OPERATIONS[failing_table](store, a1)
        assert head(store) == before, "ledger clock must roll back with the failed batch"
        counts_after = {name: store.connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in counts_before}
        assert counts_after == counts_before, "no partial rows, decisions, manifest or assignments may survive"
        assert audit_file(path) == []
        injector.execute("DROP TRIGGER inject_fail")
        injector.commit()
        injector.close()
        OPERATIONS[failing_table](store, a1)          # the same connection works after the failure
        assert head(store) == before + 1
        assert audit_file(path) == []
    finally:
        store.close()


# -- concurrency (threads, then separate processes) ----------------------------------------------------

def test_threads_writing_distinct_subjects_get_unique_contiguous_sequences(tmp_path):
    path = tmp_path / "a.sqlite"
    with open_store(path) as base:
        seed(base)
        for index in range(4):
            base.append("event", {"event_id": f"EVT-T{index}", "canonical_title": "t", "topic": "x", "event_type": "e",
                                  "initial_status": "candidate", "created_at": T0})
    errors: list[BaseException] = []
    barrier = threading.Barrier(4)

    def worker(index: int) -> None:
        try:
            with EventStore(path, actor_context=context(TEST_HUMAN)) as own:   # SQLite handles are thread-bound
                a1 = A1Ledger(own, actor_id=TEST_HUMAN)
                barrier.wait()
                for step in range(15):
                    a1.decide("event_attribute_decision", decision_id=f"T{index}-{step}", rationale="r", decided_at=T0,
                              fields={"event_id": f"EVT-T{index}", "attribute_name": "topic", "attribute_value_json": json.dumps(f"v{step}")})
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors, errors
    assert audit_file(path) == []
    raw = sqlite3.connect(path)
    assert raw.execute("SELECT COUNT(*), COUNT(DISTINCT ledger_seq) FROM event_attribute_decision").fetchone() == (60, 60)
    raw.close()


def test_two_writers_racing_for_one_subject_never_create_two_roots_or_a_branch(tmp_path):
    path = tmp_path / "a.sqlite"
    with open_store(path) as base:
        seed(base)
    outcomes: list[str] = []
    barrier = threading.Barrier(2)

    def worker(index: int) -> None:
        with EventStore(path, actor_context=context(TEST_HUMAN)) as own:
            a1 = A1Ledger(own, actor_id=TEST_HUMAN)
            barrier.wait()
            try:
                a1.decide("event_attribute_decision", decision_id=f"ROOT-{index}", rationale="r", decided_at=T0, action="assert",
                          fields={"event_id": "EVT-1", "attribute_name": "topic", "attribute_value_json": json.dumps(f"v{index}")})
                outcomes.append("won")
            except sqlite3.IntegrityError:
                outcomes.append("lost")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert sorted(outcomes) == ["lost", "won"]
    assert audit_file(path) == []
    raw = sqlite3.connect(path)
    assert raw.execute("SELECT COUNT(*) FROM decision_record WHERE subject_id='EVT-1:topic'").fetchone()[0] == 1
    raw.close()


_PROCESS_SCRIPT = """
import json, sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
from event_store import EventStore
from event_store_a1 import A1Ledger
from event_store_test_support import TEST_HUMAN, context
path, tag = sys.argv[3], sys.argv[4]
store = EventStore(path, actor_context=context(TEST_HUMAN))
a1 = A1Ledger(store, actor_id=TEST_HUMAN)
for step in range(20):
    a1.decide("event_attribute_decision", decision_id=f"{tag}-{step}", rationale="r", decided_at="2026-12-01T00:00:00Z",
              fields={"event_id": "EVT-1", "attribute_name": "topic", "attribute_value_json": json.dumps(f"{tag}{step}")})
store.close()
"""


def test_separate_processes_serialize_on_one_subject_and_leave_a_linear_chain(tmp_path):
    path = tmp_path / "a.sqlite"
    with open_store(path) as base:
        seed(base)
    procs = [
        subprocess.Popen([sys.executable, "-I", "-c", _PROCESS_SCRIPT, str(ROOT), str(ROOT / "tests"), str(path), tag],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for tag in ("P", "Q")
    ]
    results = [proc.communicate(timeout=120) for proc in procs]
    assert [proc.returncode for proc in procs] == [0, 0], results
    assert audit_file(path) == []
    with EventStore(path, actor_context=context(TEST_HUMAN)) as store:
        chain = at(store).chain("event_attribute", "EVT-1:topic")
        assert chain.ok and chain.length == 40


def test_a_writer_blocked_by_another_connection_proceeds_after_the_bounded_wait(tmp_path):
    path = tmp_path / "a.sqlite"
    open_store(path).close()             # provision
    # busy_timeout rộng (15 s) để Timer 0.6 s có nổ trễ trên máy CI đang tải thì ghi vẫn chờ được tới khi khoá nhả;
    # ý định giữ nguyên: lệnh ghi CHỜ khoá (>= 0.5 s) rồi tiếp tục, không lỗi.
    store = EventStore(path, actor_context=context(TEST_HUMAN), busy_timeout_ms=15_000)
    try:
        seed(store)
        blocker = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        blocker.execute("BEGIN IMMEDIATE")
        threading.Timer(0.6, lambda: blocker.execute("ROLLBACK")).start()
        started = time.monotonic()
        article(store, "ART-WAIT")       # waits on the lock, then commits as one batch
        assert time.monotonic() - started >= 0.5
        assert store.count("article") == 2
    finally:
        store.close()
    assert audit_file(path) == []

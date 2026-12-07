"""A1 integration tests: decision streams, verification, H5/H6-MVP, assignments, as-of projections.

All tests use synthetic data on a temporary local SQLite file. TrustedActorContext is a test double;
no network, AI, Telegram or production state is involved.
"""
from __future__ import annotations

import json
import sqlite3

import pytest
from event_store_test_support import TEST_HUMAN, open_store

from event_store import EventStore
from event_store_a1 import A1Ledger
from event_store_projection import Projector

T0 = "2026-12-01T00:00:00Z"


def head(store: EventStore) -> int:
    return int(store.connection.execute("SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1").fetchone()[0])


def at(store: EventStore, seq: int | None = None) -> Projector:
    return Projector(store.connection, head(store) if seq is None else seq)


def article(store, article_id, **extra):
    record = {
        "article_id": article_id, "original_url": f"https://example.test/{article_id}", "title_original": "t " + article_id,
        "title_normalized": "t " + article_id, "language": "en", "ingested_at": T0, **extra,
    }
    store.append("article", record)


def seed(store: EventStore, *, relations=("ART-1",)) -> A1Ledger:
    """One event EVT-1, articles/relations, entity, one claim from ART-1, evidence from each article."""
    for art in relations:
        article(store, art)
    store.append("event", {"event_id": "EVT-1", "canonical_title": "Bridge closed", "topic": "transport",
                           "event_type": "closure", "initial_status": "candidate", "created_at": T0,
                           "primary_actor_ids_json": ["ENT-1"], "location_ids_json": []})
    for art in relations:
        store.append("event_article", {"relation_id": "REL-" + art, "event_id": "EVT-1", "article_id": art,
                                       "classification": "new_event" if art == relations[0] else "substantive_update",
                                       "match_confidence": "high", "decision_rationale": "synthetic", "review_status": "unreviewed",
                                       "created_at": T0})
    store.append("entity", {"entity_id": "ENT-1", "entity_type": "place", "canonical_name": "Bridge", "created_at": T0})
    store.append("claim", {"claim_id": "CLM-1", "event_id": "EVT-1", "article_id": relations[0], "subject_id": "ENT-1",
                           "predicate": "is_closed", "object_value": "true", "reported_time": T0, "attribution": "ministry",
                           "verification_status": "unverified"})
    for art in relations:
        store.append("evidence", {"evidence_id": "EV-" + art, "event_id": "EVT-1", "article_id": art, "evidence_type": "text",
                                  "source_family": "wire", "independence_group": "g-" + art, "excerpt_or_locator": "quote",
                                  "captured_at": T0})
    return A1Ledger(store, actor_id=TEST_HUMAN)


def accept_and_make_eligible(a1: A1Ledger, rel: str, suffix: str = "") -> None:
    a1.decide("event_article_decision", decision_id="EAD-" + rel + suffix, rationale="reviewed", decided_at=T0,
              fields={"relation_id": rel, "classification": "new_event", "match_confidence": "high",
                      "review_status": "reviewed", "membership_status": "accepted"})
    a1.decide("event_evidence_eligibility_decision", decision_id="EED-" + rel + suffix, rationale="eligible", decided_at=T0,
              fields={"eligibility_id": "ELIG:" + rel, "status": "eligible", "exception_reason": None})


def link_supports(a1: A1Ledger, evidence: str, claim: str = "CLM-1") -> str:
    link_id = f"LNK-{claim}-{evidence}"
    a1.link_claim_evidence(link_id=link_id, claim_id=claim, evidence_id=evidence, created_at=T0, linker_version="t1")
    a1.decide("claim_evidence_link_decision", decision_id="D-" + link_id, rationale="supports", decided_at=T0,
              fields={"link_id": link_id, "stance": "supports", "link_status": "active", "error_type": "none"})
    return link_id


# -- schema / EVENT view ------------------------------------------------------------------------

def test_event_is_a_read_only_projection_of_event_identity(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        seed(store)
        view = store.connection.execute("SELECT * FROM event WHERE event_id='EVT-1'").fetchone()
        assert view["canonical_title"] == "Bridge closed" and view["status"] == "candidate"
        assert view["current_assessment_id"] is None and view["last_updated_at"] is None
    raw = sqlite3.connect(tmp_path / "a.sqlite")
    for sql in ("INSERT INTO event(event_id) VALUES ('X')", "UPDATE event SET status='x'", "DELETE FROM event"):
        with pytest.raises(sqlite3.DatabaseError, match="read-only projection"):
            raw.execute(sql)
    raw.close()


def test_every_origin_object_gets_exactly_one_root_assignment_in_its_own_batch(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        seed(store)
        rows = store.connection.execute("SELECT object_type, object_id, ledger_seq FROM event_object_assignment").fetchall()
        kinds = {(r["object_type"], r["object_id"]) for r in rows}
        assert {("event_article_relation", "REL-ART-1"), ("claim", "CLM-1"), ("evidence_eligibility", "ELIG:REL-ART-1")} <= kinds
        for r in rows:
            owner = store.connection.execute(
                "SELECT ledger_seq FROM claim WHERE claim_id=?", (r["object_id"],)).fetchone() if r["object_type"] == "claim" else None
            if owner:
                assert owner["ledger_seq"] == r["ledger_seq"]
        manifest = {tuple(r) for r in store.connection.execute(
            "SELECT object_type, object_id FROM ledger_entry_object WHERE object_type='event_object_assignment'").fetchall()}
        assert len(manifest) == len(rows)


# -- P1-R7 attributes, current_assessment_id, last_updated_at -------------------------------------

def test_attribute_chain_fallback_and_as_of(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store)

        def decide(did, value, action=None):
            a1.decide("event_attribute_decision", decision_id=did, rationale="r", decided_at=T0, action=action,
                      fields={"event_id": "EVT-1", "attribute_name": "status", "attribute_value_json": json.dumps(value)})
            return head(store)
        s0 = head(store)
        s1 = decide("D1", "ongoing")
        s2 = decide("D2", "paused")
        a1.decide("event_attribute_decision", decision_id="D3", rationale="undo", decided_at=T0, action="revoke",
                  fields={"event_id": "EVT-1", "attribute_name": "status"})
        s3 = head(store)
        a1.decide("event_attribute_decision", decision_id="D4", rationale="undo", decided_at=T0, action="revoke",
                  fields={"event_id": "EVT-1", "attribute_name": "status"})
        s4 = head(store)
        status = lambda seq: at(store, seq).event("EVT-1")["status"]  # noqa: E731
        assert (status(s0), status(s1), status(s2), status(s3), status(s4)) == (
            "candidate", "ongoing", "paused", "ongoing", "candidate")
        assert at(store, 0).event("EVT-1") is None  # identity itself is invisible before it was written
        assert store.connection.execute("SELECT status FROM event").fetchone()[0] == "candidate"
        chain = at(store).chain("event_attribute", "EVT-1:status")
        assert chain.ok and chain.effective_id is None and chain.length == 4


def test_current_assessment_is_ordered_by_ledger_seq_only(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store)
        for ident, assessed in (("AS-1", "2026-12-09T00:00:00Z"), ("AS-2", "2026-12-02T00:00:00Z")):  # later seq, earlier assessed_at
            a1.record_assessment(assessment_id=ident, event_id="EVT-1", summary_of_known_facts="s", uncertainties=[],
                                 conflicts=[], confidence_band="medium", assessed_at=assessed, method_version="m1",
                                 inputs=[("claim", "CLM-1")])
        assert at(store).event("EVT-1")["current_assessment_id"] == "AS-2"
        assert store.connection.execute("SELECT current_assessment_id FROM event").fetchone()[0] == "AS-2"
        first = int(store.connection.execute("SELECT ledger_seq FROM assessment WHERE assessment_id='AS-1'").fetchone()[0])
        assert at(store, first).event("EVT-1")["current_assessment_id"] == "AS-1"
        assert [r["input_ref_id"] for r in at(store).assessment_inputs("AS-1")] == ["CLM-1"]


def test_assessment_inputs_are_closed_in_their_own_batch_and_must_match_the_event(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store)
        with pytest.raises(Exception, match="belong to the assessment event|unique|exists"):
            a1.record_assessment(assessment_id="AS-X", event_id="EVT-1", summary_of_known_facts="s", uncertainties=[],
                                 conflicts=[], confidence_band="low", assessed_at=T0, method_version="m1",
                                 inputs=[("claim", "CLM-NOPE")])
        assert store.count("assessment") == 0
        a1.record_assessment(assessment_id="AS-1", event_id="EVT-1", summary_of_known_facts="s", uncertainties=[],
                             conflicts=[], confidence_band="low", assessed_at=T0, method_version="m1", inputs=[("claim", "CLM-1")])
        with pytest.raises(Exception):  # direct late input is not even in the generic API; scoped writer is the only path
            a1.db.run_batch(lambda s: s.execute(
                "INSERT INTO assessment_input(input_id,assessment_id,input_type,input_ref_id,ledger_seq) VALUES ('Z','AS-1','claim','CLM-1',?)",
                (s.ledger_seq,)), entry_type="attack")


# -- H5 ---------------------------------------------------------------------------------------

def test_article_identity_duplicates_live_blog_versions_and_syndication_cycles(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store, relations=("ART-1", "ART-2"))
        ident = dict(article_id="ART-1", identity_type="canonical_url_version", normalization_version="n1", observed_at=T0)
        a1.record_article_identity(identity_id="I1", identity_value="https://example.test/live#v1", **ident)
        a1.record_article_identity(identity_id="I2", identity_value="https://example.test/live#v2", **ident)  # changed version
        with pytest.raises(sqlite3.IntegrityError):  # same version on another article
            a1.record_article_identity(identity_id="I3", identity_value="https://example.test/live#v1",
                                       **{**ident, "article_id": "ART-2"})
        # content hashes legitimately repeat across articles: candidate relation, not rejection
        a1.record_article_identity(identity_id="I4", article_id="ART-1", identity_type="content_hash",
                                   identity_value="abc", normalization_version="n1", observed_at=T0)
        a1.record_article_identity(identity_id="I5", article_id="ART-2", identity_type="content_hash",
                                   identity_value="abc", normalization_version="n1", observed_at=T0)
        with pytest.raises(sqlite3.IntegrityError):
            a1.record_article_identity(identity_id="I6", article_id="ART-1", identity_type="content_hash",
                                       identity_value="abc", normalization_version="n1", observed_at=T0)
        article(store, "ART-3", syndication_parent_id="ART-1")
        with pytest.raises(sqlite3.IntegrityError, match="syndication parent"):
            article(store, "ART-SELF", syndication_parent_id="ART-SELF")
        with pytest.raises(sqlite3.IntegrityError, match="syndication parent"):
            article(store, "ART-ORPHAN", syndication_parent_id="ART-MISSING")
        assert store.count("article") == 3


# -- H6-MVP -----------------------------------------------------------------------------------

def alias(store, alias_id, text, *, language="km", script="Khmr", **extra):
    store.append("entity_alias", {"alias_id": alias_id, "entity_id": "ENT-1", "alias": text, "language": language,
                                  "script": script, "source_article_id": "ART-1", "created_at": T0, **extra})


def test_alias_preserves_original_derives_nfc_key_and_never_equates_km_with_khm(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        seed(store)
        decomposed = "Café ​Bridge"  # combining acute + zero-width space
        alias(store, "AL-1", decomposed, language="fr", script="Latn")
        alias(store, "AL-2", "ស្ពាន", language="km", script="Khmr")
        alias(store, "AL-3", "ស្ពាន", language="khm", script="Khmr")  # distinct tag, same text: still its own row
        rows = {r["alias_id"]: r for r in store.rows("entity_alias")}
        assert rows["AL-1"]["alias"] == decomposed                      # original untouched
        assert rows["AL-1"]["alias_normalized"] == "Café Bridge"   # NFC, invisible char removed, whitespace collapsed
        assert rows["AL-2"]["language"] == "km" and rows["AL-3"]["language"] == "khm"
        with pytest.raises(ValueError, match="alias_normalized"):
            alias(store, "AL-4", "x", alias_normalized="forged", language="en", script="Latn")
        for bad in ({"language": "not a tag"}, {"language": "k"}, {"script": "khmer"}, {"script": "KHMR"}):
            with pytest.raises(ValueError):
                alias(store, "AL-BAD", "y", **{"language": "km", "script": "Khmr", **bad})
        with pytest.raises(ValueError, match="provenance"):
            store.append("entity_alias", {"alias_id": "AL-5", "entity_id": "ENT-1", "alias": "z", "language": "en",
                                          "script": "Latn", "created_at": T0})
        assert store.count("entity_alias") == 3


def test_alias_history_is_append_only_human_reviewed_and_lookup_only_uses_reviewed_aliases(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store)
        alias(store, "AL-1", "ស្ពាន")
        key = store.rows("entity_alias")[0]["alias_normalized"]
        s_fact = head(store)
        assert at(store).alias_lookup(key) == []                              # unreviewed alias is not a match
        assert at(store).alias_history("ENT-1")[0]["alias_status"] == "unreviewed"

        def review(did, status, **kw):
            a1.decide("entity_alias_decision", decision_id=did, rationale="human review", decided_at=T0,
                      fields={"alias_id": "AL-1", "alias_status": status, "provenance": "ART-1", **kw})
            return head(store)
        s_active = review("AD-1", "active")
        s_retired = review("AD-2", "retired", valid_to="2026-12-31T00:00:00Z")
        assert [a["alias_id"] for a in at(store, s_active).alias_lookup(key)] == ["AL-1"]
        assert at(store, s_retired).alias_lookup(key) == []
        assert at(store, s_fact).alias_lookup(key) == []                      # as-of: history is preserved
        assert [d["alias_status"] for d in at(store).alias_history("ENT-1")[0]["decisions"]] == ["active", "retired"]
        with pytest.raises(ValueError, match="valid_from"):
            review("AD-3", "corrected", valid_from="2027-01-01T00:00:00Z", valid_to="2026-01-01T00:00:00Z")
        raw = sqlite3.connect(tmp_path / "a.sqlite")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            raw.execute("UPDATE entity_alias SET alias='x'")
        raw.close()


def test_alias_decision_requires_a_registered_human_actor(tmp_path):
    path = tmp_path / "a.sqlite"
    with open_store(path) as store:
        seed(store)
        alias(store, "AL-1", "ស្ពាន")
    # the batch actor is a registered *system* actor, never human
    from event_store_test_support import TEST_BOOTSTRAP, context
    with EventStore(path, actor_context=context(TEST_BOOTSTRAP)) as boot:
        a1 = A1Ledger(boot, actor_id=TEST_BOOTSTRAP)
        with pytest.raises(Exception, match="human|eligib"):
            a1.decide("entity_alias_decision", decision_id="X", rationale="r", decided_at=T0,
                      fields={"alias_id": "AL-1", "alias_status": "active", "provenance": "p"})
        assert boot.count("entity_alias") == 1


# -- C1 / H4 / T05 -----------------------------------------------------------------------------

def verify_claim(a1, did, status, evidence, scope="attribution", action=None):
    a1.decide("claim_verification_decision", decision_id=did, rationale="verify", decided_at=T0, action=action,
              fields={"claim_id": "CLM-1", "verification_scope": scope, "status": status,
                      "qualifying_evidence_ids_json": json.dumps(evidence)})
    return None


def test_verification_fails_closed_without_current_eligible_supporting_evidence(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store, relations=("ART-1", "ART-2"))
        before = head(store)
        with pytest.raises((PermissionError, ValueError, sqlite3.IntegrityError)):   # no ids at all
            verify_claim(a1, "V0", "partially_verified", [])
        with pytest.raises(PermissionError, match="no link"):                          # no link
            verify_claim(a1, "V1", "partially_verified", ["EV-ART-1"])
        link_supports(a1, "EV-ART-1")
        with pytest.raises(PermissionError, match="not currently eligible|inactive_ineligible"):  # link exists, not eligible
            verify_claim(a1, "V2", "partially_verified", ["EV-ART-1"])
        assert at(store).claim_support("CLM-1", "attribution", "partially_verified", ["EV-ART-1"]).ok is False
        assert head(store) > before  # the successful link batches advanced the clock; the failed ones did not
        seqs = [r[0] for r in store.connection.execute("SELECT ledger_seq FROM ledger_entry ORDER BY ledger_seq")]
        assert seqs == list(range(1, len(seqs) + 1))   # no gaps from rejected attempts
        accept_and_make_eligible(a1, "REL-ART-1")
        verify_claim(a1, "V3", "partially_verified", ["EV-ART-1"])
        assert at(store).verification("claim", "CLM-1", "attribution")["current_status"] == "partially_verified"


def test_eligibility_revocation_downgrades_a_stale_verified_decision_and_reinstatement_needs_a_new_decision(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store)
        accept_and_make_eligible(a1, "REL-ART-1")
        link_supports(a1, "EV-ART-1")
        verify_claim(a1, "V1", "verified", ["EV-ART-1"], scope="attribution")
        s_ok = head(store)
        assert at(store).verification("claim", "CLM-1", "attribution")["current_status"] == "verified"
        a1.decide("event_evidence_eligibility_decision", decision_id="EED-REV", rationale="withdrawn", decided_at=T0,
                  action="revoke", fields={"eligibility_id": "ELIG:REL-ART-1"})
        stale = at(store).verification("claim", "CLM-1", "attribution")
        assert stale["recorded_status"] == "verified" and stale["current_status"] == "unverified" and stale["support_lost"]
        assert at(store).link("LNK-CLM-1-EV-ART-1")["status"] == "inactive_ineligible"   # history kept, support gone
        assert at(store, s_ok).verification("claim", "CLM-1", "attribution")["current_status"] == "verified"  # as-of kept
        a1.decide("event_evidence_eligibility_decision", decision_id="EED-RE", rationale="reinstated", decided_at=T0,
                  action="assert" if False else None, fields={"eligibility_id": "ELIG:REL-ART-1", "status": "eligible",
                                                              "exception_reason": None})
        assert at(store).verification("claim", "CLM-1", "attribution")["current_status"] == "verified"
        assert at(store).chain("evidence_eligibility", "ELIG:REL-ART-1").length == 3


def test_eligibility_without_accepted_membership_needs_an_explicit_reviewed_exception(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store)
        with pytest.raises(PermissionError, match="accepted membership"):
            a1.decide("event_evidence_eligibility_decision", decision_id="E1", rationale="r", decided_at=T0,
                      fields={"eligibility_id": "ELIG:REL-ART-1", "status": "eligible", "exception_reason": None})
        a1.decide("event_evidence_eligibility_decision", decision_id="E2", rationale="r", decided_at=T0,
                  fields={"eligibility_id": "ELIG:REL-ART-1", "status": "eligible", "exception_reason": "official statement"})
        assert at(store).article_eligible("EVT-1", "ART-1") == {"eligible": True, "reason": "exception"}
        with pytest.raises(ValueError, match="requires review_status=reviewed"):
            a1.decide("event_article_decision", decision_id="M1", rationale="r", decided_at=T0,
                      fields={"relation_id": "REL-ART-1", "classification": "new_event", "match_confidence": "high",
                              "review_status": "unreviewed", "membership_status": "accepted"})


def test_underlying_truth_needs_independent_evidence_from_another_article(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store, relations=("ART-1", "ART-2"))
        for rel in ("REL-ART-1", "REL-ART-2"):
            accept_and_make_eligible(a1, rel)
        link_supports(a1, "EV-ART-1")
        link_supports(a1, "EV-ART-2")
        # attribution by the origin article alone is fine ...
        verify_claim(a1, "V1", "verified", ["EV-ART-1"], scope="attribution")
        # ... but it can never satisfy underlying_truth, and neither can an evidence of unknown lineage
        for evidence in (["EV-ART-1"], ["EV-ART-2"]):
            with pytest.raises(PermissionError, match="independent evidence"):
                verify_claim(a1, "V-T", "verified", evidence, scope="underlying_truth")
        a1.decide("evidence_independence_decision", decision_id="I1", rationale="syndicated copy", decided_at=T0,
                  fields={"evidence_id": "EV-ART-2", "source_family_asserted": "wire", "independence_group": "g-1",
                          "lineage_parent_evidence_id": "EV-ART-1", "relationship": "syndicated"})
        with pytest.raises(PermissionError, match="independent evidence"):
            verify_claim(a1, "V-T", "verified", ["EV-ART-2"], scope="underlying_truth")
        a1.decide("evidence_independence_decision", decision_id="I2", rationale="found independent", decided_at=T0,
                  fields={"evidence_id": "EV-ART-2", "source_family_asserted": "agency", "independence_group": "g-2",
                          "lineage_parent_evidence_id": None, "relationship": "independent"})
        verify_claim(a1, "V-T", "verified", ["EV-ART-2"], scope="underlying_truth")
        assert at(store).verification("claim", "CLM-1", "underlying_truth")["current_status"] == "verified"
        # late discovery of syndication appends a decision; earlier projection is preserved
        s_before = head(store)
        a1.decide("evidence_independence_decision", decision_id="I3", rationale="syndication discovered", decided_at=T0,
                  fields={"evidence_id": "EV-ART-2", "source_family_asserted": "wire", "independence_group": "g-1",
                          "lineage_parent_evidence_id": "EV-ART-1", "relationship": "same_origin"})
        assert at(store).verification("claim", "CLM-1", "underlying_truth")["current_status"] == "unverified"
        assert at(store, s_before).verification("claim", "CLM-1", "underlying_truth")["current_status"] == "verified"


def test_lineage_cycles_and_contradicting_links_do_not_support(tmp_path):
    with open_store(tmp_path / "a.sqlite") as store:
        a1 = seed(store, relations=("ART-1", "ART-2"))
        a1.decide("evidence_independence_decision", decision_id="I1", rationale="r", decided_at=T0,
                  fields={"evidence_id": "EV-ART-2", "source_family_asserted": "w", "independence_group": "g",
                          "lineage_parent_evidence_id": "EV-ART-1", "relationship": "translated"})
        with pytest.raises(ValueError, match="cycle"):
            a1.decide("evidence_independence_decision", decision_id="I2", rationale="r", decided_at=T0,
                      fields={"evidence_id": "EV-ART-1", "source_family_asserted": "w", "independence_group": "g",
                              "lineage_parent_evidence_id": "EV-ART-2", "relationship": "same_origin"})
        with pytest.raises(sqlite3.IntegrityError):  # independent/unclear must not name a parent; others must
            a1.decide("evidence_independence_decision", decision_id="I3", rationale="r", decided_at=T0,
                      fields={"evidence_id": "EV-ART-2", "source_family_asserted": "w", "independence_group": "g",
                              "lineage_parent_evidence_id": "EV-ART-1", "relationship": "independent"})
        accept_and_make_eligible(a1, "REL-ART-1")
        a1.link_claim_evidence(link_id="L-C", claim_id="CLM-1", evidence_id="EV-ART-1", created_at=T0, linker_version="t")
        a1.decide("claim_evidence_link_decision", decision_id="LD1", rationale="r", decided_at=T0,
                  fields={"link_id": "L-C", "stance": "contradicts", "link_status": "active", "error_type": "none"})
        with pytest.raises(PermissionError, match="contradicts"):
            verify_claim(a1, "V1", "partially_verified", ["EV-ART-1"])
        assert at(store).independence("EV-ART-1")["relationship"] == "unclear"   # never presumed independent

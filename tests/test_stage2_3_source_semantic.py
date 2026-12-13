"""Tests for GĐ 2 (Global Source Intelligence) and GĐ 3 (Advanced Semantic Filtering)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import semantic_filter
import source_intelligence


def test_source_registry_includes_research_opinionated_and_independence_groups():
    reg = source_intelligence.build_source_registry()
    types = {r["source_type"] for r in reg}
    assert "official" in types
    assert "press" in types
    assert "research" in types
    assert all(r.get("independence_group") for r in reg)
    assert all(0 <= r.get("trust_score", -1) <= 100 for r in reg)

    # Mirrored AKP endpoints must share independence_group
    akp_web = next(r for r in reg if "akp.gov.kh" in r["source_id"])
    akp_tg = next(r for r in reg if "TheAKP" in r["source_id"])
    assert akp_web["independence_group"] == akp_tg["independence_group"] == "kh_state_akp"


def test_dead_source_detection_and_crosscheck_suggestions():
    now = 1_700_000_000.0
    health_state = {
        "src:https://mef.gov.kh/": {
            "last_attempt": now - 100,
            "last_ok": now - 100 * 3600,
            "fail": 7,
            "ok": 1,
            "err": "HTTP 503",
        }
    }
    dead = source_intelligence.detect_dead_sources(health_state, now=now, min_consecutive_failures=5)
    mef = next(d for d in dead if d["source_id"] == "src:https://mef.gov.kh/")
    assert mef["access_status"] == "FAILED"
    assert mef["consecutive_failures"] == 7
    assert mef["crosscheck_candidates"]
    assert all(c["independence_group"] != "kh_mef" for c in mef["crosscheck_candidates"])


def test_discover_candidate_endpoints_extracts_rss_and_atom():
    html = """
    <html><head>
      <link rel="alternate" type="application/rss+xml" href="/feed.xml" />
      <link rel="alternate" type="application/atom+xml" href="https://example.org/atom.xml" />
      <link rel="stylesheet" href="/style.css" />
    </head></html>
    """
    found = source_intelligence.discover_candidate_endpoints(html, "https://example.org/news/")
    assert [f["url"] for f in found] == [
        "https://example.org/feed.xml",
        "https://example.org/atom.xml",
    ]


def test_semantic_filter_catches_indirect_adb_loan_and_trade_without_literal_keywords():
    # Roadmap example 1: omits literal "ADB" acronym, uses full name & Phnom Penh
    loan_item = {
        "id": "ind-1",
        "title": "Asian Development Bank approves $30 million concessional loan for Phnom Penh water supply",
        "desc": "Multilateral financing agreement signed with Ministry of Economy and Finance.",
        "domain": "adb.org",
        "official": True,
    }
    prof = semantic_filter.evaluate_semantic_profile(loan_item)
    assert "development_finance" in prof["concept_tags"]
    assert prof["critical_protected"] is True
    assert prof["relevance_level"] == "A"
    assert prof["importance_score"] >= 4

    # Roadmap example 2: omits literal "Cambodia" in title, discusses EBA/garment trade in Phnom Penh
    trade_item = {
        "id": "ind-2",
        "title": "EU reviews EBA tariff preferences affecting Phnom Penh garment and footwear exports",
        "desc": "Trade delegation discusses customs rules and export volumes.",
        "domain": "reuters.com",
        "official": False,
    }
    prof2 = semantic_filter.evaluate_semantic_profile(trade_item)
    assert "economic_trade" in prof2["concept_tags"]
    assert prof2["relevance_score"] >= 0.5
    assert semantic_filter.route_filtering_decision(trade_item)["route"] in ("KEEP", "REVIEW", "FASTTRACK_CRITICAL")


def test_semantic_filter_drops_noise_and_detects_new_information():
    junk = {
        "id": "j1",
        "title": "Top 10 celebrity beauty pageant moments and football scores",
        "desc": "Showbiz horoscope update.",
        "domain": "tabloid.example.com",
    }
    assert semantic_filter.route_filtering_decision(junk)["route"] == "DROP"

    prior = [{
        "id": "p1",
        "title": "ADB approves $30 million loan for Cambodia water project",
        "desc": "Approved by board.",
    }]
    disbursed = {
        "id": "p2",
        "title": "ADB disburses first $12 million tranche for Cambodia water project",
        "desc": "Disbursement milestone completed.",
    }
    nov = semantic_filter.detect_new_information(disbursed, prior)
    assert nov["is_new_information"] is True
    assert nov["is_duplicate"] is False

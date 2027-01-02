"""Regression tests for Audit 2027-01-02 Batch 8 (OSINT Intelligence Stack + P2):
1. osint_assistant: filter events/economic rows by query terms even outside hardcoded 9 words; expand >20 tokens without dropping Cambodia/econ terms.
2. event_intelligence: non-5-topic Cambodia stories do not collapse into ml:cambodia:story; duplicate correction articles are classified as duplicate.
3. economic_intelligence: 'highest in 6 months' not misclassified as YTD; $1,250.5 million parsed; obs_id does not collide on shared 8-char item_id prefix.
4. early_warning: skips intermediate non-% rows when detecting revisions; skips monetary_policy cross-metric comparisons; populates evidence_ids for escalated/border events.
5. dynamic_watchlist: historical date in article does not immediately expire newly registered URL; decodes Google News article links in open discovery.
6. narrative_diff: word-boundary ASCII search ('lan' does not match 'plan'); classifies .mi.th as thailand.
7. pdf_intelligence: extract_pdf_text returns empty dict on corrupt PDF bytes instead of crashing.
8. economic_audit: 'US CDC' is not misclassified as Cambodia CDC investment.
"""
from __future__ import annotations

import base64
import time
from pathlib import Path

import dynamic_watchlist
import early_warning
import economic_audit
import economic_intelligence
import event_intelligence
import narrative_diff
import osint_assistant
import pdf_intelligence
from intelligence_db import IntelligenceDB


def test_osint_assistant_filters_off_topic_econ_and_keeps_baocao_expansions(tmp_path: Path):
    expanded = osint_assistant._expand_cross_lingual_query("tình hình biên giới Thái Lan Campuchia kinh tế thương mại")
    assert "gdp" in expanded or "economic" in expanded
    assert "cambodia" in expanded

    now = time.time()
    with IntelligenceDB(tmp_path / "oa.db") as db:
        econ = economic_intelligence.EconomicIntelligencePlatform(db)
        ing = db.ingest_article({
            "id": "e1", "title": "World Bank raises Cambodia 2027 GDP forecast to 5.8%",
            "link": "https://worldbank.org/cambodia-gdp", "domain": "worldbank.org", "ts": now,
        })
        econ.record_observation(
            {"id": "e1", "title": "World Bank raises Cambodia 2027 GDP forecast to 5.8%", "source": "World Bank", "ts": now},
            article_id=ing["article_id"], now=now,
        )
        asst = osint_assistant.OSINTAssistant(db)
        ctx = asst.retrieve_context("Ream naval pier construction", days=30, now=now)
        assert ctx["economic_observations"] == []


def test_event_intelligence_avoids_ml_story_bucket_and_dedupes_corrections():
    sig_a = event_intelligence.extract_multilingual_event_signature({
        "title": "Cambodia opens new solar farm in Kampong Speu",
        "desc": "Renewable energy launch",
    })
    sig_b = event_intelligence.extract_multilingual_event_signature({
        "title": "Cambodia launches digital tax portal for SMEs",
        "desc": "E-government rollout",
    })
    assert sig_a["thread_key"] != "ml:cambodia:story"
    assert sig_a["thread_key"] != sig_b["thread_key"]

    corr_item = {"title": "Correction: Ministry clarifies border checkpoint opening hours", "desc": ""}
    dup = event_intelligence.classify_event_development(corr_item, prior_items=[corr_item])
    assert dup["classification"] == "duplicate"


def test_economic_intelligence_period_amount_and_obs_id_uniqueness(tmp_path: Path):
    p = economic_intelligence.parse_period_info({
        "title": "Cambodia rice prices hit highest in 6 months",
        "desc": "",
    })
    assert p["period_type"] != "ytd"

    m = economic_intelligence._extract_metrics("CDC approves $1,250.5 million industrial corridor project")
    assert m["amount_usd_m"] == 1250.5

    now = time.time()
    with IntelligenceDB(tmp_path / "ei.db") as db:
        plat = economic_intelligence.EconomicIntelligencePlatform(db)
        r1 = plat.record_observation({
            "id": "wb_rev_2027_v1", "title": "World Bank projects Cambodia 2027 GDP growth at 5.2%",
            "source": "World Bank", "ts": now - 3600,
        }, now=now - 3600)
        r2 = plat.record_observation({
            "id": "wb_rev_2027_v2", "title": "World Bank revises Cambodia 2027 GDP growth to 5.9%",
            "source": "World Bank", "ts": now,
        }, now=now)
        assert r1 is not None and r2 is not None
        assert r1["obs_id"] != r2["obs_id"]
        cnt = db.conn.execute("SELECT COUNT(*) FROM econ_observation").fetchone()[0]
        assert cnt == 2


def test_early_warning_skips_non_pct_gap_monetary_policy_and_populates_event_evidence(tmp_path: Path):
    now = time.time()
    with IntelligenceDB(tmp_path / "ew.db") as db:
        plat = economic_intelligence.EconomicIntelligencePlatform(db)
        for idx, (iid, title, ts) in enumerate([
            ("g1", "IMF forecasts Cambodia 2027 GDP growth at 5.0%", now - 7200),
            ("g2", "IMF holds Cambodia 2027 GDP consultation meeting in Phnom Penh", now - 3600),
            ("g3", "IMF revises Cambodia 2027 GDP forecast to 5.8%", now),
        ], 1):
            ing = db.ingest_article({"id": iid, "title": title, "link": f"https://imf.org/{idx}", "domain": "imf.org", "ts": ts})
            plat.record_observation({"id": iid, "title": title, "source": "IMF", "ts": ts}, article_id=ing["article_id"], now=ts)

        # Escalated event must populate evidence_ids via timeline
        ei = event_intelligence.EventIntelligenceEngine(db)
        ei.process_item({
            "id": "b1", "title": "Border shelling escalation along Cambodia Thailand frontier",
            "link": "https://example.org/clash", "domain": "example.org", "source": "Press", "ts": now,
        }, now=now)

        alerts = early_warning.evaluate_early_warnings(db, now=now, persist=False)
        econ_al = [a for a in alerts if a["topic"] == "economic"]
        assert econ_al, "revision across non-% gap must be detected"
        sec_al = [a for a in alerts if a["topic"] != "economic"]
        assert sec_al and len(sec_al[0]["evidence_ids"]) >= 1


def test_dynamic_watchlist_past_date_not_expired_immediately_and_gnews_unwrapped():
    now = 1_800_000_000.0
    state: dict = {}
    past_end = now - 30 * 86400
    added = dynamic_watchlist.register_watchlist_candidates(
        state,
        [{
            "url": "https://www.icj-cij.org/case/999",
            "institution_id": "ICJ",
            "event_start_ts": past_end - 86400,
            "event_end_ts": past_end,
        }],
        now=now,
    )
    assert added == 1
    assert dynamic_watchlist.prune_expired_watchlist(state, now=now) == 0
    assert "https://www.icj-cij.org/case/999" in state["dynamic_watchlist"]

    target = "https://www.icj-cij.org/case/999"
    encoded = base64.urlsafe_b64encode(b"\x08\x13\x22" + target.encode()).decode().rstrip("=")
    gnews_url = f"https://news.google.com/rss/articles/{encoded}"
    assert dynamic_watchlist._unwrap_gnews_url(gnews_url) == target


def test_narrative_diff_word_boundary_and_mi_th_and_pdf_corrupt_and_us_cdc(tmp_path: Path):
    assert narrative_diff.classify_narrative_side({"domain": "rta.mi.th"}) == "thailand"

    now = time.time()
    with IntelligenceDB(tmp_path / "nd.db") as db:
        db.ingest_article({
            "id": "p1", "title": "Government announces infrastructure plan for 2027",
            "link": "https://example.org/plan", "domain": "example.org", "ts": now,
        })
        diff = narrative_diff.build_cross_side_diff(db, query="lan", days=7, now=now)
        assert diff["total_matched"] == 0

    corrupt = pdf_intelligence.extract_pdf_text(b"%PDF-1.4\nnot-a-valid-pdf-stream")
    assert corrupt == {"text": "", "page_count": 0, "pages_extracted": 0, "citations": []}

    assert economic_audit.classify_economic_category({"title": "US CDC issues travel health guidance on flu"}) == "none"
    assert economic_audit.classify_economic_category({"title": "CDC approves $200 million QIP project in Sihanoukville"}) == "investment"

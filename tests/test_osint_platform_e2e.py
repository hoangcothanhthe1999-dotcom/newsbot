"""End-to-end verification tests for GĐ 4–10 (Persistent DB, Event Engine,
Entity Graph, Strategic Intelligence, Economic Platform, Early Warning, OSINT Assistant).
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import early_warning
import entity_graph
import event_intelligence
import osint_assistant
import strategic_intelligence
from event_store import EventStore
from intelligence_db import IntelligenceDB


def test_intelligence_db_v9_fts5_provenance_and_v8_sync(tmp_path):
    # Create a v8 EventStore and verify read-only sync into IntelligenceDB v9
    v8_path = tmp_path / "shadow_v8.db"
    v8 = EventStore(v8_path)
    v8.close()

    idb_path = tmp_path / "intel_v9.db"
    with IntelligenceDB(idb_path) as db:
        assert db.sync_from_event_store_v8(v8_path) == 0
        res = db.ingest_article(
            {
                "id": "art_kh_1",
                "title": "Cambodia and Thailand hold GBC border security talks in Phnom Penh",
                "desc": "Defense ministries discussed border checkpoints.",
                "link": "https://mod.gov.kh/news/1",
                "domain": "mod.gov.kh",
                "source": "MOD Cambodia",
                "lang": "en",
                "official": True,
                "published_at": 1_700_000_000.0,
            }
        )
        assert res["article_id"] == "art_kh_1"
        hits = db.search_articles_fts("Phnom Penh border")
        assert len(hits) == 1
        assert hits[0]["article_id"] == "art_kh_1"
        assert db.verify_provenance_integrity() == []


def test_multilingual_event_clustering_7class_updates_conflict_and_correction(tmp_path):
    with IntelligenceDB(tmp_path / "events.db") as db:
        eng = event_intelligence.EventIntelligenceEngine(db)
        base_ts = 1_700_000_000.0

        # 1. Initial Khmer article on Cambodia-Thailand border
        r1 = eng.process_item(
            {
                "id": "ev1",
                "title": "កម្ពុជា និងថៃ ជួបប្រជុំពិភាក្សាបញ្ហាព្រំដែន",
                "link": "https://akp.gov.kh/1",
                "domain": "akp.gov.kh",
                "lang": "km",
                "official": True,
            },
            now=base_ts,
        )
        assert r1["classification"] == "new_event"

        # 2. English official reaction clusters into the SAME multilingual thread
        r2 = eng.process_item(
            {
                "id": "ev2",
                "title": "Thailand Foreign Ministry responds on Cambodia border talks",
                "link": "https://mfa.go.th/1",
                "domain": "mfa.go.th",
                "lang": "en",
                "official": True,
            },
            now=base_ts + 3600,
        )
        assert r2["event_id"] == r1["event_id"]
        assert r2["classification"] == "official_reaction"

        # 3. Denial triggers conflict detection + disputed status
        r3 = eng.process_item(
            {
                "id": "ev3",
                "title": "MOD Cambodia denies border firing allegations and confirms talks",
                "link": "https://mod.gov.kh/2",
                "domain": "mod.gov.kh",
                "lang": "en",
                "official": True,
            },
            now=base_ts + 7200,
        )
        assert r3["event_id"] == r1["event_id"]

        # 4. Correction preserves prior update row via supersedes_update_id
        r4 = eng.process_item(
            {
                "id": "ev4",
                "title": "Correction: Cambodia-Thailand border talks scheduled for 14:00",
                "link": "https://akp.gov.kh/2",
                "domain": "akp.gov.kh",
                "lang": "en",
                "official": True,
            },
            now=base_ts + 10800,
        )
        assert r4["classification"] == "correction"
        tl = eng.get_event_timeline(r1["event_id"])
        assert tl is not None
        assert len(tl["timeline"]) == 4
        assert tl["timeline"][-1]["is_correction"] == 1
        assert tl["timeline"][-1]["supersedes_update_id"] == r3["update_id"]


def test_event_update_golden_16_evaluation():
    golden = ROOT / "golden" / "event_update_golden_16.jsonl"
    res = event_intelligence.evaluate_event_update_golden(golden)
    assert res["total"] == 16
    assert res["accuracy"] >= 0.75


def test_entity_graph_requires_evidence_and_builds_agency_profile(tmp_path):
    with IntelligenceDB(tmp_path / "graph.db") as db:
        entity_graph.ensure_seed_entities(db)
        with pytest.raises(ValueError, match="evidence_id"):
            entity_graph.add_evidenced_relation(
                db,
                src_entity_id="ent_adb",
                predicate="financed_or_loaned",
                dst_entity_id="ent_mef",
                evidence_id="",
                article_id="art_missing",
            )

        # Mere co-occurrence without explicit predicate must NOT create a relation
        ing_co = db.ingest_article(
            {
                "id": "co1",
                "title": "Hun Manet and ADB attend opening ceremony in Phnom Penh",
                "link": "https://example.org/co1",
                "domain": "example.org",
            }
        )
        co_res = entity_graph.extract_entities_and_relations(
            db,
            {"title": "Hun Manet and ADB attend opening ceremony in Phnom Penh"},
            article_id=ing_co["article_id"],
            evidence_id=ing_co["evidence_id"],
        )
        assert co_res["relations"] == []

        # Explicit financing relation MUST create an evidenced edge
        ing_fin = db.ingest_article(
            {
                "id": "fin1",
                "title": "ADB approves $30 million concessional loan for Cambodia's MEF water supply project",
                "link": "https://adb.org/loan/1",
                "domain": "adb.org",
                "official": True,
                "published_raw": "2026-12-10",
            }
        )
        fin_res = entity_graph.extract_entities_and_relations(
            db,
            {
                "title": "ADB approves $30 million concessional loan for Cambodia's MEF water supply project",
                "published_raw": "2026-12-10",
            },
            article_id=ing_fin["article_id"],
            evidence_id=ing_fin["evidence_id"],
        )
        assert len(fin_res["relations"]) == 1
        prof = entity_graph.query_entity_profile(db, "ក្រសួងសេដ្ឋកិច្ច និងហិរញ្ញវត្ថុ")
        assert prof is not None
        assert len(prof["incoming_relations"]) == 1
        assert prof["incoming_relations"][0]["evidence_url"] == "https://adb.org/loan/1"


def test_full_osint_pipeline_economic_strategic_early_warning_and_assistant(tmp_path):
    now = 1_700_000_000.0
    db_path = tmp_path / "full_osint.db"
    with osint_assistant.OSINTPipeline(db_path) as pipe:
        # Syndicated AKP web + Telegram must count as 1 independence_group, while MFA Thailand is a 2nd independent group
        pipe.ingest_item(
            {
                "id": "s1",
                "title": "Cambodia confirms Thailand border ceasefire violations in Preah Vihear",
                "link": "https://akp.gov.kh/s1",
                "domain": "akp.gov.kh",
                "source": "AKP",
                "official": True,
                "ts": now - 7200,
            },
            now=now - 7200,
        )
        pipe.ingest_item(
            {
                "id": "s2",
                "title": "AKP: Cambodia reports Thailand border ceasefire violation near Preah Vihear",
                "link": "https://t.me/s/TheAKP/2",
                "domain": "t.me",
                "source": "TheAKP",
                "official": True,
                "ts": now - 5400,
            },
            now=now - 5400,
        )
        pipe.ingest_item(
            {
                "id": "s3",
                "title": "Thailand MFA denies Cambodia border firing claim and calls for urgent GBC talks",
                "link": "https://mfa.go.th/s3",
                "domain": "mfa.go.th",
                "source": "MFA Thailand",
                "official": True,
                "ts": now - 3600,
            },
            now=now - 3600,
        )
        pipe.ingest_item(
            {
                "id": "s4",
                "title": "MOD Cambodia deploys forces to Preah Vihear border after clashes",
                "link": "https://mod.gov.kh/s4",
                "domain": "mod.gov.kh",
                "source": "MOD Cambodia",
                "official": True,
                "ts": now - 1800,
            },
            now=now - 1800,
        )

        # Economic lifecycle: ADB loan approved -> signed -> disbursed + WB GDP forecast revision
        pipe.ingest_item(
            {
                "id": "ec1",
                "title": "ADB approves $30 million water supply loan for Cambodia",
                "link": "https://adb.org/ec1",
                "domain": "adb.org",
                "official": True,
                "ts": now - 86400 * 5,
            },
            now=now - 86400 * 5,
        )
        pipe.ingest_item(
            {
                "id": "ec2",
                "title": "ADB disburses $15 million tranche for Cambodia water supply loan",
                "link": "https://adb.org/ec2",
                "domain": "adb.org",
                "official": True,
                "ts": now - 3600,
            },
            now=now - 3600,
        )
        pipe.ingest_item(
            {
                "id": "wb1",
                "title": "World Bank forecasts Cambodia 2026 GDP growth at 5.8%",
                "link": "https://worldbank.org/wb1",
                "domain": "worldbank.org",
                "official": True,
                "ts": now - 86400 * 3,
            },
            now=now - 86400 * 3,
        )
        pipe.ingest_item(
            {
                "id": "wb2",
                "title": "World Bank revises Cambodia 2026 GDP growth forecast down to 4.9%",
                "link": "https://worldbank.org/wb2",
                "domain": "worldbank.org",
                "official": True,
                "ts": now - 1200,
            },
            now=now - 1200,
        )

        # Contradictions & Early Warnings
        contradictions = strategic_intelligence.detect_contradictions(pipe.db)
        assert contradictions
        alerts = pipe.run_early_warnings(now=now)
        assert any(a["level"] in ("Quan trọng", "Khẩn cấp") for a in alerts)
        assert any(a["topic"] == "economic" for a in alerts)
        assert pipe.db.verify_provenance_integrity() == []

        # Economic lifecycle & series comparison
        adb_water = pipe.econ.get_project_lifecycle("ADB:water:30m")
        assert len(adb_water) >= 1
        wb_comp = pipe.econ.compare_series("WB", "gdp_forecast", period_type="annual")
        assert wb_comp["count"] == 2
        assert wb_comp["latest_deltas"]["pct_value_delta"] == pytest.approx(-0.9)

        # OSINT Assistant grounded query
        asst = osint_assistant.OSINTAssistant(pipe.db)
        ans = asst.answer_query("Tình hình biên giới Campuchia Thái Lan và dự báo kinh tế ADB", days=30, now=now)
        assert ans["evidence_count"] >= 3
        assert "Nguồn gốc truy xuất:" in ans["answer"]


def test_early_warning_benchmark_measures_false_and_missed_alerts():
    now = 1_700_000_000.0
    cases = [
        {
            "expected_alert": True,
            "now": now,
            "items": [
                {"id": "w1", "title": "Cambodia MOD reports border clashes at Preah Vihear", "link": "https://mod.gov.kh/1", "domain": "mod.gov.kh", "official": True, "ts": now - 3600},
                {"id": "w2", "title": "MFAIC issues statement on Thailand border shelling", "link": "https://mfaic.gov.kh/2", "domain": "mfaic.gov.kh", "official": True, "ts": now - 1800},
                {"id": "w3", "title": "Thailand MFA denies border violation claim", "link": "https://mfa.go.th/3", "domain": "mfa.go.th", "official": True, "ts": now - 900},
            ],
        },
        {
            "expected_alert": False,
            "now": now,
            "items": [
                {"id": "c1", "title": "Cambodia hosts regional tourism workshop in Siem Reap", "link": "https://example.org/1", "domain": "example.org", "official": False, "ts": now - 3600},
            ],
        },
    ]
    res = early_warning.evaluate_warning_benchmark(cases)
    assert res["false_alarm_rate"] == 0.0
    assert res["missed_alert_rate"] == 0.0


def test_bot_telegram_osint_commands_when_enabled(monkeypatch, tmp_path):
    db_path = tmp_path / "bot_osint.db"
    with osint_assistant.OSINTPipeline(db_path) as pipe:
        pipe.ingest_item(
            {
                "id": "tg1",
                "title": "ADB approves $40 million energy loan for Cambodia MEF",
                "link": "https://adb.org/tg1",
                "domain": "adb.org",
                "official": True,
            }
        )

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_osint")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("NEWSBOT_INTELLIGENCE_DB", str(db_path))
    sys.modules.pop("bot", None)
    bot = importlib.import_module("bot")
    monkeypatch.setattr(bot, "save_state", lambda: None)
    bot.STATE["owner"] = "111"
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append((cid, text)))

    for cmd_txt in ("/hoi ADB", "/chuthe ADB", "/canhbao"):
        bot.handle_message({"from": {"id": 111}, "chat": {"id": 111, "type": "private"}, "text": cmd_txt})
    assert len(sent) == 3
    assert "ADB" in sent[0][1]
    assert "Asian Development Bank" in sent[1][1]

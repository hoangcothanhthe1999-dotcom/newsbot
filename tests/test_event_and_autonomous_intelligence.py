"""Tests for Stage 2 Event Intelligence shadow replay & Stage 4 Autonomous News Intelligence."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_auto")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_event_timeline_synthesis_preserves_four_stage_adb_lifecycle(bot_mod):
    import event_intelligence as ei

    items = [
        {
            "id": "adb-s1",
            "title": "ADB announces $60 million loan for Cambodia clean water",
            "domain": "adb.org",
            "source": "ADB",
            "ts": 1000.0,
        },
        {
            "id": "adb-s2",
            "title": "ADB water project designates Ministry of Industry and 3 provinces",
            "desc": "Implementing agency and project location announced for ADB Cambodia clean water.",
            "domain": "adb.org",
            "source": "ADB",
            "ts": 2000.0,
        },
        {
            "id": "adb-s3",
            "title": "Cambodia signs $60 million ADB clean water loan agreement",
            "domain": "adb.org",
            "source": "ADB",
            "ts": 3000.0,
        },
        {
            "id": "adb-s3-rewrite",
            "title": "Cambodia signs $60 million ADB clean water loan agreement in Phnom Penh",
            "domain": "khmertimeskh.com",
            "source": "Khmer Times",
            "ts": 3100.0,
        },
        {
            "id": "adb-s4",
            "title": "ADB disburses $60 million loan for Cambodia clean water",
            "domain": "adb.org",
            "source": "ADB",
            "ts": 4000.0,
        },
    ]

    rep = bot_mod.event_shadow_replay_report(items=items)
    assert rep["thread_count"] == 1
    assert rep["event_store_kept"] == 4
    assert rep["event_store_collapsed"] == 1
    only_thread = next(iter(rep["threads"].values()))
    assert only_thread["stages_seen"] == ["initial_detection", "details_added", "agreement_signed", "completed"]
    assert ei.classify_event_lifecycle_stage(items[3]) == "agreement_signed"


def test_read_shadow_articles_queries_sqlite_readonly(tmp_path):
    # Dùng schema THẬT của EventStore v8 (qua đường ghi thật của shadow ingest), không dựng bảng giả:
    # bảng giả từng che lỗi truy vấn sai cột (title/source_domain/fetched_at) khiến replay luôn rỗng.
    import event_intelligence as ei
    import event_store_shadow_ingest as shadow

    db = tmp_path / "shadow.db"
    stats = shadow.shadow_ingest(
        [{"link": "https://akp.gov.kh/1", "title": "Cambodia exports grow", "source": "AKP"}],
        normalize=str.casefold, tracking_keys=(), path=str(db),
    )
    shadow.close_all()
    assert stats is not None and stats.ingested == 1

    rows = ei.read_shadow_articles(db)
    assert len(rows) == 1
    assert rows[0]["id"].startswith("ART-")
    assert rows[0]["title"] == "Cambodia exports grow"
    assert rows[0]["domain"] == "akp.gov.kh"
    assert rows[0]["source"] == "AKP"


def test_autonomous_quality_audit_and_safe_rollback_flag(bot_mod, monkeypatch, tmp_path):
    dec_file = tmp_path / "decisions.jsonl"
    rows = [
        {"stage": "relevance", "status": "passed", "reason": "ai_relevant", "src": "MEF", "econ_cat": "macro"},
        {"stage": "relevance", "status": "dropped", "reason": "ai_irrelevant", "src": "Random Press", "econ_cat": "none"},
    ] * 4
    dec_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    monkeypatch.setattr(bot_mod, "DECISIONS_FILE", str(dec_file))

    now = 1_700_000_000.0
    bot_mod.STATE["health"]["src:https://mef.gov.kh/"] = {"ok": 0, "fail": 3, "last_attempt": now - 60, "err": "HTTP 403"}
    bot_mod.STATE["discovery_publishers"] = {"opendevelopmentcambodia.net": {"articles": 5, "status": "active"}}

    audit = bot_mod.autonomous_quality_audit(now=now)
    assert audit["enabled"] is True
    assert audit["source_scoring_summary"]["critical_degraded"] >= 1
    assert audit["gaps_and_proposals"]["candidate_source_proposals"][0]["domain"] == "opendevelopmentcambodia.net"
    assert audit["gaps_and_proposals"]["recommended_tasks"]
    assert len(audit["digest_lines"]) >= 3

    # Rollback flag disables autonomous audit cleanly
    monkeypatch.setenv("NEWSBOT_AUTONOMOUS_AUDIT", "0")
    disabled = bot_mod.autonomous_quality_audit(now=now)
    assert disabled["enabled"] is False
    assert disabled["status"] == "disabled_by_flag"

"""Tests for async IntelligenceDB ingest worker, Actions branch snapshot,
bot OSINT commands (/baocao, /sukien, /hoi), and workflow integrity.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import intelligence_ingest
import osint_assistant
from intelligence_db import IntelligenceDB
from scripts import benchmark_global_discovery, intelligence_snapshot_branch


def test_intelligence_ingest_async_worker_and_shutdown(tmp_path):
    db_path = tmp_path / "async_intel.db"
    intelligence_ingest.reset_totals()
    ok = intelligence_ingest.submit(
        [
            {
                "id": "async1",
                "title": "ADB approves $25 million irrigation loan for Cambodia",
                "link": "https://adb.org/async1",
                "domain": "adb.org",
                "official": True,
            }
        ],
        db_path=db_path,
    )
    assert ok is True
    assert intelligence_ingest.shutdown(timeout=10.0) is True
    stats = intelligence_ingest.totals()
    assert stats["ingested"] == 1
    assert stats["failed"] == 0
    with IntelligenceDB(db_path) as db:
        assert db.stats()["article"] == 1
        assert db.stats()["event"] >= 1


def test_intelligence_snapshot_roundtrip_and_tamper_detection(tmp_path):
    db1 = tmp_path / "db1.db"
    with osint_assistant.OSINTPipeline(db1) as pipe:
        pipe.ingest_item(
            {
                "id": "snap1",
                "title": "Cambodia MEF releases 2026 budget report",
                "link": "https://mef.gov.kh/snap1",
                "domain": "mef.gov.kh",
                "official": True,
            }
        )

    gz_path = tmp_path / "snap" / "intelligence.db.gz"
    manifest = intelligence_snapshot_branch._snapshot_db(db1, gz_path)
    assert manifest["articles"] == 1
    assert gz_path.is_file()

    db2 = tmp_path / "db2.db"
    restored_manifest = intelligence_snapshot_branch._restore_gz(gz_path, db2)
    assert restored_manifest["db_sha256"] == manifest["db_sha256"]
    with IntelligenceDB(db2) as check_db:
        assert check_db.stats()["article"] == 1

    # Tampered gzip payload must be rejected
    gz_path.write_bytes(b"corrupt")
    try:
        intelligence_snapshot_branch._restore_gz(gz_path, tmp_path / "bad.db")
        raise AssertionError("Expected IntelBranchError on corrupt snapshot")
    except intelligence_snapshot_branch.IntelBranchError:
        pass


def test_bot_osint_sukien_baocao_and_health_report(monkeypatch, tmp_path):
    db_path = tmp_path / "cmd_intel.db"
    with osint_assistant.OSINTPipeline(db_path) as pipe:
        pipe.ingest_item(
            {
                "id": "sk1",
                "title": "Cambodia and Thailand hold GBC border security meeting",
                "link": "https://mod.gov.kh/sk1",
                "domain": "mod.gov.kh",
                "official": True,
            }
        )

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_cmd")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("NEWSBOT_INTELLIGENCE_DB", str(db_path))
    sys.modules.pop("bot", None)
    bot = importlib.import_module("bot")
    monkeypatch.setattr(bot, "save_state", lambda: None)
    bot.STATE["owner"] = "111"
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append((cid, text)) or {"message_id": 1})

    bot.handle_message({"from": {"id": 111}, "chat": {"id": 111, "type": "private"}, "text": "/sukien border"})
    bot.handle_message({"from": {"id": 111}, "chat": {"id": 111, "type": "private"}, "text": "/baocao"})
    assert len(sent) == 2
    assert "GBC border security meeting" in sent[0][1]
    assert "Báo cáo OSINT 30 ngày" in sent[1][1]

    bot.STATE.pop("hr_day", None)
    real_dt = bot.datetime
    monkeypatch.setattr(
        bot,
        "datetime",
        type("_FakeDT", (), {"now": staticmethod(lambda tz=None: real_dt(2026, 12, 13, 17, 0, tzinfo=tz)), "fromtimestamp": real_dt.fromtimestamp}),
    )
    bot.health_report()
    assert any("OSINT Platform:" in text for _cid, text in sent)


def test_benchmark_global_discovery_contract_with_events_reference():
    golden = benchmark_global_discovery.read_jsonl(ROOT / "golden" / "events_reference_2026.jsonl")
    assert len(golden) >= 10
    first_id = golden[0]["event_id"]
    second_id = golden[1]["event_id"]
    rep = benchmark_global_discovery.evaluate(
        golden,
        [{"event_id": first_id, "source": "akp.gov.kh", "url": "https://akp.gov.kh/1", "relevant": True}],
        [{"event_id": second_id, "source": "adb.org", "url": "https://adb.org/2", "relevant": True}],
    )
    assert rep["combined"]["events_found"] == 2
    assert rep["combined"]["incremental_event_recall"] > 0


def test_workflow_intelligence_db_wiring_is_fail_open_and_safe():
    wf = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    assert 'NEWSBOT_INTEL_ENABLED: "1"' in wf
    assert "id: intel_restore" in wf
    assert "scripts/intelligence_snapshot_branch.py restore" in wf
    assert "NEWSBOT_INTELLIGENCE_DB: ${{ steps.intel_restore.outputs.db }}" in wf
    assert "scripts/intelligence_snapshot_branch.py save" in wf
    assert "if: always() && steps.intel_restore.outputs.db != ''" in wf


def test_run_cycle_submits_only_approved_items_to_intelligence_observe(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_rc")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    sys.modules.pop("bot", None)
    bot = importlib.import_module("bot")
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "release_pending_queues", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "ensure_expansions", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "ensure_lang_translations", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "shadow_observe", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "summarize", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "deliver_deferred", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "should_defer_to_morning", lambda *_a, **_k: False)
    monkeypatch.setattr(bot, "should_release_morning_queue", lambda *_a, **_k: False)

    bot.STATE["chats"] = {"111": {"topics": ["campuchia"], "keywords": [], "watch_topics": [], "paused": False, "summary": False, "scope": {"vn": False, "intl": True}, "hot_only": False, "langs": [], "sources": [], "lang_order": ["en"], "init": {"t:campuchia": True}, "sent": {}, "titles": [], "pending": {}, "translation_pending": {}, "ai_review": {}, "saved": [], "kmsel": []}}
    kept = {"id": "kept1", "title": "ADB approves $30M loan for Cambodia", "link": "https://adb.org/1", "domain": "adb.org", "ts": 1_700_000_000.0, "official": True}
    dropped = {"id": "drop1", "title": "Celebrity gossip", "link": "https://tabloid.example/2", "domain": "tabloid.example", "ts": 1_700_000_000.0}
    monkeypatch.setattr(bot, "fetch_many", lambda *_a, **_k: {})
    monkeypatch.setattr(bot, "chat_subs", lambda *_a, **_k: [("t:campuchia", "campuchia", [kept, dropped])])
    monkeypatch.setattr(bot, "filter_new", lambda _cs, _c, entries, _now: [(kept, {"campuchia"})])

    observed = []
    monkeypatch.setattr(bot, "intelligence_observe", lambda entries: observed.extend(entries))
    # Ingestion now happens inside deliver(), after translation and final screening.
    monkeypatch.setattr(bot, "deliver", lambda *_a, **_k: bot.intelligence_observe(_a[3]))
    bot.run_cycle()
    assert [it["id"] for it, _tags in observed] == ["kept1"]


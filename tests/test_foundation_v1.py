"""Tests for Foundation v1.0: VPS deploy manifest, latency telemetry, and backup/rollback."""
from __future__ import annotations

import ast
import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import latency_metrics
from event_store import EventStore
from scripts import backup_and_rollback


def test_vps_deploy_scripts_include_all_local_modules_imported_by_bot():
    install_sh = (ROOT / "deploy" / "install_server.sh").read_text(encoding="utf-8")
    deploy_ps1 = (ROOT / "deploy" / "deploy_vps.ps1").read_text(encoding="utf-8")
    assert "*.py" in install_sh
    assert "*.py" in deploy_ps1
    assert "scripts" in install_sh
    assert "scripts" in deploy_ps1

    tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8"))
    local_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name.split(".")[0]
                if (ROOT / f"{name}.py").exists():
                    local_modules.add(name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            name = node.module.split(".")[0]
            if (ROOT / f"{name}.py").exists():
                local_modules.add(name)
    assert {"source_intelligence", "economic_intelligence", "latency_metrics", "filter_rules"}.issubset(local_modules)
    for mod in local_modules:
        assert not mod.startswith("test_"), f"bot.py must not import test module {mod}"


def test_latency_metrics_never_fabricates_and_computes_percentiles():
    no_pub = {"id": "1", "title": "x", "ts": 1000.0, "time_basis": "discovered"}
    res_none = latency_metrics.compute_item_latency(no_pub, sent_at=1500.0)
    assert res_none["publish_to_send_sec"] is None
    assert res_none["publish_to_fetch_sec"] is None

    tracker = latency_metrics.LatencyTracker()
    for lag in (10.0, 20.0, 30.0, 40.0, 100.0):
        tracker.record(
            {"id": str(lag), "published_at": 1000.0, "discovered_at": 1005.0},
            sent_at=1000.0 + lag,
        )
    snap = tracker.snapshot()
    assert snap["delivered_count"] == 5
    assert snap["pub_to_send_count"] == 5
    assert snap["p50_sec"] == 30.0
    assert snap["p95_sec"] == 88.0
    assert snap["max_sec"] == 100.0
    assert snap["fetch_to_send_p50_sec"] == 25.0


def test_bot_runsum_includes_latency_snapshot(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_lat")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    sys.modules.pop("bot", None)
    bot = importlib.import_module("bot")
    bot._LATENCY_TRACKER.reset()
    bot._LATENCY_TRACKER.record({"id": "a1", "published_at": 1000.0, "discovered_at": 1002.0}, sent_at=1015.0)
    with caplog.at_level("INFO"):
        bot.log_run_ledger()
    runsum_lines = [rec.message for rec in caplog.records if rec.message.startswith("RUNSUM ")]
    assert runsum_lines
    payload = json.loads(runsum_lines[-1].split("RUNSUM ", 1)[1])
    assert payload["latency"]["pub_to_send_count"] == 1
    assert payload["latency"]["p50_sec"] == 15.0


def test_backup_verify_and_restore_roundtrip(tmp_path):
    state_path = tmp_path / "live" / "state.json"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(json.dumps({"owner": "111", "chats": {"111": {"topics": ["campuchia"]}}}), encoding="utf-8")

    db_path = tmp_path / "live" / "shadow.db"
    store = EventStore(db_path)
    store.close()

    backup_dir = tmp_path / "backups" / "b1"
    manifest = backup_and_rollback.backup_artifacts(backup_dir, state_file=state_path, db_file=db_path)
    assert set(manifest["artifacts"]) == {"state", "db"}
    assert backup_and_rollback.verify_backup(backup_dir)["ok"] is True

    # Corrupt live state and verify restore + pre-rollback backup
    state_path.write_text('{"corrupt": true}', encoding="utf-8")
    restore_res = backup_and_rollback.restore_backup(backup_dir, state_dest=state_path, db_dest=db_path)
    assert restore_res["ok"] is True
    assert json.loads(state_path.read_text(encoding="utf-8"))["owner"] == "111"
    assert (state_path.with_suffix(".json.pre-rollback.bak")).exists()

    # Tampered backup must fail verification
    (backup_dir / "state.json").write_text('{"tampered": 1}', encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        backup_and_rollback.verify_backup(backup_dir)

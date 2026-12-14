"""Tests for PR #4: snapshot save steps require at least one completed scan cycle."""
import datetime as dt
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKE_TOKEN = "123456:FAKE-TOKEN_abcDEF"


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    marker = tmp_path / "newsbot-scan-completed.marker"
    monkeypatch.setenv("NEWSBOT_SCAN_MARKER", str(marker))
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod, marker
    sys.path.remove(str(ROOT))


def test_early_exit_evening_does_not_create_scan_marker(bot_mod, monkeypatch):
    """Lượt chạy thoát ngay buổi tối không được ghi tệp đánh dấu vòng quét."""
    mod, marker = bot_mod
    marker.write_text("stale\n", encoding="utf-8")
    evening = dt.datetime(2026, 12, 15, 16, 20, 0, tzinfo=mod.VN_TZ)

    class _FakeDatetime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.fromtimestamp(evening.timestamp(), tz=tz)

    monkeypatch.setattr(mod, "datetime", _FakeDatetime)
    monkeypatch.setattr(mod.time, "time", lambda: evening.timestamp())
    monkeypatch.setattr(mod, "RUN_MINUTES", 350)
    monkeypatch.setattr(mod, "END_TIME_VN", "16:15")
    monkeypatch.setattr(mod, "tg", lambda *a, **k: pytest.fail("tg() must not be called on early exit"))

    mod.main()
    assert not marker.exists()


def test_worker_writes_scan_marker_only_after_run_cycle_completes(bot_mod, monkeypatch):
    """Tệp đánh dấu chỉ được ghi sau khi vòng quét đầu tiên hoàn tất, không ghi nếu run_cycle lỗi."""
    mod, marker = bot_mod
    monkeypatch.setattr(mod, "heartbeat", lambda: None)
    monkeypatch.setattr(mod, "health_report", lambda: None)
    monkeypatch.setattr(mod, "daily_briefing", lambda: None)
    monkeypatch.setattr(mod, "process_pending_summaries", lambda: None)
    monkeypatch.setattr(mod, "check_alerts", lambda: None)
    monkeypatch.setattr(mod, "error_alert", lambda: None)

    def _fail_cycle():
        mod.STOP.set()
        mod.WAKE.set()
        raise RuntimeError("simulated scan failure")

    monkeypatch.setattr(mod, "run_cycle", _fail_cycle)
    mod.STOP.clear()
    mod.WAKE.clear()
    mod.worker()
    assert not marker.exists()

    def _ok_cycle():
        mod.STOP.set()
        mod.WAKE.set()

    monkeypatch.setattr(mod, "run_cycle", _ok_cycle)
    mod.STOP.clear()
    mod.WAKE.clear()
    mod.worker()
    assert marker.exists()


def test_newsbot_workflow_guards_both_snapshot_save_steps_with_scan_marker():
    """Hai bước save snapshot trong newsbot.yml phải kiểm tệp đánh dấu vòng quét."""
    wf = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    assert "NEWSBOT_SCAN_MARKER: ${{ github.workspace }}/newsbot-scan-completed.marker" in wf
    assert "if: always() && steps.shadow_restore.outputs.db != '' && hashFiles('newsbot-scan-completed.marker') != ''" in wf
    assert "if: always() && steps.intel_restore.outputs.db != '' && hashFiles('newsbot-scan-completed.marker') != ''" in wf

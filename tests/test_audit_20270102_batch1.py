"""Regression tests for Audit 2027-01-02 Batch 1:
1. Workflow masking of TELEGRAM_OWNER_ID (watchdog.yml, daily-report.yml) and raw base64 token (newsbot.yml).
2. watchdog.py: 4h silence detection surviving >100 cancelled cron runs, non-running statuses, timed_out alerts, and <4096 char cap.
3. bot.py _public_connect(): proper urllib3 ConnectTimeoutError / NameResolutionError / NewConnectionError so tg("sendMessage") retries pre-connect failures.
4. check_run.list_newsbot_runs(): skips cancelled 5-minute cron runs.
"""
from __future__ import annotations

import importlib
import json
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
from urllib3.exceptions import (
    ConnectTimeoutError,
    NameResolutionError,
    NewConnectionError,
)

ROOT = Path(__file__).resolve().parents[1]
VN = timezone(timedelta(hours=7))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_workflows_mask_owner_id_and_raw_sync_base64():
    for wf_name in ("watchdog.yml", "daily-report.yml"):
        text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
        assert "::add-mask::" in text, f"{wf_name} must mask owner_id before writing GITHUB_OUTPUT"
    newsbot_wf = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    assert '::add-mask::${_SYNC_AUTH_HEADER#AUTHORIZATION: basic }' in newsbot_wf


def test_watchdog_last_activity_ignores_waiting_and_pending():
    import watchdog

    runs = [
        {"status": "waiting", "created_at": "2027-01-02T10:00:00Z"},
        {"status": "pending", "created_at": "2027-01-02T10:00:00Z"},
        {"status": "requested", "created_at": "2027-01-02T10:00:00Z"},
        {"status": "completed", "conclusion": "success", "updated_at": "2027-01-02T01:00:00Z"},
    ]
    last = watchdog.last_activity_from_runs(runs)
    assert last == datetime(2027, 1, 2, 1, 0, tzinfo=timezone.utc)


def test_watchdog_main_finds_last_success_evicted_beyond_100_cancelled_runs(monkeypatch):
    import watchdog

    now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    # 100 cancelled runs in default page (no success run in first 100!)
    cancelled_page = [
        {"id": 1000 + i, "status": "completed", "conclusion": "cancelled", "updated_at": "2027-01-02T11:55:00Z"}
        for i in range(100)
    ]
    # True last success was 5 hours ago (07:00Z); prev watchdog ran at 10:50Z (gap 3h50m < 4h -> hadn't alerted yet)
    success_page = [
        {"id": 500, "status": "completed", "conclusion": "success", "updated_at": "2027-01-02T07:00:00Z"},
    ]
    own_runs = [
        {"id": 90, "status": "completed", "conclusion": "success", "run_started_at": "2027-01-02T10:50:00Z"},
    ]

    def fake_get(url, _token):
        if "watchdog.yml" in url:
            return {"workflow_runs": own_runs}
        if "status=success" in url:
            return {"workflow_runs": success_page}
        return {"workflow_runs": cancelled_page}

    sent = []
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "99999")
    monkeypatch.setenv("GITHUB_RUN_ID", "91")
    monkeypatch.setattr(watchdog, "_get", fake_get)
    monkeypatch.setattr(watchdog, "send_telegram", lambda _t, _c, text: sent.append(text))

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(watchdog, "datetime", FixedDatetime)
    assert watchdog.main() == 0
    assert len(sent) == 1
    assert "im khoảng 5.0 giờ" in sent[0]


def test_watchdog_failed_runs_alert_includes_timed_out_and_caps_under_4096():
    import watchdog

    now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    prev = now - timedelta(hours=4)
    runs = [
        {
            "status": "completed",
            "conclusion": "timed_out" if i == 0 else "failure",
            "updated_at": (now - timedelta(minutes=i + 1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "run_number": 1000 + i,
            "html_url": f"https://github.com/hoangcothanhthe1999-dotcom/newsbot/actions/runs/{90000000000 + i}",
        }
        for i in range(60)
    ]
    msg = watchdog.failed_runs_alert(now, runs, prev)
    assert msg is not None
    assert len(msg) <= 3800
    assert "timed_out" in msg
    assert "run lỗi nữa" in msg


def test_public_connect_wraps_urllib3_exceptions_and_rejects_multicast(bot, monkeypatch):
    class DummyConn:
        host = "api.telegram.org"
        _dns_host = "api.telegram.org"
        port = 443
        timeout = 5
        source_address = None
        socket_options = None

    # 1. DNS failure -> NameResolutionError
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: (_ for _ in ()).throw(socket.gaierror("dns fail")))
    with pytest.raises(NameResolutionError):
        bot._public_connect(DummyConn())

    # 2. Connect timeout -> ConnectTimeoutError (NOT raw TimeoutError that becomes ReadTimeout!)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("149.154.167.220", 443))])
    import urllib3.util.connection as uconn
    monkeypatch.setattr(uconn, "create_connection", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("connect timed out")))
    with pytest.raises(ConnectTimeoutError):
        bot._public_connect(DummyConn())

    # 3. Connection refused -> NewConnectionError (so requests doesn't wrap into ProtocolError("Connection aborted"))
    monkeypatch.setattr(uconn, "create_connection", lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError("refused")))
    with pytest.raises(NewConnectionError):
        bot._public_connect(DummyConn())

    # 4. Multicast / NAT64 rejected
    for bad_ip in ("224.0.0.1", "64:ff9b::127.0.0.1"):
        monkeypatch.setattr(socket, "getaddrinfo", lambda *a, _ip=bad_ip, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (_ip, 443))])
        with pytest.raises(NewConnectionError):
            bot._public_connect(DummyConn())

    # Confirm _tg_send_maybe_delivered returns False for ConnectTimeout & NewConnectionError
    assert bot._tg_send_maybe_delivered(requests.exceptions.ConnectTimeout("connect")) is False
    with pytest.raises(NewConnectionError) as exc_info:
        bot._public_connect(DummyConn())
    assert bot._tg_send_maybe_delivered(requests.exceptions.ConnectionError(exc_info.value)) is False


def test_check_run_skips_cancelled_runs(monkeypatch):
    import check_run

    runs = [
        {"id": 10, "created_at": "2027-01-02T01:00:00Z", "conclusion": "success"},
        {"id": 11, "created_at": "2027-01-02T01:05:00Z", "conclusion": "cancelled"},
        {"id": 12, "created_at": "2027-01-02T01:10:00Z", "conclusion": "failure"},
        {"id": 13, "created_at": "2027-01-02T01:15:00Z"},  # legacy fixture without conclusion
    ]

    class FakeProc:
        stdout = json.dumps({"workflow_runs": runs}).encode()

    monkeypatch.setattr(check_run.subprocess, "run", lambda *a, **k: FakeProc())
    got = check_run.list_newsbot_runs(datetime(2027, 1, 2, 0, 0, tzinfo=timezone.utc), datetime(2027, 1, 2, 5, 0, tzinfo=timezone.utc))
    assert got == [10, 12, 13]

from datetime import datetime, timedelta, timezone

import watchdog

VN = timezone(timedelta(hours=7))


def t(h, m=0):
    return datetime(2026, 11, 24, h, m, tzinfo=VN)


def test_quiet_only_between_end_and_night_start():
    # Bot chạy 24/24 (chỉ gom tin đêm 21:00-06:00, không tắt máy): không còn giờ nghỉ.
    assert watchdog.decide(t(17), t(9)) is not None
    assert watchdog.decide(t(19, 50), None) is not None
    assert watchdog.decide(t(3), None) is not None


def test_no_alert_when_recent():
    assert watchdog.decide(t(12), t(10, 30)) is None


def test_alert_after_4h_once_window():
    assert watchdog.decide(t(14, 10), t(10, 0)) is not None
    # không còn chặn trên cố định: chống báo lặp nhờ lần watchdog thành công trước (prev_run)
    assert watchdog.decide(t(15, 40), t(10, 0), prev_run=t(14, 40)) is None
    assert watchdog.decide(t(15, 40), t(10, 0)) is not None


def test_reference_is_night_start_not_before():
    # Chạy 24/24: tính thẳng từ lần hoạt động gần nhất, không reset ở 20:00 hay 06:00.
    assert watchdog.decide(t(20, 0), t(16, 15)) is None
    assert watchdog.decide(t(20, 20), t(16, 15)) is not None
    # phiên đêm còn chạy lúc 23:00 hôm trước: sáng hôm sau tính tiếp từ 23:00
    assert watchdog.decide(t(2, 50), t(23, 0) - timedelta(days=1)) is None
    assert watchdog.decide(t(3, 10), t(23, 0) - timedelta(days=1)) is not None


def test_runs_parse():
    runs = [{"status": "completed", "conclusion": "failure", "updated_at": "2026-11-24T05:00:00Z"},
            {"status": "completed", "conclusion": "success", "updated_at": "2026-11-24T03:00:00Z"}]
    last = watchdog.last_activity_from_runs(runs)
    assert last is not None and last.hour == 3


def _run(conclusion, updated, status="completed", n=54):
    return {"status": status, "conclusion": conclusion, "updated_at": updated, "run_number": n,
            "html_url": "https://github.com/x/y/actions/runs/1"}


def test_failed_run_alert_recent_only():
    now = datetime(2026, 11, 25, 0, 10, tzinfo=timezone.utc)
    assert watchdog.failed_runs_alert(now, [_run("failure", "2026-11-25T00:01:00Z")]) is not None
    assert watchdog.failed_runs_alert(now, [_run("failure", "2026-11-24T22:00:00Z")]) is None  # quá cũ: đã báo rồi
    assert watchdog.failed_runs_alert(now, [_run("success", "2026-11-25T00:01:00Z")]) is None
    assert watchdog.failed_runs_alert(now, [_run(None, "2026-11-25T00:01:00Z", status="in_progress")]) is None


def test_failed_run_alert_any_hour():
    now = datetime(2026, 11, 25, 12, 10, tzinfo=timezone.utc)  # 19:10 VN, ngoài giờ bot
    assert watchdog.failed_runs_alert(now, [_run("failure", "2026-11-25T12:00:00Z")]) is not None


def test_no_activity_alerts_once_not_every_hour():
    now = t(10, 0)
    assert watchdog.decide(now, None) is not None
    assert watchdog.decide(now, None, prev_run=t(9, 0)) is None

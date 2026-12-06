import json

import daily_alert


def test_normal_day_no_alert():
    rep = "📅 12 phiên; gửi 5 tin; đọc 900 bài\n🟡 Nguồn lỗi kéo dài: A(6/12)\nℹ AI: gemini 20/22 lượt 30s"
    assert daily_alert.build_alert(rep) is None


def test_flag_and_traceback_alert():
    rep = "📅 12 phiên; gửi 5 tin; đọc 900 bài\n🔴 2 phiên có Traceback\n🚩 Cờ: gemini_all_failed×3"
    msg = daily_alert.build_alert(rep)
    assert msg is not None and "Traceback" in msg and "gemini_all_failed" in msg


def test_zero_sent_alert():
    msg = daily_alert.build_alert("📅 10 phiên; gửi 0 tin; đọc 500 bài")
    assert msg is not None and "gửi 0 tin" in msg


def test_empty_report_alert():
    assert daily_alert.build_alert("") is not None


def test_alert_truncated():
    rep = "📅 1 phiên; gửi 3 tin; đọc 1 bài\n" + "\n".join("🔴 " + "x" * 100 for _ in range(30))
    msg = daily_alert.build_alert(rep)
    assert msg is not None and len(msg) <= daily_alert.MAX_CHARS


def test_owner_from_env_after_state_migration(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # repo mã không còn state.json
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "123456789")
    assert daily_alert.load_owner() == "123456789"


def test_owner_from_private_state_checkout(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TELEGRAM_OWNER_ID", raising=False)
    monkeypatch.delenv("NEWSBOT_STATE_PATH", raising=False)
    p = tmp_path / ".newsbot-state" / "runtime-state"
    p.mkdir(parents=True)
    (p / "state.json").write_text('{"owner": 42}', encoding="utf-8")
    assert daily_alert.load_owner() == "42"


def test_invalid_environment_owner_fails_closed_without_using_stale_state(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "not-a-number")
    p = tmp_path / ".newsbot-state" / "runtime-state"
    p.mkdir(parents=True)
    (p / "state.json").write_text('{"owner": 42}', encoding="utf-8")
    assert daily_alert.load_owner() is None


def test_invalid_private_state_owner_values_are_rejected(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TELEGRAM_OWNER_ID", raising=False)
    monkeypatch.delenv("NEWSBOT_STATE_PATH", raising=False)
    p = tmp_path / ".newsbot-state" / "runtime-state"
    p.mkdir(parents=True)
    state_file = p / "state.json"
    for value in (True, 0, "0", "-42", "abc", {}, None):
        state_file.write_text(json.dumps({"owner": value}), encoding="utf-8")
        assert daily_alert.load_owner() is None


def test_owner_missing_returns_none(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TELEGRAM_OWNER_ID", raising=False)
    monkeypatch.delenv("NEWSBOT_STATE_PATH", raising=False)
    assert daily_alert.load_owner() is None


def test_daily_report_workflow_reads_private_state():
    import pathlib
    wf = (pathlib.Path(__file__).resolve().parents[1] / ".github/workflows/daily-report.yml").read_text(encoding="utf-8")
    assert "newsbot-ops" in wf and "TELEGRAM_OWNER_ID" in wf and "validate_private_state.py" in wf

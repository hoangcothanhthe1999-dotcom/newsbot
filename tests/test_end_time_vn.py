"""Tests for END_TIME_VN deadline clamping in bot.main()."""
import datetime as dt
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_TOKEN = "123456:FAKE-TOKEN_abcDEF"


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "setup_profile", lambda: None)
    monkeypatch.setattr(mod, "note_session_start", lambda: None)
    monkeypatch.setattr(mod, "note_session_end", lambda: None)
    monkeypatch.setattr(mod, "log_session_summary", lambda: None)
    monkeypatch.setattr(mod, "ensure_cambodia_preset", lambda: None)
    monkeypatch.setattr(mod, "shadow_shutdown", lambda: None)
    monkeypatch.setattr(mod, "intelligence_shutdown", lambda: None)
    monkeypatch.setattr(mod, "ALL_FEEDS", [])
    monkeypatch.setattr(mod, "LANG_SOURCES", {})
    monkeypatch.setattr(mod, "tg_reader", None)
    monkeypatch.setattr(mod, "worker", lambda: None)
    monkeypatch.setattr(mod, "stop_worker", lambda th, timeout=150: True)
    yield mod
    sys.path.remove(ROOT)


def _run_main_with_clock(bot_mod, monkeypatch, start_vn: dt.datetime, run_minutes: int, end_time_vn: str):
    clock = {"now": start_vn.timestamp()}
    tg_calls = []

    class _FakeDatetime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.fromtimestamp(clock["now"], tz=tz)

    def _fake_tg(method, **kwargs):
        tg_calls.append(method)
        if method == "getMe":
            return {"username": "testbot"}
        if method == "getUpdates":
            clock["now"] += max(1, int(kwargs.get("timeout", 25)))
            return []
        return {}

    monkeypatch.setattr(bot_mod, "datetime", _FakeDatetime)
    monkeypatch.setattr(bot_mod.time, "time", lambda: clock["now"])
    monkeypatch.setattr(bot_mod, "RUN_MINUTES", run_minutes)
    monkeypatch.setattr(bot_mod, "END_TIME_VN", end_time_vn)
    monkeypatch.setattr(bot_mod, "tg", _fake_tg)

    bot_mod.main()
    return dt.datetime.fromtimestamp(clock["now"], tz=bot_mod.VN_TZ), tg_calls


def test_end_time_vn_clamps_session_starting_at_11_46(bot_mod, monkeypatch):
    """Phiên bắt đầu 11:46 VN với RUN_MINUTES=350 phải dừng lúc 16:15 VN."""
    start = dt.datetime(2026, 12, 15, 11, 46, 0, tzinfo=bot_mod.VN_TZ)
    stopped_at, tg_calls = _run_main_with_clock(bot_mod, monkeypatch, start, run_minutes=350, end_time_vn="16:15")
    expected_stop = dt.datetime(2026, 12, 15, 16, 15, 0, tzinfo=bot_mod.VN_TZ)
    assert "getMe" in tg_calls
    assert expected_stop <= stopped_at < expected_stop + dt.timedelta(seconds=60)


def test_end_time_vn_preserves_01_00_session_deadline_06_50(bot_mod, monkeypatch):
    """Phiên bắt đầu 01:00 VN với RUN_MINUTES=350 giữ nguyên deadline 06:50 VN."""
    start = dt.datetime(2026, 12, 15, 1, 0, 0, tzinfo=bot_mod.VN_TZ)
    stopped_at, tg_calls = _run_main_with_clock(bot_mod, monkeypatch, start, run_minutes=350, end_time_vn="16:15")
    expected_stop = dt.datetime(2026, 12, 15, 6, 50, 0, tzinfo=bot_mod.VN_TZ)
    assert "getMe" in tg_calls
    assert expected_stop <= stopped_at < expected_stop + dt.timedelta(seconds=60)


def test_end_time_vn_early_exit_after_16_15_preserved(bot_mod, monkeypatch):
    """Khối thoát sớm ở đầu main() sau 16:15 VN vẫn hoạt động."""
    start = dt.datetime(2026, 12, 15, 16, 20, 0, tzinfo=bot_mod.VN_TZ)
    stopped_at, tg_calls = _run_main_with_clock(bot_mod, monkeypatch, start, run_minutes=350, end_time_vn="16:15")
    assert tg_calls == []
    assert stopped_at == start


def test_night_start_vn_allows_night_session_after_quiet_gap(bot_mod, monkeypatch):
    """Khi đặt NIGHT_START_VN='20:00', phiên sau 20:00 VN không bị END_TIME_VN='16:15' thoát sớm."""
    start = dt.datetime(2026, 12, 15, 20, 5, 0, tzinfo=bot_mod.VN_TZ)
    monkeypatch.setattr(bot_mod, "NIGHT_START_VN", "20:00")
    stopped_at, tg_calls = _run_main_with_clock(bot_mod, monkeypatch, start, run_minutes=350, end_time_vn="16:15")
    expected_stop = start + dt.timedelta(minutes=350)
    assert "getMe" in tg_calls
    assert expected_stop <= stopped_at < expected_stop + dt.timedelta(seconds=60)


def test_night_start_vn_still_blocks_quiet_gap_before_20_00(bot_mod, monkeypatch):
    """Trong khoảng nghỉ 16:15..19:59 VN, phiên vẫn thoát sớm dù đã đặt NIGHT_START_VN='20:00'."""
    start = dt.datetime(2026, 12, 15, 17, 0, 0, tzinfo=bot_mod.VN_TZ)
    monkeypatch.setattr(bot_mod, "NIGHT_START_VN", "20:00")
    stopped_at, tg_calls = _run_main_with_clock(bot_mod, monkeypatch, start, run_minutes=350, end_time_vn="16:15")
    assert tg_calls == []
    assert stopped_at == start

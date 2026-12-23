"""Dòng "Nguồn tự tìm" trong báo cáo cuối ngày: cho thấy bot có tự tìm và theo dõi tạm trang tin mới hay không."""
import datetime as dt
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = 1_800_000_000.0


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def test_empty_registry_says_nothing_found(bot):
    bot.STATE["discovery_publishers"] = {}
    assert bot.discovery_publishers_summary(NOW) == "Nguồn tự tìm: chưa phát hiện trang tin mới nào."


def test_counts_active_waiting_new_and_refused(bot):
    bot.STATE["discovery_publishers"] = {
        "a.com.kh": {"status": "active", "home_url": "https://a.com.kh/", "last_seen": NOW - 3600, "seen_ids": ["1", "2"]},
        "old.com.kh": {"status": "active", "home_url": "https://old.com.kh/", "last_seen": NOW - 40 * 86400, "seen_ids": ["1", "2"]},
        "b.com.kh": {"status": "candidate", "last_seen": NOW, "seen_ids": ["1", "2"]},
        "c.com.kh": {"status": "candidate", "last_seen": NOW, "seen_ids": ["1"]},
        "d.com.kh": {"status": "blocked", "last_seen": NOW, "seen_ids": ["1", "2"]},
    }
    line = bot.discovery_publishers_summary(NOW)
    assert line == "Nguồn tự tìm: đang theo dõi tạm 1 trang (a.com.kh); chờ thử 1; mới thấy 1; bị loại/chặn 1."


def test_health_report_includes_discovery_line(bot, monkeypatch):
    class FixedDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 21, 0, tzinfo=tz)

    sent = []
    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append(text))
    bot.STATE["hr_day"] = ""
    bot.STATE["discovery_publishers"] = {}
    bot.health_report()
    assert sent and "Nguồn tự tìm: chưa phát hiện trang tin mới nào." in sent[0]

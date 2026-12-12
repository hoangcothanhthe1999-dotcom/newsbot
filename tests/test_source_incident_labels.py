"""Mức A (báo cáo MEF 08/12): nhãn lỗi đúng nguyên nhân, lỗi đầu tiên, nhắc lại 24h, cooldown nguồn chính thức."""
import importlib
import os
import sys
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEF = "src:https://www.mef.gov.kh/"


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "OFFICIAL_SOURCE_DOMAINS", ("mef.gov.kh",))
    monkeypatch.setattr(mod, "PROBATION_UNTIL", 0)
    yield mod
    sys.path.remove(ROOT)


def resp(status, text=""):
    return SimpleNamespace(status_code=status, text=text)


def test_unverifiable_robots_is_labelled_not_as_disallow(bot, monkeypatch):
    monkeypatch.setattr(bot, "safe_get", lambda *_a, **_k: resp(403))
    assert bot.robots_allows("https://blocked.example/x") is False
    msg = bot.robots_block_message("https://blocked.example/x")
    assert "không xác minh được" in msg and "403" in msg


def test_real_disallow_keeps_original_label(bot, monkeypatch):
    monkeypatch.setattr(bot, "safe_get", lambda *_a, **_k: resp(200, "User-agent: *\nDisallow: /\n"))
    assert bot.robots_allows("https://closed.example/x") is False
    assert bot.robots_block_message("https://closed.example/x") == "robots.txt không cho phép theo dõi"


def test_first_error_kept_and_cleared_on_ok(bot):
    bot.mark_fail(MEF, "HTTP 403 (bị từ chối)")
    bot.mark_fail(MEF, "timeout khác")
    h = bot.health(MEF)
    assert h["first_err"].startswith("HTTP 403") and h["first_err_at"]
    bot.mark_ok(MEF)
    assert bot.health(MEF)["first_err"] == ""


def test_official_temporary_error_cooldown_capped_at_1h_blocks_stay_6h(bot):
    for _ in range(10):
        bot.mark_fail(MEF, "Read timed out")
    h = bot.health(MEF)
    assert h["skip_until"] - bot.time.time() <= 3600 + 5
    other = "src:https://www.mef.gov.kh/b"
    for _ in range(10):
        bot.mark_fail(other, "HTTP 403 (bị từ chối)")
    assert bot.health(other)["skip_until"] - bot.time.time() > 5 * 3600


def test_critical_source_realerted_after_24h_with_first_error(bot, monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "send", lambda _t, m, *a, **k: sent.append(m) or {"message_id": 1})
    monkeypatch.setitem(bot.STATE, "owner", 1)
    bot.mark_fail(MEF, "HTTP 403 (bị từ chối)")
    h = bot.health(MEF)
    h["since"] = bot.time.time() - 4 * 3600
    bot.check_alerts()
    assert len(sent) == 1 and "lỗi đầu tiên" in sent[0]
    bot.check_alerts()
    assert len(sent) == 1                       # chưa đủ 24h: im
    h["alerted_at"] = bot.time.time() - 25 * 3600
    bot.check_alerts()
    assert len(sent) == 2                       # nhắc lại


def test_normal_source_alerted_once_only(bot, monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "send", lambda _t, m, *a, **k: sent.append(m) or {"message_id": 1})
    monkeypatch.setitem(bot.STATE, "owner", 1)
    u = "src:https://example.org/"
    bot.mark_fail(u, "HTTP 403 (bị từ chối)")
    h = bot.health(u)
    h["since"] = bot.time.time() - 4 * 3600
    bot.check_alerts()
    h["alerted_at"] = bot.time.time() - 48 * 3600
    bot.check_alerts()
    assert len(sent) == 1

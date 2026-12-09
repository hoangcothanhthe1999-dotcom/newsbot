"""Chẩn đoán: khi robots.txt đọc được nhưng CẤM URL (vd Google News chặng 0), log phải nêu dòng quy tắc khớp và siêu dữ liệu
phản hồi (không ghi nội dung robots.txt); quyết định cho/cấm không đổi; mỗi lần tải robots.txt chỉ ghi một dòng."""
import importlib
import logging
import os
import sys
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
    yield mod
    sys.path.remove(ROOT)


def _resp(text, status=200, ctype="text/plain; charset=utf-8"):
    return SimpleNamespace(status_code=status, text=text, headers={"Content-Type": ctype})


def test_disallow_logs_matching_rule_and_response_meta(bot, monkeypatch, caplog):
    robots = "User-agent: *\nDisallow: /rss/search\nAllow: /rss/topics\n"
    monkeypatch.setattr(bot, "safe_get", lambda url, **_kw: _resp(robots))
    with caplog.at_level(logging.INFO):
        assert bot.robots_allows("https://gnews.example/rss/search?q=Cambodia+when%3A1d") is False
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "robots.txt CẤM gnews.example" in text
    assert "Disallow: /rss/search" in text
    assert "HTTP 200" in text and "text/plain" in text
    assert "Allow: /rss/topics" not in text          # chỉ nêu quy tắc khớp URL, không dump nội dung robots.txt


def test_diagnostic_is_logged_once_per_robots_fetch_and_decision_unchanged(bot, monkeypatch, caplog):
    monkeypatch.setattr(bot, "safe_get", lambda url, **_kw: _resp("User-agent: *\nDisallow: /rss\n"))
    with caplog.at_level(logging.INFO):
        for q in ("a", "b", "c"):
            assert bot.robots_allows(f"https://gnews.example/rss/search?q={q}") is False
        assert bot.robots_allows("https://gnews.example/news/x") is True
    lines = [r.getMessage() for r in caplog.records if "robots.txt CẤM" in r.getMessage()]
    assert len(lines) == 1


def test_allowed_url_writes_no_diagnostic(bot, monkeypatch, caplog):
    monkeypatch.setattr(bot, "safe_get", lambda url, **_kw: _resp("User-agent: *\nDisallow: /private\n"))
    with caplog.at_level(logging.INFO):
        assert bot.robots_allows("https://ok.example/public") is True
    assert not [r for r in caplog.records if "robots.txt CẤM" in r.getMessage()]


def test_diagnostic_failure_never_changes_decision(bot, monkeypatch):
    monkeypatch.setattr(bot, "safe_get", lambda url, **_kw: _resp("User-agent: *\nDisallow: /\n"))
    monkeypatch.setattr(bot, "_robots_meta", None)   # làm hỏng siêu dữ liệu: chẩn đoán lỗi nhưng quyết định vẫn là CẤM
    assert bot.robots_allows("https://broken-diag.example/x") is False

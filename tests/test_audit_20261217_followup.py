"""Hồi quy cho các lỗi audit 17/12/2026 (lọc chuỗi con, retry_after, robots UA, cổng Khmer, bộ regex bí mật)."""
import importlib
import os
import sys
import time
from types import SimpleNamespace

import pytest

import event_intelligence
import filter_rules
import semantic_filter
from scripts import groq_review, openrouter_review

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.setenv("NEWSBOT_LOG_FILE", "")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    return importlib.import_module("bot")


def test_retry_after_is_capped_at_24h(bot):
    url = "src:https://example.com/feed"
    bot.mark_fail(url, "HTTP 429", retry_after=10**10)
    assert bot.health(url)["skip_until"] - time.time() <= 86400 + 5


def test_robots_checked_with_bot_token_not_mozilla(bot, monkeypatch):
    seen = {}

    class _RP:
        def set_url(self, _u):
            pass

        def parse(self, _lines):
            pass

        def can_fetch(self, ua, _url):
            seen["ua"] = ua
            return True

    import urllib.robotparser as rp_mod
    monkeypatch.setattr(rp_mod, "RobotFileParser", _RP)
    monkeypatch.setattr(bot, "safe_get", lambda *a, **k: SimpleNamespace(status_code=200, text="User-agent: *"))
    bot._robots.clear()
    assert bot.robots_allows("https://news.example/a") is True
    assert seen["ua"] == "3XNewsBot"


def test_chat_snapshot_keeps_khmer_keyword_gate(bot):
    cid = "42"
    c = bot.chat_state(cid)
    c["khmer_keyword_gate"] = True
    c["topics"] = ["economy"]
    live, _ = bot.revalidate_dispatch(cid, {"khmer_keyword_gate": False}, [], {}, time.time())
    assert live["khmer_keyword_gate"] is True


def _it(title, desc=""):
    return {"title": title, "desc": desc, "link": "https://x.example/a", "domain": "x.example", "source": "x"}


def test_trafficking_rescue_not_triggered_by_freedom():
    assert filter_rules.is_routine_trafficking_rescue(
        _it("Cambodia human trafficking report cites freedom of movement limits")) is False
    assert filter_rules.is_routine_trafficking_rescue(
        _it("Cambodia human trafficking victims freed in Phnom Penh")) is True


def test_scam_enforcement_not_triggered_by_substrings():
    for word in ("disclosed", "afraid", "robust"):
        assert filter_rules.is_routine_scam_enforcement(
            _it(f"Cambodia online scam compound operator {word} finances")) is False
    assert filter_rules.is_routine_scam_enforcement(
        _it("Cambodia online scam compound raided, suspects arrested")) is True


@pytest.mark.parametrize("title", ["Hun Manet attended ASEAN meeting", "Cambodia extended ceasefire talks"])
def test_lifecycle_not_completed_by_attended_or_extended(title):
    assert event_intelligence.classify_event_lifecycle_stage(title) != "completed"
    assert event_intelligence.classify_event_lifecycle_stage("Cambodia project ended") == "completed"


def test_semantic_indirect_cambodia_needs_word_boundary():
    assert semantic_filter._word_in("us senate debate on tariffs", "eba") is False
    assert semantic_filter._word_in("eu eba tariffs", "eba") is True


@pytest.mark.parametrize("module", [openrouter_review, groq_review])
def test_secret_patterns_cover_json_env_and_provider_keys(module):
    samples = [
        '{"api_key": "abcdefghijklmnop1234"}',
        '{"password": "abcdefghijklmnop1234"}',
        "GROQ_API_KEY=abcdefghijklmnop1234",
        "CF_API_TOKEN=abcdefghijklmnop1234",
        "gsk_" + "A" * 30,
        "csk-" + "A" * 30,
    ]
    assert all(module.contains_secret(s) for s in samples)
    assert module.contains_secret("GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}") is False
    assert module.contains_secret("ordinary source text without credentials") is False

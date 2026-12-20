"""Regression tests (FAIL -> FIX -> PASS) for individual murder & cooking show noise tightening."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

WORKTREE = str(Path(__file__).resolve().parent.parent)


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, WORKTREE)
    sys.modules.pop("bot", None)
    sys.modules.pop("filter_rules", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    if WORKTREE in sys.path:
        sys.path.remove(WORKTREE)


@pytest.mark.parametrize("title,desc,expected_noise", [
    ("中国男子涉嫌杀害19岁柬籍女友在金边被捕", "金边警方逮捕一名中国籍嫌疑人。", True),
    ("Chinese man arrested for killing girlfriend in Phnom Penh", "Police detained a suspect in a domestic murder case.", True),
    ("Cooking show promotes culinary identity of Cambodia’s coastal provinces", "Tourism Minister speaks at culinary showcase.", True),
    ("Cooking show promotes local food festival in Kep", "Culinary tourism event.", True),
    # Safeguard controls: transnational scam / macro export / policy MUST NOT be dropped.
    ("Scam compound boss arrested after murder probe and extradition", "Online scam syndicate crackdown.", False),
    ("Cambodia food exports surge to $1.2 billion via food festival partnerships", "Ministry of Commerce reports exports growth.", False),
])
def test_individual_murder_and_cooking_show_noise_filter(bot, title, desc, expected_noise):
    import filter_rules

    item = {"title": title, "desc": desc, "link": "https://example.com/1", "source": "Test"}
    assert filter_rules.is_clear_non_news_noise(item) is expected_noise


def test_ai_relevant_prompt_explicitly_excludes_personal_murder_and_cooking_shows(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    captured = []
    monkeypatch.setattr(bot, "gemini", lambda p: captured.append(p) or "[]")
    bot.ai_relevant([(
        {"id": "p_check", "title": "Cambodia policy update", "desc": "", "source": "S", "link": "https://e.com/1", "ts": 0},
        "Campuchia",
    )])
    prompt = captured[0]
    assert "án mạng/hình sự cá nhân" in prompt
    assert "cooking show" in prompt.lower()
    assert len(prompt) < 5800

"""Regression: AI-outage fallback must honor the existing Boss-labeled golden examples."""
import importlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN_FILES = (
    os.path.join(ROOT, "golden", "golden_set.jsonl"),
    os.path.join(ROOT, "golden", "golden_holdout.jsonl"),
)


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_fallback")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def test_ai_outage_fallback_matches_boss_labeled_golden_examples(bot):
    mismatches = []
    for path in GOLDEN_FILES:
        with open(path, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
        for row in rows:
            item = {
                "id": row["id"],
                "title": row["title"],
                "desc": row.get("desc", ""),
                "domain": row.get("domain", ""),
                "source": row.get("domain", ""),
                "official": row.get("official", False),
                "link": "",
            }
            expected = row["label"] == "keep"
            actual = bot.fallback_ok(item)
            if actual != expected:
                mismatches.append((row["id"], expected, actual, row["title"]))

    assert not mismatches, f"Fallback disagrees with Boss-labeled golden examples: {mismatches}"


def test_regional_press_thai_military_signal_survives_ai_outage_fallback(bot):
    item = {
        "id": "thai-military-media",
        "title": "Thailand plans to buy US-made rocket systems",
        "desc": "Thai army seeks long-range rocket launchers amid border tension",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "official": False,
    }
    assert bot.fallback_ok(item) is True


def test_regional_press_unrelated_thai_myanmar_military_story_is_dropped(bot):
    item = {
        "id": "thai-myanmar-media",
        "title": "Thai Army reinforces Myanmar border after clashes",
        "desc": "The deployment is unrelated to Cambodia.",
        "domain": "bangkokpost.com",
        "source": "Bangkok Post",
        "official": False,
    }
    assert bot.fallback_ok(item) is False


def test_cambodian_trade_minister_statement_is_kept_but_foreign_minister_is_not(bot):
    local = {
        "id": "cambodian-commerce-minister",
        "title": "Minister of Commerce announces export target at trade expo",
        "desc": "Minister speech at expo opening",
        "domain": "phnompenhpost.com",
        "source": "The Phnom Penh Post",
        "official": False,
    }
    foreign = {
        **local,
        "id": "foreign-commerce-minister",
        "title": "Thailand's Minister of Commerce announces export target at trade expo",
    }
    assert bot.fallback_ok(local) is True
    assert bot.fallback_ok(foreign) is False

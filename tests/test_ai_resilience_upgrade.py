"""Tests for AI Resilience: provider quota snapshot, A/B/C triage, and ai_review queue metrics."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_aires")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_ai_provider_health_snapshot_reports_ready_cooldown_unconfigured(bot_mod, monkeypatch):
    now = 1_700_000_000.0
    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "g")
    monkeypatch.setattr(bot_mod, "GROQ_KEY", "q")
    monkeypatch.setattr(bot_mod, "CEREBRAS_KEY", "c")
    monkeypatch.setattr(bot_mod, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot_mod, "CF_KEY", "f")

    bot_mod._gem_cool[0] = now + 600
    bot_mod.AI["disabled_until"] = 0.0
    bot_mod._groq["off_until"] = 0.0
    bot_mod._cerebras["off_until"] = 0.0
    bot_mod._orr["off_until"] = 0.0
    bot_mod._cf["off_until"] = now + 120

    snap = bot_mod.ai_provider_health_snapshot(now=now)
    assert snap["configured_count"] == 4
    assert snap["ready_count"] == 2
    assert snap["cooldown_count"] == 2
    assert snap["providers"]["gemini"]["status"] == "cooldown"
    assert snap["providers"]["gemini"]["cooldown_remaining_sec"] == 600
    assert snap["providers"]["groq"]["status"] == "ready"
    assert snap["providers"]["cerebras"]["status"] == "ready"
    assert snap["providers"]["openrouter"]["status"] == "unconfigured"
    assert snap["providers"]["cloudflare"]["status"] == "cooldown"


def test_priority_grade_sorts_a_before_b_before_c_in_drop_irrelevant(bot_mod, monkeypatch):
    now = 1_700_000_000.0
    item_c = {
        "id": "grade-c",
        "title": "Regional startup conference opens in Singapore",
        "desc": "Tech founders meet.",
        "domain": "straitstimes.com",
        "source": "Straits Times",
        "ts": now,
    }
    item_b = {
        "id": "grade-b",
        "title": "Thai army deploys new radar unit near regional border",
        "desc": "Regional defense update.",
        "domain": "bangkokpost.com",
        "source": "Bangkok Post",
        "ts": now - 100,
    }
    item_a = {
        "id": "grade-a",
        "title": "MEF publishes Q3 2026 Cambodia public debt report",
        "desc": "Public debt at 34.2% of GDP.",
        "domain": "mef.gov.kh",
        "source": "MEF",
        "official": True,
        "ts": now - 200,
    }
    assert bot_mod.item_priority_grade(item_a) == "A"
    assert bot_mod.item_priority_grade(item_b) == "B"
    assert bot_mod.item_priority_grade(item_c) == "C"

    seen_order = []

    def fake_ai_relevant(pairs):
        seen_order.extend(it["id"] for it, _kw in pairs)
        return {(it["id"], kw) for it, kw in pairs}, set()

    monkeypatch.setattr(bot_mod, "ai_relevant", fake_ai_relevant)
    # Input given C, B, A — drop_irrelevant must send A, B, C to ai_relevant
    bot_mod.drop_irrelevant([
        (item_c, {bot_mod.CAMBO_TAG}),
        (item_b, {bot_mod.CAMBO_TAG}),
        (item_a, {bot_mod.CAMBO_TAG}),
    ])
    assert seen_order == ["grade-a", "grade-b", "grade-c"]


def test_ai_review_queue_metrics_and_health_report(bot_mod, monkeypatch):
    now = 1_700_000_000.0
    bot_mod.STATE["chats"] = {
        "100": {
            "ai_review": {
                "q1": {
                    "item": {
                        "id": "q1",
                        "title": "ADB approves $40M loan for Cambodia agriculture",
                        "domain": "adb.org",
                        "official": True,
                    },
                    "tags": [bot_mod.CAMBO_TAG],
                    "queued_at": now - 3600,
                    "last_attempt": now - 1800,
                    "attempts": 2,
                },
                "q2": {
                    "item": {
                        "id": "q2",
                        "title": "Thailand border military drill scheduled",
                        "domain": "mod.go.th",
                        "official": True,
                    },
                    "tags": [bot_mod.CAMBO_TAG],
                    "queued_at": now - 600,
                    "last_attempt": now - 600,
                    "attempts": 1,
                },
            }
        }
    }
    bot_mod.STATE["ai_review_stats"] = {"expired": 3}

    metrics = bot_mod.ai_review_queue_metrics(now=now)
    assert metrics["total"] == 2
    assert metrics["oldest_wait_sec"] == 3600
    assert metrics["retried_count"] == 1
    assert metrics["expired_count"] == 3
    assert metrics["by_grade"]["A"] == 1
    assert metrics["by_grade"]["B"] == 1
    assert sum(metrics["by_domain"].values()) == 2
    json.dumps(metrics, ensure_ascii=False)

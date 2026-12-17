"""Regression tests for P0 hardening: #126 GNews link decode, search_fallback execution & telemetry, #127 3-tier dedupe, #121 strategic env scope."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_p0")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_resolve_link_supports_googlenewsdecoder_022_success_and_legacy_status(bot_mod, monkeypatch):
    fake_mod = SimpleNamespace(
        gnewsdecoder=lambda url: {"success": True, "decoded_url": "https://www.khmertimeskh.com/501234/article/"}
    )
    monkeypatch.setitem(sys.modules, "googlenewsdecoder", fake_mod)
    out = bot_mod.resolve_link({"link": "https://news.google.com/rss/articles/abc", "gnews": True})
    assert out == "https://www.khmertimeskh.com/501234/article/"

    # Legacy 0.1.x shape still supported
    fake_legacy = SimpleNamespace(
        gnewsdecoder=lambda url: {"status": True, "decoded_url": "https://www.adb.org/news/123"}
    )
    monkeypatch.setitem(sys.modules, "googlenewsdecoder", fake_legacy)
    assert bot_mod.resolve_link({"link": "https://news.google.com/rss/articles/xyz", "gnews": True}) == "https://www.adb.org/news/123"

    # Failed decode or non-http payload keeps wrapper link safely
    fake_fail = SimpleNamespace(
        gnewsdecoder=lambda url: {"success": False, "message": "blocked"}
    )
    monkeypatch.setitem(sys.modules, "googlenewsdecoder", fake_fail)
    assert bot_mod.resolve_link({"link": "https://news.google.com/rss/articles/fail", "gnews": True}) == "https://news.google.com/rss/articles/fail"


def test_fetch_fallback_items_executes_search_fallback_and_tracks_telemetry(bot_mod, monkeypatch):
    bot_mod.STATE["health"].clear()
    bot_mod._fallback_telemetry.clear()
    now = 1_700_000_000.0
    # Mark telegram and ODC fallback candidates as BLOCKED so search_fallback is reached and executed
    bot_mod.STATE["health"]["tgch:mefcambodia"] = {"fail": 2, "ok": 0, "last_attempt": now, "err": "HTTP 403"}
    bot_mod.STATE["health"]["src:https://opendevelopmentcambodia.net/en/public_announcement_source/government"] = {
        "fail": 2, "ok": 0, "last_attempt": now, "err": "HTTP 403",
    }

    fetched_urls = []

    def fake_fetch_feed(url):
        fetched_urls.append(url)
        return [{"id": "fb-mef-1", "title": "MEF issues Q3 public debt bulletin", "link": "https://mef.gov.kh/debt-q3"}]

    monkeypatch.setattr(bot_mod, "fetch_feed", fake_fetch_feed)
    items = bot_mod._fetch_fallback_items("src:https://mef.gov.kh/", reason="HTTP 403")
    assert len(items) == 1
    assert items[0]["id"] == "fb-mef-1"
    assert fetched_urls and "site%3Amef.gov.kh" in fetched_urls[0]

    tel = bot_mod.fallback_telemetry_report()
    assert tel["chains_triggered"] == 1
    assert tel["configured_total"] == 3
    assert tel["skipped_total"] == 2
    assert tel["attempted_total"] == 1
    assert tel["succeeded_total"] == 1
    assert tel["items_retrieved_total"] == 1
    assert tel["by_primary"]["src:https://mef.gov.kh/"]["succeeded"] == ["gnews:site:mef.gov.kh"]


def test_three_tier_dedupe_prompt_and_stage_transition_preserve_new_developments(bot_mod, monkeypatch):
    import ai_pipeline
    import economic_audit

    prompt = ai_pipeline.build_dedupe_prompt("A1. Leaders arrive at ASEAN Summit", "B1. Cambodia and ADB sign $100M loan at ASEAN Summit")
    assert "Sự kiện lớn" in prompt and "Diễn biến mới" in prompt and "Cập nhật" in prompt
    assert "DIỄN BIẾN MỚI" in prompt and "chọn KHÔNG trùng" in prompt
    assert "BÀI BÁO TRƯỚC" in prompt and "ផ្សាយបន្តផ្ទាល់" in prompt

    # Same stage ("launch" vs "begin") does NOT trigger stage transition bypass
    assert economic_audit.has_substantive_stage_transition(
        "Cambodia, China to Begin Joint Military Exercises on November 25",
        "Cambodia and China to launch 15-day Golden Dragon military exercise",
    ) is False

    # Opposing/outcome stage ("agreed" -> "collapsed"/"concluded") DOES trigger stage transition
    assert economic_audit.has_substantive_stage_transition(
        "Cambodia and China conclude Golden Dragon joint military exercises",
        "Cambodia and China launch Golden Dragon joint military exercises",
    ) is True

    monkeypatch.setattr(bot_mod, "drop_irrelevant", lambda e, _review=None: (e, []))
    monkeypatch.setattr(bot_mod, "ai_dedupe", lambda e, s, history=(): (e, []))
    now = 1_700_000_000.0
    cs = {"_id": "1", "sent": {}, "titles": [[["x"], now, "Cambodia and China launch Golden Dragon military exercise"]]}
    concluded = {
        "id": "gd-end",
        "title": "Cambodia and China conclude Golden Dragon military exercise with new drills",
        "ts": now + 100,
        "desc": "",
        "source": "AKP",
        "link": "https://akp.gov.kh/gd-end",
        "domain": "akp.gov.kh",
    }
    out = bot_mod.filter_new(cs, {}, [(concluded, {"t"})], now + 200)
    assert len(out) == 1 and out[0][0]["id"] == "gd-end"


def test_strategic_mekong_energy_and_env_policy_not_blanket_excluded(bot_mod):
    import filter_rules
    import sources

    ai_desc = sources.TOPICS["campuchia"]["ai_desc"]
    assert "Mekong" in ai_desc and "chiến lược" in ai_desc

    mekong_item = {
        "id": "mk-1",
        "title": "Cambodia and Mekong River Commission adopt new transboundary water resources policy",
        "desc": "Foreign aid from ADB supports Mekong hydropower environmental impact framework.",
        "source": "AKP",
        "domain": "akp.gov.kh",
        "link": "https://akp.gov.kh/mekong-1",
        "official": True,
    }
    assert filter_rules.has_strategic_env_or_resource_signal(mekong_item) is True
    assert filter_rules.has_cambo_scope_override(mekong_item) is True
    assert bot_mod.fallback_ok(mekong_item) is True

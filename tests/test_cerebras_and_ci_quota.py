"""Tests verifying Cerebras paid provider removal and CI_REVIEW_PREFER_FREE quota routing."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "0:test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_cerebras_removed_and_runtime_chain_goes_groq_to_openrouter(bot_mod, monkeypatch):
    assert not hasattr(bot_mod, "CEREBRAS_KEY")
    assert not hasattr(bot_mod, "CEREBRAS_MODEL")
    assert not hasattr(bot_mod, "_cerebras")
    assert not hasattr(bot_mod, "_cerebras_call")
    assert "cerebras" not in bot_mod.FALLBACK_AI_PROVIDERS
    assert "cerebras" not in bot_mod.ai_provider_health_snapshot()["providers"]

    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "g")
    monkeypatch.setattr(bot_mod, "GEMINI_KEYS_EXTRA", "")
    monkeypatch.setattr(bot_mod, "GEMINI_KEYS_EXTRA_2", "")
    monkeypatch.setattr(bot_mod, "GROQ_KEY", "q")
    monkeypatch.setattr(bot_mod, "OPENROUTER_KEY", "o")
    monkeypatch.setattr(bot_mod, "CF_KEY", "f")
    bot_mod._gem_cool[0] = 0.0
    bot_mod.AI["disabled_until"] = 0.0
    monkeypatch.setattr(bot_mod, "ai_track", lambda _name, fn, prompt: fn(prompt))

    calls = []
    monkeypatch.setattr(bot_mod, "_gemini_call", lambda _p: calls.append("gemini") or None)
    monkeypatch.setattr(bot_mod, "_groq_call", lambda _p: calls.append("groq") or None)
    monkeypatch.setattr(bot_mod, "_openrouter_call", lambda _p: calls.append("openrouter") or "openrouter-ok")
    monkeypatch.setattr(bot_mod, "_cf_call", lambda _p: calls.append("cloudflare") or None)

    assert bot_mod.gemini("p") == "openrouter-ok"
    assert calls == ["gemini", "groq", "openrouter"]
    assert bot_mod.configured_ai_providers() == ("gemini", "groq", "openrouter", "cloudflare")


def test_ci_review_prefer_free_skips_gemini_cleanly(monkeypatch, tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        gate = importlib.import_module("gemini_review_gate")
        sha = "a" * 40
        valid_groq = "\n".join([
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: ok",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: ok",
            "Test hồi quy đủ sức: ok",
            "Phạm vi thay đổi: ok",
            "KET_LUAN: PASS",
        ])
        assert not gate.should_run_openrouter_fallback("skipped", "skipped", False)
        assert gate.should_run_openrouter_fallback("skipped", "skipped", False, prefer_free=True)

        monkeypatch.chdir(tmp_path)
        (tmp_path / ".gemini-review").mkdir()
        out_file = tmp_path / "out.txt"
        monkeypatch.setenv("GITHUB_OUTPUT", str(out_file))
        monkeypatch.setenv("CI_REVIEW_PREFER_FREE", "true")
        monkeypatch.setenv("GEMINI1_OUTCOME", "skipped")
        monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
        monkeypatch.setenv("GEMINI1_SUMMARY", "")
        monkeypatch.setenv("GEMINI2_SUMMARY", "")
        monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
        monkeypatch.setenv("FALLBACK_OUTCOME", "success")
        monkeypatch.setenv("FALLBACK_SUMMARY", valid_groq)
        monkeypatch.setenv("OPENROUTER_OUTCOME", "skipped")
        monkeypatch.setenv("OPENROUTER_SUMMARY", "")
        monkeypatch.setenv("CLOUDFLARE_OUTCOME", "skipped")
        monkeypatch.setenv("CLOUDFLARE_SUMMARY", "")
        monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
        monkeypatch.setenv("EXPECTED_SHA", sha)

        gate.main()
        assert "verdict=PASS" in out_file.read_text(encoding="utf-8")
    finally:
        sys.path.remove(str(ROOT / "scripts"))


def test_workflows_remove_cerebras_and_keep_ci_review_prefer_free():
    newsbot_wf = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    eval_wf = (ROOT / ".github" / "workflows" / "eval-rnd108.yml").read_text(encoding="utf-8")
    review_wf = (ROOT / ".github" / "workflows" / "gemini-review.yml").read_text(encoding="utf-8")
    assert "CEREBRAS_API_KEY" not in newsbot_wf and "CEREBRAS_MODEL" not in newsbot_wf
    assert "CEREBRAS_API_KEY" not in eval_wf and "CEREBRAS_MODEL" not in eval_wf
    assert "CI_REVIEW_PREFER_FREE" in review_wf

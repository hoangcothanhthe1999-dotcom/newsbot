"""Tests for Cerebras zero-card fallback provider and CI_REVIEW_PREFER_FREE quota routing."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


class _FakeResponse:
    def __init__(self, status_code: int, payload=None, text: str = "", headers: dict | None = None):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_cerebras")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_cerebras_call_success_and_error_handling(bot_mod, monkeypatch):
    monkeypatch.setattr(bot_mod, "CEREBRAS_KEY", "test-cerebras-key")
    monkeypatch.setitem(bot_mod._cerebras, "off_until", 0.0)
    monkeypatch.setitem(bot_mod._cerebras, "last", 0.0)
    ai_calls = []
    monkeypatch.setattr(bot_mod, "ai_set", lambda ok, msg: ai_calls.append((ok, msg)))

    posted = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        posted["url"] = url
        posted["headers"] = headers
        posted["json"] = json
        return _FakeResponse(200, {"choices": [{"message": {"content": "[1]"}}]})

    monkeypatch.setattr(bot_mod.requests, "post", fake_post)
    assert bot_mod._cerebras_call("prompt-x") == "[1]"
    assert posted["url"] == "https://api.cerebras.ai/v1/chat/completions"
    assert posted["headers"]["Authorization"] == "Bearer test-cerebras-key"
    assert posted["headers"]["User-Agent"] == bot_mod.UA
    assert ai_calls[-1][0] is True

    # Empty reasoning content falls through cleanly without marking healthy
    monkeypatch.setattr(bot_mod.requests, "post", lambda *a, **k: _FakeResponse(200, {"choices": [{"message": {"content": "  "}}]}))
    assert bot_mod._cerebras_call("prompt-x") is None

    # 429 daily quota sets long cooldown
    monkeypatch.setattr(bot_mod.requests, "post", lambda *a, **k: _FakeResponse(429, text="Daily quota exceeded"))
    t0 = bot_mod.time.time()
    assert bot_mod._cerebras_call("prompt-x") is None
    assert bot_mod._cerebras["off_until"] >= t0 + 86400

    # Reset and verify 404 model error pauses 24h
    monkeypatch.setitem(bot_mod._cerebras, "off_until", 0.0)
    monkeypatch.setattr(bot_mod.requests, "post", lambda *a, **k: _FakeResponse(404, text="model not found"))
    t1 = bot_mod.time.time()
    assert bot_mod._cerebras_call("prompt-x") is None
    assert bot_mod._cerebras["off_until"] >= t1 + 86400


def test_runtime_chain_includes_cerebras_after_groq(bot_mod, monkeypatch):
    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "g")
    monkeypatch.setattr(bot_mod, "GROQ_KEY", "q")
    monkeypatch.setattr(bot_mod, "CEREBRAS_KEY", "c")
    monkeypatch.setattr(bot_mod, "OPENROUTER_KEY", "o")
    monkeypatch.setattr(bot_mod, "CF_KEY", "f")
    bot_mod._gem_cool[0] = 0.0
    bot_mod.AI["disabled_until"] = 0.0
    monkeypatch.setattr(bot_mod, "ai_track", lambda name, fn, prompt: fn(prompt))

    calls = []
    monkeypatch.setattr(bot_mod, "_gemini_call", lambda _p: calls.append("gemini") or None)
    monkeypatch.setattr(bot_mod, "_groq_call", lambda _p: calls.append("groq") or None)
    monkeypatch.setattr(bot_mod, "_cerebras_call", lambda _p: calls.append("cerebras") or "cerebras-ok")
    monkeypatch.setattr(bot_mod, "_openrouter_call", lambda _p: calls.append("openrouter") or None)
    monkeypatch.setattr(bot_mod, "_cf_call", lambda _p: calls.append("cloudflare") or None)

    assert bot_mod.gemini("p") == "cerebras-ok"
    assert calls == ["gemini", "groq", "cerebras"]

    # Configured check works with only CEREBRAS_KEY
    for k in ("GEMINI_KEY", "GROQ_KEY", "OPENROUTER_KEY", "CF_KEY"):
        monkeypatch.setattr(bot_mod, k, "")
    assert bot_mod.configured_ai_providers() == ("cerebras",)
    assert bot_mod.ai_available() is True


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


def test_workflows_wire_cerebras_and_ci_review_prefer_free():
    newsbot_wf = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    eval_wf = (ROOT / ".github" / "workflows" / "eval-rnd108.yml").read_text(encoding="utf-8")
    review_wf = (ROOT / ".github" / "workflows" / "gemini-review.yml").read_text(encoding="utf-8")
    assert "CEREBRAS_API_KEY" in newsbot_wf and "CEREBRAS_MODEL" in newsbot_wf
    assert "CEREBRAS_API_KEY" in eval_wf and "CEREBRAS_MODEL" in eval_wf
    assert "CI_REVIEW_PREFER_FREE" in review_wf

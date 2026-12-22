"""Tests (FAIL -> FIX -> PASS) for GEMINI_API_KEYS_EXTRA additional secret rotation."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

WORKTREE = Path(__file__).resolve().parent.parent


def test_gemini_api_keys_extra_env_is_included_in_key_rotation(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem-key-1")
    monkeypatch.setenv("GEMINI_API_KEYS", "fake-gem-key-2,fake-gem-key-3")
    monkeypatch.setenv("GEMINI_API_KEYS_EXTRA", "fake-gem-key-5,fake-gem-key-3")
    monkeypatch.setenv("GEMINI_API_KEYS_EXTRA_2", "fake-gem-key-6\nfake-gem-key-5")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)

    root = str(WORKTREE)
    sys.path.insert(0, root)
    sys.modules.pop("bot", None)
    try:
        mod = importlib.import_module("bot")
        keys = mod._gemini_keys()
        assert keys == [
            "fake-gem-key-1",
            "fake-gem-key-2",
            "fake-gem-key-3",
            "fake-gem-key-5",
            "fake-gem-key-6",
        ]
    finally:
        sys.modules.pop("bot", None)
        if root in sys.path:
            sys.path.remove(root)


def test_newsbot_workflow_passes_gemini_api_keys_extra_secret():
    wf = (WORKTREE / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    assert "GEMINI_API_KEYS_EXTRA: ${{ secrets.GEMINI_API_KEYS_EXTRA }}" in wf
    assert "GEMINI_API_KEYS_EXTRA_2: ${{ secrets.GEMINI_API_KEYS_EXTRA_2 }}" in wf

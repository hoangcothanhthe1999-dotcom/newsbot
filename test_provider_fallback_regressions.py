"""Regression tests for provider authorization diagnostics."""
import time

import pytest

import bot


@pytest.mark.parametrize(
    ("status_code", "expected_log"),
    [
        (401, "xác thực thất bại"),
        (403, "chưa thể kết luận API key sai"),
    ],
)
def test_groq_auth_errors_are_diagnosed_without_claiming_key_is_invalid(
    monkeypatch, caplog, status_code, expected_log
):
    class FakeResponse:
        def __init__(self):
            self.status_code = status_code
            self.headers = {}
            self.text = ""

    def fake_post(*args, **kwargs):
        return FakeResponse()

    monkeypatch.setattr(bot, "GROQ_KEY", "test-key")
    monkeypatch.setattr(bot, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(bot.requests, "post", fake_post)
    monkeypatch.setattr(bot.time, "sleep", lambda _seconds: None)
    bot._groq.update({"off_until": 0.0, "last": 0.0})

    assert bot._groq_call("test prompt") is None
    assert expected_log in caplog.text
    assert bot._groq["off_until"] >= time.time() + 3590


def test_groq_413_does_not_lock_provider_for_subsequent_small_calls(monkeypatch):
    class FakeResponse:
        def __init__(self, status_code, payload=None):
            self.status_code = status_code
            self.headers = {}
            self.text = "Request too large" if status_code == 413 else ""
            self._payload = payload or {}

        def json(self):
            return self._payload

    calls = []

    def fake_post(*args, **kwargs):
        calls.append(kwargs.get("json", {}))
        if len(calls) == 1:
            return FakeResponse(413)
        return FakeResponse(
            200, {"choices": [{"message": {"content": '{"ok": true}'}}]}
        )

    monkeypatch.setattr(bot, "GROQ_KEY", "test-key")
    monkeypatch.setattr(bot, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(bot.requests, "post", fake_post)
    monkeypatch.setattr(bot.time, "sleep", lambda _seconds: None)
    bot._groq.update({"off_until": 0.0, "last": 0.0})

    assert bot._groq_call("oversized prompt") is None
    assert bot._groq["off_until"] <= time.time()
    assert bot._groq_call("small translate prompt") == '{"ok": true}'
    assert len(calls) == 2


def test_summarize_uses_smaller_batches_and_content_when_gemini_unavailable(monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "gem-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "groq-key")
    monkeypatch.setattr(bot, "CEREBRAS_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "")
    monkeypatch.setattr(bot, "_gem_cool", [time.time() + 600.0])
    monkeypatch.setitem(bot.AI, "disabled_until", 0.0)
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "fetch_text", lambda it: it.get("desc", ""))
    monkeypatch.setattr(bot.ai_pipeline, "record_sum_cache", lambda *args, **kwargs: None)

    captured_prompts = []

    def fake_gemini(prompt):
        captured_prompts.append(prompt)
        return "[]"

    monkeypatch.setattr(bot, "gemini", fake_gemini)

    long_marker = "X" * 4000
    items = [
        {
            "id": f"id-{idx}",
            "source": "Test Source",
            "title": f"Headline {idx}",
            "link": f"https://example.com/{idx}",
            "desc": f"Start {idx} {long_marker} TAIL_MARKER_{idx}",
            "ts": 1700000000 + idx,
        }
        for idx in range(4)
    ]

    bot.summarize(items)

    assert len(captured_prompts) >= 2
    for idx, prompt in enumerate(captured_prompts):
        assert f"TAIL_MARKER_{idx}" not in prompt


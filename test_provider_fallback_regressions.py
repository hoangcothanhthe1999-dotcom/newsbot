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

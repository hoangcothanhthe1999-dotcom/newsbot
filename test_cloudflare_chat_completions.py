"""Regression tests for the Cloudflare Workers AI chat-completions adapter."""
import time

import bot


class FakeResponse:
    def __init__(self, payload):
        self.status_code = 200
        self.headers = {}
        self.text = ""
        self.payload = payload

    def json(self):
        return self.payload


def _prepare_cloudflare(monkeypatch):
    monkeypatch.setattr(bot, "CF_KEY", "test-token")
    monkeypatch.setattr(bot, "CF_ACCOUNT", "test-account")
    monkeypatch.setattr(bot, "CF_MODEL", "@cf/meta/llama-3.1-8b-instruct")
    monkeypatch.setattr(bot, "CF_MAX_TOKENS", 2048)
    monkeypatch.setattr(bot.time, "sleep", lambda _seconds: None)
    bot._cf.update({"off_until": 0.0, "last": 0.0})


def test_cloudflare_uses_openai_compatible_chat_completions(monkeypatch):
    _prepare_cloudflare(monkeypatch)
    captured = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return FakeResponse(
            {"choices": [{"message": {"content": "valid output"}}]}
        )

    monkeypatch.setattr(bot.requests, "post", fake_post)

    assert bot._cf_call("test prompt") == "valid output"
    assert captured["url"].endswith("/ai/v1/chat/completions")
    assert captured["kwargs"]["json"]["model"] == bot.CF_MODEL
    assert captured["kwargs"]["json"]["max_tokens"] == 2048


def test_cloudflare_empty_chat_completion_is_rejected_and_cooled_down(monkeypatch, caplog):
    _prepare_cloudflare(monkeypatch)
    monkeypatch.setattr(
        bot.requests,
        "post",
        lambda *_args, **_kwargs: FakeResponse(
            {"choices": [{"message": {"content": "  "}}]}
        ),
    )

    assert bot._cf_call("test prompt") is None
    assert "nội dung rỗng" in caplog.text
    assert bot._cf["off_until"] >= time.time() + 290

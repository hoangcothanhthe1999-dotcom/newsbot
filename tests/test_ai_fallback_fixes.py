"""Test offline cho sửa lỗi audit 24/11/2026: Groq/Cloudflare dự phòng (không gọi mạng thật)."""
import email.utils
import importlib
import os
import sys
from datetime import UTC, datetime, timedelta

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AI_SET_CALLS = []   # các lần ai_set(ok, msg) trong test


class FakeResp:
    def __init__(self, status, data=None, text="", headers=None):
        self.status_code = status
        self._data = data
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(mod, "GROQ_KEY", "fake-groq")
    monkeypatch.setattr(mod, "CF_KEY", "fake-cf")
    monkeypatch.setattr(mod, "CF_ACCOUNT", "acc-SECRET-ID")
    mod._groq.update(off_until=0.0, last=0.0)
    mod._cf.update(off_until=0.0, last=0.0)
    AI_SET_CALLS.clear()
    monkeypatch.setattr(mod, "ai_set", lambda ok, msg: AI_SET_CALLS.append((ok, msg)))
    yield mod
    sys.path.remove(ROOT)


def test_deprecated_cloudflare_model_uses_supported_default(bot):
    assert bot.normalize_cf_model("@cf/meta/infire-llama-3.1-8b-instruct") == "@cf/openai/gpt-oss-20b"
    assert bot.normalize_cf_model(None) == "@cf/openai/gpt-oss-20b"


def test_custom_cloudflare_model_is_preserved(bot):
    assert bot.normalize_cf_model("@cf/custom/model") == "@cf/custom/model"


def test_ai_fallback_batches_shrink_when_gemini_is_unavailable(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "fake-gemini")
    monkeypatch.setattr(bot, "GROQ_KEY", "fake-groq")
    bot._gem_cool[0] = bot.time.time() + 3600
    assert bot.ai_fallback_batch_size(20) == 8
    assert bot.ai_fallback_batch_size(30) == 8

    bot._gem_cool[0] = 0.0
    bot.AI["disabled_until"] = bot.time.time() + 3600
    assert bot.ai_fallback_batch_size(20) == 8

    bot.AI["disabled_until"] = 0.0
    assert bot.ai_fallback_batch_size(20) == 20

    monkeypatch.setattr(bot, "GEMINI_KEY", "")
    assert bot.ai_fallback_batch_size(20) == 8


def test_cf_sends_max_tokens(bot, monkeypatch):
    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        sent["body"] = json
        return FakeResp(200, {"choices": [{"message": {"content": '{"ok": 1}'}}]})
    monkeypatch.setattr(bot.requests, "post", fake_post)
    assert bot._cf_call("p") == '{"ok": 1}'
    assert sent["body"]["max_tokens"] >= 1024
    assert AI_SET_CALLS and AI_SET_CALLS[-1][0] is True


def test_cf_network_error_does_not_log_account(bot, monkeypatch, caplog):
    def boom(*a, **k):
        raise bot.requests.ConnectionError("Max retries for url /client/v4/accounts/acc-SECRET-ID/ai/run")
    monkeypatch.setattr(bot.requests, "post", boom)
    with caplog.at_level("WARNING"):
        assert bot._cf_call("p") is None
    assert "acc-SECRET-ID" not in caplog.text


def test_cf_empty_response_not_reported_ok(bot, monkeypatch):
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(200, {"result": {"response": ""}}))
    assert bot._cf_call("p") is None
    assert not AI_SET_CALLS


def test_groq_bad_json_not_reported_ok(bot, monkeypatch):
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(200, {"choices": []}))
    assert bot._groq_call("p") is None
    assert not AI_SET_CALLS


def test_groq_null_content_not_reported_ok(bot, monkeypatch):
    monkeypatch.setattr(bot.requests, "post",
                        lambda *a, **k: FakeResp(200, {"choices": [{"message": {"content": None}}]}))
    assert bot._groq_call("p") is None
    assert not AI_SET_CALLS


def test_groq_ok(bot, monkeypatch):
    monkeypatch.setattr(bot.requests, "post",
                        lambda *a, **k: FakeResp(200, {"choices": [{"message": {"content": "[1]"}}]}))
    assert bot._groq_call("p") == "[1]"
    assert AI_SET_CALLS[-1][0] is True


@pytest.mark.parametrize("code,min_off", [(500, 60), (503, 60)])
def test_groq_pauses_on_5xx(bot, monkeypatch, code, min_off):
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(code, text="err"))
    t0 = bot.time.time()
    assert bot._groq_call("p") is None
    assert bot._groq["off_until"] >= t0 + min_off


@pytest.mark.parametrize("code", [400, 413])
def test_groq_400_and_413_no_pause(bot, monkeypatch, code):
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(code, text="bad"))
    assert bot._groq_call("p") is None
    assert bot._groq["off_until"] == 0.0


def test_groq_sends_newsbot_user_agent(bot, monkeypatch):
    sent = {}
    def fake_post(url, headers=None, json=None, timeout=None):
        sent["headers"] = headers
        return FakeResp(200, {"choices": [{"message": {"content": "[1]"}}]})
    monkeypatch.setattr(bot.requests, "post", fake_post)
    assert bot._groq_call("p") == "[1]"
    assert sent["headers"]["User-Agent"] == bot.UA


@pytest.mark.parametrize("headers,expected", [
    ({"retry-after": "90"}, 90.0),
    ({"x-ratelimit-reset-requests": "1h2m3.5s"}, 3723.5),
    ({"x-ratelimit-reset-tokens": "7m"}, 420.0),
    ({"retry-after": "30", "x-ratelimit-reset-tokens": "1h"}, 3600.0),
    ({}, 60.0),
])
def test_rate_limit_cooldown_respects_provider_reset_headers(bot, headers, expected):
    assert bot._rate_limit_cooldown(headers) == expected


def test_groq_429_uses_daily_quota_reset_header(bot, monkeypatch):
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(
        429, text="rate limit", headers={"x-ratelimit-reset-requests": "12h"}))
    now = bot.time.time()
    assert bot._groq_call("p") is None
    assert bot._groq["off_until"] >= now + 12 * 3600


def test_openrouter_429_uses_retry_after_without_five_minute_cap(bot, monkeypatch):
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "fake-openrouter")
    monkeypatch.setitem(bot._orr, "off_until", 0.0)
    monkeypatch.setitem(bot._orr, "last", 0.0)
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(
        429, text="rate limit", headers={"retry-after": "7200"}))
    now = bot.time.time()
    assert bot._openrouter_call("p") is None
    assert bot._orr["off_until"] >= now + 7200

def test_daily_quota_body_uses_long_cooldown(bot):
    assert bot._rate_limit_cooldown({}, default=60.0, body="Daily quota exceeded") == 86400.0


def test_groq_429_daily_quota_body_without_headers(bot, monkeypatch):
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(429, text="Daily quota exceeded"))
    now = bot.time.time()
    assert bot._groq_call("p") is None
    assert bot._groq["off_until"] >= now + 86400


def test_cloudflare_429_daily_quota_body_without_headers(bot, monkeypatch):
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(429, text="Daily quota exceeded"))
    now = bot.time.time()
    assert bot._cf_call("p") is None
    assert bot._cf["off_until"] >= now + 86400


def test_openrouter_blocks_non_free_environment_override(bot, monkeypatch):
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "fake-openrouter")
    monkeypatch.setattr(bot, "OPENROUTER_MODEL", "provider/paid-model")
    called = []
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: called.append(True))
    assert bot._openrouter_call("p") is None
    assert called == []


def test_gemini_429_respects_retry_after_header_without_daily_quota(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "fake-gemini")
    monkeypatch.setattr(bot, "model_candidates", lambda: ["gemini-test-a"])
    monkeypatch.setitem(bot._models, "discovered", True)
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(
        429, text="temporary rate limit", headers={"Retry-After": "7200"}))
    bot._gem_cool[0] = 0.0
    now = bot.time.time()
    assert bot._gemini_call("p") is None
    assert bot._gem_cool[0] >= now + 7200


def test_gemini_rate_limit_stops_model_rotation(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "fake-gemini")
    monkeypatch.setattr(bot, "model_candidates", lambda: ["gemini-test-a", "gemini-test-b"])
    monkeypatch.setitem(bot._models, "discovered", True)
    calls = []
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: (
        calls.append(a[0]) or FakeResp(429, text="temporary rate limit",
                                      headers={"Retry-After": "120"})
    ))
    bot._gem_cool[0] = 0.0
    assert bot._gemini_call("p") is None
    assert len(calls) == 1


def test_gemini_daily_quota_stops_model_rotation(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "fake-gemini")
    monkeypatch.setattr(bot, "model_candidates", lambda: ["gemini-test-a", "gemini-test-b"])
    monkeypatch.setitem(bot._models, "discovered", True)
    calls = []
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: (calls.append(a[0]) or FakeResp(429, text="Daily quota exceeded")))
    bot._gem_cool[0] = 0.0
    now = bot.time.time()
    assert bot._gemini_call("p") is None
    assert len(calls) == 1
    assert bot._gem_cool[0] >= now + 86400

def test_runtime_fallback_chain_reaches_cloudflare_and_total_failure(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "fake-gemini")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "fake-openrouter")
    monkeypatch.setattr(bot, "CF_KEY", "fake-cf")
    monkeypatch.setattr(bot, "ai_track", lambda name, fn, prompt: fn(prompt))
    calls = []
    def fail(name):
        def call(prompt):
            calls.append(name)
        return call
    monkeypatch.setattr(bot, "_gemini_call", fail("gemini"))
    monkeypatch.setattr(bot, "_groq_call", fail("groq"))
    monkeypatch.setattr(bot, "_openrouter_call", fail("openrouter"))
    monkeypatch.setattr(bot, "_cf_call", lambda prompt: (calls.append("cloudflare") or "cf-result"))
    bot._gem_cool[0] = 0.0
    bot._groq.update(off_until=0.0, last=0.0)
    bot._orr.update(off_until=0.0, last=0.0)
    bot._cf.update(off_until=0.0, last=0.0)
    assert bot.gemini("p") == "cf-result"
    assert calls == ["gemini", "groq", "openrouter", "cloudflare"]
    monkeypatch.setattr(bot, "_cf_call", fail("cloudflare"))
    bot._gem_cool[0] = 0.0
    assert bot.gemini("p") is None
    assert calls[-4:] == ["gemini", "groq", "openrouter", "cloudflare"]

def test_gemini_wrapper_preserves_daily_quota_when_groq_succeeds(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "fake-gemini")
    monkeypatch.setattr(bot, "ai_track", lambda name, fn, prompt: fn(prompt))
    monkeypatch.setattr(bot, "_gemini_call", lambda prompt: (bot._gem_cool.__setitem__(0, bot.time.time() + 86400) or None))
    monkeypatch.setattr(bot, "_groq_call", lambda prompt: "groq-result")
    bot._gem_cool[0] = 0.0
    assert bot.gemini("p") == "groq-result"
    assert bot._gem_cool[0] > bot.time.time() + 80000


def test_daily_quota_error_variants_are_recognized(bot):
    assert bot._is_daily_quota_error("quota exhausted")
    assert bot._is_daily_quota_error("daily cap reached")
    assert bot._is_daily_quota_error({"error": {"message": "Daily cap exceeded"}})
    assert bot._is_daily_quota_error({"message": "Daily quota exceeded"})
    assert bot._is_daily_quota_error({"error": {"details": "Daily limit reached"}})
    assert bot._is_daily_quota_error('{"message": "Daily quota exceeded"}')


def test_daily_quota_beats_short_retry_after(bot):
    assert bot._rate_limit_cooldown(
        {"Retry-After": "60"}, default=60.0, body="Daily quota exceeded") == 86400.0


@pytest.mark.parametrize("headers", [
    {"x-ratelimit-reset-requests": "12h"},
    {"x-ratelimit-reset-tokens": "7m"},
    {"retry-after": "30", "x-ratelimit-reset-requests": "1h2m3.5s",
     "x-ratelimit-reset-tokens": "5s", "x-ratelimit-remaining-requests": "0"},
])
def test_daily_quota_beats_provider_reset_headers(bot, headers):
    assert bot._rate_limit_cooldown(
        headers, default=60.0, body='{"error": {"message": "Daily quota exceeded"}}') == 86400.0


def test_daily_quota_beats_http_date_retry_after(bot):
    retry_at = datetime.now(UTC) + timedelta(seconds=45)
    http_date = email.utils.format_datetime(retry_at, usegmt=True)
    assert bot._rate_limit_cooldown(
        {"Retry-After": http_date}, body="Daily limit reached") == 86400.0


def test_ordinary_429_still_uses_header_cooldown(bot):
    body = "Rate limit exceeded, please slow down"
    assert not bot._is_daily_quota_error(body)
    assert bot._rate_limit_cooldown({"Retry-After": "60"}, default=300.0, body=body) == 60.0
    assert bot._rate_limit_cooldown(
        {"retry-after": "30", "x-ratelimit-reset-tokens": "1h"}, body=body) == 3600.0
    assert bot._rate_limit_cooldown({"Retry-After": "172800"}, body=body) == 86400.0
    assert bot._rate_limit_cooldown({}, default=300.0, body=body) == 300.0


def test_gemini_429_daily_quota_with_short_retry_after_cools_down_full_day(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "fake-gemini")
    monkeypatch.setattr(bot, "model_candidates", lambda: ["gemini-test-a"])
    monkeypatch.setitem(bot._models, "discovered", True)
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: FakeResp(
        429, text="Daily quota exceeded", headers={"Retry-After": "60"}))
    bot._gem_cool[0] = 0.0
    now = bot.time.time()
    assert bot._gemini_call("p") is None
    assert bot._gem_cool[0] >= now + 86400 - 5


def test_retry_after_is_clamped_and_http_date_is_supported(bot):
    assert bot._rate_limit_cooldown({"Retry-After": "172800"}) == 86400.0
    retry_at = datetime.now(UTC) + timedelta(hours=2)
    http_date = email.utils.format_datetime(retry_at, usegmt=True)
    cooldown = bot._rate_limit_cooldown({"Retry-After": http_date})
    assert 7190 <= cooldown <= 7200


@pytest.mark.parametrize("status", [402, 403])
def test_openrouter_unavailable_free_model_cools_down_and_fallback_can_continue(bot, monkeypatch, status):
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "fake-openrouter")
    monkeypatch.setattr(bot, "OPENROUTER_MODEL", "provider/free-model:free")
    calls = []
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: (calls.append(True) or FakeResp(status, text="model no longer available")))
    now = bot.time.time()
    assert bot._openrouter_call("p") is None
    assert bot._orr["off_until"] >= now + 3599
    assert bot._openrouter_call("p") is None
    assert calls == [True]


@pytest.mark.parametrize("status", [404, 410])
def test_cloudflare_dead_model_is_persistently_disabled_until_model_changes(bot, monkeypatch, status):
    calls = []
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: (
        calls.append(True) or FakeResp(status, text="model is deprecated")
    ))
    now = bot.time.time()
    assert bot._cf_call("p") is None
    assert bot._cf["off_until"] >= now + 86400 - 2
    assert bot.STATE["meta"]["cf_disabled_model"] == bot.CF_MODEL
    assert bot.STATE["meta"]["cf_disabled_status"] == status
    # Giả lập một process/phiên Actions mới: bộ đếm RAM trở về 0,
    # nhưng marker state vẫn ngăn gọi lại model lỗi.
    bot._cf["off_until"] = 0.0
    assert bot._cf_call("p") is None
    assert calls == [True]


def test_cloudflare_model_change_allows_new_model_attempt(bot, monkeypatch):
    bot.STATE.setdefault("meta", {})["cf_disabled_model"] = "old/deprecated-model"
    calls = []
    monkeypatch.setattr(bot, "CF_MODEL", "new/verified-model")
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: (
        calls.append(True) or FakeResp(200, {"choices": [{"message": {"content": "ok"}}]})
    ))
    assert bot._cf_call("p") == "ok"
    assert calls == [True]

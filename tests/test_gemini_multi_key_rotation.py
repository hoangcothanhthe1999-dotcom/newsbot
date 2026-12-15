"""Kiểm thử xoay vòng nhiều GEMINI_API_KEY miễn phí khi key trước gặp 429 hoặc lỗi key."""
from types import SimpleNamespace

import bot


def test_gemini_rotates_to_second_key_on_429(monkeypatch):
    used_keys = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "key1,key2")
    monkeypatch.setattr(bot, "GEMINI_KEYS_EXTRA", "")
    monkeypatch.setattr(bot, "_gem_cool", [0.0])
    monkeypatch.setattr(bot, "_gem_key_cool", {})
    monkeypatch.setitem(bot.AI, "disabled_until", 0.0)
    monkeypatch.setattr(bot, "_models", {"list": ["gemini-2.5-flash-lite"], "dead": set(), "discovered": True, "good": "gemini-2.5-flash-lite"})
    monkeypatch.setattr(bot.time, "sleep", lambda *_: None)

    def fake_post(url, headers=None, json=None, timeout=None):
        key = (headers or {})["x-goog-api-key"]
        used_keys.append(key)
        if key == "key1":
            return SimpleNamespace(status_code=429, headers={}, text="Quota exceeded per day")
        return SimpleNamespace(
            status_code=200,
            headers={},
            text="{}",
            json=lambda: {"candidates": [{"content": {"parts": [{"text": '[{"i":1,"ok":true}]'}]}}]},
        )

    monkeypatch.setattr(bot.requests, "post", fake_post)
    out = bot._gemini_call("test prompt")
    assert out == '[{"i":1,"ok":true}]'
    assert used_keys == ["key1", "key2"]
    assert bot._gem_cool[0] == 0.0  # key2 còn dùng được nên chưa khóa cả Gemini


def test_gemini_sets_global_cooldown_only_when_all_keys_exhausted(monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "key1, key2")
    monkeypatch.setattr(bot, "GEMINI_KEYS_EXTRA", "")
    monkeypatch.setattr(bot, "_gem_cool", [0.0])
    monkeypatch.setattr(bot, "_gem_key_cool", {})
    monkeypatch.setitem(bot.AI, "disabled_until", 0.0)
    monkeypatch.setattr(bot, "_models", {"list": ["gemini-2.5-flash-lite"], "dead": set(), "discovered": True, "good": "gemini-2.5-flash-lite"})
    monkeypatch.setattr(bot.time, "sleep", lambda *_: None)

    def fake_post(url, headers=None, json=None, timeout=None):
        return SimpleNamespace(status_code=429, headers={}, text="Quota exceeded per day")

    monkeypatch.setattr(bot.requests, "post", fake_post)
    assert bot._gemini_call("test prompt") is None
    assert bot._gem_cool[0] > bot.time.time()
    assert len(bot._gem_key_cool) == 2


def test_gemini_rotates_on_invalid_first_key_without_disabling_valid_second_key(monkeypatch):
    used_keys = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "bad-key\nvalid-key")
    monkeypatch.setattr(bot, "GEMINI_KEYS_EXTRA", "")
    monkeypatch.setattr(bot, "_gem_cool", [0.0])
    monkeypatch.setattr(bot, "_gem_key_cool", {})
    monkeypatch.setitem(bot.AI, "disabled_until", 0.0)
    monkeypatch.setattr(bot, "_models", {"list": ["gemini-2.5-flash-lite"], "dead": set(), "discovered": True, "good": "gemini-2.5-flash-lite"})
    monkeypatch.setattr(bot.time, "sleep", lambda *_: None)

    def fake_post(url, headers=None, json=None, timeout=None):
        key = (headers or {})["x-goog-api-key"]
        used_keys.append(key)
        if key == "bad-key":
            return SimpleNamespace(status_code=400, headers={}, text="API_KEY_INVALID")
        return SimpleNamespace(
            status_code=200,
            headers={},
            text="{}",
            json=lambda: {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
        )

    monkeypatch.setattr(bot.requests, "post", fake_post)
    assert bot._gemini_call("test prompt") == "ok"
    assert used_keys == ["bad-key", "valid-key"]
    assert bot.AI["disabled_until"] == 0.0

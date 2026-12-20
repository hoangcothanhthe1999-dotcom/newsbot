"""Regression tests for Groq fallback prompt compaction (FAIL -> FIX -> PASS)."""

import bot


class _FakeResp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = {}
        self.text = ""

    def json(self):
        return self._payload


def test_groq_compacts_oversized_summarize_prompt_preserving_headers_and_footer(monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fake-groq")
    bot._groq.update(off_until=0.0, last=0.0)
    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        assert json is not None
        sent["content"] = json["messages"][0]["content"]
        return _FakeResp(200, {"choices": [{"message": {"content": "[]"}}]})

    monkeypatch.setattr(bot.requests, "post", fake_post)

    articles = [
        f"### BÀI {i}\nNguồn: Test {i}\nTiêu đề: Tiêu đề bài {i}\nNội dung nguồn: " + ("X" * 5500)
        for i in range(1, 5)
    ]
    prompt = "TOP_INSTRUCTIONS_KEEP\n\n" + "\n\n".join(articles) + '\n\nFOOTER_JSON_SCHEMA: [{"i":1}]'
    assert len(prompt) > 22000

    assert bot._groq_call(prompt) == "[]"
    content = sent["content"]
    assert len(content) <= bot.GROQ_MAX_PROMPT_CHARS + 120
    assert "TOP_INSTRUCTIONS_KEEP" in content
    assert 'FOOTER_JSON_SCHEMA: [{"i":1}]' in content
    for i in range(1, 5):
        assert f"### BÀI {i}" in content


def test_groq_compacts_oversized_generic_prompt_preserving_head_and_tail(monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fake-groq")
    bot._groq.update(off_until=0.0, last=0.0)
    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        assert json is not None
        sent["content"] = json["messages"][0]["content"]
        return _FakeResp(200, {"choices": [{"message": {"content": "[]"}}]})

    monkeypatch.setattr(bot.requests, "post", fake_post)

    prompt = "HEAD_RULES_KEEP\n" + ("M" * 20000) + "\nTAIL_SCHEMA_KEEP"
    assert bot._groq_call(prompt) == "[]"
    content = sent["content"]
    assert len(content) <= bot.GROQ_MAX_PROMPT_CHARS + 120
    assert "HEAD_RULES_KEEP" in content
    assert "TAIL_SCHEMA_KEEP" in content


def test_groq_keeps_short_prompt_unchanged(monkeypatch):
    monkeypatch.setattr(bot, "GROQ_KEY", "fake-groq")
    bot._groq.update(off_until=0.0, last=0.0)
    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        assert json is not None
        sent["content"] = json["messages"][0]["content"]
        return _FakeResp(200, {"choices": [{"message": {"content": "[1]"}}]})

    monkeypatch.setattr(bot.requests, "post", fake_post)

    assert bot._groq_call("Short test prompt") == "[1]"
    assert sent["content"].startswith("Short test prompt\n\n")

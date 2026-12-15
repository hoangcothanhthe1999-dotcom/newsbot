"""Kiểm thử tiết kiệm quota Gemini: ưu tiên fallback cho translate_titles và tắt EVENT_TIME thừa."""
import json
from pathlib import Path

import bot


def test_translate_titles_prefers_fallback_before_gemini(monkeypatch):
    order = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "gem-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "groq-key")
    monkeypatch.setattr(bot, "CEREBRAS_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "")
    monkeypatch.setattr(bot, "_gem_cool", [0.0])
    monkeypatch.setitem(bot.AI, "disabled_until", 0.0)
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "_ai_last", [0.0])
    monkeypatch.setattr(bot, "AI_GAP", 0.0)

    def fake_gemini_call(prompt):
        order.append("gemini")
        return json.dumps([{"i": 1, "title_vi": "Tiêu đề từ Gemini"}])

    def fake_groq_call(prompt):
        order.append("groq")
        return json.dumps([{"i": 1, "title_vi": "Tiêu đề từ Groq"}])

    monkeypatch.setattr(bot, "_gemini_call", fake_gemini_call)
    monkeypatch.setattr(bot, "_groq_call", fake_groq_call)

    item = {"id": "q1", "title": "Cambodia exports rise", "source": "AKP"}
    translated = bot.translate_titles([item])
    assert translated == {"q1"}
    assert item["title_vi"] == "Tiêu đề từ Groq"
    assert order == ["groq"]


def test_translate_titles_falls_back_to_gemini_when_fallbacks_fail(monkeypatch):
    order = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "gem-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "groq-key")
    monkeypatch.setattr(bot, "CEREBRAS_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "")
    monkeypatch.setattr(bot, "_gem_cool", [0.0])
    monkeypatch.setitem(bot.AI, "disabled_until", 0.0)
    monkeypatch.setattr(bot, "_summary_cache", {})

    def fake_gemini_call(prompt):
        order.append("gemini")
        return json.dumps([{"i": 1, "title_vi": "Tiêu đề dự phòng từ Gemini"}])

    def fake_groq_call(prompt):
        order.append("groq")

    monkeypatch.setattr(bot, "_gemini_call", fake_gemini_call)
    monkeypatch.setattr(bot, "_groq_call", fake_groq_call)

    item = {"id": "q2", "title": "Cambodia GDP grows", "source": "AKP"}
    translated = bot.translate_titles([item])
    assert translated == {"q2"}
    assert item["title_vi"] == "Tiêu đề dự phòng từ Gemini"
    assert order == ["groq", "gemini"]


def test_default_gemini_call_still_prefers_gemini_first(monkeypatch):
    order = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "gem-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "groq-key")
    monkeypatch.setattr(bot, "_gem_cool", [0.0])
    monkeypatch.setitem(bot.AI, "disabled_until", 0.0)
    monkeypatch.setattr(bot, "_ai_last", [0.0])
    monkeypatch.setattr(bot, "AI_GAP", 0.0)
    monkeypatch.setattr(bot, "_gemini_call", lambda p: order.append("gemini") or "ok")
    monkeypatch.setattr(bot, "_groq_call", lambda p: order.append("groq") or "ok")
    assert bot.gemini("hello") == "ok"
    assert order == ["gemini"]


def test_newsbot_workflow_disables_unused_event_time():
    wf = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "newsbot.yml"
    content = wf.read_text(encoding="utf-8")
    assert 'EVENT_TIME: "0"' in content

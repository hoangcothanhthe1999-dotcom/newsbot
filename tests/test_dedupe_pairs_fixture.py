"""Bộ cặp ai_dedupe hợp lệ và lời nhắc có luật tin báo trước/trực tiếp (không gọi AI)."""
import json

import bot
from scripts import eval_dedupe


def test_pairs_fixture_valid():
    rows = eval_dedupe.load()
    assert len(rows) >= 6 and len({r["id"] for r in rows}) == len(rows)
    assert any(r["dup"] for r in rows) and any(not r["dup"] for r in rows)
    for r in rows:
        assert r["sent"] and r["new"] and isinstance(r["dup"], bool)
        json.dumps(r, ensure_ascii=False)


def test_prompt_mentions_preannounce_rule(monkeypatch):
    seen = []
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "gemini", lambda p: seen.append(p) or "[]")
    bot.ai_dedupe([({"id": "x", "title": "t", "source": "s"}, ["t"])], ["u"])
    assert seen and "BÁO TRƯỚC" in seen[0] and "KHÔNG trùng" in seen[0]

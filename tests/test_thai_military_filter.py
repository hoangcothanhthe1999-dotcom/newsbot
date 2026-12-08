"""Offline regression: Thai military exercises must be retained under the approved rule."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def test_prompt_keeps_real_thai_military_exercises_even_far_from_cambodia(bot, monkeypatch):
    seen = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "x")
    monkeypatch.setattr(bot, "gemini", lambda p, *a, **k: seen.append(p) or "[]")
    monkeypatch.setattr(bot, "ai_json", lambda raw: [])
    bot._relevance_cache.clear()
    it = {"id": "t1", "title": "Thailand conducts routine military exercise with US forces far from Cambodia border", "desc": ""}
    bot.ai_relevant([(it, "chủ đề quân sự Campuchia")])
    assert seen, "ai_relevant không gọi AI"
    p = seen[0]
    assert "quân đội Thái Lan mua sắm vũ khí" in p
    assert "GIỮ tập trận quân sự thực chất của quân đội Thái Lan" in p
    assert "kể cả tập trận thường kỳ, phối hợp đa quốc gia và diễn ra xa biên giới Campuchia" in p
    assert "không loại chỉ vì khoảng cách" in p
    assert "hoạt động nghi lễ, thể thao quân đội, nhân sự/hành chính" in p
    assert p.index("GIỮ tập trận quân sự thực chất") < p.index("RIÊNG với dòng có «chủ đề»")

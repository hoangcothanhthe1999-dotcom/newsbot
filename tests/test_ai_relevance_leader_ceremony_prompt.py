"""AI relevance prompt must not treat senior-leader ceremony attendance as relevance."""
import bot


def test_ai_prompt_requires_substantive_content_for_senior_leader_events(monkeypatch):
    story = {
        "id": "leader-ceremony-prompt-regression",
        "title": "Prime Minister attends a cultural heritage ceremony",
        "desc": "The Prime Minister attended the ceremonial event.",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "link": "https://khmertimeskh.com/story",
    }
    key = (story["id"], bot.CAMBO_TAG)
    bot._relevance_cache.pop(key, None)
    captured = {}

    def fake_gemini(prompt):
        captured["prompt"] = prompt
        return '[{"i": 1, "ok": false, "c": "hi"}]'

    monkeypatch.setattr(bot, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "")
    monkeypatch.setattr(bot, "gemini", fake_gemini)

    ok, unknown = bot.ai_relevant([(story, bot.CAMBO_TAG)])

    assert key not in ok
    assert key not in unknown
    prompt = captured["prompt"]
    assert "tên/chức vụ hoặc việc trực tiếp dự sự kiện KHÔNG đủ để giữ" in prompt
    assert "tưởng niệm/viếng, dâng lễ/tôn giáo" in prompt
    assert "chúc mừng/sinh nhật" in prompt
    assert "giữ cả phát biểu/chúc mừng tại sự kiện nghi lễ" not in prompt

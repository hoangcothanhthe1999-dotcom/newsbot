"""Hồi quy sổ lỗi #23: prompt ai_relevant phân biệt phát biểu kinh tế ở hội chợ và loại tin ngoài chủ đề."""
import bot


def _capture_prompt(monkeypatch):
    story = {
        "id": "issue23-prompt-check",
        "title": "Prime Minister Hun Manet opens Cambodia international trade fair",
        "desc": "Speech at opening ceremony",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "link": "https://khmertimeskh.com/trade-fair",
    }
    key = (story["id"], bot.CAMBO_TAG)
    bot._relevance_cache.pop(key, None)
    captured = {}

    def fake_gemini(prompt):
        captured["prompt"] = prompt
        return '[{"i": 1, "ok": true, "c": "hi", "s": 4}]'

    monkeypatch.setattr(bot, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "")
    monkeypatch.setattr(bot, "CEREBRAS_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "")
    monkeypatch.setattr(bot, "gemini", fake_gemini)

    ok, unknown = bot.ai_relevant([(story, bot.CAMBO_TAG)])
    assert ok == {(story["id"], bot.CAMBO_TAG)}
    assert unknown == set()
    return captured["prompt"]


def test_ai_relevant_prompt_keeps_trade_expo_speeches_and_drops_issue23_noise(monkeypatch):
    prompt = _capture_prompt(monkeypatch)
    # Bảo vệ SÓT g005/g006: Thủ tướng / Bộ trưởng phát biểu kinh tế-thương mại tại hội chợ/triển lãm vẫn GIỮ
    assert "hội chợ" in prompt and "triển lãm" in prompt
    # Loại RÁC gk20: thông điệp chúc mừng ngày lễ quốc gia-quốc tế (សារលិខិត / អបអរសាទរ)
    assert "សារលិខិត" in prompt or "ngày quốc tế" in prompt
    # Loại RÁC gk18 & gk19: nhân đạo/y tế trong diễn tập và nội quy/đám cưới trong căn cứ quân đội
    assert "nhân đạo" in prompt and ("ពិនិត្យសុខភាព" in prompt or "khám chữa bệnh" in prompt)
    assert "អាពាហ៍ពិពាហ៍" in prompt
    # Loại RÁC g041 & gk21: án phúc thẩm/kết án nội địa và chỉ thị bảo vệ rừng cấp nội địa
    assert "phúc thẩm" in prompt or "nhà hoạt động" in prompt
    assert "chặt phá rừng" in prompt or "bảo vệ rừng" in prompt

"""AI relevance prompt must keep national election (NEC) news (Boss 09/12)."""
import bot


def test_ai_prompt_keeps_national_election_news(monkeypatch):
    story = {
        "id": "nec-election-prompt-regression",
        "title": "គ.ជ.ប ជូនដំណឹងពីការដាក់ និងទទួលពាក្យសុំចុះបញ្ជីបេក្ខជនគណបក្សនយោបាយ",
        "desc": "",
        "domain": "freshnewsasia.com",
        "source": "Fresh News",
        "link": "https://example.com/nec",
    }
    key = (story["id"], bot.CAMBO_TAG)
    bot._relevance_cache.pop(key, None)
    captured = {}

    def fake_gemini(prompt):
        captured["prompt"] = prompt
        return '[{"i": 1, "ok": true, "c": "hi", "s": 4}]'

    monkeypatch.setattr(bot, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "")
    monkeypatch.setattr(bot, "CF_KEY", "")
    monkeypatch.setattr(bot, "gemini", fake_gemini)

    ok, _unknown = bot.ai_relevant([(story, bot.CAMBO_TAG)])

    assert key in ok
    prompt = captured["prompt"]
    assert "Bầu cử quốc gia" in prompt and "គ.ជ.ប" in prompt
    assert prompt.index("Bầu cử quốc gia") < prompt.index("thông báo hành chính / nghiệp vụ nội ngành")

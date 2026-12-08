import bot
import sources


def test_khmer_thai_chinese_anchors_pass_gate():
    flt = sources.TOPICS["campuchia"]["filter"]
    for text in ["ហ៊ុន ម៉ាណែត ជួបពិភាក្សាអំពីព្រំដែន", "គម្រោងប្រឡាយហ្វូណនតេជោ", "សម្តេចតេជោ ហ៊ុន សែន ថ្លែង",
                 "泰柬边境冲突", "扶南运河进展", "โครงการฟูนัน เตโช"]:
        assert bot.any_match_ml(flt, text), text


def test_gate_still_rejects_unrelated():
    flt = sources.TOPICS["campuchia"]["filter"]
    assert not bot.any_match_ml(flt, "Japan central bank holds rates steady")


def test_ai_dedupe_prompt_keeps_new_developments(monkeypatch):
    seen = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "k")
    monkeypatch.setattr(bot, "gemini", lambda prompt: seen.append(prompt) or "[]")
    monkeypatch.setattr(bot, "ai_json", lambda x: [])
    entries = [({"id": "1", "title": "Cambodia Thailand ceasefire collapses", "source": "x"}, {"t"})]
    bot.ai_dedupe(entries, ["Cambodia Thailand agree ceasefire"])
    assert seen and "DIỄN BIẾN MỚI" in seen[0] and "chọn KHÔNG trùng" in seen[0]

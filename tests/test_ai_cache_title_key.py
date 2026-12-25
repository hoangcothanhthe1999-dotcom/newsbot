import json

import ai_pipeline
import bot


def test_translate_titles_invalidates_stale_title_vi_when_title_changes(monkeypatch):
    item_id = "5c37611cd8d9ef6c"
    old_title = "Border Situation Update on 25 December 2026"
    new_title = "Official Inauguration Ceremony of Pochentong Public Park"
    old_vi = "Cập nhật tình hình biên giới Campuchia - Thái Lan ngày 25 tháng 12 năm 2026"
    new_vi = "Lễ khánh thành chính thức Công viên công cộng Pochentong"

    monkeypatch.setattr(bot, "_summary_cache", {
        item_id: {
            "title_vi": old_vi,
            "summary": "Bản tin cập nhật tình hình biên giới cũ.",
        }
    })
    monkeypatch.setattr(bot, "_summary_cache_title", {item_id: ai_pipeline.title_hash(old_title)})
    monkeypatch.setattr(bot, "STATE", {"items": {item_id: {"title": old_title, "title_vi": old_vi}}})

    calls = []

    def fake_gemini(prompt):
        calls.append(prompt)
        return json.dumps([{"i": 1, "title_vi": new_vi}], ensure_ascii=False)

    monkeypatch.setattr(bot, "gemini", fake_gemini)
    it = {"id": item_id, "source": "TVK", "title": new_title}
    bot.translate_titles([it])

    assert len(calls) == 1
    assert it["title_vi"] == new_vi
    assert bot._summary_cache[item_id].get("summary") is None
    assert bot._summary_cache_title[item_id] == ai_pipeline.title_hash(new_title)


def test_translate_titles_reuses_cache_when_title_unchanged_or_legacy(monkeypatch):
    item_same = "aaaaaaaaaaaaaaaa"
    item_legacy = "bbbbbbbbbbbbbbbb"
    monkeypatch.setattr(bot, "_summary_cache", {
        item_same: {
            "title_vi": "Tiêu đề đã dịch ổn định",
            "summary": "Tóm tắt hợp lệ.",
        },
        item_legacy: {
            "title_vi": "Tiêu đề cũ không có hash",
            "summary": "Tóm tắt cũ hợp lệ.",
        },
    })
    monkeypatch.setattr(bot, "_summary_cache_title", {item_same: ai_pipeline.title_hash("Stable Headline")})
    monkeypatch.setattr(bot, "STATE", {"items": {}})
    called = []
    monkeypatch.setattr(bot, "gemini", lambda _p: called.append(1) or "[]")

    it1 = {"id": item_same, "source": "TVK", "title": "Stable Headline"}
    it2 = {"id": item_legacy, "source": "TVK", "title": "Legacy Headline"}
    bot.translate_titles([it1, it2])

    assert not called
    assert it1["title_vi"] == "Tiêu đề đã dịch ổn định"
    assert it2["title_vi"] == "Tiêu đề cũ không có hash"


def test_ai_relevant_invalidates_persisted_and_memory_cache_when_title_changes(monkeypatch):
    item_id = "5c37611cd8d9ef6c"
    crit = "biên giới Campuchia Thái Lan"
    old_title = "Border Situation Update on 25 December 2026"
    new_title = "Official Inauguration Ceremony of Pochentong Public Park"

    state = {"ai_cache": {"v": ai_pipeline.AI_PROMPT_VERSION, "crits": {}, "rel": {}, "sum": {}}}
    ai_pipeline.record_rel_cache(state, item_id, crit, True, now=1000, title=old_title)

    rel_cache = {}
    sum_cache = {}
    rel_title = {}
    ai_pipeline.hydrate_ai_cache_from_state(state, rel_cache, sum_cache, now=1010, rel_title=rel_title)
    assert rel_cache[(item_id, crit)] is True
    assert rel_title[(item_id, crit)] == ai_pipeline.title_hash(old_title)

    monkeypatch.setattr(bot, "STATE", state)
    monkeypatch.setattr(bot, "_relevance_cache", rel_cache)
    monkeypatch.setattr(bot, "_relevance_cache_title", rel_title)
    monkeypatch.setattr(bot, "_relevance_cache_provider", {(item_id, crit): "gemini"})
    monkeypatch.setattr(bot, "_relevance_audit", {(item_id, crit): {"score": 5}})
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_active_gemini_keys", lambda: ["k"])

    seen_prompts = []

    def fake_gemini(prompt):
        seen_prompts.append(prompt)
        return json.dumps([{"i": 1, "ok": False, "c": "hi", "s": 2, "level": "C", "domain": 4, "r": "khánh thành công viên"}])

    monkeypatch.setattr(bot, "gemini", fake_gemini)
    monkeypatch.setattr(bot, "_resolve_ai_attempt_provider", lambda: ("gemini", False, {"model": "test"}, []))

    ok, unknown = bot.ai_relevant([({"id": item_id, "title": new_title, "desc": "", "source": "TVK"}, crit)])
    assert len(seen_prompts) == 1
    assert (item_id, crit) not in ok
    assert (item_id, crit) not in unknown
    assert bot._relevance_cache[(item_id, crit)] is False
    assert bot._relevance_cache_title[(item_id, crit)] == ai_pipeline.title_hash(new_title)

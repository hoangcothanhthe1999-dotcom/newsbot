"""Soát mã 19/12, 4 lỗi mức vừa: (1) model ưu tiên của khâu lọc có trần thời gian riêng và luôn chừa thời gian cho
flash-lite; (2) chỉ chia đôi lô lọc khi AI có trả lời hoặc lời gọi chậm; (3) tiêu đề nói diễn biến mới của sự việc cũ
không bị loại theo ngày trong tiêu đề; (4) chúc mừng lãnh đạo mới/đắc cử không bị luật chúc mừng trơn chặn."""
import json
import time
from datetime import date

import pytest

import bot
import event_age
import filter_rules as fr


# 1. Trần thời gian theo bậc model
def test_preferred_tiers_get_own_budget_and_leave_time_for_lite(monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "_active_gemini_keys", lambda now=None: ["K1", "K2"])
    monkeypatch.setattr(bot, "_preferred_models", lambda: ["pro", "flash"])
    monkeypatch.setattr(bot, "GEMINI_BUDGET", 60.0)

    def fake_with_key(prompt, key, deadline, only_models=None):
        calls.append((only_models, deadline - time.time()))
        return None, "other", 0.0

    lite = []
    monkeypatch.setattr(bot, "_gemini_call_with_key", fake_with_key)
    monkeypatch.setattr(bot, "_gemini_call_keys", lambda prompt, keys, deadline: lite.append(deadline - time.time()) or "ok-lite")
    bot._tls.gemini_prefer_models = ("pro", "flash")
    try:
        assert bot._gemini_call("x") == "ok-lite"
    finally:
        bot._tls.gemini_prefer_models = None
    assert [c[0] for c in calls] == [("pro",), ("pro",), ("flash",), ("flash",)]
    assert all(left <= bot.RELEVANCE_TIER_SEC + 0.5 for _m, left in calls)
    assert lite and lite[0] >= 60.0 - 1   # gọi giả trả ngay: model thường vẫn còn gần đủ trần


def test_slow_preferred_tier_cannot_eat_lite_reserve(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(bot.time, "time", lambda: clock[0])
    monkeypatch.setattr(bot, "_active_gemini_keys", lambda now=None: ["K1"])
    monkeypatch.setattr(bot, "_preferred_models", lambda: ["pro", "flash"])
    monkeypatch.setattr(bot, "GEMINI_BUDGET", 60.0)
    deadlines = []

    def slow(prompt, key, deadline, only_models=None):
        deadlines.append(deadline)
        clock[0] = deadline          # mỗi bậc dùng hết phần thời gian được cấp (quá giờ)
        return None, "other", 0.0

    lite = []
    monkeypatch.setattr(bot, "_gemini_call_with_key", slow)
    monkeypatch.setattr(bot, "_gemini_call_keys", lambda prompt, keys, deadline: lite.append(deadline - clock[0]) or None)
    bot._tls.gemini_prefer_models = ("pro", "flash")
    try:
        bot._gemini_call("x")
    finally:
        bot._tls.gemini_prefer_models = None
    assert deadlines[0] == 1000.0 + bot.RELEVANCE_TIER_SEC
    assert lite and lite[0] >= bot.RELEVANCE_LITE_RESERVE_SEC - 0.01


# 2. Chia đôi lô
def _pairs(n):
    return [({"id": f"s{i}", "title": f"Campuchia ký thỏa thuận số {i}", "desc": "", "source": "t",
              "link": f"https://example.com/s{i}", "ts": 0}, "Campuchia") for i in range(n)]


@pytest.fixture
def _rel(monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "ai_fallback_batch_size", lambda n: n)
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})


def test_fast_ai_failure_does_not_split(monkeypatch, _rel):
    sizes = []
    monkeypatch.setattr(bot, "gemini", lambda p: sizes.append(p.count("Theo dõi: «")))
    bot.ai_relevant(_pairs(10))
    assert sizes == [10]


def test_answered_but_unscored_batch_is_split(monkeypatch, _rel):
    sizes = []

    def fake(prompt):
        n = prompt.count("Theo dõi: «")
        sizes.append(n)
        if n > 6:
            return "[]"                                    # AI trả lời nhưng không chấm bài nào
        return json.dumps([{"i": i, "ok": False, "c": "hi", "s": 1, "level": "C", "domain": 1, "r": "x"}
                           for i in range(1, n + 1)])

    monkeypatch.setattr(bot, "gemini", fake)
    bot.ai_relevant(_pairs(10))
    assert sizes == [10, 5, 5]


# 3. Ngày trong tiêu đề
REF = date(2026, 12, 19)


@pytest.mark.parametrize("title", [
    "Thái Lan bác cáo buộc về vụ đụng độ ngày 8/12",
    "Cambodia rejects Thai claims over 8 December clash",
    "កម្ពុជាច្រានចោលការចោទប្រកាន់ពីការប៉ះទង្គិចថ្ងៃទី៨ ខែធ្នូ",
    "Điều tra vụ cháy chợ ngày 10/12",
])
def test_followup_title_is_not_dropped_by_title_date(title):
    assert event_age.title_event_date(title, REF) is None


def test_plain_old_event_title_is_still_dropped():
    ev = event_age.title_event_date("Khai mạc hội chợ thương mại ngày 10/12", REF)
    assert ev == date(2026, 12, 10) and event_age.is_old(ev, REF)


# 4. Chúc mừng
@pytest.mark.parametrize("title", [
    "សម្ដេចធិបតី ហ៊ុន ម៉ាណែត ផ្ញើសារអបអរសាទរ នាយករដ្ឋមន្ត្រីថ្មីនៃព្រះរាជាណាចក្រថៃ",
    "Thủ tướng Hun Manet chúc mừng tân Thủ tướng Thái Lan",
    "洪玛奈祝贺泰国新任总理",
])
def test_congrats_to_new_leader_is_not_courtesy(title):
    assert not fr.is_pure_courtesy_title({"title": title, "desc": ""})


def test_bare_congrats_is_still_courtesy():
    assert fr.is_pure_courtesy_title({"title": "អបអរសាទរស្នាដៃសិល្បៈ", "desc": ""})

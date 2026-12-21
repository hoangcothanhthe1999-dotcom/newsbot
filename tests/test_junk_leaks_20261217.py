"""Ba lỗi lọt tin sáng 17/12/2026: bài cũ hưởng hạn 7 ngày, tin nội bộ Thái qua chữ border, trùng trong loạt tin đêm."""
import pytest

import bot
import filter_rules


def _it(title, desc, link, id_="x"):
    return {"id": id_, "title": title, "desc": desc, "link": link, "source": "t", "ts": 1.0}


def test_infrastructure_feature_is_not_priority_economic():
    it = _it("The 135 km Phnom Penh to Bavet expressway that could pull Cambodia into the next manufacturing boom",
             "Cambodia's $1.7 billion Chinese-backed expressway plugs the country into established regional export routes.",
             "https://www.msn.com/a")
    assert not filter_rules.is_priority_economic_item(it)


def test_trade_figures_stay_priority_economic():
    it = _it("Cambodia exports to the US reached $9 billion", "", "https://example.com/a")
    assert filter_rules.is_priority_economic_item(it)


@pytest.mark.parametrize("title,desc,ok", [
    ("Uniform tourism fee irks Hat Yai", "visitors enter through land border checkpoints", False),
    ("Prachachat in turmoil after govt exit", "its future in the three southern border provinces", False),
    ("Army reinforces eastern border", "Troops deployed after border clash", True),
    ("Border talks to resume", "Thailand and Cambodia agree on border talks", True),
])
def test_bangkok_post_bypass(title, desc, ok):
    it = _it(title, desc, "https://www.bangkokpost.com/a")
    assert bot._filtered_feed_bypass_ok(it) is ok


def test_morning_ai_dedupe_drops_only_confirmed(monkeypatch):
    a, b = _it("A", "", "https://a", "a"), _it("B", "", "https://b", "b")
    b["ts"] = 2.0
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "ai_dedupe", lambda e, t, history=(): (e[:1], [b]))
    cs = {"pending": {"a": {}, "b": {}}, "sent": {}}
    out = bot._ai_dedupe_morning_batch(1, cs, [(a, []), (b, [])], 5.0)
    assert out is not None and [i["id"] for i, _ in out] == ["a"]
    assert "b" not in cs["pending"] and cs["sent"]["b"] == 5.0


def test_morning_ai_dedupe_keeps_all_when_ai_unavailable(monkeypatch):
    e = [(_it("A", "", "https://a", "a"), []), (_it("B", "", "https://b", "b"), [])]
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "ai_dedupe", lambda entries, t, history=(): ([], []))
    cs = {"morning_dedupe_wait": 5.0}
    assert bot._ai_dedupe_morning_batch(1, cs, e, 5.0 + bot.MORNING_DEDUPE_RETRY_SEC) == e

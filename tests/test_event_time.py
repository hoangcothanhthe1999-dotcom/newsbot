"""Test offline cho dòng 📅 thời điểm sự kiện (event_time.py + annotate_events/fmt_item trong bot.py)."""
import importlib
import json
import os
import sys
from datetime import date, datetime

import pytest

import event_time as et

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUB = date(2026, 12, 4)       # Thứ Sáu
TODAY = date(2026, 12, 4)
HAY = "Cambodian PM visits Vietnam. The visit took place on Monday and ended Tuesday, officials said."


def ok(d, hay=HAY, pub=PUB):
    return et.parse_entry(d, pub, hay)


def test_valid_past_single_day_with_lag():
    ev, why = ok({"d": "2026-11-30", "p": "day", "c": "hi", "q": "took place on Monday"})
    assert why == "ok" and ev["start"] == date(2026, 11, 30)
    line = et.format_line(ev, PUB, TODAY)
    assert line == "📅 Diễn ra: Thứ Hai 30/11 (đã qua, báo đăng trễ ~4 ngày)"


def test_weekday_mismatch_rejected():
    ev, why = ok({"d": "2026-12-01", "p": "day", "c": "hi", "q": "took place on Monday"})   # 01/12 là Thứ Ba
    assert ev is None and why == "weekday_mismatch"


def test_evidence_must_appear_in_text():
    ev, why = ok({"d": "2026-11-30", "c": "hi", "q": "on Monday morning in Hanoi"})
    assert ev is None and why == "evidence_not_in_text"


def test_missing_or_low_confidence_gives_no_event():
    assert ok({"d": None})[0] is None
    assert ok({"d": "2026-11-30", "c": "lo", "q": "on Monday"})[1] == "low_conf"
    assert ok({"d": "2026-11-30", "c": "hi", "q": ""})[1] == "no_evidence"
    assert ok("không phải dict")[0] is None
    assert ok({"d": "2026-13-45", "c": "hi", "q": "on Monday"})[1] == "bad_date"


def test_window_rejects_absurd_dates():
    assert ok({"d": "2025-01-01", "c": "hi", "q": "on Monday"})[1] == "out_of_window"
    assert ok({"d": "2027-12-01", "c": "hi", "q": "on Monday"})[1] == "out_of_window"


def test_upcoming_and_range_and_today():
    hay = "Hun Manet will visit Hanoi from 11 to 13 December and a talk today."
    ev, _ = et.parse_entry({"d": "2026-12-11", "d2": "2026-12-13", "p": "day", "c": "hi", "q": "from 11 to 13 December"}, PUB, hay)
    assert et.format_line(ev, PUB, TODAY) == "📅 Dự kiến: 11/12–13/12 (sắp tới, còn 7 ngày)"
    ev, _ = et.parse_entry({"d": "2026-12-04", "c": "hi", "q": "a talk today"}, PUB, hay)
    assert et.format_line(ev, PUB, TODAY) == "📅 Diễn ra: hôm nay (Thứ Sáu 04/12)"
    ev, _ = et.parse_entry({"d": "2026-12-03", "d2": "2026-12-06", "c": "hi", "q": "from 11 to 13 December"}, PUB, hay)
    assert et.format_line(ev, PUB, TODAY).startswith("📅 Đang diễn ra: 03/12–06/12")


def test_month_precision_and_other_year():
    ev, why = et.parse_entry({"d": "2026-11", "p": "month", "c": "hi", "q": "in November"}, PUB, "Trade rose in November")
    assert why == "ok" and et.format_line(ev, PUB, TODAY) == "📅 Diễn ra: tháng 11/2026 (đã qua)"
    ev, _ = et.parse_entry({"d": "2027-01-05", "c": "hi", "q": "on January 5"}, PUB, "Signing on January 5")
    assert et.format_line(ev, PUB, TODAY).endswith("05/01/2027 (sắp tới, còn 32 ngày)")


def test_vietnamese_weekday_cross_check_and_khmer_quote():
    hay = "Thủ tướng thăm Hà Nội hôm thứ Hai vừa qua. ព្រឹកនេះ"
    assert et.parse_entry({"d": "2026-11-30", "c": "hi", "q": "hôm thứ Hai"}, PUB, hay)[1] == "ok"
    assert et.parse_entry({"d": "2026-12-02", "c": "hi", "q": "hôm thứ Hai"}, PUB, hay)[1] == "weekday_mismatch"
    assert et.parse_entry({"d": "2026-12-04", "c": "hi", "q": "ព្រឹកនេះ"}, PUB, hay)[1] == "ok"


def test_prompt_contains_anchor_and_rules():
    p = et.build_prompt([(1, "Khmer Times", "Title", "Body text", PUB)])
    assert "2026-12-04 (Thứ Sáu)" in p and "không đoán" in p.lower() and "null" in p


# ---- tích hợp với bot.py -------------------------------------------------------------------------------------------
@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "item_info", lambda _item: {"title_vi": "Campuchia công bố kế hoạch mới"})
    monkeypatch.setattr(mod, "GEMINI_KEY", "fake")
    mod._event_cache.clear()
    yield mod
    sys.path.remove(ROOT)


def test_event_time_fetch_is_independent_of_summary_fulltext_setting(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "FETCH_FULLTEXT", 0)
    monkeypatch.setattr(
        bot, "_fetch_article_text",
        lambda item, *, require_fulltext_setting=True: calls.append(require_fulltext_setting) or "article body",
    )
    item = make_item(bot, "independent", "Headline", "Description")
    assert bot.fetch_text(item) == "article body"
    assert bot.fetch_event_text(item) == "article body"
    assert calls == [True, False]


def make_item(bot, iid, title, desc):
    ts = datetime(2026, 12, 4, 9, 0, tzinfo=bot.VN_TZ).timestamp()
    return {"id": iid, "title": title, "desc": desc, "source": "freshnews", "link": f"https://x.test/{iid}",
            "real_link": f"https://x.test/{iid}", "ts": ts, "domain": "x.test"}


def test_annotate_caches_event_but_fmt_item_never_renders_line(bot, monkeypatch):
    """annotate_events vẫn chấm được thời điểm, nhưng fmt_item không còn hiển thị dòng 📅 (tính năng đã tắt khỏi
    đường gửi: deliver/deliver_deferred không gọi annotate_events nữa)."""
    a = make_item(bot, "a", "Cambodian PM visits Vietnam", "The visit took place on Monday, officials said.")
    b = make_item(bot, "b", "Cambodia exports rise", "Exports rose 12 percent this year.")
    monkeypatch.setattr(bot, "fetch_event_text", lambda it: it["desc"])
    monkeypatch.setattr(bot, "gemini", lambda prompt: json.dumps(
        [{"i": 1, "d": "2026-11-30", "p": "day", "c": "hi", "q": "took place on Monday"}, {"i": 2, "d": None}]))
    monkeypatch.setattr(bot, "_item_pub_date", lambda it: date(2026, 12, 4))
    bot.annotate_events([a, b])
    monkeypatch.setattr(bot, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: datetime(2026, 12, 4, 10, 0, tzinfo=tz)),
                                                         "fromtimestamp": staticmethod(datetime.fromtimestamp)}))
    text_a, text_b = bot.fmt_item(a, [], False), bot.fmt_item(b, [], False)
    assert bot._event_cache.get("a") is not None
    assert "📅" not in text_a and "Thời gian đăng:" not in text_a
    assert text_a.endswith("https://x.test/a")
    assert bot._event_cache.get("b") is None
    assert "📅" not in text_b and "Thời gian đăng:" not in text_b


def test_ai_failure_or_off_switch_keeps_items_unchanged(bot, monkeypatch):
    a = make_item(bot, "a", "T", "d")
    monkeypatch.setattr(bot, "fetch_event_text", lambda it: "")
    monkeypatch.setattr(bot, "gemini", lambda prompt: (_ for _ in ()).throw(RuntimeError("hết lượt")))
    bot.annotate_events([a])
    assert bot._event_cache.get("a") is None and "📅" not in bot.fmt_item(a, [], False)
    bot._event_cache.clear()
    monkeypatch.setattr(bot, "EVENT_TIME", 0)
    bot.annotate_events([a])
    assert "a" not in bot._event_cache                         # tắt hẳn: không gọi gì


def test_unopened_article_gets_no_line_and_no_ai_call(bot, monkeypatch):
    a = make_item(bot, "a", "Thủ tướng thăm Hà Nội hôm thứ Hai", "The visit took place on Monday.")
    calls = []
    monkeypatch.setattr(bot, "fetch_event_text", lambda it: "")          # không mở được bài
    monkeypatch.setattr(bot, "gemini", lambda prompt: calls.append(prompt) or "[]")
    bot.annotate_events([a])
    assert calls == [] and bot._event_cache["a"] is None and "📅" not in bot.fmt_item(a, [], False)

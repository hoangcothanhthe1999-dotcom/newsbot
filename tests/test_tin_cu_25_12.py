"""25/12: hai tin cũ đã gửi thật. W1 = Daily News tháng 7/2025 không ngày đăng; W30 = bài phát biểu 28/11 chép lời đăng 25/12."""
import json
from datetime import date, datetime

import pytest

import bot
import event_age

NOW = datetime(2026, 12, 25, 6, 0, tzinfo=bot.VN_TZ).timestamp()
TODAY = date(2026, 12, 25)


def _dn(path, **kw):
    return {"id": "w1", "title": "พร้อมทุกสถานการณ์", "link": f"https://www.dailynews.co.th/{path}/", "source": "dailynews.co.th",
            "ts": NOW - 8 * 3600, "published_at": None, "time_basis": "discovered", **kw}


@pytest.mark.parametrize("item", [
    _dn("articles/4970594"),                                                              # W1 25/12: không ngày đăng
    _dn("news/4952495", published_at=NOW - 8 * 3600, time_basis="source"),                # W61 22/12: nguồn ghi sai ngày
    _dn("articles/1500207"),                                                              # cũ hơn mốc đầu
    _dn("", link="https://news.google.com/x", real_link="https://www.dailynews.co.th/articles/4970594/"),
])
def test_old_dailynews_article_is_not_fresh(item):
    assert bot._fresh_by_age(item, NOW)          # trước bản sửa chỉ có lớp này nên tin lọt
    assert not bot.fresh(item, NOW)


@pytest.mark.parametrize("link", [
    "https://www.dailynews.co.th/news/6456907/",          # tin ổn đã gửi 22/12
    "https://www.dailynews.co.th/news/6465882/",          # bài mới 25/12
    "https://www.dailynews.co.th/news/9999999/",          # tương lai: vượt mốc cuối thì luôn cho qua
    "https://www.dailynews.co.th/news/6400000/",          # khoảng đầu tháng 12: trong biên an toàn
    "https://www.dailynews.co.th/politics/",
    "https://www.matichon.co.th/news/4970594",            # báo khác, không áp dụng
    "https://notdailynews.co.th/news/4970594/",
])
def test_recent_or_other_sites_pass(link):
    assert bot.fresh(_dn("", link=link), NOW)


def test_new_serial_never_blocked_even_years_later():
    assert not event_age.url_serial_is_old("https://www.dailynews.co.th/news/6456908/", date(2030, 1, 1))


@pytest.mark.parametrize("body,want", [
    ("CMF: 28/11/2026 Excellencies, Distinguished Guests", date(2026, 11, 28)),
    ("25 December, 2026\nCMF : 28/11/2026 1:58 pm Excellencies", date(2026, 11, 28)),
    ("Ref: 28/11/2026 No. 12 Press release", None),
    ("28/11/2026 Excellencies", None),
    ("Excellencies " * 60 + "CMF: 28/11/2026", None),
    ("CMF: 45/13/2026 x", None),
    ("", None),
])
def test_body_label_date(body, want):
    assert event_age.body_label_date(body) == want


def _summarize(monkeypatch, body, row):
    it = {"id": "w30", "title": "Address by Samdech Hun Manet at the 12th CLMV Summit [Transcripted from Video Broadcast]",
          "link": "https://pressocm.gov.kh/en/archives/129657", "source": "Press OCM", "domain": "pressocm.gov.kh",
          "ts": NOW, "published_at": NOW, "time_basis": "source", "desc": ""}
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "_summary_cache_title", {})
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "fetch_text", lambda _it: body)
    monkeypatch.setattr(bot, "gemini", lambda _p: json.dumps([{"i": 1, "hot": 4, "title_vi": "Phát biểu", **row}], ensure_ascii=False))
    bot.summarize([it])
    return it


SPEECH = " Excellencies, Distinguished Guests, Ladies and Gentlemen! " * 4


def test_transcript_of_month_old_speech_is_old(monkeypatch):
    it = _summarize(monkeypatch, "CMF: 28/11/2026" + SPEECH, {"summary": "Tại Hội nghị CLMV lần thứ 12, Thủ tướng nêu bốn ưu tiên."})
    assert bot._summary_cache["w30"]["event_date"] == "2026-11-28"
    assert bot._event_date_is_old(it, NOW)


def test_transcript_of_yesterday_and_unlabelled_body_still_pass(monkeypatch):
    it = _summarize(monkeypatch, "CMF: 24/12/2026" + SPEECH, {"summary": "Thủ tướng nêu bốn ưu tiên."})
    assert not bot._event_date_is_old(it, NOW)
    it = _summarize(monkeypatch, SPEECH, {"summary": "Thủ tướng nêu bốn ưu tiên."})
    assert not bot._event_date_is_old(it, NOW)

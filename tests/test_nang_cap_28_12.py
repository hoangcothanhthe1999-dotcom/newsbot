"""28/12: thị trường Bing tiếng Trung, giờ AKP gắn nhầm nhãn, thông cáo đăng lại nguyên văn, lịch nhắc sai ngày."""
from datetime import date
from urllib.parse import parse_qs, urlparse

import bot
import event_reminder
import global_discovery


def test_bing_chinese_market_has_rss():
    q = parse_qs(urlparse(global_discovery.bing_news_url("柬埔寨", "zh")).query)
    assert q["setmkt"] == ["zh-HK"]


def _stamp(url, raw, now):
    it = {"id": "a1", "link": "https://akp.gov.kh/post/detail/390720", "title": "x"}
    return bot.stamp_feed_time(it, url, raw, None, now)


def test_akp_utc_labelled_ict_is_corrected():
    raw, now = "Mon, 28 Dec 2026 03:55:53 +0700", 1798430340      # 10:59 giờ VN
    assert _stamp("https://akp.gov.kh/rss.xml", raw, now)["published_at"] == 1798404953 + 7 * 3600
    assert _stamp("https://khac.example/rss.xml", raw, now)["published_at"] == 1798404953


def test_akp_correct_label_not_pushed_to_future():
    raw, now = "Mon, 28 Dec 2026 10:55:53 +0700", 1798430340
    assert _stamp("https://akp.gov.kh/rss.xml", raw, now)["published_at"] == 1798404953 + 7 * 3600


def test_verbatim_title_other_source_shares_key():
    title = "សេចក្តីថ្លែងការណ៍របស់អ្នកនាំពាក្យក្រសួងការបរទេស និងសហប្រតិបត្តិការអន្តរជាតិ ស្តីពីខួប១ឆ្នាំ នៃសេចក្តីប្រកាសរួម"
    a, b = {"title": title, "source": "Bộ Ngoại giao"}, {"title": title, "source": "Lục quân"}
    assert bot._cross_title_key(a) and bot._cross_title_key(a) == bot._cross_title_key(b)
    assert bot._dup_title_key(a) != bot._dup_title_key(b)
    assert bot._cross_title_key({"title": "Thông cáo báo chí"}) == ""


def test_republished_only_counts_other_source_within_ttl():
    title = "Statement of the Spokesperson of the Ministry of Foreign Affairs on the anniversary of the Joint Statement"
    a = {"title": title, "source": "MFA"}
    k = bot._cross_title_key(a)
    seen = {k: 1000.0, k + ":mfa": 1000.0}
    assert bot._republished_by_other_source({"title": title, "source": "Army"}, seen, 1000.0 + 3 * 3600)
    assert not bot._republished_by_other_source(a, seen, 1000.0 + 3 * 3600)
    assert not bot._republished_by_other_source({"title": title, "source": "Army"}, seen, 1000.0 + 13 * 3600)


def test_reminder_uses_range_start_and_needs_explicit_day():
    f = event_reminder.confirmed_day
    s = "Hội nghị diễn ra từ ngày 27-29/12/2026 tại Quế Lâm."
    assert f(date(2026, 12, 29), s, date(2026, 12, 28)) is None
    assert f(date(2026, 12, 29), s, date(2026, 12, 26)) == date(2026, 12, 27)
    assert f(date(2027, 1, 1), "Phiên tòa dự kiến vào tháng 1 năm 2027", date(2026, 12, 25)) is None
    assert f(date(2027, 1, 4), "kỳ họp diễn ra vào ngày 04/01/2027", date(2026, 12, 25)) == date(2027, 1, 4)

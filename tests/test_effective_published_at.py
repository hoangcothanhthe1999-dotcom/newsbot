"""Thời điểm đăng hiệu lực (effective_published_at): quy tắc thống nhất cho mọi nguồn.

Không có giờ đăng chính xác -> lấy lúc bot phát hiện (không 00:00, không 08:00 giả, không -7h đoán múi giờ).
Có giờ đăng chính xác -> giữ nguyên, bài cũ vẫn bị lọc theo tuổi thật. Test offline, không mạng.
"""
import importlib
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, cast

import pytest

import item_time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H = 3600
VN = timezone(timedelta(hours=7))
NOW = datetime(2026, 12, 9, 15, 30, tzinfo=VN).timestamp()   # bot quét lúc 15:30 ngày 09/12/2026 (giờ VN)


def vn(day, hh, mm=0):
    return datetime(2026, 12, day, hh, mm, tzinfo=VN).timestamp()


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "d.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["last_end"] = 0
    mod._feed_cache.clear()
    mod.STATE["pg"].clear()
    clock = {"now": NOW}
    monkeypatch.setattr(mod.time, "time", lambda: clock["now"])
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    cast(Any, mod)._clock = clock
    yield mod
    sys.path.remove(ROOT)


class _Resp:
    status_code = 200

    def __init__(self, body):
        self.headers: dict = {}
        self.content = body if isinstance(body, bytes) else body.encode("utf-8")

    def raise_for_status(self):
        return None


def rss(*pubs):
    """RSS 2.0 với mỗi bài một chuỗi thời gian thô (None = không có thẻ ngày)."""
    items = []
    for n, pub in enumerate(pubs, 1):
        date_tag = f"<pubDate>{pub}</pubDate>" if pub else ""
        items.append(f"<item><title>Tin số {n}</title><link>https://news.example/a{n}</link>{date_tag}</item>")
    return ("<?xml version='1.0'?><rss version='2.0'><channel><title>Báo thử</title><link>https://news.example/</link>"
            + "".join(items) + "</channel></rss>")


def atom_date_only(day):
    return ("<?xml version='1.0'?><feed xmlns='http://www.w3.org/2005/Atom'><title>Báo thử</title>"
            f"<entry><title>Tin chỉ ngày</title><link href='https://news.example/d1'/><updated>{day}</updated></entry></feed>")


def scan(bot, monkeypatch, body, url="https://news.example/feed"):
    monkeypatch.setattr(bot, "robots_get", lambda *a, **k: _Resp(body))
    bot._feed_cache.pop(url, None)
    bot.health(url)["skip_until"] = 0
    return bot.fetch_feed(url)


# ---------- item_time: quy tắc thuần ----------

def test_t01_exact_date_time_tz_uses_published_time(bot, monkeypatch):
    items = scan(bot, monkeypatch, rss("Wed, 09 Dec 2026 14:00:00 +0700"))
    it = items[0]
    assert it["published_at"] == vn(9, 14)
    assert it["effective_published_at"] == it["ts"] == vn(9, 14)
    assert it["time_basis"] == "source"
    assert it["discovered_at"] == NOW
    assert it["published_raw"] == "Wed, 09 Dec 2026 14:00:00 +0700"   # giữ giờ gốc để kiểm toán


def test_t02_date_only_uses_discovery_time_not_midnight(bot, monkeypatch):
    it = scan(bot, monkeypatch, atom_date_only("2026-12-09"))[0]
    assert it["published_at"] is None
    assert it["effective_published_at"] == it["ts"] == NOW          # 15:30 ngày 09/12, KHÔNG phải 00:00
    assert it["effective_published_at"] != datetime(2026, 12, 9, tzinfo=timezone.utc).timestamp()
    assert it["time_basis"] == "discovered"
    assert "date_only" in it["time_flags"]
    assert it["published_raw"] == "2026-12-09"
    assert bot.fresh(it, NOW)


def test_t03_no_date_uses_discovery_time(bot, monkeypatch):
    it = scan(bot, monkeypatch, rss(None))[0]
    assert it["published_at"] is None and it["published_raw"] is None
    assert it["effective_published_at"] == it["ts"] == NOW
    assert "no_time" in it["time_flags"]
    assert bot.fresh(it, NOW)


def test_t04_old_parser_midnight_no_longer_wrongly_dropped(bot, monkeypatch):
    # Trước sửa: "00:00:00 GMT" -> ts = 00:00 UTC ngày 09/12 = 07:00 VN -> tuổi 8,5h; với MAX 6h là too_old oan.
    legacy = {"ts": datetime(2026, 12, 9, tzinfo=timezone.utc).timestamp(), "title": "t", "link": "https://x/1"}
    assert bot.fresh(legacy, NOW, 6) is False                      # hành vi cũ (tái hiện lỗi)
    it = scan(bot, monkeypatch, rss("Wed, 09 Dec 2026 00:00:00 GMT"))[0]
    assert it["published_at"] is None
    assert "midnight_placeholder" in it["time_flags"]
    assert it["effective_published_at"] == NOW
    assert bot.fresh(it, NOW, 6) is True


@pytest.mark.parametrize("raw,expected", [
    ("Wed, 09 Dec 2026 15:30:00 +0700", vn(9, 15, 30)),
    ("Wed, 09 Dec 2026 15:30:00 -0500", datetime(2026, 12, 9, 15, 30, tzinfo=timezone(timedelta(hours=-5))).timestamp()),
    ("Wed, 09 Dec 2026 08:30:00 GMT", vn(9, 15, 30)),
    ("2026-12-09T15:30:00+07:00", vn(9, 15, 30)),
    ("2026-12-09T08:30:00Z", vn(9, 15, 30)),
])
def test_t05_timezones_are_normalised_exactly(raw, expected):
    src = item_time.classify(raw)
    assert src["kind"] == "exact"
    assert src["ts"] == expected
    assert "tz_assumed_utc" not in src["flags"]


def test_t05_missing_timezone_is_flagged_not_silently_trusted():
    src = item_time.classify("Wed, 09 Dec 2026 15:30:00")
    assert src["kind"] == "exact" and "tz_assumed_utc" in src["flags"]


def test_t06_future_timestamp_is_controlled(bot, monkeypatch):
    # giờ VN ghi nhầm là GMT -> lệch +7h ở tương lai: không tin, không tự trừ 7h, ghi cờ lỗi
    it = scan(bot, monkeypatch, rss("Wed, 09 Dec 2026 22:00:00 GMT"))[0]
    assert it["published_at"] is None
    assert "future_time" in it["time_flags"]
    assert it["effective_published_at"] == NOW
    assert it["published_raw"] == "Wed, 09 Dec 2026 22:00:00 GMT"
    # tin cũ trong state mang ts tương lai (không có effective_published_at) vẫn bị loại
    assert bot.fresh({"ts": NOW + 700, "link": "https://x/1"}, NOW) is False
    # trong ngưỡng lệch đồng hồ 10 phút vẫn nhận giờ nguồn
    near = scan(bot, monkeypatch, rss("Wed, 09 Dec 2026 08:35:00 GMT"))[0]
    assert near["published_at"] == NOW + 300 and near["time_basis"] == "source"


def test_t06_unparseable_time_falls_back_and_records_error(bot, monkeypatch):
    src = item_time.classify("hôm qua lúc nào đó")
    assert src["kind"] == "invalid" and "invalid_time" in src["flags"]
    res = item_time.resolve(src, NOW)
    assert res["effective_published_at"] == NOW and res["published_at"] is None
    assert "invalid_time" in res["time_flags"] and res["published_raw"] == "hôm qua lúc nào đó"


def test_t07_old_exact_post_discovered_late_stays_old(bot, monkeypatch):
    it = scan(bot, monkeypatch, rss("Mon, 07 Dec 2026 09:00:00 +0700"))[0]   # đăng 2 ngày trước, bot mới thấy
    assert it["effective_published_at"] == vn(7, 9)
    assert it["discovered_at"] == NOW
    assert bot.fresh(it, NOW, 12) is False


def test_t07_old_date_only_post_is_not_turned_into_new(bot, monkeypatch):
    it = scan(bot, monkeypatch, atom_date_only("2026-12-04"))[0]            # chỉ có ngày 04/12, bot thấy 09/12
    assert it["time_basis"] == "date_noon" and "date_only_past_day" in it["time_flags"]
    assert it["effective_published_at"] == vn(4, 12)                       # ngày đã cũ -> 12:00 ngày đó
    assert bot.fresh(it, NOW, 12) is False


def test_t08_new_post_without_time_is_not_dropped(bot, monkeypatch):
    items = scan(bot, monkeypatch, rss("Wed, 09 Dec 2026 00:00:00 +0700", None))
    assert all(bot.fresh(i, NOW, 12) for i in items)
    assert all(i["effective_published_at"] == NOW for i in items)


def test_date_only_past_day_is_noon_and_today_is_discovery_time():
    disc = vn(9, 15, 30)
    past = item_time.resolve(item_time.classify("2026-12-08"), disc)       # hôm qua -> 12:00 ngày 08/12
    assert past["effective_published_at"] == vn(8, 12) and past["time_basis"] == "date_noon"
    today = item_time.resolve(item_time.classify("2026-12-09"), disc)      # hôm nay -> lúc phát hiện
    assert today["effective_published_at"] == disc and today["time_basis"] == "discovered"
    ahead = item_time.resolve(item_time.classify("2026-12-10"), disc)      # ngày tương lai -> lúc phát hiện
    assert ahead["effective_published_at"] == disc
    zone = item_time.resolve(item_time.classify("Tue, 08 Dec 2026 00:00:00 -0500"), disc)   # múi giờ không quan trọng
    assert zone["effective_published_at"] == vn(8, 12)


# ---------- Telegram / GDELT / proxy / trang web / GDCE ----------

def test_t09_telegram_exact_time_is_preserved(bot, monkeypatch):
    sent_at = vn(9, 10, 12)
    midnight = vn(9, 0, 0)   # 00:00:00 thật của Telegram không bị coi là giờ giả
    msgs = [
        {"id": 1, "ts": sent_at, "published_raw": "2026-12-09T03:12:00+00:00", "text": "Tin một", "photo": False,
         "channel": "KênhThử"},
        {"id": 2, "ts": midnight, "published_raw": "2026-12-08T17:00:00+00:00", "text": "Tin hai", "photo": False,
         "channel": "KênhThử"},
        {"id": 3, "ts": None, "published_raw": None, "text": "Tin ba không giờ", "photo": False, "channel": "KênhThử"},
    ]

    class Reader:
        def fetch(self, username, limit=25):
            return msgs

    monkeypatch.setattr(bot, "tg_reader", type("M", (), {"get_reader": staticmethod(lambda: Reader())}))
    items = {i["title"]: i for i in bot.fetch_channel("kenhthu")}
    assert items["Tin một"]["published_at"] == sent_at and items["Tin một"]["ts"] == sent_at
    assert items["Tin hai"]["published_at"] == midnight and items["Tin hai"]["time_basis"] == "source"
    assert items["Tin ba không giờ"]["published_at"] is None
    assert items["Tin ba không giờ"]["effective_published_at"] == NOW


def test_t09_web_reader_does_not_guess_timezone_or_use_now(monkeypatch):   # naive ISO -> ts None, không đoán múi giờ máy
    import web_reader
    block = ('<div class="tgme_widget_message_wrap"><div data-post="kenh/7"></div>'
             '<div class="tgme_widget_message_text">Nội dung</div><time datetime="2026-12-09T10:12:00">x</time></div>')
    block_tz = block.replace("10:12:00", "10:12:00+00:00").replace("kenh/7", "kenh/8")

    class R:
        status_code = 200
        text = "x" + block + "x" + block_tz

    monkeypatch.setattr(web_reader.requests, "get", lambda *a, **k: R())
    msgs = {m["id"]: m for m in web_reader.fetch("kenh")}
    assert msgs[7]["ts"] is None and msgs[7]["published_raw"] == "2026-12-09T10:12:00"
    assert msgs[8]["ts"] == datetime(2026, 12, 9, 10, 12, tzinfo=timezone.utc).timestamp()


def test_t10_gdelt_keeps_index_seen_semantics():
    import global_discovery as gd
    seen = datetime(2026, 12, 9, 1, 0, tzinfo=timezone.utc)   # chỉ mục thấy 08:00 VN; bot quét lúc 15:30 VN
    payload = {"articles": [{"title": "Tin cũ mới được chỉ mục", "url": "https://old.example/a", "domain": "old.example",
                             "language": "English", "seendate": seen.strftime("%Y%m%dT%H%M%SZ")}]}
    real_time = gd.time.time
    gd.time.time = lambda: NOW
    try:
        it = gd.normalize_gdelt_articles(payload)[0]
    finally:
        gd.time.time = real_time
    assert it["timestamp_type"] == "gdelt_seen" and it["time_basis"] == "gdelt_index_seen"
    assert it["published_at"] is None
    assert it["effective_published_at"] == it["ts"] == seen.timestamp()   # KHÔNG bị thay bằng lúc bot quét
    assert it["discovered_at"] == NOW


def test_t10_gdelt_old_item_never_becomes_new_and_limit_is_unchanged(bot):
    old = {"ts": NOW - 7 * H, "effective_published_at": NOW - 7 * H, "timestamp_type": "gdelt_seen",
           "discovery": "gdelt", "link": "https://old.example/a"}
    assert bot.GDELT_MAX_AGE_HOURS == 6
    assert bot.fresh(old, NOW, 12) is False                       # 7h > 6h dù MAX_AGE_HOURS = 12
    ok = {**old, "ts": NOW - 5 * H, "effective_published_at": NOW - 5 * H}
    assert bot.fresh(ok, NOW, 12) is True


def test_t11_repeated_scans_do_not_refresh_item_age(bot, monkeypatch):
    body = atom_date_only("2026-12-09")
    first = scan(bot, monkeypatch, body)[0]
    assert first["effective_published_at"] == NOW
    bot._clock["now"] = NOW + 3 * H                      # 3 giờ sau, nguồn vẫn liệt kê bài chỉ có ngày đó
    again = scan(bot, monkeypatch, body)[0]
    assert again["discovered_at"] == NOW + 3 * H          # lần quét hiện tại
    assert again["first_discovered_at"] == NOW            # lần đầu bot phát hiện (lưu bền)
    assert again["effective_published_at"] == NOW         # tuổi KHÔNG bị làm mới
    assert bot.fresh(again, NOW + 13 * H, 12) is False    # sau 13 giờ thì hết hạn như thường


def test_t11_cache_hit_returns_same_stamped_items(bot, monkeypatch):
    items = scan(bot, monkeypatch, rss(None))
    bot._clock["now"] = NOW + 10                           # trong chu kỳ cache: không tải lại
    monkeypatch.setattr(bot, "robots_get", lambda *a, **k: pytest.fail("không được tải lại khi còn cache"))
    cached = bot.fetch_feed("https://news.example/feed")
    assert cached == items and cached[0]["effective_published_at"] == NOW


def test_t11_exact_time_items_leave_no_discovery_state(bot, monkeypatch):
    scan(bot, monkeypatch, rss("Wed, 09 Dec 2026 14:00:00 +0700"))
    assert not any(k.startswith("disc:") for k in bot.STATE["pg"])


def test_proxy_date_only_and_midnight_use_discovery_not_midnight(bot):
    for pub in ("2026-12-09", "Wed, 09 Dec 2026 00:00:00 +0000", "", "linh tinh"):
        src = item_time.classify(pub)
        res = item_time.resolve(src, NOW, NOW - 3 * H)
        assert res["published_at"] is None, pub
        assert res["effective_published_at"] == NOW - 3 * H, pub        # mốc phát hiện lần đầu từ sổ px:
    exact = item_time.resolve(item_time.classify("Wed, 09 Dec 2026 14:00:00 +0700"), NOW, NOW - 3 * H)
    assert exact["effective_published_at"] == vn(9, 14)


def test_page_reader_keeps_first_seen_and_marks_no_time():
    item = item_time.stamp_state_first_seen({"title": "t"}, NOW - 3 * 86400, NOW, bootstrap=True)
    assert item["published_at"] is None and item["effective_published_at"] == item["ts"] == NOW - 3 * 86400
    assert item["discovered_at"] == NOW and "bootstrap_backdated" in item["time_flags"]


def test_gdce_publication_date_is_not_turned_into_0800():
    import gdce_stats
    months = {(2026, 11): {"published": "2026-12-09"}}
    it = gdce_stats.make_items(months, {})[0]
    assert it["published_raw"] == "2026-12-09" and it["published_at"] is None
    assert "date_only" in it["time_flags"]
    assert it["ts"] != datetime(2026, 12, 9, 8, tzinfo=VN).timestamp()


# ---------- T12: hồi quy night queue / catch-up / feed lag / dedupe ----------

def test_t12_fresh_prefers_effective_over_legacy_ts(bot):
    it = {"ts": NOW - 20 * H, "effective_published_at": NOW - H, "link": "https://x/1"}
    assert bot.fresh(it, NOW, 12) is True


def test_t12_catchup_uses_effective_time(bot):
    bot.STATE["last_end"] = NOW - 14 * H
    official = {"ts": NOW - 9 * H, "effective_published_at": NOW - 9 * H, "official": True, "link": "https://x/1"}
    assert bot.fresh(official, NOW, 6) is True
    assert bot.fresh({**official, "official": False}, NOW, 6) is False


def test_t12_night_queue_window_still_applies(bot):
    morning = datetime(2026, 12, 9, 7, 0, tzinfo=VN).timestamp()
    night_item = {"ts": vn(8, 23), "effective_published_at": vn(8, 23), "link": "https://x/n"}
    assert bot.is_night_item(night_item) is True
    assert bot.fresh(night_item, morning, 6) is True          # phiên sáng nhận tin đêm (8h < 16h)
    too_old = {"ts": vn(7, 23), "effective_published_at": vn(7, 23), "link": "https://x/o"}
    assert bot.fresh(too_old, morning, 6) is False


def test_t12_feed_lag_and_dedupe_ids_unchanged(bot, monkeypatch):
    akp = {"ts": NOW - 13 * H, "effective_published_at": NOW - 13 * H, "link": "https://www.akp.gov.kh/post/1"}
    assert bot.fresh(akp, NOW, 6) is True and bot.feed_lag_hours(akp) == 8
    a = scan(bot, monkeypatch, rss(None))[0]
    bot._clock["now"] = NOW + H
    b = scan(bot, monkeypatch, rss(None))[0]
    assert a["id"] == b["id"]                                  # id (dedupe) không phụ thuộc thời điểm quét


def test_max_age_hours_default_not_loosened(bot):
    assert bot.MAX_AGE_HOURS == 12 and bot.GDELT_MAX_AGE_HOURS == 6

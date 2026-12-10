"""AKP (rss.xml) hiện bài trễ ~7 giờ so với giờ đăng; giới hạn tuổi của riêng miền này được cộng số giờ trễ.
Hồi quy 01/12/2026: mọi bài AKP vừa vào bot đã >6 giờ nên bị loại too_old (0 bài AKP được gửi cả ngày)."""
import importlib
import os
import sys
from datetime import datetime

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "d.jsonl"))
    monkeypatch.setenv("MAX_AGE_HOURS", "6")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    mod.STATE["last_end"] = 0
    yield mod
    sys.path.remove(ROOT)


def ts(bot, day, hh, mm=0):
    return datetime(2026, 12, day, hh, mm, tzinfo=bot.VN_TZ).timestamp()


def item(bot, link, day, hh, mm=0, timestamp_type=""):
    return {"ts": ts(bot, day, hh, mm), "title": "t", "link": link,
            "timestamp_type": timestamp_type, "official": False}


def test_akp_item_seen_seven_hours_after_posting_is_fresh(bot):
    now = ts(bot, 1, 15, 54)   # phiên 15:54, bài đăng 09:09 (6h45) và 08:53 (7h01)
    assert bot.fresh(item(bot, "https://www.akp.gov.kh/post/detail/388382", 1, 9, 9), now)
    assert bot.fresh(item(bot, "https://akp.gov.kh/post/detail/388378", 1, 8, 53), now)


def test_akp_item_beyond_extended_limit_is_still_dropped(bot):
    now = ts(bot, 1, 15, 54)
    assert not bot.fresh(item(bot, "https://www.akp.gov.kh/post/detail/388291", 1, 1, 42), now)   # 14h12 > 6h + 8h
    future = item(bot, "https://www.akp.gov.kh/post/detail/388185", 1, 15, 54)
    future["ts"] = now + 700
    assert not bot.fresh(future, now)   # giờ đăng ở tương lai vẫn bị loại


def test_other_domains_keep_the_original_limit(bot):
    now = ts(bot, 1, 15, 54)
    for link in ("https://www.khmertimeskh.com/502064301/x/", "https://en.kampucheathmey.com/national/1152356/",
                 "https://notakp.gov.kh/x", "https://t.me/khmertimesbreakingnews/99768"):
        assert not bot.fresh(item(bot, link, 1, 9, 9), now), link      # 6h45 > 6h
        assert bot.fresh(item(bot, link, 1, 10, 30), now), link        # 5h24 <= 6h


def test_feed_lag_matches_subdomain_and_ignores_empty_link(bot):
    assert bot.feed_lag_hours({"link": "https://v2.akp.gov.kh/post/detail/1"}) == 8
    assert bot.feed_lag_hours({"link": "https://www.akp.gov.kh/rss.xml"}) == 8
    assert bot.feed_lag_hours({"link": ""}) == 0
    assert bot.feed_lag_hours({"link": None}) == 0
    assert bot.feed_lag_hours({}) == 0


def test_world_bank_document_subdomains_get_same_day_discovery_grace(bot):
    now = ts(bot, 1, 15, 54)
    link = "https://documents1.worldbank.org/curated/en/example/report.pdf"
    assert bot.feed_lag_hours({"link": link}) == 0  # precise/unspecified timestamp gets no grace
    assert bot.feed_lag_hours({"link": link, "timestamp_type": "date_only"}) == 18
    assert bot.fresh(item(bot, link, 1, 7, 24, "date_only"), now)  # 8h30, within 6h + 18h grace
    precise = item(bot, link, 1, 7, 24, "")
    assert not bot.fresh(precise, now)
    stale = item(bot, link, 1, 0, 0, "date_only")
    stale["ts"] = now - (24 * 3600 + 60)
    assert not bot.fresh(stale, now)  # beyond the 24h combined limit

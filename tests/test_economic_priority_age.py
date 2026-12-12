"""Regression tests: keep high-priority Cambodia economic alerts for up to seven days."""
import importlib
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_economic-age")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("MAX_AGE_HOURS", "24")
    monkeypatch.setenv("GDELT_MAX_AGE_HOURS", "24")
    monkeypatch.setenv("ECONOMIC_PRIORITY_MAX_AGE_HOURS", "168")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["last_end"] = 0
    yield mod
    sys.path.remove(ROOT)


def _item(now, title, domain, source, desc="", age_hours=74):
    return {
        "ts": now - age_hours * 3600,
        "timestamp_type": "gdelt_seen",
        "title": title,
        "desc": desc,
        "domain": domain,
        "source": source,
        "link": f"https://{domain}/news/example",
        "official": True,
    }


def test_adb_cambodia_loan_survives_three_day_gdelt_delay(bot):
    now = time.time()
    item = _item(
        now,
        "ADB approves $30 million financing for safer road links in Cambodia",
        "www.adb.org",
        "ADB",
    )
    assert bot.fresh(item, now) is True


def test_world_bank_cambodia_growth_forecast_survives_three_day_delay(bot):
    now = time.time()
    item = _item(
        now,
        "World Bank lowers Cambodia economic growth forecast for 2026",
        "www.worldbank.org",
        "World Bank",
    )
    assert bot.fresh(item, now) is True


def test_akp_cambodia_monthly_trade_story_survives_two_day_delay(bot):
    now = time.time()
    item = _item(
        now,
        "Cambodia's international trade surpasses US$69.5 billion in first 11 months",
        "akp.gov.kh",
        "AKP",
        "According to GDCE, exports rose 20.6 percent and imports rose 20 percent.",
        age_hours=50,
    )
    assert bot.fresh(item, now) is True


def test_non_cambodia_development_loan_keeps_normal_age_limit(bot):
    now = time.time()
    item = _item(
        now,
        "ADB approves $30 million loan for a road project in Nepal",
        "www.adb.org",
        "ADB",
    )
    assert bot.fresh(item, now) is False


def test_ordinary_cambodia_news_keeps_normal_age_limit(bot):
    now = time.time()
    item = _item(
        now,
        "Cambodia and Thailand discuss border developments",
        "example.com",
        "News outlet",
    )
    assert bot.fresh(item, now) is False


def test_priority_economic_news_older_than_seven_days_is_rejected(bot):
    now = time.time()
    item = _item(
        now,
        "ADB approves $30 million financing for safer road links in Cambodia",
        "www.adb.org",
        "ADB",
        age_hours=169,
    )
    assert bot.fresh(item, now) is False


def test_adb_and_akp_sources_use_working_news_endpoints():
    from sources import OFFICIAL_SITES

    urls = {entry["name"]: entry["url"] for entry in OFFICIAL_SITES}
    assert urls["ADB – thông cáo và tin tức (RSS)"] == "https://feeds.feedburner.com/adb_news"
    assert urls["AKP – Thông tấn xã Campuchia"] == "https://akp.gov.kh/"
    assert urls["AKP – Business News"] == "https://akp.gov.kh/post/category/9"


def test_chinese_world_bank_forecast_is_priority_economic_news(bot):
    now = time.time()
    item = _item(
        now,
        "财经 世行：柬埔寨今年经济增长3.5% 明年有望回升至4%",
        "cc-times.com",
        "柬中时报",
        age_hours=48,
    )
    assert bot.is_priority_economic_item(item) is True
    assert bot.fresh(item, now) is True


def test_thai_world_bank_forecast_is_priority_economic_news(bot):
    now = time.time()
    item = _item(
        now,
        "ธนาคารโลกคาดการณ์การเติบโตทางเศรษฐกิจของกัมพูชา",
        "example.co.th",
        "ข่าวเศรษฐกิจ",
        age_hours=48,
    )
    assert bot.is_priority_economic_item(item) is True
    assert bot.fresh(item, now) is True


def test_khmer_adb_financing_is_priority_economic_news(bot):
    now = time.time()
    item = _item(
        now,
        "ធនាគារអភិវឌ្ឍន៍អាស៊ីអនុម័តប្រាក់កម្ចីសម្រាប់កម្ពុជា",
        "example.kh",
        "ព័ត៌មានសេដ្ឋកិច្ច",
        age_hours=48,
    )
    assert bot.is_priority_economic_item(item) is True
    assert bot.fresh(item, now) is True


def test_chinese_world_bank_story_bypasses_keyword_mismatch(bot, monkeypatch):
    now = time.time()
    item = _item(
        now,
        "财经 世行：柬埔寨今年经济增长3.5% 明年有望回升至4%",
        "cc-times.com",
        "柬中时报",
        age_hours=48,
    )
    item["vn"] = False
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    monkeypatch.setattr(
        bot,
        "kw_expansion",
        lambda _kw: {"en": [], "vi": [], "native": [], "smart": False},
    )
    monkeypatch.setattr(bot, "kw_translations", lambda _kw, _langs: {})
    monkeypatch.setattr(bot, "keyword_gnews_urls", lambda *_args: set())
    monkeypatch.setattr(bot, "keyword_match", lambda *_args: False)
    result = bot.collect_keyword(
        "unrelated keyword",
        {"src:fixture": [item]},
        now,
        when="1d",
        langs=("zh",),
    )
    assert result == [item]

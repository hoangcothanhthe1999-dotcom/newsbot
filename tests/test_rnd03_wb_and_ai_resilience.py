import os
from types import SimpleNamespace

import pytest


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", os.environ.get("TELEGRAM_BOT_TOKEN", "0:test"))
    import bot as bot_mod

    monkeypatch.setattr(bot_mod, "STATE_FILE", str(tmp_path / "state.json"))
    return bot_mod


def test_wb_news_parse_documents_extracts_exact_utc_and_https():
    import wb_news

    payload = {
        "documents": {
            "facets": {},
            "doc1": {
                "id": "doc1",
                "title": {"cdata!": "Strengthening Grid Reliability in Cambodia"},
                "url": "http://www.worldbank.org/en/news/press-release/2026/06/26/grid-reliability",
                "lnchdt": "2026-06-26T13:40:13Z",
                "lang": "English",
                "conttype": "Press Release",
                "descr": {"cdata!": "World Bank approved a new energy project for Cambodia."},
            },
        }
    }
    items = wb_news.parse_documents(payload)
    assert len(items) == 1
    it = items[0]
    assert it["link"].startswith("https://www.worldbank.org/")
    assert it["official"] is True
    assert it["domain"] == "worldbank.org"
    assert it["published_at"] is not None
    assert it["time_basis"] == "source"


def test_bot_fetch_source_handles_wb_api_and_records_health(bot, monkeypatch):
    import wb_news

    sample = {
        "value": [
            {
                "title": "Cambodia Economic Update",
                "publishUrl": "https://www.worldbank.org/en/news/feature/2026/12/01/cambodia-update",
                "contentDate": "2026-12-01T08:00:00Z",
                "language": "English",
                "languageCode": "en",
                "contentType": "Feature Story",
                "description": "GDP growth forecast.",
            }
        ]
    }
    monkeypatch.setattr(bot, "_feed_cache", {})
    monkeypatch.setitem(bot.STATE, "health", {})
    monkeypatch.setattr(
        bot,
        "robots_post",
        lambda u, **kw: SimpleNamespace(status_code=200, json=lambda: sample, raise_for_status=lambda: None),
    )
    items = bot.fetch_source(wb_news.API_URL, "Ngân hàng Thế giới – Campuchia (API tin tức)")
    assert len(items) == 1
    h = bot.health("src:" + wb_news.API_URL)
    assert h["ok"] == 1
    assert h["last_items"] == 1
    assert h["last_published_item"] is not None


def test_drop_irrelevant_holds_official_priority_economic_lowconf_in_review(bot, monkeypatch):
    it = {
        "id": "df07",
        "title": "MAFF and World Bank discuss agricultural financing in Cambodia",
        "desc": "World Bank supports Cambodia agriculture.",
        "source": "Bộ Nông nghiệp",
        "domain": "maff.gov.kh",
        "link": "https://www.maff.gov.kh/newsdetail/q4NFSFpFyQ",
        "ts": 1_700_000_000.0,
        "official": True,
    }
    monkeypatch.setattr(bot, "ai_relevant", lambda pairs: (set(), set()))
    monkeypatch.setattr(bot, "_relevance_lowconf", set())
    bot._relevance_lowconf.add((it["id"], bot.tag_criterion(bot.CAMBO_TAG)))
    review_candidates = []
    kept, dropped = bot.drop_irrelevant([(it, {bot.CAMBO_TAG})], review_candidates=review_candidates)
    assert kept == []
    assert len(dropped) == 1
    assert len(review_candidates) == 1
    assert review_candidates[0][0]["id"] == "df07"


def test_wb_api_url_requests_newest_first_order():
    import sources
    import wb_news

    assert wb_news.AEM_CAMBODIA_PAYLOAD["orderby"] == "contentDate desc"
    assert "srt=docdt" in wb_news.WDS_API_URL
    assert "order=desc" in wb_news.WDS_API_URL
    wb_urls = [
        s["url"]
        for s in sources.OFFICIAL_SITES
        if wb_news.is_wb_api(s.get("url", ""))
    ]
    assert wb_urls == [wb_news.API_URL, wb_news.WDS_API_URL]

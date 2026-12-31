import datetime
import os
from types import SimpleNamespace

import pytest


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", os.environ.get("TELEGRAM_BOT_TOKEN", "0:test"))
    import bot as bot_mod

    monkeypatch.setattr(bot_mod, "STATE_FILE", str(tmp_path / "state.json"))
    return bot_mod


def test_wb_api_uses_live_aem_and_wds_v3_not_frozen_v2_news():
    import source_intelligence
    import sources
    import wb_news

    assert wb_news.API_URL == wb_news.AEM_API_URL
    assert "webapi.worldbank.org/aemsite/everything/search" in wb_news.API_URL
    assert "/api/v2/news" not in wb_news.API_URL

    assert "search.worldbank.org/api/v3/wds" in wb_news.WDS_API_URL
    assert "count_exact=Cambodia" in wb_news.WDS_API_URL
    assert "Publications+%26+Research" in wb_news.WDS_API_URL
    assert "srt=docdt" in wb_news.WDS_API_URL
    assert "order=desc" in wb_news.WDS_API_URL

    wb_urls = [s["url"] for s in sources.OFFICIAL_SITES if wb_news.is_wb_api(s.get("url", ""))]
    assert wb_news.API_URL in wb_urls
    assert wb_news.WDS_API_URL in wb_urls
    assert not any("/api/v2/news" in u for u in wb_urls)

    gnews_en = sources.TOPICS["campuchia"]["gnews_en"]
    assert "Cambodia site:worldbank.org/en/news/press-release" not in gnews_en
    assert "Cambodia site:worldbank.org" in gnews_en

    fb_ids = [
        e["source_id"]
        for e in source_intelligence.FALLBACK_CHAINS["src:https://www.worldbank.org/en/country/cambodia"]
    ]
    assert "api:worldbank_cambodia" in fb_ids
    assert "api:worldbank_cambodia_reports" in fb_ids


def test_wb_parse_aem_search_extracts_cambodia_news_and_skips_events():
    import wb_news

    payload = {
        "value": [
            {
                "title": "As Growth Slows, Stronger Productivity Key to Better Jobs in Cambodia",
                "publishUrl": "https://www.worldbank.org/en/news/press-release/2026/12/09/as-growth-slows",
                "contentDate": "2026-12-09T04:47:57Z",
                "contentType": "Press Release",
                "language": "English",
                "languageCode": "en",
                "description": "Cambodia growth projected to slow to 3.5 percent in 2026.",
                "countries": ["Cambodia"],
            },
            {
                "title": "ខណៈកំណើនសេដ្ឋកិច្ចថយល្បឿន ការបង្កើនផលិតភាព ជាគន្លឹះក្នុងការបង្កើតការងារ",
                "publishUrl": "https://www.worldbank.org/km/news/press-release/2026/12/09/as-growth-slows",
                "contentDate": "2026-12-09T04:47:57Z",
                "contentType": "Press Release",
                "language": "Khmer",
                "languageCode": "km",
                "description": "",
                "bodyContent": "ភ្នំពេញ ថ្ងៃទី៩ ខែធ្នូ ឆ្នាំ២០២៦ — ធនាគារពិភពលោក...",
                "countries": ["Cambodia"],
            },
            {
                "title": "Cambodia SEADRM2 Project Early Market Engagement (EME) Workshop",
                "publishUrl": "https://www.worldbank.org/en/events/2026/08/16/eme-workshop",
                "contentDate": "2026-08-16T00:00:00Z",
                "contentType": "Event",
                "language": "English",
                "languageCode": "en",
                "description": "Procurement workshop.",
                "countries": ["Cambodia"],
            },
        ]
    }
    items = wb_news.parse_aem_search(payload)
    assert len(items) == 2
    en_item, km_item = items[0], items[1]

    assert en_item["link"] == "https://www.worldbank.org/en/news/press-release/2026/12/09/as-growth-slows"
    assert en_item["lang"] == "en"
    assert en_item["official"] is True
    assert en_item["domain"] == "worldbank.org"
    assert en_item["time_basis"] == "source"
    assert en_item["desc"].startswith("[Press Release]")

    assert km_item["lang"] == "km"
    assert "ធនាគារពិភពលោក" in km_item["desc"]


def test_wb_parse_wds_v3_reports_handles_pdf_and_blocks_archival_timestamp_leak():
    import wb_news

    payload = {
        "documents": {
            "facets": {},
            "D40143649": {
                "id": "40143649",
                "display_title": "Cambodia Economic Update : Growth under Strain",
                "docty": "Report",
                "majdocty": "Publications & Research",
                "lang": "English",
                "docdt": "2026-12-08T05:00:00Z",
                "disclosure_date": "2026-12-08T16:36:01Z",
                "url": "http://documents.worldbank.org/curated/en/099120826110522633",
                "pdfurl": "https://documents.worldbank.org/curated/en/099120826110522633/pdf/P519920.pdf",
                "abstracts": {"cdata!": "Cambodia faces overlapping external and domestic headwinds."},
            },
            "D40134301": {
                "id": "40134301",
                "display_title": "Macro Poverty Outlook for Cambodia : Annual Meetings 2026",
                "docty": "Brief",
                "majdocty": "Publications & Research",
                "lang": "English",
                "docdt": "2026-10-01T04:00:00Z",
                "disclosure_date": "2026-10-20T12:51:05Z",
                "url": "http://documents.worldbank.org/curated/en/099251410202632452",
                "pdfurl": "https://documents.worldbank.org/curated/en/099251410202632452/pdf/mpo.pdf",
                "abstracts": {"cdata!": "Cambodia's growth is moderating to 3.5 percent."},
            },
            "D_ARCHIVAL": {
                "id": "999999",
                "display_title": "Announcement of IFC Helps Boost Competitiveness (2022)",
                "docty": "Announcement",
                "majdocty": "Publications & Research",
                "lang": "English",
                "docdt": "2022-04-01T04:00:00Z",
                "disclosure_date": "2026-12-11T17:34:25Z",
                "url": "http://documents.worldbank.org/curated/en/099040122000000001",
                "pdfurl": "",
                "abstracts": {"cdata!": "Old 2022 document re-disclosed in 2026."},
            },
        }
    }
    items = wb_news.parse_wds_documents(payload)
    assert len(items) == 3
    by_title = {it["title"]: it for it in items}

    ceu = by_title["Cambodia Economic Update : Growth under Strain"]
    assert ceu["link"] == "https://documents.worldbank.org/curated/en/099120826110522633"
    assert ceu["pdf"] is True
    assert ceu["official"] is True
    assert ceu["domain"] == "worldbank.org"
    assert datetime.datetime.fromtimestamp(ceu["published_at"], tz=datetime.timezone.utc).date() == datetime.date(2026, 12, 8)

    mpo = by_title["Macro Poverty Outlook for Cambodia : Annual Meetings 2026"]
    assert mpo["pdf"] is True
    assert datetime.datetime.fromtimestamp(mpo["published_at"], tz=datetime.timezone.utc).date() == datetime.date(2026, 10, 20)

    archival = by_title["Announcement of IFC Helps Boost Competitiveness (2022)"]
    assert archival.get("pdf") is not True
    # Must keep 2022 docdt, NOT 2026 disclosure_date!
    assert datetime.datetime.fromtimestamp(archival["published_at"], tz=datetime.timezone.utc).year == 2022


def test_bot_robots_post_enforces_robots_and_fetch_source_routes_aem_and_wds(bot, monkeypatch):
    import wb_news

    # 1. robots_post MUST fail closed when robots_allows returns False
    monkeypatch.setattr(bot, "public_url_ok", lambda u: True)
    monkeypatch.setattr(bot, "robots_allows", lambda u: False)
    with pytest.raises(PermissionError):
        bot.robots_post(wb_news.AEM_API_URL, json={"search": "*"})

    # 2. fetch_source routes AEM API via robots_post and WDS v3 via robots_get
    aem_calls = []
    wds_calls = []

    aem_sample = {
        "value": [
            {
                "title": "As Growth Slows, Stronger Productivity Key to Better Jobs in Cambodia",
                "publishUrl": "https://www.worldbank.org/en/news/press-release/2026/12/09/as-growth-slows",
                "contentDate": "2026-12-09T04:47:57Z",
                "contentType": "Press Release",
                "language": "English",
                "languageCode": "en",
                "description": "Growth outlook for Cambodia.",
            }
        ]
    }
    wds_sample = {
        "documents": {
            "D1": {
                "display_title": "Cambodia Economic Update : Growth under Strain",
                "docty": "Report",
                "lang": "English",
                "docdt": "2026-12-08T05:00:00Z",
                "disclosure_date": "2026-12-08T16:36:01Z",
                "url": "http://documents.worldbank.org/curated/en/099120826110522633",
                "pdfurl": "https://documents.worldbank.org/curated/en/099120826110522633/pdf/ceu.pdf",
                "abstracts": {"cdata!": "Macro update."},
            }
        }
    }

    def fake_post(u, **kw):
        aem_calls.append((u, kw.get("json")))
        return SimpleNamespace(status_code=200, json=lambda: aem_sample, raise_for_status=lambda: None)

    def fake_get(u, **kw):
        wds_calls.append(u)
        return SimpleNamespace(status_code=200, json=lambda: wds_sample, raise_for_status=lambda: None)

    monkeypatch.setattr(bot, "_feed_cache", {})
    monkeypatch.setitem(bot.STATE, "health", {})
    monkeypatch.setattr(bot, "robots_post", fake_post)
    monkeypatch.setattr(bot, "robots_get", fake_get)

    aem_items = bot.fetch_source(wb_news.API_URL, "Ngân hàng Thế giới – Campuchia (API tin tức)")
    assert len(aem_items) == 1
    assert len(aem_calls) == 1
    assert aem_calls[0][0] == wb_news.AEM_API_URL
    assert "Cambodia" in (aem_calls[0][1] or {}).get("filter", "")
    assert bot.health("src:" + wb_news.API_URL)["ok"] == 1

    wds_items = bot.fetch_source(wb_news.WDS_API_URL, "Ngân hàng Thế giới – Campuchia (Báo cáo WDS)")
    assert len(wds_items) == 1
    assert wds_items[0]["pdf"] is True
    assert len(wds_calls) == 1
    assert wds_calls[0] == wb_news.WDS_API_URL
    assert bot.health("src:" + wb_news.WDS_API_URL)["ok"] == 1

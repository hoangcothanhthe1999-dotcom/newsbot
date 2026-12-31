"""Hồi quy kiểm toán 5 nguồn quốc tế & Thái Lan 31/12/2026:
1. Ngân hàng TW Thái Lan (BOT): API AEM JSON (EN + TH, year=0 không phụ thuộc năm) thay trang HTML JS.
2. Bộ Ngoại giao Thái Lan (MFA TH): bổ sung chuyên mục /en/content-category/press-release có bài thật.
3. ADB: bổ sung RSS ấn phẩm feeds.feedburner.com/adb_publications + truy vấn 'ADB Cambodia'.
4. Thai Rath: nối fallback RSS chính thức thairath.co.th/rss/news (được robots.txt cho phép).
5. IMF: bổ sung truy vấn 'International Monetary Fund Cambodia' và 'Cambodia IMF' (vì imf.org trả 403).
"""
from types import SimpleNamespace

import bot
import source_intelligence
import sources


def test_bot_th_news_parses_english_and_thai_buddhist_dates():
    import bot_th_news

    assert bot_th_news.is_bot_th_api(bot_th_news.API_URL_EN)
    assert bot_th_news.is_bot_th_api(bot_th_news.API_URL_TH)
    # Must use year=0 (year-agnostic) so it does not freeze on Jan 1, 2027
    assert ".descending.0.sk0.true.json" in bot_th_news.API_URL_EN
    assert ".descending.0.sk0.true.json" in bot_th_news.API_URL_TH

    en_payload = {
        "success": True,
        "results": [
            {
                "pagePath": "https://www.bot.or.th/en/news-and-media/news/news-20261230.html",
                "listingTitle": "The Bank of Thailand Bond Issuance Programme for 2027",
                "issueDt": "30 Dec 2026",
                "releaseNumber": "88/2026",
            }
        ],
    }
    en_items = bot_th_news.parse_results(en_payload, lang="en")
    assert len(en_items) == 1
    assert en_items[0]["link"] == "https://www.bot.or.th/en/news-and-media/news/news-20261230.html"
    assert en_items[0]["domain"] == "bot.or.th"
    assert en_items[0]["official"] is True
    assert en_items[0]["lang"] == "en"
    assert en_items[0]["published_raw"] == "2026-12-30"

    th_payload = {
        "success": True,
        "results": [
            {
                "pagePath": "/content/bot/th/news-and-media/news/news-20261230.html",
                "listingTitle": "แผนการออกพันธบัตรธนาคารแห่งประเทศไทย ปี 2570",
                "issueDt": "30 ธ.ค. 2569",
            },
            {
                "pagePath": "https://www.bot.or.th/th/news-and-media/news/news-20270115.html",
                "listingTitle": "แถลงข่าวเศรษฐกิจ ม.ค. 2570",
                "issueDt": "15 ม.ค. 2570",
            },
        ],
    }
    th_items = bot_th_news.parse_results(th_payload, lang="th")
    assert len(th_items) == 2
    assert th_items[0]["link"] == "https://www.bot.or.th/th/news-and-media/news/news-20261230.html"
    assert th_items[0]["published_raw"] == "2026-12-30"
    assert th_items[1]["published_raw"] == "2027-01-15"
    assert th_items[0]["lang"] == "th"


def test_bot_fetch_source_routes_bot_th_aem_api_and_fallback(monkeypatch):
    import bot_th_news

    sample = {
        "success": True,
        "results": [
            {
                "pagePath": "https://www.bot.or.th/en/news-and-media/news/news-20261230.html",
                "listingTitle": "Monetary Policy Committee Decision 6/2026",
                "issueDt": "30 Dec 2026",
            }
        ],
    }
    monkeypatch.setattr(bot, "_feed_cache", {})
    monkeypatch.setitem(bot.STATE, "health", {})
    monkeypatch.setattr(
        bot,
        "robots_get",
        lambda u, **kw: SimpleNamespace(status_code=200, json=lambda: sample, raise_for_status=lambda: None),
    )

    items = bot.fetch_source(bot_th_news.API_URL_EN, "Ngân hàng Trung ương Thái Lan (API EN)")
    assert len(items) == 1
    assert bot.health("src:" + bot_th_news.API_URL_EN)["ok"] == 1
    assert bot.health("src:" + bot_th_news.API_URL_EN)["last_items"] == 1

    # Fallback from src:https://www.bot.or.th/ should resolve to api:bot_th_en
    monkeypatch.setattr(bot, "_feed_cache", {})
    fb_items = bot._fetch_fallback_items("src:https://www.bot.or.th/", reason="JS homepage")
    assert len(fb_items) == 1
    assert fb_items[0]["domain"] == "bot.or.th"


def test_sources_and_fallbacks_cover_bot_mfa_adb_thairath_imf():
    import bot_th_news

    official_urls = {s["url"] for s in sources.OFFICIAL_SITES}
    assert bot_th_news.API_URL_EN in official_urls
    assert bot_th_news.API_URL_TH in official_urls
    assert "https://www.mfa.go.th/en/content-category/press-release" in official_urls
    assert "https://feeds.feedburner.com/adb_publications" in official_urls

    mfa_pr = next(s for s in sources.OFFICIAL_SITES if s["url"] == "https://www.mfa.go.th/en/content-category/press-release")
    assert mfa_pr.get("no_rss_redirect") is True

    bot_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:https://www.bot.or.th/"]]
    assert bot_fb[0] == "api:bot_th_en"
    assert "api:bot_th_th" in bot_fb

    mfa_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:https://www.mfa.go.th/en/page/news"]]
    assert mfa_fb[0] == "src:https://www.mfa.go.th/en/content-category/press-release"

    adb_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:https://www.adb.org/where-we-work/cambodia"]]
    assert "src:https://feeds.feedburner.com/adb_publications" in adb_fb

    tr_fb = [e["source_id"] for e in source_intelligence.FALLBACK_CHAINS["src:https://www.thairath.co.th/"]]
    assert tr_fb[0] == "rss:https://www.thairath.co.th/rss/news"

    gnews_en = sources.TOPICS["campuchia"]["gnews_en"]
    assert "ADB Cambodia" in gnews_en
    assert "International Monetary Fund Cambodia" in gnews_en
    assert "Cambodia IMF" in gnews_en

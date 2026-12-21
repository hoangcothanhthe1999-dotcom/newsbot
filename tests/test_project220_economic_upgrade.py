"""Unit and integration tests for Project 220 economic intelligence upgrades."""
from __future__ import annotations

import json
import time

import bot
import economic_audit
import sources


def test_classify_five_economic_categories():
    assert economic_audit.classify_economic_category(
        {"title": "ADB approves $120 million concessional loan for Cambodia road project"}
    ) == "intl_finance"
    assert economic_audit.classify_economic_category(
        {"title": "GDCE reports Cambodia garment exports rose 14% in November"}
    ) == "import_export"
    assert economic_audit.classify_economic_category(
        {"title": "Cambodia CDC approves $250 million FDI investment project in SEZ"}
    ) == "investment"
    assert economic_audit.classify_economic_category(
        {"title": "Cambodia total trade volume reaches $45 billion under FTA tariff cuts"}
    ) == "trade"
    assert economic_audit.classify_economic_category(
        {"title": "National Bank of Cambodia forecasts 6.0% GDP growth and stable inflation"}
    ) == "macro"
    assert economic_audit.classify_economic_category(
        {"title": "Local football tournament opens in Siem Reap"}
    ) == "none"


def test_has_material_update_delta():
    # Different numeric figure -> material update
    assert economic_audit.has_material_update_delta(
        {"title": "ADB approves $150 million loan for Cambodia water supply"},
        "ADB proposes $120 million loan for Cambodia water supply",
    ) is True
    # Different reporting period -> material update
    assert economic_audit.has_material_update_delta(
        {"title": "Cambodia exports reach $2.4 billion in November 2026"},
        "Cambodia exports reach $2.4 billion in October 2026",
    ) is True
    # Same figure, period, and milestone -> rewrite/duplicate
    assert economic_audit.has_material_update_delta(
        {"title": "ADB approves $120 million loan for Cambodia water supply"},
        "ADB approves $120 million loan for Cambodia water supply project",
    ) is False


def test_sources_and_no_rss_redirect_configured():
    assert "https://cdc.gov.kh/recent-news/" in bot._NO_RSS_REDIRECT_URLS
    assert "https://www.imf.org/en/Countries/KHM" in bot._NO_RSS_REDIRECT_URLS
    for dom in ("aiib.org", "data.mef.gov.kh", "stats.customs.gov.kh", "imf.org", "adb.org", "worldbank.org"):
        assert dom in sources.OFFICIAL_DOMAINS


def test_is_priority_economic_item_covers_all_five_categories():
    now = time.time()
    cases: list[dict[str, object]] = [
        {"title": "Cambodia CDC approves $80 million FDI solar investment project", "domain": "cdc.gov.kh"},
        {"title": "National Bank of Cambodia reports 2.5% inflation and stable riel exchange rate", "domain": "nbc.gov.kh"},
        {"title": "Cambodia Ministry of Commerce signs new trade agreement on tariffs", "domain": "moc.gov.kh"},
        {"title": "AIIB approves $100 million financing for Cambodia infrastructure", "domain": "aiib.org"},
        {"title": "GDCE Cambodia customs statistics show 12% export growth", "domain": "customs.gov.kh"},
    ]
    for it in cases:
        it["ts"] = now - 72 * 3600  # 3 days old: would fail 12h limit if not priority economic
        assert bot.is_priority_economic_item(it) is True
        assert bot.fresh(it, now) is True


def test_fallback_ok_preserves_domestic_macro_and_cdc_investment():
    cdc_item = {
        "title": "Cambodia CDC approves $150 million FDI factory project in Sihanoukville SEZ",
        "desc": "",
        "domain": "cdc.gov.kh",
        "source": "CDC",
        "official": True,
    }
    nbc_item = {
        "title": "National Bank of Cambodia reports Cambodia GDP growth at 6.1% and stable inflation",
        "desc": "",
        "domain": "nbc.gov.kh",
        "source": "NBC",
        "official": True,
    }
    assert bot.fallback_ok(cdc_item) is True
    assert bot.fallback_ok(nbc_item) is True


def test_filter_new_preserves_material_update_over_title_dedupe(monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, rc=None: (entries, []))
    monkeypatch.setattr(bot, "ai_dedupe", lambda entries, sent_titles, history=(): (entries, []))
    now = time.time()
    old_title = "ADB proposes $120 million loan for Cambodia water project"
    cs = {
        "_id": "test_chat",
        "titles": [[list(bot.title_tokens(old_title)), now - 3600, old_title]],
        "sent": {},
        "dropped": [],
    }
    updated_item = {
        "id": "upd1",
        "title": "ADB approves $150 million loan for Cambodia water project",
        "desc": "",
        "source": "ADB",
        "domain": "adb.org",
        "ts": now,
    }
    out = bot.filter_new(cs, {"topics": ["campuchia"]}, [(updated_item, {bot.CAMBO_TAG})], now)
    assert len(out) == 1
    assert out[0][0]["id"] == "upd1"


def test_trace_and_summarize_decisions_jsonl(tmp_path, monkeypatch):
    dec_file = tmp_path / "decisions.jsonl"
    monkeypatch.setattr(bot, "DECISIONS_FILE", str(dec_file))
    bot._trace_seen.clear()
    bot.trace("relevance", "passed", "ai_relevant", {
        "id": "t1",
        "title": "Cambodia CDC approves $90 million FDI project",
        "link": "https://cdc.gov.kh/recent-news/1",
        "source": "CDC",
    })
    summary = economic_audit.summarize_decisions_jsonl(dec_file)
    assert summary["total"] == 1
    assert summary["by_econ_cat"]["investment"] == 1
    row = json.loads(dec_file.read_text(encoding="utf-8").strip())
    assert row["econ_cat"] == "investment"


def test_round2_pre_decide_and_fallback_and_dedupe_fixes():
    # Fix 1: Publisher suffix Fibre2Fashion and ADB health loan must not be dropped by pre_decide
    adb_health = {
        "id": "r2_1",
        "title": "ADB Approves $52.2 Million Loan to Expand Quality Health Care in Cambodia",
        "desc": "",
        "domain": "adb.org",
        "source": "ADB",
    }
    f2f_gdp = {
        "id": "r2_2",
        "title": "Cambodia's GDP growth to slow to 3.5% in 2026: World Bank - Fibre2Fashion",
        "desc": "",
        "domain": "news.google.com",
        "source": "Fibre2Fashion",
    }
    imf_scam = {
        "id": "r2_3",
        "title": "IMF Assessment of Cambodia's 2026 Growth Forecast Flags Scam Activities",
        "desc": "",
        "domain": "news.google.com",
        "source": "US-ASEAN Business Council",
    }
    assert bot.pre_decide(bot.CAMBO_TAG, adb_health) is not False
    assert bot.pre_decide(bot.CAMBO_TAG, f2f_gdp) is not False
    assert bot.pre_decide(bot.CAMBO_TAG, imf_scam) is not False

    # Fix 2 & 3: Offline fallback_strict_ok + CAMBODIA_EN_OUTLETS
    budget_item = {
        "id": "r2_4",
        "title": "Draft 2027 Budget Proposes $9.8 Billion National Spending, Up 3.2% - CamboJA News",
        "desc": "",
        "domain": "news.google.com",
        "source": "CamboJA News",
        "lang": "en",
    }
    assert bot.cambodia_en_outlet(budget_item) is True
    assert bot.fallback_strict_ok(budget_item) is True

    # Fix 4: event_key matches duplicate ADB $30M loans & preserves $50B 8-month trade update
    k1 = bot.event_key("ADB Approves $30 Million Financing to Build Road Links in Cambodia")
    k2 = bot.event_key("ADB approves $30M loan for Siem Reap ring road")
    assert k1 is not None and k1 == k2
    kt7 = bot.event_key("Cambodia's trade turnover reaches $44B in 7 months")
    kt8 = bot.event_key("Cambodia trade tops $50B in 8 months")
    assert kt7 is not None and kt8 is not None and kt7 != kt8

    # Final validation fixes: H04 routine small scam rescue dropped; Case A diff-project does not collide
    h04 = {
        "id": "h04",
        "title": "Police rescue 5 victims from Sihanoukville call center scam",
        "desc": "",
        "domain": "kiripost.com",
        "source": "Kiripost",
        "lang": "en",
    }
    assert bot.pre_decide(bot.CAMBO_TAG, h04) is False
    k_road = bot.event_key("ADB approves $30 million loan for Siem Reap ring road")
    k_water = bot.event_key("ADB approves $30 million loan for Phnom Penh water supply")
    assert k_road is not None and k_water is not None and k_road != k_water


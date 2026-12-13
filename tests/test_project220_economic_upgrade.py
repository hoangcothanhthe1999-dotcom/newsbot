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
    cases = [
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
    monkeypatch.setattr(bot, "ai_dedupe", lambda entries, sent_titles: (entries, []))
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

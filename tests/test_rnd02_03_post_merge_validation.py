import os
import time
from datetime import datetime

import pytest


@pytest.fixture
def bot(monkeypatch, tmp_path):
    os.environ.setdefault("TELEGRAM_BOT_TOKEN", "0:test")
    import bot as bot_mod

    monkeypatch.setattr(bot_mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(bot_mod, "save_state", lambda: None)
    return bot_mod


def test_automatic_source_fallback_switches_on_block_and_recovers_on_primary(bot, monkeypatch, caplog):
    bot._feed_cache.clear()
    bot.STATE["health"].clear()
    primary = "https://mef.gov.kh/"
    fallback_item = {
        "id": "mef-tg-1",
        "title": "MEF releases monthly fiscal report",
        "link": "https://t.me/mefcambodia/101",
        "ts": time.time(),
        "published_at": 1_700_000_123.0,
        "official": True,
    }
    monkeypatch.setattr(bot, "resolve_source", lambda u, force=False: {"type": "page", "url": u, "name": "MEF"})
    monkeypatch.setattr(bot, "fetch_page", lambda u, n="": (_ for _ in ()).throw(PermissionError("robots_http_403")))
    monkeypatch.setattr(bot, "fetch_channel", lambda uname: [dict(fallback_item)] if uname == "mefcambodia" else [])

    with caplog.at_level("INFO"):
        items = bot.fetch_source(primary, "MEF")
    assert len(items) == 1
    assert items[0]["id"] == "mef-tg-1"
    assert any("[FALLBACK]" in rec.message and "tgch:mefcambodia" in rec.message for rec in caplog.records)

    # Recovery: clear cooldown and primary succeeds -> primary items returned, no fallback needed
    bot._feed_cache.clear()
    bot.health("src:" + primary)["skip_until"] = 0
    primary_item = {
        "id": "mef-web-1",
        "title": "MEF official press release",
        "link": "https://mef.gov.kh/press/1",
        "ts": time.time(),
        "published_at": 1_700_000_500.0,
        "official": True,
    }
    monkeypatch.setattr(bot, "fetch_page", lambda u, n="": [dict(primary_item)])
    monkeypatch.setattr(bot, "fetch_channel", lambda uname: (_ for _ in ()).throw(AssertionError("should not call fallback")))
    recovered = bot.fetch_source(primary, "MEF")
    assert len(recovered) == 1
    assert recovered[0]["id"] == "mef-web-1"
    assert bot.health("src:" + primary)["last_published_item"] == 1_700_000_500.0


def test_health_report_persists_si_history(bot, monkeypatch):
    bot.STATE["health"].clear()
    bot.STATE["si_history"] = []
    bot.STATE["hr_day"] = ""
    bot.STATE["owner"] = 12345
    bot.mark_ok("src:https://akp.gov.kh/", item_count=5, last_published_item=1_700_000_000.0)
    sent_msgs = []
    monkeypatch.setattr(bot, "send", lambda target, text, silent=True: sent_msgs.append(text) or True)

    class FixedDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 13, 17, 0, 0, tzinfo=tz)

    monkeypatch.setattr(bot, "datetime", FixedDT)
    bot.health_report()
    assert len(sent_msgs) == 1
    assert "Source Intelligence (" in sent_msgs[0]
    assert len(bot.STATE["si_history"]) == 1
    assert bot.STATE["si_history"][0]["counts"]["HEALTHY"] >= 1


def test_wb_api_and_wb_html_dedupe_by_canonical_link(bot, monkeypatch):
    import wb_news

    monkeypatch.setattr(bot, "ai_relevant", lambda pairs: ({(it["id"], kw) for it, kw in pairs}, set()))
    monkeypatch.setattr(bot, "ai_dedupe", lambda entries, sent_titles: (entries, []))
    payload = {
        "documents": {
            "d1": {
                "title": {"cdata!": "Cambodia Energy Efficiency Project"},
                "url": "http://www.worldbank.org/en/news/press-release/2026/12/13/energy",
                "lnchdt": "2026-12-13T05:00:00Z",
                "lang": "English",
                "conttype": "Press Release",
                "descr": {"cdata!": "World Bank approves project."},
            }
        }
    }
    api_items = wb_news.parse_documents(payload)
    html_item = {
        "id": api_items[0]["id"],
        "title": "Cambodia Energy Efficiency Project",
        "link": "https://www.worldbank.org/en/news/press-release/2026/12/13/energy",
        "desc": "",
        "source": "World Bank",
        "domain": "worldbank.org",
        "ts": time.time(),
        "official": True,
    }
    cs = {"_id": "1", "sent": {}, "titles": []}
    c = {"topics": ["campuchia"], "keywords": [], "watch_topics": [], "sources": [], "langs": [], "scope": {"vn": False, "intl": True}}
    out = bot.filter_new(cs, c, [(api_items[0], {"campuchia"}), (html_item, {"campuchia"})], time.time())
    assert len(out) == 1


def test_ai_cascade_six_scenarios_and_recovery(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "g-key")
    monkeypatch.setattr(bot, "GROQ_KEY", "q-key")
    monkeypatch.setattr(bot, "OPENROUTER_KEY", "o-key")
    monkeypatch.setattr(bot, "CF_KEY", "c-key")
    monkeypatch.setattr(bot, "AI_GAP", 0)
    bot.AI["disabled_until"] = 0
    bot._gem_cool[0] = 0

    calls = []
    state = {"gem": None, "groq": "groq-ok", "or": "or-ok", "cf": "cf-ok"}

    def fake_gem(p):
        calls.append("gemini")
        return state["gem"]

    def fake_groq(p):
        calls.append("groq")
        return state["groq"]

    def fake_or(p):
        calls.append("openrouter")
        return state["or"]

    def fake_cf(p):
        calls.append("cloudflare")
        return state["cf"]

    monkeypatch.setattr(bot, "_gemini_call", fake_gem)
    monkeypatch.setattr(bot, "_groq_call", fake_groq)
    monkeypatch.setattr(bot, "_openrouter_call", fake_or)
    monkeypatch.setattr(bot, "_cf_call", fake_cf)

    # 1. Gemini fails -> Groq
    assert bot.gemini("test") == "groq-ok"
    assert calls == ["gemini", "groq"]

    # 2. Gemini + Groq fail -> OpenRouter
    calls.clear()
    bot._gem_cool[0] = 0
    state["groq"] = None
    assert bot.gemini("test") == "or-ok"
    assert calls == ["gemini", "groq", "openrouter"]

    # 3. Gemini + Groq + OpenRouter fail -> Cloudflare
    calls.clear()
    bot._gem_cool[0] = 0
    state["or"] = None
    assert bot.gemini("test") == "cf-ok"
    assert calls == ["gemini", "groq", "openrouter", "cloudflare"]

    # 4 & 5. All 4 AI fail -> returns None, drop_irrelevant preserves Cambodia news in review_candidates
    calls.clear()
    bot._gem_cool[0] = 0
    state["cf"] = None
    assert bot.gemini("test") is None
    important_item = {
        "id": "imp-1",
        "title": "Cambodia border talks resume with Thailand",
        "desc": "Officials met today.",
        "source": "AKP",
        "domain": "akp.gov.kh",
        "link": "https://akp.gov.kh/post/1",
        "ts": time.time(),
        "official": True,
    }
    review_candidates = []
    kept, _dropped = bot.drop_irrelevant([(important_item, {bot.CAMBO_TAG})], review_candidates=review_candidates)
    assert len(review_candidates) == 1 or len(kept) == 1

    # 6. AI recovers -> Gemini works again
    calls.clear()
    bot._gem_cool[0] = 0
    state["gem"] = "gemini-recovered"
    assert bot.gemini("test") == "gemini-recovered"
    assert calls == ["gemini"]

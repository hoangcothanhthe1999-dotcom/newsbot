"""Regression tests (FAIL -> FIX -> PASS) for 2026-12-16 EOD audit findings."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = str(Path(__file__).resolve().parent.parent)


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    if ROOT in sys.path:
        sys.path.remove(ROOT)


def test_morning_queue_drops_stale_items_exceeding_publication_age_ceiling(bot, monkeypatch):
    """Run 49669977944 sent a 170.4h World Bank release and >24h news via morning_queue."""
    now = 1_765_840_000.0
    stale_wb = {
        "id": "cfb60388_wb",
        "title": "As Growth Slows, Stronger Productivity Key to Better Jobs in Cambodia",
        "desc": "World Bank Cambodia economic update.",
        "source": "worldbank.org",
        "domain": "worldbank.org",
        "link": "https://www.worldbank.org/en/news/press-release/2026/12/09/as-growth-slows",
        "real_link": "https://www.worldbank.org/en/news/press-release/2026/12/09/as-growth-slows",
        "ts": now - 170.4 * 3600,
    }
    stale_normal = {
        "id": "stale_norm_1",
        "title": "Thailand border meeting recap from two days ago",
        "desc": "Routine follow-up.",
        "source": "Example News",
        "domain": "example.com",
        "link": "https://example.com/old-story",
        "real_link": "https://example.com/old-story",
        "ts": now - 31.5 * 3600,
    }
    fresh_overnight = {
        "id": "fresh_night_1",
        "title": "Cambodia border committee holds late session",
        "desc": "Border security update.",
        "source": "Fresh News",
        "domain": "freshnewsasia.com",
        "link": "https://freshnewsasia.com/fresh-1",
        "real_link": "https://freshnewsasia.com/fresh-1",
        "ts": now - 14.0 * 3600,
    }
    cs = {
        "_id": "123",
        "sent": {},
        "titles": [],
        "pending": {
            stale_wb["id"]: {"item": stale_wb, "tags": [bot.CAMBO_TAG], "queued_at": now - 10 * 3600},
            stale_normal["id"]: {"item": stale_normal, "tags": [bot.CAMBO_TAG], "queued_at": now - 10 * 3600},
            fresh_overnight["id"]: {"item": fresh_overnight, "tags": [bot.CAMBO_TAG], "queued_at": now - 10 * 3600},
        },
    }
    traced = []
    monkeypatch.setattr(bot, "trace", lambda st, status, reason, it, **kw: traced.append((st, status, reason, it["id"])))

    entries = bot.pending_entries(cs, now)
    assert [it["id"] for it, _ in entries] == [fresh_overnight["id"]]
    assert stale_wb["id"] in cs["sent"] and stale_normal["id"] in cs["sent"]
    assert ("queue", "dropped", "pending_too_old", stale_wb["id"]) in traced
    assert ("queue", "dropped", "pending_too_old", stale_normal["id"]) in traced

    # Direct deliver_deferred must also block stale items if passed directly.
    sent_msgs = []
    monkeypatch.setattr(bot, "drop_irrelevant", lambda ents, held=None: (list(ents), []))
    monkeypatch.setattr(bot, "translate_titles", lambda items: {it["id"] for it in items})
    monkeypatch.setattr(bot, "annotate_events", lambda items: None)
    monkeypatch.setattr(bot, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    monkeypatch.setattr(bot, "send", lambda _to, msg, **_k: sent_msgs.append(msg) or {"message_id": 1})

    cs2 = {"_id": "123", "sent": {}, "titles": [], "pending": {stale_wb["id"]: {"item": stale_wb, "tags": [bot.CAMBO_TAG], "queued_at": now - 10 * 3600}}}
    bot.deliver_deferred("123", cs2, [(stale_wb, {bot.CAMBO_TAG})], now)
    assert sent_msgs == []
    assert stale_wb["id"] in cs2["sent"]


def test_ai_cache_persists_and_hydrates_audit_metadata_for_relevance_reviews(bot, monkeypatch):
    """Morning-queue & cross-run cached Gemini approvals lost provider -> 57 'unknown_provider' flags."""
    monkeypatch.setattr(bot, "GEMINI_KEY", "test-gem-key")
    it = {
        "id": "cached_adb_item",
        "title": "ADB approves $74 million resilient road project in Cambodia",
        "desc": "ADB financing for climate-resilient rural roads in Siem Reap.",
        "source": "ADB",
        "domain": "adb.org",
        "link": "https://www.adb.org/news/adb-74m-cambodia",
        "ts": 1_765_800_000.0,
    }

    def fake_gemini(_prompt):
        bot._tls.ai_attempts = [{"provider": "gemini", "model": "gemini-flash-lite-latest", "ok": True}]
        return json.dumps([{
            "i": 1,
            "ok": True,
            "c": "hi",
            "s": 5,
            "level": "A",
            "domain": 3,
            "r": "ADB tai tro 74 trieu USD ha tang Campuchia.",
        }], ensure_ascii=False)

    orig_save = bot.STATE_FILE

    def real_save():
        with open(orig_save, "w", encoding="utf-8") as f:
            json.dump(bot.STATE, f)

    monkeypatch.setattr(bot, "save_state", real_save)
    monkeypatch.setattr(bot, "gemini", fake_gemini)
    bot._relevance_cache.clear()
    bot._relevance_audit.clear()
    crit = bot.tag_criterion(bot.CAMBO_TAG)

    ok, _unknown = bot.ai_relevant([(it, crit)])
    assert (it["id"], crit) in ok
    bot.save_state()

    # Simulate cold start next run: clear memory caches & reload persisted state.
    bot._relevance_cache.clear()
    bot._relevance_audit.clear()
    bot.STATE = bot.load_state()
    assert (it["id"], crit) in bot._relevance_cache
    assert (it["id"], crit) in bot._relevance_audit
    assert bot._relevance_audit[(it["id"], crit)]["provider"] == "gemini"

    traced = []
    monkeypatch.setattr(bot, "trace", lambda st, status, reason, item, **kw: traced.append((st, status, reason, item["id"], kw)))
    kept, _ = bot.drop_irrelevant([(it, {bot.CAMBO_TAG})])
    assert len(kept) == 1
    rel_row = next(r for r in traced if r[0] == "relevance" and r[3] == it["id"])
    reviews = rel_row[4].get("relevance_reviews") or []
    assert reviews and reviews[0]["provider"] == "gemini"


def test_deterministic_pre_decide_keep_emits_provider_provenance(bot, monkeypatch):
    """pre_decide_keep approvals must not appear as provider='unknown' in audit telemetry."""
    it = {
        "id": "det_keep_1",
        "title": "Cambodia-Thailand border ceasefire agreement signed",
        "desc": "Joint border committee ceasefire update.",
        "source": "Fresh News",
        "domain": "freshnewsasia.com",
        "link": "https://freshnewsasia.com/ceasefire-1",
    }
    traced = []
    monkeypatch.setattr(bot, "trace", lambda st, status, reason, item, **kw: traced.append((st, status, reason, item["id"], kw)))
    kept, _ = bot.drop_irrelevant([(it, {bot.CAMBO_TAG})])
    assert len(kept) == 1
    rel_row = next(r for r in traced if r[0] == "relevance" and r[3] == it["id"])
    assert rel_row[2] == "pre_decide_keep"
    reviews = rel_row[4].get("relevance_reviews") or []
    assert reviews and reviews[0]["provider"] == "deterministic"


def test_trace_url_preserves_youtube_watch_video_id_without_leaking_tokens(bot):
    """_trace_url stripped ?v= on YouTube, collapsing 1,403 records to 'www.youtube.com/watch'."""
    assert (
        bot._trace_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=track123&token=SECRET")
        == "www.youtube.com/watch?v=dQw4w9WgXcQ"
    )
    assert (
        bot._trace_url("https://user:FakePass123@m.youtube.com/watch?v=abc_DEF-12&utm_source=x")
        == "m.youtube.com/watch?v=abc_DEF-12"
    )
    # Non-YouTube URLs continue stripping all query params.
    assert bot._trace_url("https://news.example/article?v=secret12345&token=SECRET") == "news.example/article"


def test_page_links_handles_default_port_443_and_skips_cdn_cgi_and_template_junk(bot):
    """nbc.gov.kh:443 bypassed _MENU_ONLY_DOMAINS, and ncdm/ministries leaked template & cf email links."""
    assert bot.domain_of("https://www.nbc.gov.kh:443/news/articles/945") == "nbc.gov.kh"
    assert bot.domain_in(bot.domain_of("https://www.nbc.gov.kh:443/news/articles/945"), bot.OFFICIAL_DOMAINS)

    nbc_html = (
        '<a href="https://www.nbc.gov.kh:443/sitemap">ប្លង់គេហទំព័រ សម្រាប់ស្វែងរក</a>'
        '<a href="https://www.nbc.gov.kh:443/statistics/interest-rate">អត្រាការប្រាក់ប្រចាំខែ</a>'
        '<a href="https://www.nbc.gov.kh/news/articles/950">ធនាគារជាតិនៃកម្ពុជា ចុះអនុស្សរណៈយោគយល់ថ្មី</a>'
    )
    nbc_links = bot._page_links(nbc_html, "https://www.nbc.gov.kh:443/")
    assert list(nbc_links.keys()) == ["https://www.nbc.gov.kh/news/articles/950"]

    ncdm_html = (
        '<a href="/cdn-cgi/l/email-protection">[email protected]</a>'
        '<a href="/public/news/graphics/youtube" aria-label="Navigate to YouTube"></a>'
        '<a href="/public/news/presentation-templates/pitch" aria-label="Navigate to Pitch"></a>'
        '<a href="/public/news/stock-video/motion-graphics/infographics">Animated Infographics</a>'
        '<a href="/public/news//compatible-with-after-effects">After Effects Templates</a>'
        '<a href="/public/news/detail/456">គណៈកម្មាធិការជាតិគ្រប់គ្រងគ្រោះមហន្តរាយ ចេញរបាយការណ៍ទឹកជំនន់</a>'
    )
    ncdm_links = bot._page_links(ncdm_html, "https://ncdm.gov.kh/public/news")
    assert list(ncdm_links.keys()) == ["https://ncdm.gov.kh/public/news/detail/456"]


def test_khmer_macro_import_story_is_priority_economic_and_held_when_fallback_drops_lowconf(bot, monkeypatch):
    """Run 49711690244 dropped '$3.59B Cambodia fuel imports' on Cloudflare lowconf hallucination."""
    import filter_rules

    story = {
        "id": "64997_kh_import",
        "title": "🔴 កម្ពុជាចំណាយទឹកប្រាក់ ៣,៥៩ ពាន់លានដុល្លារ លើការនាំចូលប្រេងឥន្ធនៈ",
        "desc": "កោះសន្តិភាព របាយការណ៍នាំចូលប្រេងឥន្ធនៈកម្ពុជា",
        "source": "Koh Santepheap Daily",
        "domain": "t.me",
        "link": "https://t.me/kohsantepheapdaily/64997",
        "official": False,
    }
    assert filter_rules.is_priority_economic_item(story) is True

    crit = bot.tag_criterion(bot.CAMBO_TAG)
    bot._relevance_cache.clear()
    bot._relevance_lowconf.clear()
    bot._relevance_audit.clear()
    bot._relevance_cache[(story["id"], crit)] = False
    bot._relevance_lowconf.add((story["id"], crit))
    bot._relevance_audit[(story["id"], crit)] = {
        "decision": "drop",
        "score": 1,
        "confidence": "lo",
        "provider": "cloudflare",
        "model": "@cf/openai/gpt-oss-20b",
    }
    monkeypatch.setattr(bot, "ai_relevant", lambda _pairs: (set(), set()))
    review_candidates = []
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})], review_candidates=review_candidates)
    assert kept == [] and dropped == [story]
    assert [it["id"] for it, _tags, _flag in review_candidates] == [story["id"]]

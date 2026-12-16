import os
import time

import pytest


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", os.environ.get("TELEGRAM_BOT_TOKEN", "0:test"))
    import bot as bot_mod

    monkeypatch.setattr(bot_mod, "STATE_FILE", str(tmp_path / "state.json"))
    return bot_mod


def test_source_registry_has_p1_to_p4_and_types():
    import source_intelligence as si

    reg = si.build_source_registry()
    assert len(reg) >= 80
    tiers = {r["priority_tier"] for r in reg}
    assert {"P1", "P2", "P3", "P4"} <= tiers
    types = {r["source_type"] for r in reg}
    assert {"official", "press", "aggregator"} <= types
    by_id = {r["source_id"]: r for r in reg}
    assert by_id["src:https://mef.gov.kh/"]["priority_tier"] == "P1"
    assert by_id["src:https://mef.gov.kh/"]["source_type"] == "official"
    assert by_id["tgch:mefcambodia"]["source_type"] == "official"
    assert by_id["tgch:RFI_Km"]["source_type"] == "press"
    assert by_id["gdelt:cambodia"]["source_type"] == "aggregator"


def test_classify_access_status_distinguishes_all_six_states_and_no_new_items():
    import source_intelligence as si

    now = 1_700_000_000.0
    assert si.classify_access_status({}, now=now) == "NOT_VERIFIED"
    assert si.classify_access_status({"last_attempt": now - 60, "ok": 3, "fail": 0, "last_items": 0}, now=now) == "HEALTHY"
    assert si.classify_access_status({"last_attempt": now - 60, "ok": 2, "fail": 1, "last_ok": now - 120}, now=now) == "DEGRADED"
    assert si.classify_access_status({"last_attempt": now - 60, "ok": 0, "fail": 2, "err": "Read timed out"}, now=now) == "FAILED"
    assert si.classify_access_status({"last_attempt": now - 60, "ok": 0, "fail": 1, "err": "HTTP 403 (bị từ chối)"}, now=now) == "BLOCKED"
    assert si.classify_access_status({"last_attempt": now - 90000, "ok": 5, "fail": 0}, now=now) == "STALE"


def test_health_record_has_16_fields_and_redacts_secrets():
    import source_intelligence as si

    now = 1_700_000_000.0
    reg = si.build_source_registry()
    mef = next(r for r in reg if r["source_id"] == "src:https://mef.gov.kh/")
    health_state = {
        "src:https://mef.gov.kh/": {
            "ok": 0,
            "fail": 2,
            "last_attempt": now - 30,
            "last_ok": 0,
            "err": "HTTP 403 https://user:secretpass@mef.gov.kh/?api_key=XYZ123",
            "first_err": "robots_http_403",
        }
    }
    rec = si.evaluate_source_health(mef, health_state, now=now)
    expected_fields = {
        "source_id", "source_name", "official_url", "source_type",
        "collection_method", "access_status", "http_status_or_error",
        "last_attempt", "last_successful_fetch", "last_published_item",
        "items_retrieved", "update_frequency", "consecutive_failures",
        "failure_reason", "fallback_source", "evidence",
    }
    assert expected_fields <= set(rec.keys())
    assert rec["access_status"] == "BLOCKED"
    assert rec["fallback_source"] == "tgch:mefcambodia"
    assert "secretpass" not in rec["http_status_or_error"]
    assert "XYZ123" not in rec["failure_reason"]


def test_fallback_plan_preserves_trust_separation():
    import source_intelligence as si

    now = time.time()
    health_state = {
        "tgch:mefcambodia": {"ok": 5, "fail": 0, "last_attempt": now - 10, "last_ok": now - 10},
        "tgch:freshnewsasia": {"ok": 4, "fail": 0, "last_attempt": now - 10, "last_ok": now - 10},
    }
    mef_plan = si.resolve_fallback_plan("src:https://mef.gov.kh/", health_state)
    assert mef_plan[0]["source_id"] == "tgch:mefcambodia"
    assert mef_plan[0]["trust"] == "official"
    assert mef_plan[0]["current_status"] == "HEALTHY"

    fn_plan = si.resolve_fallback_plan("src:https://www.freshnewsasia.com/", health_state)
    assert fn_plan[0]["trust"] == "press"


def test_provenance_and_content_nature_do_not_upgrade_press():
    import source_intelligence as si

    press_item = {
        "title": "Cambodia exports rise 15% in Q3, report says",
        "link": "https://www.khmertimeskh.com/501234/exports-rise/",
        "source": "Khmer Times",
        "domain": "khmertimeskh.com",
        "ts": 1_700_000_000.0,
    }
    prov = si.build_provenance(press_item, initial_discovery_source="tgch:khmertimesbreakingnews")
    assert prov["content_nature"] == "press_report"
    assert prov["verification_status"] == "verified_press"
    assert prov["original_document_url"] == ""

    official_item = {
        "title": "MEF issues budget execution report",
        "link": "https://mef.gov.kh/press/123",
        "source": "MEF",
        "domain": "mef.gov.kh",
        "ts": 1_700_000_000.0,
        "official": True,
    }
    oprov = si.build_provenance(official_item)
    assert oprov["content_nature"] == "official_statement"
    assert oprov["verification_status"] == "verified_official"
    assert oprov["original_document_url"] == "https://mef.gov.kh/press/123"


def test_coverage_matrix_covers_core_topics():
    import source_intelligence as si

    matrix = si.build_coverage_matrix()
    ids = {row["topic_id"] for row in matrix}
    assert {"macro_economy", "trade_customs", "fiscal_budget", "investment_fdi", "development_finance", "defense_border"} <= ids


def test_bot_mark_fail_gdelt_transient_vs_429_and_report(bot):
    bot.STATE["health"].clear()
    bot.mark_fail("gdelt:cambodia", "Read timed out")
    h1 = bot.health("gdelt:cambodia")
    assert 200 <= h1["skip_until"] - time.time() <= 3605

    bot.STATE["health"].clear()
    bot.mark_fail("gdelt:cambodia", "HTTP 429 Too Many Requests")
    h2 = bot.health("gdelt:cambodia")
    # 1st fail with 429 still uses 300s backoff, and cap is 6h on repeated fails
    assert h2["last_status"] == "failed"

    bot.mark_ok("src:https://akp.gov.kh/", item_count=12, last_published_item=1_700_000_000.0)
    rep = bot.source_intelligence_report()
    assert rep["total_sources"] >= 80
    akp_row = next(r for r in rep["rows"] if r["source_id"] == "src:https://akp.gov.kh/")
    assert akp_row["access_status"] == "HEALTHY"
    assert akp_row["last_published_item"] == 1_700_000_000.0


def test_fetch_many_fault_isolation_one_source_error_does_not_stop_others(bot, monkeypatch):
    def fake_fetch_feed(url):
        if "broken" in url:
            raise RuntimeError("simulated source outage")
        return [{"id": "ok1", "title": "Valid item", "link": url + "/1", "ts": time.time()}]

    monkeypatch.setattr(bot, "fetch_feed", fake_fetch_feed)
    bot._feed_cache.clear()
    out = bot.fetch_many(["https://broken.example.com/rss", "https://healthy.example.com/rss"])
    assert len(out["https://healthy.example.com/rss"]) == 1
    assert out["https://broken.example.com/rss"] == [] or out["https://broken.example.com/rss"] is None

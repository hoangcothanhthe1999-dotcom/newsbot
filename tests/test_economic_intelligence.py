"""Tests for R&D-10 Cambodia Economic Intelligence: period separation, change detection, and AI-independent fast-track."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_econ10")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_period_separation_never_mixes_annual_and_monthly():
    import economic_intelligence as ei

    store: dict = {}
    gdce_oct = {
        "id": "gdce-10",
        "title": "Hải quan Campuchia công bố thống kê thương mại tháng 10/2026 (số tạm tính): xuất khẩu 2,10 tỷ USD (+8,0% so cùng kỳ), lũy kế 21,00 tỷ USD (+10,0%); nhập khẩu 2,30 tỷ USD (+5,0% so cùng kỳ), lũy kế 23,00 tỷ USD (+7,0%)",
        "desc": "Nguồn: GDCE, International Merchandise Trade Statistics.",
        "source": "Tổng cục Hải quan Campuchia (GDCE)",
        "domain": "stats.customs.gov.kh",
        "link": "https://stats.customs.gov.kh/en",
        "official": True,
    }
    gdce_nov = {
        "id": "gdce-11",
        "title": "Hải quan Campuchia công bố thống kê thương mại tháng 11/2026 (số tạm tính): xuất khẩu 2,40 tỷ USD (+14,3% so cùng kỳ), lũy kế 23,40 tỷ USD (+10,5%); nhập khẩu 2,50 tỷ USD (+8,7% so cùng kỳ), lũy kế 25,50 tỷ USD (+7,2%)",
        "desc": "Nguồn: GDCE, International Merchandise Trade Statistics.",
        "source": "Tổng cục Hải quan Campuchia (GDCE)",
        "domain": "stats.customs.gov.kh",
        "link": "https://stats.customs.gov.kh/en",
        "official": True,
    }
    comtrade_annual = {
        "id": "ct-2024",
        "title": "UN Comtrade công bố số liệu thương mại năm 2024 của Campuchia: xuất khẩu 26,10 tỷ USD; nhập khẩu 28,20 tỷ USD; tổng kim ngạch 54,30 tỷ USD",
        "desc": "Nguồn: UN Comtrade Public Preview API (period_type=annual, data_period=2024, monthly_status=NO_DATA).",
        "source": "UN Comtrade (Campuchia)",
        "domain": "comtradeapi.un.org",
        "link": "https://comtradeplus.un.org/",
        "official": True,
        "period_type": "annual",
        "data_period": "2024",
        "monthly_status": "NO_DATA",
    }

    r1 = ei.detect_and_record_economic_change(store, gdce_oct, now=1000.0)
    r2 = ei.detect_and_record_economic_change(store, gdce_nov, now=2000.0)
    r3 = ei.detect_and_record_economic_change(store, comtrade_annual, now=3000.0)

    assert r1 and r1["change_type"] == "new_baseline"
    assert r1["observation"]["period_type"] == "monthly"
    assert r1["observation"]["data_period"] == "2026-10"

    assert r2 and r2["change_type"] == "new_period"
    assert r2["observation"]["data_period"] == "2026-11"
    assert r2["deltas"]["exports_bn_delta"] == pytest.approx(0.30, abs=1e-3)
    assert r2["deltas"]["exports_bn_pct_change"] == pytest.approx(14.29, abs=0.1)

    # UN Comtrade annual stays in its own annual bucket and flags monthly_gap
    assert r3 and r3["change_type"] == "new_baseline"
    assert r3["observation"]["period_type"] == "annual"
    assert r3["observation"]["data_period"] == "2024"
    assert r3["monthly_gap"] is True
    assert "GDCE:trade_monthly:monthly" in store
    assert "UN_COMTRADE:trade_annual:annual" in store


def test_gdp_forecast_revision_and_milestone_detection():
    import economic_intelligence as ei

    store: dict = {}
    wb1 = {
        "id": "wb-may",
        "title": "World Bank projects Cambodia GDP growth at 5.5% in 2026",
        "desc": "Cambodia Economic Update.",
        "source": "Ngân hàng Thế giới – Campuchia (API)",
        "domain": "worldbank.org",
        "link": "https://www.worldbank.org/en/news/1",
        "official": True,
    }
    wb2 = {
        "id": "wb-dec",
        "title": "World Bank revises Cambodia GDP growth forecast to 4.8% in 2026",
        "desc": "Cambodia Economic Update December.",
        "source": "Ngân hàng Thế giới – Campuchia (API)",
        "domain": "worldbank.org",
        "link": "https://www.worldbank.org/en/news/2",
        "official": True,
    }
    ei.detect_and_record_economic_change(store, wb1, now=1000.0)
    rev = ei.detect_and_record_economic_change(store, wb2, now=2000.0)
    assert rev and rev["change_type"] == "value_updated"
    assert rev["deltas"]["pct_value_delta"] == pytest.approx(-0.7, abs=1e-3)

    adb_app = {
        "id": "adb-1",
        "title": "ADB approves $85 million concessional loan for Cambodia power grid",
        "desc": "",
        "domain": "adb.org",
        "link": "https://www.adb.org/news/1",
        "official": True,
    }
    adb_disb = {
        "id": "adb-2",
        "title": "ADB disburses $85 million financing for Cambodia power grid",
        "desc": "",
        "domain": "adb.org",
        "link": "https://www.adb.org/news/2",
        "official": True,
    }
    ei.detect_and_record_economic_change(store, adb_app, now=1000.0)
    prog = ei.detect_and_record_economic_change(store, adb_disb, now=2000.0)
    assert prog and prog["change_type"] == "milestone_progressed"


def test_structured_economic_fasttrack_survives_ai_outage(bot_mod, monkeypatch):
    import economic_intelligence as ei

    gdce_item = {
        "id": "gdce-nov",
        "title": "Hải quan Campuchia công bố thống kê thương mại tháng 11/2026 (số tạm tính): xuất khẩu 2,40 tỷ USD (+14,3% so cùng kỳ)",
        "desc": "Nguồn: GDCE.",
        "source": "Tổng cục Hải quan Campuchia (GDCE)",
        "domain": "stats.customs.gov.kh",
        "link": "https://stats.customs.gov.kh/en",
        "official": True,
        "ts": 1_700_000_000.0,
    }
    mef_debt = {
        "id": "mef-debt",
        "title": "MEF publishes Q3 2026 Cambodia public debt bulletin at 34.2% of GDP",
        "desc": "Official quarterly debt statistics.",
        "source": "MEF",
        "domain": "mef.gov.kh",
        "link": "https://mef.gov.kh/debt-q3",
        "official": True,
        "ts": 1_700_000_000.0,
    }
    non_kh_wb = {
        "id": "wb-nepal",
        "title": "World Bank approves $100 million loan for Nepal rural roads",
        "desc": "Nepal infrastructure financing.",
        "source": "World Bank",
        "domain": "worldbank.org",
        "link": "https://www.worldbank.org/en/news/nepal",
        "official": True,
        "ts": 1_700_000_000.0,
    }
    routine_tax = {
        "id": "tax-routine",
        "title": "GDT reminder on monthly tax filing and payment deadline in Cambodia",
        "desc": "Monthly tax declaration procedure.",
        "source": "GDT",
        "domain": "tax.gov.kh",
        "link": "https://www.tax.gov.kh/1",
        "official": True,
        "ts": 1_700_000_000.0,
    }

    assert ei.is_structured_economic_fasttrack(gdce_item) is True
    assert ei.is_structured_economic_fasttrack(mef_debt) is True
    assert ei.is_structured_economic_fasttrack(non_kh_wb) is False
    assert ei.is_structured_economic_fasttrack(routine_tax) is False

    # During complete AI outage (ai_available() == False), fast-track items pass filter_new cleanly
    monkeypatch.setattr(bot_mod, "ai_available", lambda: False)
    monkeypatch.setattr(bot_mod, "ai_dedupe", lambda entries, _sent, history=(): (entries, []))
    cs = {"_id": "1", "sent": {}, "titles": [], "ai_review": {}}
    out = bot_mod.filter_new(cs, {"topics": ["campuchia"]}, [(gdce_item, {bot_mod.CAMBO_TAG}), (mef_debt, {bot_mod.CAMBO_TAG})], 1_700_000_100.0)
    assert {it["id"] for it, _ in out} == {"gdce-nov", "mef-debt"}
    assert "GDCE:trade_monthly:monthly" in bot_mod.STATE.get("econ_snapshots", {})
    assert "MEF:public_debt:quarterly" in bot_mod.STATE.get("econ_snapshots", {})


def test_assess_economic_source_gaps_reports_monthly_no_data_and_staleness():
    import economic_intelligence as ei

    now = 1_700_000_000.0
    snapshots = {
        "UN_COMTRADE:trade_annual:annual": {
            "latest": {
                "agency": "UN_COMTRADE",
                "period_type": "annual",
                "data_period": "2024",
                "monthly_status": "NO_DATA",
                "observed_at": now - 3600,
            },
            "history": [],
        },
        "MEF:public_debt:quarterly": {
            "latest": {
                "agency": "MEF",
                "period_type": "quarterly",
                "data_period": "2026-Q2",
                "monthly_status": "",
                "observed_at": now - 30 * 86400,
            },
            "history": [],
        },
    }
    gaps = ei.assess_economic_source_gaps(snapshots, now=now)
    assert gaps["agencies"]["UN_COMTRADE"]["monthly_gap"] is True
    assert gaps["agencies"]["MEF"]["status"] == "stale"
    assert any("UN_COMTRADE" in a for a in gaps["alerts"])
    assert any("MEF" in a for a in gaps["alerts"])

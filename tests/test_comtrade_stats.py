import os
from types import SimpleNamespace

import pytest


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", os.environ.get("TELEGRAM_BOT_TOKEN", "0:test"))
    import bot as bot_mod

    monkeypatch.setattr(bot_mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(bot_mod, "save_state", lambda: None)
    return bot_mod


def test_comtrade_parse_records_aggregates_total_trade_and_labels_annual():
    import comtrade_stats

    payload = {
        "data": [
            {"period": "2024", "flowCode": "X", "primaryValue": 25_000_000_000.0},
            {"period": "2024", "flowCode": "M", "primaryValue": 28_000_000_000.0},
            {"period": "2025", "flowCode": "X", "primaryValue": 31_281_322_846.405},
            {"period": "2025", "flowCode": "M", "primaryValue": 33_993_669_939.773},
            {"period": "2025", "flowCode": "RM", "primaryValue": 1_435_398.835},
            # Sub-breakdown or duplicate row must NOT be double-counted
            {"period": "2025", "flowCode": "X", "partnerCode": 840, "primaryValue": 9_999_999_999.0},
            {"period": "2025", "flowCode": "X", "primaryValue": 99_999_999_999.0},
        ]
    }
    items = comtrade_stats.parse_records(payload)
    assert len(items) == 1
    it = items[0]
    assert "năm 2025" in it["title"]
    assert "31,28 tỷ USD" in it["title"]
    assert "33,99 tỷ USD" in it["title"]
    assert "65,27 tỷ USD" in it["title"]
    assert it["period_type"] == "annual"
    assert it["data_period"] == "2025"
    assert it["monthly_status"] == "NO_DATA"
    assert it["published_at"] is None
    assert it["retrieved_at"] > 0
    assert it["official"] is True
    assert it["domain"] == "comtradeapi.un.org"


def test_comtrade_parse_records_handles_empty_data():
    import comtrade_stats

    assert comtrade_stats.parse_records({"data": []}) == []
    assert comtrade_stats.parse_records({}) == []


def test_bot_fetch_source_handles_comtrade_api(bot, monkeypatch):
    import comtrade_stats

    sample = {
        "data": [
            {"period": "2025", "flowCode": "X", "primaryValue": 31_280_000_000.0},
            {"period": "2025", "flowCode": "M", "primaryValue": 33_990_000_000.0},
        ]
    }
    bot._feed_cache.clear()
    bot.STATE["health"].clear()
    monkeypatch.setattr(
        bot,
        "robots_get",
        lambda u, **kw: SimpleNamespace(status_code=200, json=lambda: sample, raise_for_status=lambda: None),
    )
    items = bot.fetch_source(comtrade_stats.API_URL, "UN Comtrade (Campuchia)")
    assert len(items) == 1
    assert "năm 2025" in items[0]["title"]
    h = bot.health("src:" + comtrade_stats.API_URL)
    assert h["ok"] == 1
    assert h["last_items"] == 1

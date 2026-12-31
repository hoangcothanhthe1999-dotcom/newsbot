"""Hồi quy 31/12/2026:
1. Gỡ 4 nguồn con proxy Apps Script (Immigration, MISTI, MOD, Senate) lỗi r.jina.ai HTTP 401 liên tục
   vì cả 4 đã có kênh Telegram chính thức hoạt động (@GDIOfficial, @infomisti, @modgovkhm, @spmhunsen).
2. Bổ sung truy vấn Bing News 'ปปง. กัมพูชา' (TH) và 'AMLO Thailand Cambodia' (EN) do amlo.go.th chặn JS.
"""
import time
from types import SimpleNamespace

import bot
import sources


def test_dead_jina_proxy_children_retired_and_pruned_from_state(monkeypatch):
    payload = [
        {"source": "Immigration", "error": "401"},
        {"source": "MISTI", "error": "401"},
        {"source": "MOD", "error": "401"},
        {"source": "Senate", "error": "401"},
        {"source": "ADB", "title": "ADB backs Cambodia clean water", "link": "https://www.adb.org/news/1"},
    ]
    monkeypatch.setattr(bot, "APPS_PROXY_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setattr(
        bot,
        "_proxy_fetch",
        lambda _url: SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: payload),
    )
    monkeypatch.setitem(bot.STATE, "health", {})
    monkeypatch.setattr(bot, "_feed_cache", {})
    bot.SESSION_STATS["src"] = {}

    items = bot.fetch_proxy("px:docho")
    assert len(items) == 1
    for retired in ("px:Immigration", "px:MISTI", "px:MOD", "px:Senate"):
        assert retired not in bot.STATE["health"]
        assert retired not in bot.SESSION_STATS["src"]

    now = time.time()
    monkeypatch.setitem(bot.STATE, "health", {
        "px:Immigration": {"fail": 2565, "since": now - 60},
        "px:MISTI": {"fail": 2565, "since": now - 60},
        "px:MOD": {"fail": 2565, "since": now - 60},
        "px:Senate": {"fail": 942, "since": now - 60},
        "px:ADB": {"ok": 8500, "last_ok": now - 60},
    })
    bot.prune_state()
    assert set(bot.STATE["health"].keys()) == {"px:ADB"}


def test_amlo_thailand_cambodia_queries_in_sources():
    assert "ปปง. กัมพูชา" in sources.TOPICS["campuchia"]["gnews_th"]
    assert "AMLO Thailand Cambodia" in sources.TOPICS["campuchia"]["gnews_en"]

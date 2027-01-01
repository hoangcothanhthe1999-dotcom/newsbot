"""Hồi quy 01/01/2027: gỡ URL HTML trực tiếp của AMLO (chặn JS / 0 bài, lỗi 4/5 phiên)
khỏi OFFICIAL_SITES vì đã có 4 truy vấn Bing News thay thế từ PR #597; tự dọn khóa health/resolved cũ.
"""
import time

import bot
import sources


def test_amlo_direct_html_retired_and_pruned_from_state(monkeypatch):
    amlo_direct = "https://www.amlo.go.th/index.php/th/news"
    assert not any("amlo.go.th" in s.get("url", "") for s in sources.OFFICIAL_SITES)
    assert "src:" + amlo_direct not in bot.topic_feeds("campuchia")

    now = time.time()
    bing_amlo = "https://www.bing.com/news/search?q=AMLO+Thailand+Cambodia&format=rss&setmkt=en-US"
    monkeypatch.setitem(bot.STATE, "health", {
        "src:" + amlo_direct: {"fail": 65, "ok": 267, "last_ok": now - 86400, "since": now - 3600},
        bing_amlo: {"fail": 0, "ok": 291, "last_ok": now - 60},
    })
    monkeypatch.setitem(bot.STATE, "resolved", {
        amlo_direct: {"type": "page", "url": amlo_direct, "name": "AMLO", "at": now - 3600},
        "https://www.amlo.go.th/index.php/en/": {
            "type": "rss",
            "url": "https://www.amlo.go.th/index.php/en/?format=feed&type=rss",
            "name": "AMLO EN",
            "at": now - 3600,
        },
        "https://www.mfa.go.th/en/content-category/press-release": {
            "type": "page",
            "url": "https://www.mfa.go.th/en/content-category/press-release",
            "name": "MFA TH",
            "at": now - 3600,
        },
    })

    bot.prune_state()

    assert "src:" + amlo_direct not in bot.STATE["health"]
    assert amlo_direct not in bot.STATE["resolved"]
    assert "https://www.amlo.go.th/index.php/en/" not in bot.STATE["resolved"]
    # Truy vấn Bing News AMLO và các trang chính thức khác vẫn được giữ nguyên
    assert bing_amlo in bot.STATE["health"]
    assert "https://www.mfa.go.th/en/content-category/press-release" in bot.STATE["resolved"]


def test_amlo_remains_trusted_and_covered_by_search_queries():
    assert bot.trusted("amlo.go.th") is True
    en = sources.TOPICS["campuchia"]["gnews_en"]
    th = sources.TOPICS["campuchia"]["gnews_th"]
    assert "AMLO Thailand Cambodia" in en
    assert any("site:amlo.go.th" in q for q in en)
    assert "ปปง. กัมพูชา" in th
    assert any("site:amlo.go.th" in q for q in th)

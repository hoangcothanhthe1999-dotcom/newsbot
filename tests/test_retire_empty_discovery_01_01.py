"""Hồi quy 01/01/2027 (25/12-5): không kích hoạt nguồn tự tìm trả 0 bài (cpall.co.th)
và tự động gỡ nguồn đang active nhưng trả 0 bài liên tục qua nhiều phiên.
"""
import time

import bot


def test_digest_and_probe_reject_zero_item_rss_publisher(monkeypatch):
    now = 1_800_000_000.0
    home_digest = "https://cpall.co.th/"
    rss_digest = "https://www.cpall.co.th/home/feed/"
    monkeypatch.setitem(bot.STATE, "discovery_publishers", {})
    monkeypatch.setitem(bot.STATE, "discovery_publisher_probes", [])
    monkeypatch.setitem(bot.STATE, "health", {})
    monkeypatch.setitem(bot.STATE, "resolved", {})
    monkeypatch.setattr(bot, "save_state", lambda: None)
    monkeypatch.setattr(bot, "public_url_ok", lambda _u: True)

    def fake_empty_fetch(url):
        bot.STATE["resolved"][url] = {"type": "rss", "url": rss_digest, "name": "CP ALL"}
        bot.mark_ok("src:" + url, item_count=0)
        bot.mark_ok(rss_digest, item_count=0)
        return []

    monkeypatch.setattr(bot, "fetch_source", fake_empty_fetch)

    entries = [{"site": "cpall.co.th", "org": "CP ALL"}]
    bot.follow_digest_sources(entries, now=now)
    assert entries[0]["status"] == "rejected"
    assert bot.STATE["discovery_publishers"]["cpall.co.th"]["status"] == "rejected"
    assert "src:" + home_digest not in bot.discovered_publisher_urls()
    assert "src:" + home_digest not in bot.STATE["health"]

    # probe_discovery_publishers cũng không được kích hoạt nguồn trả 0 bài
    domain = "empty-feed.example"
    home_probe = f"https://{domain}/"
    bot.STATE["discovery_publishers"][domain] = {
        "status": "candidate",
        "first_seen": now - 600,
        "last_seen": now,
        "seen_ids": ["a", "b"],
        "attempts": 0,
        "next_probe": 0,
    }
    assert bot.probe_discovery_publishers({}, now=now) == 0
    assert bot.STATE["discovery_publishers"][domain]["status"] != "active"
    assert "src:" + home_probe not in bot.discovered_publisher_urls()


def test_prune_state_retires_chronically_empty_active_publisher_and_keeps_healthy(monkeypatch):
    now = time.time()
    cpall_home = "https://cpall.co.th/"
    cpall_rss = "https://www.cpall.co.th/home/feed/"
    healthy_home = "https://kh.china-embassy.gov.cn/"
    new_home = "https://brand-new.example/"

    monkeypatch.setitem(bot.STATE, "discovery_publishers", {
        "cpall.co.th": {
            "status": "active",
            "origin": "digest",
            "home_url": cpall_home,
            "resolved_type": "rss",
            "first_seen": now - 5 * 86400,
            "last_seen": now - 86400,
            "seen_ids": [],
            "attempts": 1,
        },
        "kh.china-embassy.gov.cn": {
            "status": "active",
            "origin": "digest",
            "home_url": healthy_home,
            "resolved_type": "page",
            "first_seen": now - 5 * 86400,
            "last_seen": now - 3600,
            "seen_ids": [],
            "attempts": 1,
        },
        "brand-new.example": {
            "status": "active",
            "origin": "digest",
            "home_url": new_home,
            "resolved_type": "rss",
            "first_seen": now - 600,
            "last_seen": now - 600,
            "seen_ids": [],
            "attempts": 1,
        },
    })
    monkeypatch.setitem(bot.STATE, "resolved", {
        cpall_home: {"type": "rss", "url": cpall_rss, "name": "CP ALL", "at": now - 3600},
        healthy_home: {"type": "page", "url": healthy_home, "name": "China Embassy", "at": now - 3600},
    })
    monkeypatch.setitem(bot.STATE, "health", {
        "src:" + cpall_home: {"fail": 0, "ok": 3509, "last_ok": now - 60, "last_items": 0, "last_status": "ok"},
        cpall_rss: {"fail": 0, "ok": 3509, "last_ok": now - 60, "last_items": 0, "last_status": "ok"},
        "src:" + healthy_home: {
            "fail": 0, "ok": 422, "last_ok": now - 60, "last_items": 23,
            "last_published_item": now - 3600, "last_status": "ok",
        },
        "src:" + new_home: {"fail": 0, "ok": 5, "last_ok": now - 60, "last_items": 0, "last_status": "ok"},
    })

    bot.prune_state()

    # cpall.co.th bị hạ trạng thái và dọn sạch health/resolved
    assert bot.STATE["discovery_publishers"]["cpall.co.th"]["status"] == "rejected"
    assert "src:" + cpall_home not in bot.discovered_publisher_urls()
    assert "src:" + cpall_home not in bot.STATE["health"]
    assert cpall_rss not in bot.STATE["health"]
    assert cpall_home not in bot.STATE["resolved"]

    # Nguồn hoạt động tốt và nguồn mới (< 20 lần quét) vẫn được giữ nguyên
    assert bot.STATE["discovery_publishers"]["kh.china-embassy.gov.cn"]["status"] == "active"
    assert "src:" + healthy_home in bot.discovered_publisher_urls()
    assert bot.STATE["discovery_publishers"]["brand-new.example"]["status"] == "active"
    assert "src:" + new_home in bot.discovered_publisher_urls()

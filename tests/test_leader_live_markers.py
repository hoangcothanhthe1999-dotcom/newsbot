"""Regression tests for leader livestream detection (FAIL -> FIX -> PASS)."""

from datetime import timezone

import filter_rules
import telegram_delivery


def test_leader_live_matches_live_stream_without_colon():
    it = {
        "id": "yt-live-1",
        "title": "Live stream - Thủ tướng Hun Manet chủ trì lễ khai mạc",
        "source": "Fresh News",
        "link": "https://www.youtube.com/watch?v=abc123XYZ00",
    }
    assert filter_rules.is_leader_live_item(it) is True


def test_leader_live_matches_youtube_live_url_without_title_marker():
    it = {
        "id": "yt-live-2",
        "title": "Thủ tướng Hun Manet chủ trì lễ khai mạc",
        "title_vi": "Thủ tướng Hun Manet chủ trì lễ khai mạc",
        "source": "Fresh News",
        "link": "https://www.youtube.com/live/abc123XYZ00",
        "ts": 1766200000,
    }
    assert filter_rules.is_leader_live_item(it) is True
    rendered = telegram_delivery.render_telegram_item(
        it,
        tags=set(),
        want_summary=False,
        item_info_fn=lambda x: {"title_vi": x["title_vi"]},
        item_tier_fn=lambda _x: 2,
        short_ago_fn=lambda _ts: "1p trước",
        is_border_fn=lambda _x: False,
        tz=timezone.utc,
    )
    assert rendered.startswith("🔴 Trực tiếp ")


def test_leader_live_still_rejects_placeholder_title():
    it = {
        "id": "yt-live-3",
        "title": "Live stream finished - Hun Manet",
        "source": "Hun Manet",
        "link": "https://www.youtube.com/live/abc123XYZ00",
    }
    assert filter_rules.is_leader_live_item(it) is False

"""Hồi quy sổ lỗi #26: en.kampucheathmey.com thuộc CAMBODIA_EN_OUTLETS và có đường bù wp-json tôn trọng robots.txt."""
import importlib
import json
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KW = "Campuchia: chính trị – quân sự – ngoại giao – kinh tế"
KX = {
    "smart": True,
    "title": "t",
    "vi": ["campuchia + chính trị"],
    "gq": [],
    "en": ["Cambodia politics"],
    "desc": "d",
    "lang": "vi",
    "native": [],
    "v": 2,
}


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_issue26")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["kx"][KW] = dict(KX)
    yield mod
    sys.path.remove(ROOT)


def test_en_kampucheathmey_not_dropped_by_smart_keyword_gate(bot_mod):
    now = 1_000_000.0
    story = {
        "id": "888bb35c",
        "title": "Angkor Recovery to Drive Tourism Growth Despite Visitor Decline, Official Says",
        "desc": "",
        "link": "https://en.kampucheathmey.com/economy/1153293/",
        "source": "Kampucheathmey Daily",
        "domain": "en.kampucheathmey.com",
        "ts": now - 600,
        "gnews": False,
        "vn": False,
        "lang": "en",
        "official": False,
    }
    assert "en.kampucheathmey.com" in bot_mod.CAMBODIA_EN_OUTLETS
    assert bot_mod.cambodia_en_outlet(story) is True
    got = bot_mod.collect_keyword(KW, {"src:https://en.kampucheathmey.com/": [story]}, now)
    assert [i["id"] for i in got] == ["888bb35c"]


def test_en_kampucheathmey_wp_json_fallback_when_rss_fails_and_obeys_robots(bot_mod, monkeypatch):
    home = "https://en.kampucheathmey.com/"
    feed_url = "https://en.kampucheathmey.com/feed/"
    wp_url = "https://en.kampucheathmey.com/wp-json/wp/v2/posts?per_page=15"
    bot_mod.STATE["resolved"][bot_mod._sk(home)] = {"type": "rss", "url": feed_url, "name": "Kampucheathmey Daily", "at": 10**12}
    bot_mod._feed_cache.clear()

    def failing_fetch_feed(_url):
        bot_mod.mark_fail(feed_url, "HTTP 503")
        return []

    wp_payload = [
        {
            "link": "https://en.kampucheathmey.com/economy/1153293/",
            "title": {"rendered": "Angkor Recovery &amp; Tourism Growth"},
            "excerpt": {"rendered": "<p>Official statement on growth.</p>"},
            "date_gmt": "2026-12-15T05:00:00",
        }
    ]

    called = []

    def fake_robots_get(url, **_kw):
        called.append(url)
        assert url == wp_url
        return types.SimpleNamespace(
            status_code=200,
            text=json.dumps(wp_payload),
            content=json.dumps(wp_payload).encode("utf-8"),
        )

    monkeypatch.setattr(bot_mod, "fetch_feed", failing_fetch_feed)
    monkeypatch.setattr(bot_mod, "robots_allows", lambda _u: True)
    monkeypatch.setattr(bot_mod, "robots_get", fake_robots_get)

    items = bot_mod.fetch_source(home, "Kampucheathmey Daily", allow_fallback=False)
    assert called == [wp_url]
    assert len(items) == 1
    assert items[0]["title"] == "Angkor Recovery & Tourism Growth"

    # Nếu robots.txt cấm endpoint wp-json thì tuyệt đối không gọi wp-json.
    bot_mod._feed_cache.clear()
    called.clear()
    monkeypatch.setattr(bot_mod, "robots_allows", lambda u: "wp-json" not in u)
    assert bot_mod._fetch_wp_json_backup(home, "Kampucheathmey Daily") == []
    assert called == []

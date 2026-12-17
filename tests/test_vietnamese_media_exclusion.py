"""Regression tests: source domains/platforms are never denied by a global blocklist."""
import importlib
import os
import sys

import pytest

import sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    monkeypatch.delenv("TRUSTED_ONLY", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


@pytest.mark.parametrize("domain", [
    "publisher-not-on-allowlist.example",
    "youtube.com",
    "facebook.com",
    "x.com",
    "tiktok.com",
    "news.google.com",
    "baomoi.com",
    "vnexpress.net",
    "mofa.gov.vn",
])
def test_scope_does_not_block_any_domain_or_platform(bot, domain):
    item = {"domain": domain, "vn": domain.endswith(".vn"), "gnews": True}
    assert bot.scope_ok(item, {"vn": True, "intl": True, "trusted": True}) is True
    assert bot.scope_ok(item, {"vn": True, "intl": True, "trusted": False}) is True


def test_unknown_source_is_not_required_to_be_trusted(bot):
    item = {"domain": "new-independent-outlet.example", "vn": False, "gnews": True}
    assert bot.scope_ok(item, {"vn": True, "intl": True}) is True


def test_user_geographic_scope_toggle_remains_available(bot):
    domestic = {"domain": "publisher.vn", "vn": True, "gnews": True}
    international = {"domain": "publisher.example", "vn": False, "gnews": True}
    assert bot.scope_ok(domestic, {"vn": False, "intl": True}) is False
    assert bot.scope_ok(international, {"vn": True, "intl": False}) is False


def test_global_domain_denylist_is_removed_and_reputation_metadata_is_non_blocking(bot):
    assert not hasattr(sources, "BLOCK_DOMAINS")
    assert hasattr(sources, "TRUSTED_DOMAINS")
    item = {"domain": "unknown-publisher.example", "vn": False, "gnews": True}
    assert bot.scope_ok(item, {"vn": True, "intl": True, "trusted": True}) is True

def test_mbc_youtube_feed_passes_topic_filter_and_event_dedupe_still_works(bot, monkeypatch):
    now = 1_800_000_000
    yt_feed = "https://www.youtube.com/feeds/videos.xml?channel_id=UCvB3ZkjUpbYsHXYr6z0WSQA"
    assert yt_feed not in sources.TOPICS["campuchia"]["filtered_feeds"]
    feed = sources.TOPICS["campuchia"]["filtered_feeds"][0]
    assert "캄보디아" in sources.TOPICS["campuchia"]["filter"]

    story = {
        "id": "mbc-video-1",
        "title": "한국인 범죄 집중 단속… 캄보디아 김창룡 대사, 온라인 스캠 성과 보고",
        "desc": "캄보디아 주재 김창룡 대사가 온라인 스캠 대응 성과를 보고했다.",
        "domain": "youtube.com",
        "source": "MBC Gangwon Yeongdong",
        "link": "https://www.youtube.com/watch?v=example",
        "ts": now,
        "vn": False,
        "gnews": False,
        "lang": "ko",
    }
    monkeypatch.setattr(bot, "eff_topics", lambda _chat: ["campuchia"])
    chat = {
        "scope": {"vn": True, "intl": True, "trusted": True},
        "langs": [],
        "keywords": [],
        "sources": [],
    }

    subscriptions = bot.chat_subs(chat, {feed: [story]}, now=now)
    assert subscriptions[0][2] == [story]

    unrelated = {
        **story,
        "id": "mbc-local-news",
        "title": "강릉시 도로 보수 공사와 지역 행사 안내",
        "desc": "지역 생활 뉴스",
    }
    assert bot.collect_topic("campuchia", {feed: [unrelated]}, now) == []

    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, _review=None: (entries, []))
    monkeypatch.setattr(bot, "ai_dedupe", lambda entries, _recent, history=(): (entries, []))
    state = {"_id": "test", "titles": [], "sent": {}}
    first = bot.filter_new(state, {}, [(story, {"t:campuchia"})], now)
    assert len(first) == 1

    state["titles"] = [[list(bot.title_tokens(story["title"])), now, story["title"]]]
    duplicate = {**story, "id": "mbc-video-duplicate"}
    second = bot.filter_new(state, {}, [(duplicate, {"t:campuchia"})], now + 1)
    assert second == []
    assert state["sent"]["mbc-video-duplicate"] == now + 1


def test_custom_source_receive_all_is_not_hard_blocked_by_domain(bot, monkeypatch):
    url = "https://vnexpress.net/rss"
    item = {"domain": "vnexpress.net", "vn": True, "title": "Cambodia border report"}
    monkeypatch.setattr(bot, "eff_topics", lambda _c: [])
    monkeypatch.setattr(bot, "fresh", lambda _item, _now, _max_age=None: True)
    chat = {
        "langs": [],
        "scope": {"vn": False, "intl": False, "trusted": True},
        "keywords": [],
        "sources": [{"url": url, "name": "Custom source", "all": True}],
    }

    subs = bot.chat_subs(chat, {"src:" + url: [item]}, now=1_800_000_000)

    assert len(subs) == 1
    assert subs[0][2] == [item]

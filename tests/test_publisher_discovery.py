"""Tests for bounded publisher discovery; all network access is mocked."""
import importlib
import os
import sys

import pytest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_publisher")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    mod.STATE["discovery_publishers"] = {}
    mod.STATE["discovery_publisher_probes"] = []
    yield mod
    sys.path.remove(ROOT)


def _item(domain, slug, item_id=None):
    link = f"https://{domain}/{slug}"
    return {
        "id": item_id or slug,
        "title": "Cambodia policy development",
        "link": link,
        "domain": domain,
        "desc": "",
        "ts": 1_800_000_000,
        "vn": False,
        "lang": "en",
    }


def test_discovery_observes_only_new_non_vietnamese_publisher_domains(bot):
    urls = bot.global_discovery_urls("campuchia")
    fetched = {urls[-1]: [
        _item("publisher-one.example", "a"),
        _item("publisher-one.example", "b"),
        _item("vnexpress.net", "story"),
        _item("baomoi.com", "story"),
        _item("facebook.com", "post"),
        _item("google.com", "news"),
        _item("not-a-domain", "bad"),
    ]}

    bot.observe_discovery_publishers(fetched, now=1_800_000_000)

    registry = bot.STATE["discovery_publishers"]
    assert set(registry) == {"publisher-one.example"}
    assert len(registry["publisher-one.example"]["seen_ids"]) == 2
    assert registry["publisher-one.example"]["status"] == "candidate"


def test_discovery_requires_two_distinct_articles_and_minimum_age(bot, monkeypatch):
    home = "https://publisher-two.example/"
    now = 1_800_000_000
    bot.STATE["discovery_publishers"]["publisher-two.example"] = {
        "status": "candidate",
        "first_seen": now,
        "last_seen": now,
        "seen_ids": ["article-1"],
        "attempts": 0,
        "next_probe": 0,
    }
    calls = []
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: calls.append("dns") or True)
    monkeypatch.setattr(bot, "fetch_source", lambda _url: calls.append("fetch") or [])

    assert bot.probe_discovery_publishers({}, now=now + 600) == 0
    assert calls == []

    bot.STATE["discovery_publishers"]["publisher-two.example"]["seen_ids"].append("article-2")
    assert bot.probe_discovery_publishers({}, now=now + 100) == 0
    assert calls == []


def test_discovery_activates_only_after_public_site_and_source_resolution(bot, monkeypatch):
    now = 1_800_000_000
    domain = "publisher-three.example"
    home = f"https://{domain}/"
    bot.STATE["discovery_publishers"][domain] = {
        "status": "candidate",
        "first_seen": now - 600,
        "last_seen": now,
        "seen_ids": ["article-1", "article-2"],
        "attempts": 0,
        "next_probe": 0,
    }
    expected = [_item(domain, "latest")]
    monkeypatch.setattr(bot, "public_url_ok", lambda url: url == home)

    def fake_fetch(url):
        assert url == home
        bot.STATE["resolved"][home] = {"type": "rss", "url": home, "name": "Publisher Three"}
        bot.mark_ok("src:" + home, item_count=1)
        return expected

    monkeypatch.setattr(bot, "fetch_source", fake_fetch)
    fetched = {}

    assert bot.probe_discovery_publishers(fetched, now=now) == 1
    assert bot.STATE["discovery_publishers"][domain]["status"] == "active"
    assert fetched["src:" + home] == expected
    assert "src:" + home in bot.topic_feeds("campuchia", intl=True)
    assert "src:" + home not in bot.topic_feeds("campuchia", intl=False)


def test_discovery_rejects_non_public_dns_without_fetching(bot, monkeypatch):
    now = 1_800_000_000
    domain = "private-target.example"
    bot.STATE["discovery_publishers"][domain] = {
        "status": "candidate", "first_seen": now - 600, "last_seen": now,
        "seen_ids": ["a", "b"], "attempts": 0, "next_probe": 0,
    }
    calls = []
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: False)
    monkeypatch.setattr(bot, "fetch_source", lambda _url: calls.append(1) or [])

    assert bot.probe_discovery_publishers({}, now=now) == 0
    assert calls == []
    assert bot.STATE["discovery_publishers"][domain]["status"] == "rejected"


def test_discovery_enforces_three_probe_hourly_limit(bot, monkeypatch):
    now = 1_800_000_000
    bot.STATE["discovery_publisher_probes"] = [now - 10, now - 20, now - 30]
    bot.STATE["discovery_publishers"]["publisher-four.example"] = {
        "status": "candidate", "first_seen": now - 600, "last_seen": now,
        "seen_ids": ["a", "b"], "attempts": 0, "next_probe": 0,
    }
    calls = []
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: calls.append("dns") or True)
    monkeypatch.setattr(bot, "fetch_source", lambda _url: calls.append("fetch") or [])

    assert bot.probe_discovery_publishers({}, now=now) == 0
    assert calls == []


def test_discovery_probes_at_most_one_candidate_per_cycle(bot, monkeypatch):
    now = 1_800_000_000
    for domain in ("publisher-five.example", "publisher-six.example"):
        bot.STATE["discovery_publishers"][domain] = {
            "status": "candidate", "first_seen": now - 600, "last_seen": now,
            "seen_ids": ["a", "b"], "attempts": 0, "next_probe": 0,
        }
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)

    def fake_fetch(url):
        bot.STATE["resolved"][url] = {"type": "rss", "url": url, "name": "Test"}
        bot.mark_ok("src:" + url, item_count=0)
        return []

    monkeypatch.setattr(bot, "fetch_source", fake_fetch)

    assert bot.probe_discovery_publishers({}, now=now) == 1
    assert sum(r["status"] == "active" for r in bot.STATE["discovery_publishers"].values()) == 1
    assert len(bot.STATE["discovery_publisher_probes"]) == 1


def test_discovery_prunes_expired_registry_and_caps_size(bot):
    now = bot.time.time()
    bot.STATE["discovery_publishers"] = {
        "old-candidate.example": {
            "status": "candidate", "first_seen": now - 40 * 86400,
            "last_seen": now - 40 * 86400, "seen_ids": [],
        },
        **{
            f"publisher-{i}.example": {
                "status": "candidate", "first_seen": now, "last_seen": now,
                "seen_ids": [str(i)],
            }
            for i in range(bot.DISCOVERY_PUBLISHER_MAX_TRACKED + 10)
        },
    }

    bot.prune_state()

    assert "old-candidate.example" not in bot.STATE["discovery_publishers"]
    assert len(bot.STATE["discovery_publishers"]) <= bot.DISCOVERY_PUBLISHER_MAX_TRACKED

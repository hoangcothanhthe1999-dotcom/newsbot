"""Tests for bounded publisher discovery; all network access is mocked."""
import importlib
import json
import os
import sys
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE")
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

    bot.observe_discovery_publishers(fetched, {"a", "b"}, now=1_800_000_000)

    registry = bot.STATE["discovery_publishers"]
    assert set(registry) == {"publisher-one.example"}
    assert len(registry["publisher-one.example"]["seen_ids"]) == 2
    assert registry["publisher-one.example"]["status"] == "candidate"


def test_discovery_requires_two_distinct_articles_and_minimum_age(bot, monkeypatch):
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
        bot.STATE["resolved"][home] = vars(SimpleNamespace(type="rss", url=home, name="Publisher Three"))
        bot.mark_ok("src:" + home, item_count=1)
        return expected

    monkeypatch.setattr(bot, "fetch_source", fake_fetch)
    fetched = {}

    assert bot.probe_discovery_publishers(fetched, now=now) == 1
    assert bot.STATE["discovery_publishers"][domain]["status"] == "active"
    assert fetched["src:" + home] == expected
    assert "src:" + home in bot.topic_feeds("campuchia")
    assert "src:" + home not in bot.topic_urls("campuchia", intl=False)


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
        bot.mark_ok("src:" + url, item_count=1)
        return [_item("publisher-five.example", "latest")]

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


def test_active_publishers_are_excluded_when_international_scope_is_off(bot):
    home = "https://publisher-scope.example/"
    bot.STATE["discovery_publishers"]["publisher-scope.example"] = {
        "status": "active", "home_url": home, "source_name": "Publisher Scope",
        "first_seen": bot.time.time(), "last_seen": bot.time.time(), "seen_ids": ["a", "b"],
    }

    assert "src:" + home in bot.topic_urls("campuchia", intl=True)
    assert "src:" + home not in bot.topic_urls("campuchia", intl=False)
    assert "src:" + home not in bot.topic_urls("anninh_khuvuc", intl=True)


def test_active_publishers_are_in_source_health_inventory(bot):
    home = "https://publisher-health.example/"
    bot.STATE["discovery_publishers"]["publisher-health.example"] = {
        "status": "active", "home_url": home, "source_name": "Publisher Health",
        "first_seen": bot.time.time(), "last_seen": bot.time.time(), "seen_ids": ["a", "b"],
    }

    row = bot.source_health_inventory()["src:" + home]
    assert row["kind"] == "discovered_source"
    assert row["label"] == "Publisher Health"


def test_blocked_publisher_can_be_reconsidered_after_cooldown(bot):
    now = 1_800_000_000
    domain = "publisher-retry.example"
    bot.STATE["discovery_publishers"][domain] = {
        "status": "blocked", "first_seen": now - 600, "last_seen": now - 100,
        "seen_ids": ["a", "b"], "attempts": 1, "next_probe": now - 1,
    }
    url = bot.global_discovery_urls("campuchia")[-1]
    bot.observe_discovery_publishers({url: [_item(domain, "c")]}, {"c"}, now=now)

    assert bot.STATE["discovery_publishers"][domain]["status"] == "candidate"
    assert len(bot.STATE["discovery_publishers"][domain]["seen_ids"]) == 3


def test_active_publisher_limit_prevents_more_probes(bot, monkeypatch):
    now = 1_800_000_000
    for i in range(bot.DISCOVERY_PUBLISHER_MAX_ACTIVE):
        domain = f"active-{i}.example"
        bot.STATE["discovery_publishers"][domain] = {
            "status": "active", "home_url": f"https://{domain}/",
            "first_seen": now - 600, "last_seen": now, "seen_ids": ["a", "b"],
        }
    bot.STATE["discovery_publishers"]["publisher-overflow.example"] = {
        "status": "candidate", "first_seen": now - 600, "last_seen": now,
        "seen_ids": ["a", "b"], "attempts": 0, "next_probe": 0,
    }
    calls = []
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: calls.append(1) or True)

    assert bot.probe_discovery_publishers({}, now=now) == 0
    assert calls == []


def test_collect_topic_does_not_leak_discovered_publisher_into_local_only_scope(bot):
    now = bot.time.time()
    home = "https://publisher-private-scope.example/"
    bot.STATE["discovery_publishers"]["publisher-private-scope.example"] = {
        "status": "active", "home_url": home, "source_name": "Publisher",
        "first_seen": now, "last_seen": now, "seen_ids": ["a", "b"],
    }
    item = _item("publisher-private-scope.example", "story")
    item["ts"] = now - 60
    fetched = {"src:" + home: [item]}

    assert bot.collect_topic("campuchia", fetched, now, intl=True) == [item]
    assert bot.collect_topic("campuchia", fetched, now, intl=False) == []


def test_stale_active_publisher_is_not_polled_after_thirty_days(bot):
    home = "https://publisher-stale.example/"
    bot.STATE["discovery_publishers"]["publisher-stale.example"] = {
        "status": "active", "home_url": home, "source_name": "Stale Publisher",
        "first_seen": bot.time.time() - 40 * 86400,
        "last_seen": bot.time.time() - 40 * 86400, "seen_ids": ["a", "b"],
    }

    assert "src:" + home not in bot.topic_urls("campuchia", intl=True)


def test_load_state_sanitizes_publisher_registry_fields(bot, monkeypatch, tmp_path):
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps({
        "discovery_publishers": {
            "publisher-state.example": {"seen_ids": [1, None, "article-2"]},
        },
        "discovery_publisher_probes": "invalid",
    }), encoding="utf-8")
    monkeypatch.setattr(bot, "STATE_FILE", str(state_file))

    state = bot.load_state()

    assert state["discovery_publishers"]["publisher-state.example"]["seen_ids"] == ["1", "article-2"]
    assert state["discovery_publisher_probes"] == []


def test_global_discovery_results_are_not_shared_with_local_only_scope(bot, monkeypatch):
    now = bot.time.time()
    item = _item("discovery-only.example", "story")
    item["ts"] = now - 60
    monkeypatch.setattr(bot, "topic_feeds", lambda _key: [])
    monkeypatch.setattr(bot, "topic_gnews", lambda _key, _intl=True: [])
    monkeypatch.setattr(bot, "global_discovery_urls", lambda _key: ["gdelt:cambodia"])
    fetched = {"gdelt:cambodia": [item]}

    assert bot.collect_topic("campuchia", fetched, now, intl=True) == [item]
    assert bot.collect_topic("campuchia", fetched, now, intl=False) == []


def test_discovery_does_not_activate_when_robots_blocks_publisher(bot, monkeypatch):
    now = 1_800_000_000
    domain = "robots-blocked.example"
    home = f"https://{domain}/"
    bot.STATE["discovery_publishers"][domain] = {
        "status": "candidate", "first_seen": now - 600, "last_seen": now,
        "seen_ids": ["article-1", "article-2"], "attempts": 0, "next_probe": 0,
    }
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: True)

    def blocked_fetch(_url):
        bot.mark_fail("src:" + home, "robots.txt không cho phép theo dõi")
        return []

    monkeypatch.setattr(bot, "fetch_source", blocked_fetch)

    assert bot.probe_discovery_publishers({}, now=now) == 0
    record = bot.STATE["discovery_publishers"][domain]
    assert record["status"] == "blocked"
    assert record["next_probe"] >= now + 7 * 3600
    assert "src:" + home not in bot.discovered_publisher_urls()


def test_collect_topic_respects_international_gnews_scope(bot, monkeypatch):
    now = bot.time.time()
    item = _item("international-only.example", "story")
    item["ts"] = now - 60
    intl_url = bot.gnews_url("Cambodia policy", "en")
    monkeypatch.setattr(bot, "topic_feeds", lambda _key: [])
    monkeypatch.setattr(bot, "topic_gnews", lambda _key, intl=True: [intl_url] if intl else [])
    monkeypatch.setattr(bot, "topic_gnews_queries", lambda _topic, intl=True: [("Cambodia policy", "en")] if intl else [])
    monkeypatch.setattr(bot, "global_discovery_urls", lambda _key: [])
    fetched = {intl_url: [item]}

    assert bot.collect_topic("campuchia", fetched, now, intl=True) == [item]
    assert bot.collect_topic("campuchia", fetched, now, intl=False) == []


def test_discovery_ignores_publishers_without_ai_approved_stories(bot):
    url = bot.global_discovery_urls("campuchia")[-1]
    fetched = {url: [
        _item("irrelevant-publisher.example", "irrelevant-1"),
        _item("irrelevant-publisher.example", "irrelevant-2"),
        _item("relevant-publisher.example", "relevant-1"),
        _item("relevant-publisher.example", "relevant-2"),
    ]}

    bot.observe_discovery_publishers(
        fetched, {"relevant-1", "relevant-2"}, now=1_800_000_000
    )

    assert set(bot.STATE["discovery_publishers"]) == {"relevant-publisher.example"}


def test_digest_source_checked_and_followed_without_approval(bot, monkeypatch):
    now = 1_800_000_000
    home = "https://pca-cpa.org/"
    monkeypatch.setattr(bot, "public_url_ok", lambda url: url == home)

    def fake_fetch(url):
        bot.STATE["resolved"][home] = vars(SimpleNamespace(type="rss", url=home, name="PCA"))
        bot.mark_ok("src:" + home, item_count=1)
        return [_item("pca-cpa.org", "news")]

    monkeypatch.setattr(bot, "fetch_source", fake_fetch)
    entries = [{"site": "pca-cpa.org", "org": "Tòa Trọng tài Thường trực"}]
    bot.follow_digest_sources(entries, now=now)
    assert entries[0]["status"] == "added"
    rec = bot.STATE["discovery_publishers"]["pca-cpa.org"]
    assert rec["status"] == "active" and rec["origin"] == "digest"
    assert "src:" + home in bot.discovered_publisher_urls()


def test_digest_source_rejected_with_reason_and_not_refetched(bot, monkeypatch):
    now = 1_800_000_000
    calls = []
    monkeypatch.setattr(bot, "public_url_ok", lambda _url: False)
    monkeypatch.setattr(bot, "fetch_source", lambda _url: calls.append(1) or [])
    entries = [{"site": "fake-org.example", "org": "X"}]
    bot.follow_digest_sources(entries, now=now)
    assert entries[0]["status"] == "rejected" and "tên miền" in entries[0]["why"]
    assert bot.STATE["discovery_publishers"]["fake-org.example"]["status"] == "rejected"
    again = [{"site": "fake-org.example", "org": "X"}]
    bot.follow_digest_sources(again, now=now + 3600)
    assert again[0]["status"] == "rejected" and calls == []


def test_digest_source_social_site_not_followed(bot, monkeypatch):
    monkeypatch.setattr(bot, "fetch_source", lambda _url: pytest.fail("không được tải"))
    entries = [{"site": "facebook.com", "org": "X"}]
    bot.follow_digest_sources(entries, now=1_800_000_000)
    assert entries[0]["status"] == "rejected"
    assert "facebook.com" not in bot.STATE["discovery_publishers"]

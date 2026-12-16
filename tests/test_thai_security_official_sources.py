"""Regression tests for newly onboarded Thai security and law-enforcement sources."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SOURCES = [
    ("nsc.go.th", "https://www.nsc.go.th/"),
    ("dsi.go.th", "https://www.dsi.go.th/en"),
    ("amlo.go.th", "https://www.amlo.go.th/index.php/th/news"),
    ("royalthaipolice.go.th", "https://royalthaipolice.go.th/th/main"),
    ("oncb.go.th", "https://www.oncb.go.th/information-news"),
]
# All five are trusted for search provenance; only the three in DIRECT_SOURCES are polled after robots/parser verification.


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    # Set STATE_FILE before import so tests never read the committed runtime state.
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def item(title, domain):
    return {
        "id": "thai-security-source-case",
        "title": title,
        "desc": "",
        "link": f"https://{domain}/story",
        "source": "Official Thai agency",
        "domain": domain,
        "ts": 1_795_000_000,
        "gnews": False,
        "vn": False,
        "lang": "en",
        "official": False,
    }


DIRECT_SOURCES = [
    ("amlo.go.th", "https://www.amlo.go.th/index.php/th/news"),
    ("royalthaipolice.go.th", "https://royalthaipolice.go.th/th/main"),
    ("oncb.go.th", "https://www.oncb.go.th/information-news"),
]
SEARCH_ONLY_SOURCES = [
    ("nsc.go.th", "https://www.nsc.go.th/"),
    ("dsi.go.th", "https://www.dsi.go.th/en"),
]


@pytest.mark.parametrize(("domain", "url"), DIRECT_SOURCES)
def test_verified_thai_security_sources_are_trusted_and_directly_polled(bot, domain, url):
    story = item("Official agency reports Cambodia border security cooperation", domain)
    assert bot.item_tier(story) == 1
    assert bot.trusted(domain) is True
    assert bot.hard_official(story) is False
    assert any(source.get("url") == url for source in bot.OFFICIAL_SITES)
    assert "src:" + url in bot.topic_feeds("campuchia")


@pytest.mark.parametrize(("domain", "url"), SEARCH_ONLY_SOURCES)
def test_unverified_thai_security_sources_are_trusted_but_not_directly_polled(bot, domain, url):
    story = item("Official agency reports Cambodia border security cooperation", domain)
    assert bot.item_tier(story) == 1
    assert bot.trusted(domain) is True
    assert bot.hard_official(story) is False
    assert not any(domain in source.get("url", "") for source in bot.OFFICIAL_SITES)
    assert not any(domain in feed for feed in bot.topic_feeds("campuchia"))


def test_nsc_is_trusted_for_search_results_but_not_directly_polled_until_verified(bot):
    story = item("Thailand NSC discusses Cambodia-Thailand border security and cross-border crime", "nsc.go.th")
    assert bot.item_tier(story) == 1
    assert bot.trusted("nsc.go.th") is True
    assert bot.fallback_ok(story) is True
    assert not any("nsc.go.th" in source.get("url", "") for source in bot.OFFICIAL_SITES)


@pytest.mark.parametrize(("domain", "title"), [
    ("nsc.go.th", "Thailand NSC discusses Cambodia-Thailand border security and cross-border crime"),
    ("dsi.go.th", "DSI investigates Cambodian-linked transnational scam network"),
    ("amlo.go.th", "AMLO freezes assets linked to Cambodian scam network and money laundering"),
    ("royalthaipolice.go.th", "Royal Thai Police dismantles Cambodia-linked online scam network"),
    ("oncb.go.th", "ONCB and Cambodian authorities coordinate on cross-border narcotics trafficking policy"),
])
def test_thai_security_sources_keep_cambodia_related_priority_stories_in_fallback(bot, domain, title):
    assert bot.fallback_ok(item(title, domain)) is True


@pytest.mark.parametrize("domain", [source[0] for source in SOURCES])
def test_thai_security_sources_do_not_auto_keep_unrelated_local_notices(bot, domain):
    story = item("Agency announces routine internal staff sports day and annual ceremony", domain)
    assert bot.item_tier(story) == 1
    assert bot.hard_official(story) is False
    assert bot.fallback_ok(story) is False


@pytest.mark.parametrize("domain", [source[0] for source in SOURCES])
def test_thai_security_domain_spoofing_is_not_official_or_trusted(bot, domain):
    for spoofed in (f"{domain}.attacker.com", f"attacker-{domain}", f"fake{domain}"):
        story = item("Agency reports Cambodia border security deployment", spoofed)
        assert bot.item_tier(story) == 3
        assert bot.trusted(spoofed) is False
        assert bot.hard_official(story) is False
        # Content relevance may still pass fallback; the spoofed host must not gain official trust.


@pytest.mark.parametrize("bad_domain", [None, 7])
def test_malformed_domain_metadata_does_not_raise_or_gain_trust(bot, bad_domain):
    story = item("Routine internal staff procedure announcement", "nsc.go.th")
    story["domain"] = bad_domain
    story["link"] = "not a valid URL"
    assert bot.item_tier(story) == 3
    assert bot.trusted(bad_domain) is False
    assert bot.hard_official(story) is False
    assert bot.fallback_ok(story) is False


def test_missing_domain_metadata_is_safe(bot):
    story = item("Routine internal staff procedure announcement", "dsi.go.th")
    story.pop("domain")
    story["link"] = None
    assert bot.item_tier(story) == 3
    assert bot.trusted("") is False
    assert bot.hard_official(story) is False
    assert bot.fallback_ok(story) is False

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

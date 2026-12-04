"""Guard the rule that Vietnamese news media are not ingestion sources."""
import importlib
import os
import re
import sys
from urllib.parse import urlsplit

import pytest

import sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIETNAMESE_PRESS_DOMAINS = {
    "vnexpress.net",
    "tuoitre.vn",
    "thanhnien.vn",
    "vietnamnet.vn",
    "vietnamplus.vn",
    "vov.vn",
    "vna.vn",
    "dantri.com.vn",
    "laodong.vn",
    "nhandan.vn",
    "congan.com.vn",
    "baomoi.com",
    "soha.vn",
    "kenh14.vn",
    "24h.com.vn",
    "cafef.vn",
    "vietnamnews.vn",
}


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def test_known_vietnamese_press_domains_are_classified_as_vietnamese(bot):
    for domain in VIETNAMESE_PRESS_DOMAINS:
        assert bot.is_vn(domain) is True, domain


@pytest.mark.parametrize("domain", sorted(VIETNAMESE_PRESS_DOMAINS))
def test_vietnamese_press_is_hard_blocked_before_scope_ai(bot, domain):
    item = {"domain": domain, "vn": True, "gnews": True}
    assert bot.vn_press(item) is True
    assert bot.scope_ok(item, {"vn": True, "intl": True, "trusted": False}) is False


def test_all_vn_domains_including_official_sites_are_hard_blocked(bot):
    # Boss explicitly chose to exclude every .vn source, not only Vietnamese press.
    for domain in ("mofa.gov.vn", "mod.gov.vn", "baochinhphu.vn"):
        item = {"domain": domain, "vn": True, "gnews": True}
        assert bot.is_vn(domain) is True
        assert bot.vn_press(item) is True
        assert bot.scope_ok(item, {"vn": True, "intl": True, "trusted": False}) is False


def test_cambodia_topic_has_no_vietnamese_press_in_direct_feeds():
    topic = sources.TOPICS["campuchia"]
    configured = topic.get("feeds", []) + topic.get("filtered_feeds", [])
    for configured_url in configured:
        url = configured_url.removeprefix("src:")
        if not url.startswith(("http://", "https://")):
            continue
        domain = (urlsplit(url).hostname or "").lower()
        assert domain not in VIETNAMESE_PRESS_DOMAINS, (configured_url, domain)


def test_cambodia_google_news_queries_do_not_target_vietnamese_press():
    topic = sources.TOPICS["campuchia"]
    queries = []
    for key in ("gnews", "gnews_en", "gnews_th"):
        queries.extend(topic.get(key, []))
    for query in queries:
        for domain in re.findall(r"site:([a-z0-9.-]+)", query.lower()):
            assert domain not in VIETNAMESE_PRESS_DOMAINS, (query, domain)


def test_non_vn_aggregators_remain_explicitly_blocked():
    blocked = {domain.lower() for domain in sources.BLOCK_DOMAINS}
    assert {"baomoi.com", "soha.vn", "kenh14.vn", "24h.com.vn"} <= blocked



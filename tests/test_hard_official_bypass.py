"""Regression tests for conservative official-source AI bypass."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
    sys.modules.pop("bot", None)
    sys.path.remove(ROOT)


def official_item(title, desc=""):
    return {
        "id": "official-bypass-regression",
        "title": title,
        "desc": desc,
        "domain": "mfaic.gov.kh",
        "source": "Ministry of Foreign Affairs",
        "link": "https://mfaic.gov.kh/example",
    }


@pytest.mark.parametrize(
    "title",
    [
        "Samdech attends a cultural heritage ceremony in Phnom Penh",
        "Hun Manet meets a visiting delegation",
        "Senate sends a congratulatory message on Khmer wedding heritage",
        "Cambodia celebrates a national anniversary",
        "Cambodian army marks its founding anniversary",
    ],
)
def test_official_source_leadership_country_and_ceremony_words_do_not_bypass_ai(bot, title):
    item = official_item(title)
    assert bot.hard_official(item, bot.CAMBO_TAG) is False


@pytest.mark.parametrize(
    "title",
    [
        "Cambodia and Thailand discuss border demarcation and ceasefire monitoring",
        "Cambodia reports new landmine incidents along the border",
        "Cambodia responds to sanctions targeting cross-border scam networks",
    ],
)
def test_specific_border_ceasefire_and_sanctions_signals_can_bypass_ai(bot, title):
    item = official_item(title)
    assert bot.hard_official(item, bot.CAMBO_TAG) is True


def test_official_bypass_is_never_applied_to_unrelated_or_custom_tags(bot):
    item = official_item("Cambodia and Thailand discuss border demarcation")
    assert bot.hard_official(item, "🔎 Hun Sen") is False
    assert bot.hard_official(item, "another topic") is False


def test_non_official_source_never_uses_official_bypass(bot):
    item = official_item("Cambodia and Thailand discuss border demarcation")
    item["domain"] = "khmertimeskh.com"
    assert bot.hard_official(item, bot.CAMBO_TAG) is False

"""Regression tests for the approved exclusion of routine drug-enforcement reports."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def _item(title):
    return {"id": "drug-case", "title": title, "desc": "", "link": "https://example.org/story",
            "source": "Phnom Penh Post", "domain": "phnompenhpost.com", "ts": 1_795_000_000,
            "gnews": False, "vn": False, "lang": "en"}


def test_holdout_senior_police_chief_drug_bust_is_excluded(bot):
    item = _item("Senior police chief seizes 874kg of ketamine in largest drug bust")
    assert bot.is_routine_drug_enforcement(item)
    assert bot.pre_decide(bot.CAMBO_TAG, item) is False


@pytest.mark.parametrize("title", [
    "Cambodia-linked cross-border drug trafficking network dismantled",
    "Transnational drug syndicate operating across Cambodia and Thailand exposed",
    "Cambodia launches nationwide campaign against drug trafficking networks",
])
def test_cross_border_or_national_campaign_drug_news_is_not_auto_excluded(bot, title):
    assert not bot.is_routine_drug_enforcement(_item(title))


@pytest.mark.parametrize("title", [
    "Customs police seizes illegal weapons and smuggled electronics at border checkpoint",
    "Forest rangers seized illegal timber and wildlife products in protected zone",
])
def test_non_drug_seizures_are_not_classified_as_drug_enforcement(bot, title):
    assert not bot.is_routine_drug_enforcement(_item(title))


def test_routine_drug_bust_is_excluded_even_when_ai_fallback_would_keep_tier_one(bot, monkeypatch):
    item = _item("Senior police chief seizes 874kg of ketamine in largest drug bust")
    monkeypatch.setattr(bot, "item_tier", lambda _item: 1)
    assert bot.fallback_ok(item) is False


@pytest.mark.parametrize("title", [
    "Police seize ketamine as Cambodia announces a new policy to regulate its use",
    "Police seize methamphetamine as government expands addiction treatment services",
])
def test_drug_policy_and_treatment_mentions_are_not_routine_busts(bot, title):
    assert not bot.is_routine_drug_enforcement(_item(title))


def test_explicit_drug_seizure_requires_action_and_substance(bot):
    assert bot.is_routine_drug_enforcement(
        _item("Police seized 40kg of methamphetamine in provincial raid")
    )


@pytest.mark.parametrize("title", [
    "Police seize drugs under a new policy to prevent routine drug busts",
    "Police seize drugs while procedures for reporting drug cases are announced",
])
def test_drug_policy_or_procedure_noun_phrases_are_not_enforcement_actions(bot, title):
    assert not bot.is_routine_drug_enforcement(_item(title))


def test_drug_bust_headline_with_net_action_is_excluded(bot):
    assert bot.is_routine_drug_enforcement(
        _item("Drug bust nets 100kg of ketamine in provincial raid")
    )


@pytest.mark.parametrize("title", [
    "Government reviews online drug sales through the internet network",
    "Cambodia publishes a report on drug networks and internet access",
])
def test_internet_and_network_substrings_are_not_enforcement_actions(bot, title):
    assert not bot.is_routine_drug_enforcement(_item(title))


@pytest.mark.parametrize(
    "title",
    [
        "Police dismantle drug syndicates in Phnom Penh, arrest 10 and seize 2kg of methamphetamine",
        "Police arrest 12 and seize heroin in raids on drug cartels operating in Cambodia",
        "Hun Manet launches national campaigns against drugs; police arrested 900 and seized 4 tonnes of meth",
    ],
)
def test_plural_organized_crime_and_national_campaign_exceptions_are_preserved(bot, title):
    assert not bot.is_routine_drug_enforcement(_item(title))


def test_amended_law_on_drug_control_is_preserved(bot):
    story = _item("Police arrest suspects as amended Law on Drug Control takes effect")
    assert not bot.is_routine_drug_enforcement(story)


@pytest.mark.parametrize(
    "description",
    [
        "សូមអគុណគោលនយោបាយថ្មីស្តីពីការគ្រប់គ្រងគ្រឿងញៀនសម្រាប់សិស្ស",
        "นโยบายยาเสพติดและการบำบัดยาเสพติดสำหรับผู้ป่วย",
        "关于禁毒政策以及戒毒康复的最新措施",
    ],
)
def test_non_english_policy_phrases_embedded_in_native_script_are_detected(bot, description):
    story = _item("Police seize ketamine in a routine operation")
    story["desc"] = description
    assert not bot.is_routine_drug_enforcement(story)


def test_law_enforcement_phrase_does_not_exempt_a_routine_drug_bust(bot):
    story = _item("Police seize 20kg of ketamine in routine operation")
    story["desc"] = "Law enforcement officers said the operation followed existing law."
    assert bot.is_routine_drug_enforcement(story)


@pytest.mark.parametrize("title", [
    "Government proposes new regulations on drug arrests",
    "Cambodia reviews rules governing drug raids",
    "Police seize narcotics as new guidelines on enforcement are announced",
])
def test_contextual_law_and_policy_phrases_are_preserved(bot, title):
    assert not bot.is_routine_drug_enforcement(_item(title))


def test_khmer_policy_exception_is_preserved(bot):
    story = _item("Police seize ketamine in a routine operation")
    story["desc"] = "គោលនយោបាយថ្មីស្តីពីការគ្រប់គ្រងគ្រឿងញៀន"
    assert not bot.is_routine_drug_enforcement(story)


def test_thai_drug_policy_exception_is_preserved(bot):
    story = _item("Police seize methamphetamine in a routine operation")
    story["desc"] = "นโยบายยาเสพติดและการบำบัดยาเสพติด"
    assert not bot.is_routine_drug_enforcement(story)


def test_chinese_drug_policy_exception_is_preserved(bot):
    story = _item("Police seize ketamine in a routine operation")
    story["desc"] = "禁毒政策和戒毒康复"
    assert not bot.is_routine_drug_enforcement(story)


def test_medical_checkup_does_not_exempt_a_routine_drug_bust(bot):
    story = _item("Police seize 20kg of ketamine in routine operation")
    story["desc"] = "The suspect was taken to hospital for a medical checkup."
    assert bot.is_routine_drug_enforcement(story)


def test_new_legislation_on_narcotics_is_preserved(bot):
    story = _item(
        "Police seize ketamine as parliament passes new legislation on narcotics control"
    )
    assert not bot.is_routine_drug_enforcement(story)


@pytest.mark.parametrize(
    "description",
    [
        "គោលនយោបាយរបស់អាជ្ញាធរត្រូវបានពិនិត្យឡើងវិញ",
        "យុទ្ធសាស្ត្ររបស់អាជ្ញាធរត្រូវបានប្រកាស",
    ],
)
def test_generic_khmer_policy_or_strategy_words_do_not_exempt_a_drug_bust(
    bot, description
):
    story = _item("Police seize ketamine in a routine operation")
    story["desc"] = description
    assert bot.is_routine_drug_enforcement(story)


@pytest.mark.parametrize("description", ["政府出台新法", "地方政府发布新规"])
def test_generic_chinese_law_words_do_not_exempt_a_drug_bust(bot, description):
    story = _item("Police seize ketamine in a routine operation")
    story["desc"] = description
    assert bot.is_routine_drug_enforcement(story)


def test_generic_thai_new_law_phrase_does_not_exempt_a_drug_bust(bot):
    story = _item("Police seize ketamine in a routine operation")
    story["desc"] = "รัฐบาลประกาศกฎหมายใหม่"
    assert bot.is_routine_drug_enforcement(story)



def test_generic_public_health_or_health_policy_text_does_not_exempt_a_drug_bust(bot):
    story = _item("Police seize 20kg of ketamine in routine operation")
    story["desc"] = (
        "Officials described the operation as a public health measure and a general health policy effort."
    )
    assert bot.is_routine_drug_enforcement(story)


def test_new_policy_word_boundary_does_not_match_new_policymaker(bot):
    story = _item("Police seize 20kg of ketamine in routine operation")
    story["desc"] = "The ministry appointed a new policymaker after the operation."
    assert bot.is_routine_drug_enforcement(story)


@pytest.mark.parametrize(
    "description",
    [
        "prefixxគោលនយោបាយថ្មីស្តីពីការគ្រប់គ្រងគ្រឿងញៀនsuffixy",
        "prefixxนโยบายยาเสพติดและการบำบัดยาเสพติดsuffixy",
        "prefixx禁毒政策和戒毒康复suffixy",
    ],
)
def test_embedded_non_english_policy_phrases_are_detected_without_spaces(bot, description):
    story = _item("Police seize ketamine in a routine operation")
    story["desc"] = description
    assert not bot.is_routine_drug_enforcement(story)

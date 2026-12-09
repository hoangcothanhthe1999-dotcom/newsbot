"""fallback_decision: KEEP/REVIEW/DROP khi AI không khả dụng; fallback_ok (bool) không đổi."""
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
    sys.path.remove(ROOT)


def item(title, desc=""):
    return {"title": title, "desc": desc, "domain": "", "source": "", "official": False}


@pytest.mark.parametrize("title", ["Powerful storm damages homes in Kampong Speu", "Powell remarks lift dollar",
                                   "Empowered women entrepreneurs showcase products"])
def test_pow_substring_is_not_a_signal(bot, title):
    it = item(title)
    assert bot.fallback_ok(it) is False
    assert bot.fallback_decision(it) == "DROP"


@pytest.mark.parametrize("title", ["Cambodian POWs freed in exchange, ministry confirms",
                                   "Cambodia seeks return of prisoners of war"])
def test_pow_word_is_still_a_signal(bot, title):
    assert bot.fallback_ok(item(title)) is True


@pytest.mark.parametrize("title", ["Troops moved overnight, sources say", "Border situation update",
                                   "ការដាក់ពង្រាយទាហានបន្ថែមនៅតំបន់ព្រំដែន"])
def test_ambiguous_protected_signal_goes_to_review_not_drop(bot, title):
    it = item(title)
    assert bot.fallback_ok(it) is False  # hợp đồng bool không đổi
    assert bot.fallback_decision(it) == "REVIEW"


def test_routine_items_stay_dropped(bot):
    for title in ("Army band performs at tourism festival in Battambang", "Annual tax filing seminar for small businesses"):
        assert bot.fallback_decision(item(title)) == "DROP"


def test_foreign_law_enforcement_is_not_routine_scam(bot):
    it = item("Cambodian police and FBI dismantle online scam network")
    assert bot.is_routine_scam_enforcement(it) is False


def test_large_counts_are_not_routine_cases(bot):
    """Regression: biểu thức đếm từng có \\b trong chuỗi raw nên không bao giờ khớp."""
    assert bot.is_routine_scam_enforcement(item("Police raid online scam compound, arrest 50 suspects")) is False
    assert bot.is_routine_trafficking_rescue(item("Police rescue 150 trafficking victims from compound in Bavet")) is False


@pytest.mark.parametrize("title", ["Sources say tanks seen moving toward frontier", "UN to survey disputed maritime area",
                                   "Thai commander says no escalation planned after meeting"])
def test_more_protected_signals_go_to_review(bot, title):
    assert bot.fallback_decision(item(title)) in ("KEEP", "REVIEW")


def test_strong_signal_not_blocked_by_routine_word(bot):
    assert bot.fallback_decision(item("Prisoners of war list exchanged, Red Cross says")) == "REVIEW"
    assert bot.fallback_decision(item("Garden festival opens near the Thai border")) == "DROP"
    assert bot.fallback_decision(item("Army band performs at tourism festival in Battambang")) == "DROP"


def test_large_rescue_goes_to_review(bot):
    assert bot.fallback_decision(item("Police free 80 migrant workers held in trafficking ring")) == "REVIEW"
    assert bot.fallback_decision(item("Woman rescued from trafficking in Kandal")) == "DROP"


def test_ceremonial_leader_goes_to_ai_not_hard_keep(bot):
    for t in ("Prime Minister Hun Manet receives Japanese ambassador on courtesy call",
              "Hun Sen recounts struggle for peace and national unity"):
        assert bot.pre_decide(bot.CAMBO_TAG, {"title": t, "desc": "", "domain": "", "official": False}) is None


def test_leader_with_strong_signal_still_kept(bot):
    it = {"title": "Hun Manet signs border ceasefire deal in Cambodia", "desc": "", "domain": "", "official": False}
    assert bot.pre_decide(bot.CAMBO_TAG, it) is True



def test_cambodian_nationals_recruited_for_russian_military_are_dropped(bot):
    it = item("Eight Cambodians identified as Russian military recruits; experts warn of deadly frontline")
    assert bot.is_foreign_military_recruitment_story(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False
    assert bot.fallback_ok(it) is False
    assert bot.fallback_decision(it) == "DROP"


def test_nepalese_foreign_military_recruitment_is_dropped_when_ai_is_unavailable(bot):
    it = item("Eight Nepalese identified as Russian military recruits on the frontline")
    assert bot.is_foreign_military_recruitment_story(it) is True
    assert bot.fallback_decision(it) == "DROP"


def test_civilian_recruitment_is_not_misclassified_as_military(bot):
    it = item("Cambodia hires 500 engineers for national infrastructure project")
    assert bot.is_foreign_military_recruitment_story(it) is False
    assert bot.pre_decide(bot.CAMBO_TAG, it) is None


def test_other_nationality_military_recruitment_is_not_this_policy_drop(bot):
    it = item("Eight French citizens recruited into Russian military units on the frontline")
    assert bot.is_foreign_military_recruitment_story(it) is False
    assert bot.pre_decide(bot.CAMBO_TAG, it) is None

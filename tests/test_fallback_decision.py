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

@pytest.mark.parametrize("title", [
    "Fed kept rates unchanged as funding costs ease",
    "World Bank grant for Kenya: skeptics question funding",
    "IMF disburses grant to Nigeria as officials kept silent on terms",
    "ADB approves $100 million loan for Nepal; officials say project kept on schedule",
])
def test_foreign_finance_and_kep_substring_do_not_trigger_cambodia(bot, title):
    assert bot.fallback_ok(item(title)) is False
    assert bot.fallback_decision(item(title)) == "DROP"


@pytest.mark.parametrize("title", [
    "Cambodian NGO funding workshop",
    "Microfinance loans for farmers in Kampong Cham",
    "Japan grant helps Kampot farmers",
])
def test_small_local_finance_items_are_not_national_development_finance(bot, title):
    assert bot.fallback_ok(item(title)) is False
    assert bot.fallback_decision(item(title)) == "DROP"


@pytest.mark.parametrize("title", [
    "ADB approves $30 million financing for safer road links in Siem Reap, Cambodia",
    "World Bank approves US$120 million development financing for Cambodia",
    "ADB អនុម័តហិរញ្ញប្បទាន ៣០លានដុល្លារ សាងសង់ផ្លូវនៅខេត្តសៀមរាប",
])
def test_large_international_development_finance_for_cambodia_is_kept(bot, title):
    assert bot.fallback_ok(item(title)) is True
    assert bot.fallback_decision(item(title)) == "KEEP"


@pytest.mark.parametrize("title", [
    "ADB Approves $30 Million Financing for Safer Road Links in Cambodia’s Siem Reap Province",
    "ADB approves concessional loan of $30 million for Siem Reap road corridor",
    "ADB អនុម័តហិរញ្ញប្បទាន ៣០លានដុល្លារ សាងសង់ផ្លូវនៅខេត្តសៀមរាប",
])
def test_cambodia_development_finance_is_kept_when_ai_is_unavailable(bot, title):
    assert bot.fallback_ok(item(title)) is True
    assert bot.fallback_decision(item(title)) == "KEEP"


def test_finance_story_without_cambodia_connection_is_not_kept(bot):
    it = item("ADB approves $30 million loan for a road project in Nepal")
    assert bot.fallback_ok(it) is False
    assert bot.fallback_decision(it) == "DROP"


def test_green_loan_golden_case_remains_dropped(bot):
    it = item("Green loan backs energy-efficient rice mill in Banteay Meanchey")
    assert bot.fallback_ok(it) is False
    assert bot.fallback_decision(it) == "DROP"


def test_world_bank_cambodia_macro_update_is_kept_when_ai_is_unavailable(bot):
    titles = [
        "World Bank: Cambodia economic growth forecast revised to 3.5% in 2026",
        "As Growth Slows, Stronger Productivity Key to Better Jobs in Cambodia",
        "ធនាគារពិភពលោក៖ កំណើនសេដ្ឋកិច្ចកម្ពុជា នៅក្នុងឆ្នាំ២០២៦ កើនត្រឹម៣.៥ភាគរយ",
    ]
    for title in titles:
        it = item(title)
        assert bot.fallback_ok(it) is True
        assert bot.fallback_decision(it) == "KEEP"


def test_world_bank_macro_update_for_another_country_is_not_kept(bot):
    titles = [
        "World Bank lowers Kenya economic growth forecast for 2026",
        "As Growth Slows, Stronger Productivity Key to Better Jobs in Kenya",
    ]
    for title in titles:
        it = item(title)
        assert bot.fallback_ok(it) is False
        assert bot.fallback_decision(it) == "DROP"



@pytest.mark.parametrize("title", [
    "柬埔寨和韩国加强合作 打击跨境网络诈骗",
    "Hun Manet meets Australian ambassador and Rio Tinto leaders to discuss mineral investment",
    "柬埔寨与重庆深化合作关系",
    "ADB and Cambodia discuss strategic infrastructure financing",
])
def test_non_english_or_non_keyword_cambodia_candidates_are_reviewed_during_ai_outage(bot, title):
    # The deterministic fallback cannot confidently classify these multilingual /
    # strategic stories, but must not discard them merely because English markers are absent.
    assert bot.fallback_decision(item(title)) in ("KEEP", "REVIEW")


@pytest.mark.parametrize("title", [
    "Powerful storm damages homes in Kampong Speu",
    "Powell remarks lift dollar",
    "Empowered women entrepreneurs showcase products",
    "Army band performs at tourism festival in Battambang",
    "Hun Manet sends congratulatory letter on National Day",
])
def test_clear_noise_and_pure_courtesy_remain_dropped_during_ai_outage(bot, title):
    assert bot.fallback_decision(item(title)) == "DROP"


def test_ai_unavailable_cambodia_candidate_is_held_for_review_not_strict_dropped(bot, monkeypatch):
    story = {
        "id": "multilingual-review-case",
        "title": "柬埔寨与重庆深化合作关系",
        "desc": "",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "official": False,
        "link": "https://example.org/story",
    }
    criterion = bot.tag_criterion(bot.CAMBO_TAG)
    monkeypatch.setattr(bot, "ai_relevant", lambda _pairs: (set(), {(story["id"], criterion)}))
    monkeypatch.setattr(bot, "note_dropped", lambda *_a, **_k: None)
    traces = []
    monkeypatch.setattr(bot, "trace", lambda stage, status, reason, it, **_kw: traces.append((stage, status, reason, it["id"])))
    review_candidates = []

    kept, dropped = bot.drop_irrelevant(
        [(story, {bot.CAMBO_TAG})],
        review_candidates=review_candidates,
    )

    assert kept == []
    assert dropped == [story]
    assert review_candidates == [(story, {bot.CAMBO_TAG}, False)]
    assert ("relevance", "passed", "ai_unavailable_review_hold", story["id"]) not in traces
    assert any(reason == "ai_unavailable_review_hold" for _stage, _status, reason, _id in traces)


def test_review_queue_capacity_covers_a_large_provider_outage(bot):
    assert bot.AI_REVIEW_QUEUE_MAX >= 1500


def test_filter_new_persists_review_candidate_without_evicting_200_existing_items(bot, monkeypatch):
    story = {
        "id": "new-ai-review-candidate",
        "title": "柬埔寨与重庆深化合作关系",
        "desc": "",
        "domain": "khmertimeskh.com",
        "source": "Khmer Times",
        "official": False,
        "link": "https://example.org/story",
        "ts": 1_800_000_000,
    }
    existing = {
        f"old-{index}": {"item": {"id": f"old-{index}"}, "tags": [bot.CAMBO_TAG],
                         "queued_at": float(index), "last_attempt": float(index), "attempts": 1}
        for index in range(200)
    }
    cs = {"_id": "test-chat", "titles": [], "sent": {}, "ai_review": existing}

    def hold_candidate(entries, review_candidates):
        candidate, tags = entries[0]
        review_candidates.append((candidate, set(tags), False))
        return [], [candidate]

    monkeypatch.setattr(bot, "drop_irrelevant", hold_candidate)
    monkeypatch.setattr(bot, "recent_titles", lambda _cs: [])
    monkeypatch.setattr(bot, "log_dropped", lambda *_a, **_k: None)

    result = bot.filter_new(cs, {}, [(story, {bot.CAMBO_TAG})], now=1_800_000_100)

    assert result == []
    assert len(cs["ai_review"]) == 201
    assert "old-0" in cs["ai_review"]
    assert story["id"] in cs["ai_review"]
    assert cs["ai_review"][story["id"]]["item"]["title"] == story["title"]

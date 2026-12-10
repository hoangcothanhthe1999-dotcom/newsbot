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
    it = item(title)
    assert bot.fallback_ok(it) is True
    assert bot.fallback_decision(it) == "KEEP"


def test_finance_story_without_cambodia_connection_is_not_kept(bot):
    it = item("ADB approves $30 million loan for a road project in Nepal")
    assert bot.fallback_ok(it) is False
    assert bot.fallback_decision(it) == "DROP"


def test_green_loan_golden_case_remains_dropped(bot):
    it = item("Green loan backs energy-efficient rice mill in Banteay Meanchey")
    assert bot.fallback_ok(it) is False
    assert bot.fallback_decision(it) == "DROP"


def test_adb_feed_lag_only_applies_to_date_only_items(bot):
    assert bot.feed_lag_hours({"link": "https://www.adb.org/news/example", "timestamp_type": "date_only"}) == 18
    assert bot.feed_lag_hours({"link": "https://www.adb.org/news/example"}) == 0
    assert bot.feed_lag_hours({"link": "https://www.worldbank.org/news/example", "timestamp_type": "date_only"}) == 0
    assert bot.feed_lag_hours({"link": "https://documents1.worldbank.org/news/example.pdf", "timestamp_type": "date_only"}) == 18
    assert bot.feed_lag_hours({"link": "https://example.com/news/example", "timestamp_type": "date_only"}) == 0
    assert bot.feed_lag_hours({"link": "https://www.akp.gov.kh/feed/example", "timestamp_type": "date_only"}) == 8


def test_feed_entry_timestamp_type_distinguishes_date_only_from_explicit_time(bot):
    assert bot._feed_entry_timestamp_type({"published": "2026-12-09"}) == "date_only"
    assert bot._feed_entry_timestamp_type({"published": "2026-12-09T09:30:00Z"}) == ""
    assert bot._feed_entry_timestamp_type({"updated": "Wed, 09 Dec 2026 09:30:00 GMT"}) == ""


def test_siem_reap_date_only_adb_items_get_same_day_feed_lag(bot):
    assert bot.feed_lag_hours({
        "link": "https://www.adb.org/news/adb-approves-30-million-financing",
        "timestamp_type": "date_only",
    }) == 18


def test_adb_date_only_same_day_article_is_not_marked_too_old(bot, monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(bot, "MAX_AGE_HOURS", 6)
    now = datetime(2026, 12, 9, 15, 0, tzinfo=bot.VN_TZ).timestamp()
    published_day = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc).timestamp()
    it = {"id": "adb-date-only", "title": "ADB approves $30 million financing in Siem Reap",
          "desc": "", "link": "https://www.adb.org/news/adb-approves-30-million-financing",
          "ts": published_day, "timestamp_type": "date_only", "official": True}
    assert bot.fresh(it, now) is True



def test_adb_precise_timestamp_does_not_get_date_only_grace(bot, monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(bot, "MAX_AGE_HOURS", 6)
    now = datetime(2026, 12, 9, 15, 0, tzinfo=bot.VN_TZ).timestamp()
    precise_publication = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc).timestamp()
    it = {
        "id": "adb-precise-time", "title": "ADB announces financing",
        "desc": "", "link": "https://www.adb.org/news/example",
        "ts": precise_publication, "timestamp_type": "", "official": False,
    }
    assert bot.fresh(it, now) is False


def test_cambodian_nationals_recruited_for_russian_military_are_dropped(bot):
    it = item(
        "Eight Cambodians identified as Russian military recruits; "
        "experts warn of deadly frontline"
    )
    assert bot.is_foreign_military_recruitment_story(it) is True
    assert bot.fallback_ok(it) is False
    assert bot.fallback_decision(it) == "DROP"
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False


def test_foreign_military_recruitment_without_cambodia_link_is_dropped(bot):
    it = item("Eight Nepalese identified as Russian military recruits on the frontline")
    assert bot.is_foreign_military_recruitment_story(it) is True
    assert bot.fallback_ok(it) is False
    assert bot.fallback_decision(it) == "DROP"


def test_civilian_job_recruitment_is_not_misclassified_as_foreign_military(bot):
    it = item("Cambodia announces recruitment of 500 teachers for public schools")
    assert bot.is_foreign_military_recruitment_story(it) is False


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


def test_non_ascii_and_symbol_only_titles_are_safe_to_classify(bot):
    for title in ("— １２３ — 📰", "កំណត់ហេតុ ព័ត៌មាន", "!!! … 📰"):
        it = item(title)
        assert bot.fallback_ok(it) is False
        assert bot.fallback_decision(it) == "DROP"


def test_official_url_builder_tolerates_empty_and_malformed_configuration(bot, monkeypatch):
    monkeypatch.setattr(bot, "OFFICIAL_SITES", [])
    assert bot.official_urls() == []
    monkeypatch.setattr(bot, "OFFICIAL_SITES", [
        None, {}, {"name": "missing URL"}, {"url": "javascript:alert(1)"},
        {"name": "valid", "url": "https://example.gov.kh/news"},
    ])
    assert bot.official_urls() == ["src:https://example.gov.kh/news"]

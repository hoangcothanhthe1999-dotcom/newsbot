"""Regression tests: AI-unavailable fallback must not auto-keep every official source."""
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


def item(title, domain, source="Official source", official=False):
    return {
        "id": "fallback-case",
        "title": title,
        "desc": "",
        "link": f"https://{domain}/story",
        "source": source,
        "domain": domain,
        "ts": 1_795_000_000,
        "gnews": False,
        "vn": False,
        "lang": "en",
        "official": official,
    }


def test_cambodian_official_routine_training_is_not_auto_kept(bot):
    story = item(
        "Ministry of Finance holds tax administration training workshop for provincial staff",
        "mef.gov.kh",
    )
    assert bot.item_tier(story) == 1
    assert bot.fallback_ok(story) is False


def test_cambodian_official_national_policy_is_kept(bot):
    story = item(
        "Royal Government approves new national budget and tax policy",
        "pressocm.gov.kh",
    )
    assert bot.fallback_ok(story) is True


def test_cambodian_official_border_and_ceasefire_statement_is_kept(bot):
    story = item(
        "MFAIC issues statement on Cambodia-Thailand border ceasefire",
        "mfaic.gov.kh",
    )
    assert bot.fallback_ok(story) is True


def test_thai_military_procurement_is_kept_without_cambodia_keyword(bot):
    story = item(
        "Royal Thai Army plans to procure new tanks and artillery",
        "www.mod.go.th",
    )
    assert bot.fallback_ok(story) is True


def test_unrelated_thai_government_economic_roadshow_is_dropped(bot):
    story = item(
        "Thailand launches digital economy roadshow for local businesses",
        "www.thailand.go.th",
    )
    assert bot.item_tier(story) == 1
    assert bot.fallback_ok(story) is False


def test_foreign_official_cambodia_sanctions_story_is_kept(bot):
    story = item(
        "Treasury sanctions Cambodia-linked transnational scam network",
        "home.treasury.gov",
    )
    assert bot.fallback_ok(story) is True


def test_unrelated_foreign_official_passport_notice_is_dropped(bot):
    story = item(
        "State Department announces routine passport renewal procedures",
        "www.state.gov",
    )
    assert bot.fallback_ok(story) is False


def test_cambodian_official_telegram_cultural_exhibition_is_dropped(bot):
    story = item(
        "Ministry hosts cultural exhibition in Phnom Penh",
        "t.me",
        source="Bộ Nội vụ Campuchia",
        official=True,
    )
    assert bot.item_tier(story) == 1
    assert bot.fallback_ok(story) is False


def test_cambodian_defence_channel_border_deployment_is_kept(bot):
    story = item(
        "Cambodian Army reports new deployment near Cambodia-Thailand border",
        "t.me",
        source="Bộ Quốc phòng Campuchia",
        official=True,
    )
    assert bot.fallback_ok(story) is True


def test_unknown_official_channel_does_not_pass_only_by_official_flag(bot):
    story = item(
        "Official channel announces staff training workshop",
        "t.me",
        source="Official Channel",
        official=True,
    )
    assert bot.fallback_ok(story) is False


def test_cambodian_mainstream_border_report_is_kept(bot):
    story = item(
        "Cambodian army reports troop deployment near border",
        "www.khmertimeskh.com",
        source="Khmer Times",
    )
    assert bot.fallback_ok(story) is True


def test_thai_military_routine_staff_training_is_dropped(bot):
    story = item(
        "Royal Thai Army holds annual staff training workshop",
        "www.mod.go.th",
    )
    assert bot.fallback_ok(story) is False


def test_thai_military_exercise_and_border_deployment_are_kept(bot):
    story = item(
        "Royal Thai Army conducts military exercise near the border",
        "www.mod.go.th",
    )
    assert bot.fallback_ok(story) is True


def test_foreign_official_small_cambodia_trade_workshop_is_dropped(bot):
    story = item(
        "U.S. Embassy hosts a small workshop on Cambodia trade promotion",
        "kh.usembassy.gov",
    )
    assert bot.fallback_ok(story) is False


def test_cambodian_foreign_minister_bilateral_border_meeting_is_kept(bot):
    story = item(
        "Foreign Minister meets ASEAN delegation for Cambodia-Thailand border talks",
        "mfaic.gov.kh",
    )
    assert bot.fallback_ok(story) is True


def test_cambodian_official_minister_at_cultural_exhibition_is_dropped(bot):
    story = item(
        "Minister attends cultural exhibition in Phnom Penh",
        "pressocm.gov.kh",
    )
    assert bot.fallback_ok(story) is False


def test_thai_military_myanmar_border_story_is_dropped_without_cambodia_link(bot):
    story = item(
        "Royal Thai Army secures Myanmar border after new clashes",
        "www.mod.go.th",
    )
    assert bot.fallback_ok(story) is False


def test_thai_military_office_supply_procurement_is_dropped(bot):
    story = item(
        "Royal Thai Army announces procurement of new office chairs",
        "www.mod.go.th",
    )
    assert bot.fallback_ok(story) is False


def test_thai_military_fighter_procurement_is_kept(bot):
    story = item(
        "Royal Thai Army plans to procure F-16 fighter aircraft",
        "www.mod.go.th",
    )
    assert bot.fallback_ok(story) is True


@pytest.mark.parametrize("domain", [
    "rta.mi.th",
    "navy.mi.th",
    "welcome-page.rtaf.mi.th",
    "rtarf.mi.th",
])
def test_thai_service_official_sites_are_tier_one_and_trusted(bot, domain):
    story = item(
        "Royal Thai military announces procurement of new radar and fighter aircraft",
        domain,
    )
    assert bot.item_tier(story) == 1
    assert bot.hard_official(story) is False
    story["gnews"] = True
    assert bot.scope_ok(story, {"vn": True, "intl": True, "trusted": True}) is True


@pytest.mark.parametrize("domain,title", [
    ("navy.mi.th", "Royal Thai Navy announces procurement of new frigates and radar systems"),
    ("navy.mi.th", "กองทัพเรือจัดซื้อเรือฟริเกตและระบบเรดาร์"),
    ("rtaf.mi.th", "Royal Thai Air Force conducts combat aircraft exercise near the border"),
    ("welcome-page.rtaf.mi.th", "กองทัพอากาศทดสอบเครื่องบินขับไล่และระบบเรดาร์"),
    ("rtarf.mi.th", "Royal Thai Armed Forces deploy troops for border security operation"),
])
def test_thai_service_military_topics_survive_ai_fallback(bot, domain, title):
    story = item(title, domain)
    assert bot.fallback_ok(story) is True


@pytest.mark.parametrize("domain,title", [
    ("navy.mi.th", "Royal Thai Navy holds routine staff development workshop"),
    ("rtaf.mi.th", "Royal Thai Air Force holds annual administrative training seminar"),
])
def test_thai_service_routine_administration_does_not_survive_ai_fallback(bot, domain, title):
    story = item(title, domain)
    assert bot.fallback_ok(story) is False


def test_thai_service_unrelated_myanmar_border_story_is_dropped(bot):
    story = item(
        "Royal Thai Navy conducts patrol exercise near Myanmar border",
        "navy.mi.th",
    )
    assert bot.fallback_ok(story) is False


@pytest.mark.parametrize("url", [
    "https://www.navy.mi.th/",
])
def test_verified_thai_service_source_is_in_cambodia_topic(bot, url):
    assert "src:" + url in bot.topic_feeds("campuchia")


@pytest.mark.parametrize("url", [
    "https://rta.mi.th/",
    "https://welcome-page.rtaf.mi.th/",
    "https://www.rtarf.mi.th/",
])
def test_unverified_thai_service_sites_are_search_only_not_directly_polled(bot, url):
    assert "src:" + url not in bot.topic_feeds("campuchia")


@pytest.mark.parametrize("domain", ["reuters.com", "bangkokpost.com", "thaipbs.or.th"])
def test_trusted_regional_press_thai_military_story_survives_fallback(bot, domain):
    story = item(
        "Royal Thai Navy procures new maritime patrol aircraft and defense radar systems",
        domain,
    )
    assert bot.fallback_ok(story) is True


@pytest.mark.parametrize("domain", [
    "rta.mi.th.attacker.com",
    "attacker-rta.mi.th",
    "fake.navy.mi.th.attacker.com",
    "attacker-rtarf.mi.th",
])
def test_thai_military_domain_spoofing_is_not_official_or_trusted(bot, domain):
    story = item(
        "Royal Thai military announces procurement of new radar and fighter aircraft",
        domain,
    )
    assert bot.item_tier(story) == 3
    assert bot.hard_official(story) is False
    assert bot.fallback_ok(story) is False


@pytest.mark.parametrize("neighbor", ["Laos", "Malaysia", "Vietnam"])
def test_thai_service_neighbor_border_story_is_dropped_without_cambodia_link(bot, neighbor):
    story = item(
        f"Royal Thai Navy conducts patrol exercise near {neighbor} border",
        "navy.mi.th",
    )
    assert bot.fallback_ok(story) is False



def test_thai_navy_maritime_patrol_aircraft_and_radar_procurement_is_kept(bot):
    story = item(
        "Royal Thai Navy procures new maritime patrol aircraft and defense radar systems",
        "navy.mi.th",
    )
    assert bot.fallback_ok(story) is True


def test_thai_air_force_internal_sports_and_cultural_day_is_dropped(bot):
    story = item(
        "Royal Thai Air Force organizes annual internal staff sports day and cultural celebration",
        "rtaf.mi.th",
    )
    assert bot.fallback_ok(story) is False


def test_thai_navy_myanmar_border_story_is_kept_when_cambodia_is_also_involved(bot):
    story = item(
        "Royal Thai Navy conducts military exercise near Myanmar border and reports Cambodia-Thailand maritime security coordination",
        "navy.mi.th",
    )
    assert bot.fallback_ok(story) is True


def test_thai_army_internal_cultural_day_is_dropped(bot):
    story = item(
        "Royal Thai Army organizes annual internal cultural day",
        "rta.mi.th",
    )
    assert bot.fallback_ok(story) is False


def test_ncdm_border_displacement_update_is_kept(bot):
    story = item(
        "NCDM reports 2,000 families displaced after Cambodia-Thailand border clashes",
        "ncdm.gov.kh",
        source="National Committee for Disaster Management",
        official=True,
    )
    assert bot.fallback_ok(story) is True
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_mosvy_trafficking_victim_rehabilitation_is_kept(bot):
    story = item(
        "MOSVY coordinates repatriation and rehabilitation of trafficking victims from scam compounds",
        "mosvy.gov.kh",
        source="Ministry of Social Affairs",
        official=True,
    )
    assert bot.fallback_ok(story) is True
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_mowa_national_trafficking_policy_is_kept_but_routine_training_is_dropped(bot):
    relevant = item(
        "Minister of Women's Affairs attends national meeting on human trafficking prevention",
        "mowa.gov.kh",
        source="Ministry of Women's Affairs",
        official=True,
    )
    routine = item(
        "Ministry of Women's Affairs holds routine provincial staff training workshop",
        "mowa.gov.kh",
        source="Ministry of Women's Affairs",
        official=True,
    )
    assert bot.fallback_ok(relevant) is True
    assert bot.pre_decide(bot.CAMBO_TAG, relevant) is not False
    assert bot.fallback_ok(routine) is False


def test_ministry_of_inspection_cross_border_customs_corruption_is_kept(bot):
    story = item(
        "Ministry of Inspection launches national investigation into cross-border customs corruption",
        "inspection.gov.kh",
        source="Ministry of Inspection",
        official=True,
    )
    assert bot.fallback_ok(story) is True
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_mowram_transboundary_water_security_is_kept_but_weather_forecast_is_dropped(bot):
    relevant = item(
        "MOWRAM minister signs cross-border hydropower cooperation agreement with Mekong partners",
        "mowram.gov.kh",
        source="Ministry of Water Resources and Meteorology",
        official=True,
    )
    weather = item(
        "MOWRAM publishes routine daily weather forecast for provinces",
        "mowram.gov.kh",
        source="Ministry of Water Resources and Meteorology",
        official=True,
    )
    assert bot.fallback_ok(relevant) is True
    assert bot.pre_decide(bot.CAMBO_TAG, relevant) is not False
    assert bot.fallback_ok(weather) is False


def test_nacd_cross_border_narcotics_trafficking_is_kept_but_routine_awareness_is_dropped(bot):
    relevant = item(
        "NACD and Thai police coordinate on cross-border narcotics trafficking and precursor smuggling",
        "nacd.gov.kh",
        source="National Authority for Combating Drugs",
        official=True,
    )
    routine = item(
        "NACD launches routine school drug awareness campaign in a local district",
        "nacd.gov.kh",
        source="National Authority for Combating Drugs",
        official=True,
    )
    assert bot.fallback_ok(relevant) is True
    assert bot.pre_decide(bot.CAMBO_TAG, relevant) is not False
    assert bot.fallback_ok(routine) is False


def test_verified_media_article_domains_are_trusted_for_border_news(bot):
    for domain, source in (
        ("kiripo.st", "Kiripost"),
        ("phnompenhpost.com", "The Phnom Penh Post"),
    ):
        candidate = item(
            "Cambodia and Thailand agree to resume border coordination talks",
            domain,
            source=source,
            official=False,
        )
        assert bot.fallback_ok(candidate) is True
        assert bot.pre_decide(bot.CAMBO_TAG, candidate) is not False

"""Regression tests from production false positives on 2026-11-28."""
import bot


def _story(title, desc="", domain="pressocm.gov.kh", source="Press OCM", official=True):
    return {
        "id": title[:32],
        "title": title,
        "desc": desc,
        "domain": domain,
        "source": source,
        "official": official,
        "ts": 1_795_000_000,
        "link": f"https://{domain}/story",
        "lang": "en",
    }


def test_sri_lanka_healthcare_models_are_out_of_scope():
    story = _story(
        "Arab-Asian MPs study Sri Lanka public healthcare models",
        "A Cambodian parliamentary delegation visited healthcare institutions in Sri Lanka.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_border_talks_visit_to_cambodia_is_not_misclassified_as_tourism():
    story = _story(
        "Thai Prime Minister to visit Cambodia for border talks",
        "The Thai Prime Minister will meet Cambodian leaders to discuss the border situation.",
        domain="thaigov.go.th",
        source="Thai Government",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_hun_manet_invitation_for_vietnamese_prime_minister_is_preserved():
    story = _story(
        "Hun Manet invites Vietnamese PM to visit Cambodia",
        "The invitation concerns bilateral relations and cooperation.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_un_secretary_general_official_visit_is_not_tourism_promotion():
    story = _story(
        "UN Secretary-General to visit Cambodia",
        "The official visit will include meetings with senior Cambodian leaders.",
        domain="un.org",
        source="United Nations",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_travel_agent_restriction_during_border_row_is_preserved():
    story = _story(
        "Thailand bans Cambodian travel agents amid border row",
        "The measure was announced amid Cambodia-Thailand border tensions.",
        domain="thaigov.go.th",
        source="Thai Government",
        official=True,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_prime_minister_public_health_policy_announcement_is_preserved():
    story = _story(
        "Cambodia public health policy overhaul announced by PM Hun Manet",
        "Prime Minister Hun Manet announced a nationwide policy overhaul.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_tourism_roadshow_for_chinese_agents_is_out_of_scope():
    story = _story(
        "CTB, Siem Reap airport host roadshow for 700 Chinese agents",
        "The Cambodia Tourism Board engaged travel trade representatives to attract visitors.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_substantive_japan_ambassador_meeting_remains_eligible_despite_tourism_topic():
    story = _story(
        "Cambodia, Japan to Promote Cambodia's Tourism Potential",
        "Minister of Tourism met Japan's ambassador and requested an MOU on tourism cooperation.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False



def test_mou_abbreviation_preserves_substantive_tourism_diplomacy():
    story = _story(
        "Cambodia, Japan to Promote Cambodia's Tourism Potential",
        "The two sides signed an MOU on tourism cooperation.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_tourism_roadshow_with_embassy_press_officer_is_still_dropped():
    story = _story(
        "Tourism roadshow for Chinese travel agents",
        "An embassy press officer attended the promotional event alongside travel agents.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_temple_restoration_without_foreign_assistance_is_out_of_scope():
    story = _story(
        "Restoration of Beng Mealea Temple Enters Second Phase",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_china_funded_lmc_temple_restoration_remains_eligible_as_aid():
    story = _story(
        "China-Funded Restoration of Beng Mealea Temple Enters Second Phase",
        "The project is funded by the Lancang-Mekong Cooperation Special Fund of China.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_senior_leader_meditation_event_is_reviewed_not_hard_bypassed():
    story = _story(
        "Samdech Hun Many Presides Over a Meditation Event at National Olympic Stadium",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.hard_official(story) is False
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_routine_monthly_tax_notice_in_khmer_is_out_of_scope():
    story = _story(
        "សេចក្តីជូនដំណឹង ស្តីពីការដាក់លិខិតប្រកាសនិងបង់ពន្ធប្រចាំខែតុលា ឆ្នាំ២០២៦",
        domain="tax.gov.kh",
        source="General Department of Taxation",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_monthly_tax_notice_footer_tax_policy_phrase_does_not_override_drop():
    story = _story(
        "Monthly tax filing and payment notice for October 2026",
        "Routine deadline reminder. Generic footer text: tax policy information.",
        domain="tax.gov.kh",
        source="General Department of Taxation",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_khmer_wedding_unesco_nomination_is_out_of_scope():
    story = _story(
        "ក្រសួងវប្បធម៌ បានស្នើសុំចុះបញ្ជីអាពាហ៍ពិពាហ៍ខ្មែរ ទៅអង្គការ UNESCO",
        domain="pressocm.gov.kh",
        source="Press OCM",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_provincial_festival_attendance_is_not_substantive_bilateral_cooperation():
    story = _story(
        "Preah Vihear and Champasak Provinces Strengthen Bilateral Cooperation",
        "Governor of Preah Vihear led a delegation from the Preah Vihear Provincial Administration "
        "to attend the Agricultural Products Festival in Pakse city, Champasak province, Laos.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_chinese_funded_grant_rescues_provincial_courtesy_festival():
    story = _story(
        "Provincial governor attends agricultural products festival",
        "A Chinese-funded grant was provided to the province.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.is_out_of_scope_cambo_content(story) is False


def test_new_tax_rate_in_title_rescues_monthly_tax_notice():
    story = _story(
        "Monthly tax filing notice — new tax rate announced",
        "The new tax rate takes effect next month.",
        domain="tax.gov.kh",
        source="General Department of Taxation",
        official=True,
    )
    assert bot.is_out_of_scope_cambo_content(story) is False


def test_tourism_roadshow_with_ambassador_and_mou_is_preserved():
    story = _story(
        "Cambodia tourism roadshow with Japanese ambassador met and signed MOU",
        "The ambassador and Cambodian officials signed an MOU on cooperation.",
        domain="akp.gov.kh",
        source="AKP",
        official=True,
    )
    assert bot.is_out_of_scope_cambo_content(story) is False


def test_negated_foreign_aid_does_not_rescue_out_of_scope_provincial_festival():
    story = _story(
        "Provincial governor attends agricultural products festival",
        "No foreign aid was provided. The provincial administration attended a routine local event "
        "without any trade or investment outcome.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.has_positive_marker(bot._cambo_text(story), bot.FOREIGN_ASSISTANCE_MARKERS) is False
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_unrelated_leading_negation_does_not_hide_positive_trade_agreement():
    story = _story(
        "Provincial governor attends agricultural products festival",
        "No concerns were raised, and the provincial administration signed a trade agreement "
        "creating new market access at the agricultural products festival.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.has_positive_marker(bot._cambo_text(story), bot.PROVINCIAL_EVENT_SUBSTANCE_MARKERS) is True
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_provincial_festival_with_cultural_exchange_mou_is_still_dropped():
    story = _story(
        "Preah Vihear and Champasak Provinces Strengthen Bilateral Cooperation",
        "The Preah Vihear Provincial Administration attended the Agricultural Products Festival; "
        "the governor signed a cultural exchange MOU.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_provincial_festival_with_trade_agreement_remains_eligible():
    story = _story(
        "Preah Vihear and Champasak Provinces Strengthen Bilateral Cooperation",
        "The Preah Vihear Provincial Administration attended the Agricultural Products Festival "
        "and signed a trade agreement creating new market access.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_routine_drug_bust_is_dropped_without_official_bypass(monkeypatch):
    story = _story(
        "Cambodian border police seize 874kg of ketamine in local operation",
        domain="pressocm.gov.kh",
        source="Press OCM",
    )
    assert bot.hard_official(story) is False
    monkeypatch.setattr(
        bot, "ai_relevant",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("AI should not be called")),
    )
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})])
    assert kept == []
    assert dropped == [story]


def test_high_value_manufacturing_investment_is_not_dropped():
    story = _story(
        "Cambodia shifts investment focus to high-value manufacturing",
        "Cambodia seeks more high-value manufacturing investment and technology transfer.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is None


def test_diplomatic_meeting_is_not_dropped():
    story = _story(
        "Hun Manet meets Myanmar President Min Aung Hlaing for bilateral talks",
        domain="t.me",
        source="Prime Minister Hun Manet",
        official=True,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_national_tax_rate_reform_is_not_dropped():
    story = _story(
        "Cambodia announces new tax rate reform for nationwide implementation",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is None


def test_out_of_scope_guards_do_not_change_other_topics():
    story = _story(
        "Cambodia, Japan to Promote Cambodia's Tourism Potential",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide("regional security", story) is None



def test_thailand_drug_bust_is_dropped_without_official_bypass(monkeypatch):
    story = _story("Thailand police seize 874kg of ketamine in Bangkok")
    assert bot.hard_official(story) is False
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False
    monkeypatch.setattr(
        bot, "ai_relevant",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("AI should not be called")),
    )
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})])
    assert kept == []
    assert dropped == [story]


def test_birthday_greeting_is_dropped_even_when_description_has_border_keyword(monkeypatch):
    story = _story(
        "Happy birthday to Hun Manet",
        desc="Cambodia-Thailand border security statement",
    )
    # Description-only border phrases must not grant the official-source bypass.
    assert bot.hard_official(story) is False
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False
    monkeypatch.setattr(
        bot, "ai_relevant",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("AI should not be called")),
    )
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})])
    assert kept == []
    assert dropped == [story]


def test_relevant_official_story_still_passes_without_ai_candidates(monkeypatch):
    story = _story("Hun Manet meets Thai Prime Minister on border security")
    monkeypatch.setattr(
        bot, "ai_relevant",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("AI should not be called")),
    )
    kept, dropped = bot.drop_irrelevant([(story, {bot.CAMBO_TAG})])
    assert len(kept) == 1
    assert kept[0][0] == story
    assert dropped == []


def test_provincial_festival_with_foreign_assistance_remains_eligible():
    story = _story(
        "Preah Vihear and Champasak Provinces Strengthen Bilateral Cooperation",
        "The Preah Vihear Provincial Administration attended the Agricultural Products Festival "
        "and received a China-funded agricultural equipment grant through the LMC Special Fund.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_monthly_tax_notice_with_new_rate_in_title_is_preserved():
    story = _story(
        "Monthly tax filing notice — new tax rate announced",
        "The General Department of Taxation announces a new nationwide tax rate alongside the monthly filing notice.",
        domain="tax.gov.kh",
        source="General Department of Taxation",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False

def test_provincial_festival_with_chinese_funded_aid_remains_eligible():
    story = _story(
        "Preah Vihear and Champasak Provinces Strengthen Bilateral Cooperation",
        "The provincial administration received a Chinese-funded agricultural equipment grant.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_monthly_tax_notice_with_foreign_funded_tax_exemption_remains_eligible():
    story = _story(
        "Monthly tax filing notice for October 2026",
        "The notice explains a tax exemption for a China-funded development project.",
        domain="tax.gov.kh",
        source="General Department of Taxation",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_monthly_tax_notice_body_policy_phrase_without_foreign_assistance_stays_dropped():
    story = _story(
        "Monthly tax filing notice for October 2026",
        "Routine deadline reminder. Footer: tax exemption and tax policy information.",
        domain="tax.gov.kh",
        source="General Department of Taxation",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_monthly_tax_notice_with_national_tax_reform_only_in_description_is_preserved():
    story = _story(
        "Cambodia monthly tax filing notice",
        "The General Department of Taxation announces a national tax reform and a new tax rate.",
        domain="tax.gov.kh",
        source="General Department of Taxation",
    )
    assert bot.is_out_of_scope_cambo_content(story) is False
    assert bot.has_cambo_scope_override(story) is True
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_monthly_tax_notice_with_generic_footer_tax_policy_phrase_stays_dropped():
    story = _story(
        "Monthly tax filing notice for October 2026",
        "Routine deadline reminder. Footer: tax policy information and tax exemption guidance.",
        domain="tax.gov.kh",
        source="General Department of Taxation",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False

def test_provincial_governor_variant_without_administration_marker_is_dropped():
    story = _story(
        "Provincial governor attends agricultural products festival",
        "The governor attended a routine local festival with speeches and prize awards only.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_ambassador_met_at_end_of_text_preserves_substantive_tourism_diplomacy():
    story = _story(
        "Cambodia tourism minister and ambassador met",
        "The meeting concerned a formal tourism cooperation agreement.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False

def test_negated_provincial_agreement_does_not_rescue_courtesy_event():
    story = _story(
        "Provincial governor attends agricultural products festival",
        "The governor attended the routine local event; no trade, security, or investment agreement was signed.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_positive_market_access_after_negated_agreement_is_preserved():
    story = _story(
        "Provincial governor attends agricultural products festival",
        "No trade agreement was signed, but a new market access corridor was approved.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False

def test_provincial_leader_and_authority_variants_are_excluded_for_courtesy_festivals():
    for actor in ("Provincial leader", "Provincial chief", "Provincial authorities"):
        story = _story(
            f"{actor} attends agricultural products festival",
            "The official attended a routine local event without substantive agreements.",
            domain="preahvihear.info.gov.kh",
            source="Provincial Administration",
        )
        assert bot.pre_decide(bot.CAMBO_TAG, story) is False

def test_negated_agreement_after_marker_does_not_rescue_courtesy_event():
    story = _story(
        "Provincial governor attends agricultural products festival",
        "The governor attended the routine local event; the trade agreement was not signed.",
        domain="preahvihear.info.gov.kh",
        source="Preah Vihear Provincial Administration",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False



def test_private_health_digital_platform_is_out_of_scope():
    story = _story(
        "Health Ministry launches digital platform for private health services",
        "The platform connects private clinics and patients with medical services.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_private_healthcare_service_platform_is_out_of_scope():
    story = _story(
        "Cambodia launches a private healthcare services platform",
        "The new digital platform promotes private healthcare providers.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_public_health_policy_is_not_caught_by_private_health_service_filter():
    story = _story(
        "Cambodia public health policy overhaul announced by PM Hun Manet",
        "The Prime Minister announced a nationwide policy overhaul.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_national_policy_body_mentions_public_healthcare_without_being_dropped():
    story = _story(
        "Cambodia announces nationwide public service reforms",
        "The government will strengthen public healthcare and improve healthcare delivery nationwide.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.is_out_of_scope_cambo_content(story) is False
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_health_ministry_national_policy_is_not_dropped_for_launch_wording():
    story = _story(
        "Cambodia public health policy overhaul announced by PM Hun Manet",
        "The Ministry of Health launches reforms that strengthen healthcare delivery and public healthcare access nationwide.",
        domain="akp.gov.kh",
        source="AKP",
    )
    assert bot.is_out_of_scope_cambo_content(story) is False
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_private_health_platform_mentioned_in_body_is_out_of_scope():
    story = _story(
        "Cambodia expands digital service access",
        "The initiative launches a digital health platform for private healthcare providers.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.is_out_of_scope_cambo_content(story) is True



def test_official_attendance_at_corporate_product_launch_is_out_of_scope():
    story = _story(
        "Cambodian trade official attends BIFOCO product launch in Vietnam",
        "The official attended the ceremony marking the launch of the company's product.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_product_launch_with_substantive_export_agreement_remains_eligible():
    story = _story(
        "Cambodian trade official attends BIFOCO product launch in Vietnam",
        "The event also resulted in a signed export agreement securing market access "
        "for Cambodian producers in Vietnam.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_product_launch_with_large_manufacturing_investment_remains_eligible():
    story = _story(
        "Cambodian company product launch",
        "The launch accompanies a large-scale manufacturing plant investment project.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_foreign_japan_shooting_is_dropped_even_from_cambodian_publisher():
    story = _story(
        "Two dead in suspected shooting at Japan dental clinic",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_book_about_khmer_rouge_tribunal_is_not_current_political_news():
    story = _story(
        "Book on Khmer Rouge tribunal highlights justice and historical memory",
        "Khmer Rouge Tribunal",
        domain="en.kampucheathmey.com",
        source="Kampucheathmey Daily",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_local_flood_food_distribution_is_out_of_scope():
    story = _story(
        "Battambang Governor distributes emergency food aid to thousands of flood victims",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_small_fake_car_listing_fraud_is_out_of_scope_in_khmer():
    story = _story(
        "សមត្ថកិច្ចរកឃើញការវេរប្រាក់ជាង ១ពាន់ដុល្លារ ពាក់ព័ន្ធករណីប្រកាសលក់រថយន្ត ១ដុល្លារ លើបណ្តាញសង្គម",
        domain="kampucheathmey.com",
        source="Kampuchea Thmey",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_generic_fake_overseas_job_warning_is_dropped():
    story = _story(
        "Cambodia Warns Against Fake Overseas Job Offers Amid Trafficking Risks",
        "Fake Overseas Job",
        domain="en.kampucheathmey.com",
        source="Kampucheathmey Daily",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_routine_civil_registration_progress_meeting_is_dropped():
    story = _story(
        "ឯកឧត្តម ឧត្តមសេនីយ៍ឯក បណ្ឌិត តុប នេត អញ្ជើញដឹកនាំកិច្ចប្រជុំពិនិត្យវឌ្ឍនភាព នៃប្រព័ន្ធចុះបញ្ជីអត្រានុកូលដ្ឋាន ២.០ (CRS V2.0)",
        domain="t.me",
        source="Bộ Nội vụ Campuchia",
        official=True,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_koica_feasibility_study_remains_eligible_for_ai_assessment():
    story = _story(
        "ឯកឧត្តម នាយឧត្តមសេនីយ៍ អញ្ជើញដឹកនាំកិច្ចប្រជុំត្រៀមទទួលអ្នកជំនាញ KOICA ដើម្បីពិភាក្សាអំពី Feasibility Study",
        domain="t.me",
        source="Bộ Nội vụ Campuchia",
        official=True,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_nationwide_civil_registration_rollout_is_preserved():
    story = _story(
        "Cambodia launches nationwide civil registration system",
        "The government begins nationwide implementation under a new policy.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_substantive_cambodia_thailand_border_story_is_preserved_by_noise_gate():
    story = _story(
        "Thai army claims wider border control as 20,000 Cambodians remain displaced",
        domain="phnompenhpost.com",
        source="The Phnom Penh Post",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_foreign_incident_is_not_rescued_by_generic_cambodian_source_footer():
    story = _story(
        "Two dead in suspected shooting at Japan dental clinic",
        "For more Cambodia news, follow Khmer Times.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False


def test_cambodian_national_involved_in_foreign_incident_is_not_auto_dropped():
    story = _story(
        "Cambodian worker shot dead in Japan",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_economic_diplomacy_recommendation_remains_eligible_for_ai_assessment():
    story = _story(
        "Cambodia urged to use overseas missions to boost business",
        "Economic experts said Cambodia should use its overseas missions to promote trade.",
        domain="khmertimeskh.com",
        source="Khmer Times",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is not False


def test_single_broker_attempting_small_worker_crossing_is_dropped():
    story = _story(
        "យោធានិងអាវុធហត្ថឃាត់ខ្លួនមេខ្យល់ម្នាក់ បម្រុងនាំពលករខ្មែរ៤នាក់ឆ្លងដែនទៅថៃ",
        domain="kohsantepheapdaily.com.kh",
        source="Koh Santepheap Daily",
        official=False,
    )
    assert bot.pre_decide(bot.CAMBO_TAG, story) is False

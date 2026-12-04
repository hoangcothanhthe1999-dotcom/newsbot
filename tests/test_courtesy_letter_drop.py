"""Boss chốt 01/12: thư cảm ơn / thư chúc mừng xã giao của lãnh đạo = LOẠI HẾT (kể cả cấp cao gửi người đồng cấp nước ngoài)."""
import os

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "0:test")
import bot


def item(title, domain="senate.gov.kh", official=True):
    return {"id": "x", "title": title, "desc": "", "domain": domain, "source": domain, "official": official, "link": ""}


THANK_KH = "លិខិតថ្លែងអំណរគុណរបស់សម្តេចអគ្គមហាសេនាបតីតេជោ ហ៊ុន សែន ប្រធានព្រឹទ្ធសភា ជូនប្រធានព្រឹទ្ធសភា"
LAO = "Cambodian National Assembly President Congratulates Lao Counterpart on 51st Founding Anniversary"


def test_thank_you_letter_dropped_deterministically_even_for_official_source():
    assert bot.pre_decide(bot.CAMBO_TAG, item(THANK_KH)) is False
    assert bot.fallback_ok(item(THANK_KH)) is False


def test_congratulation_to_foreign_counterpart_dropped():
    assert bot.pre_decide(bot.CAMBO_TAG, item(LAO, "freshnewsasia.com", False)) is False
    assert bot.fallback_ok(item(LAO, "freshnewsasia.com", False)) is False


def test_letter_with_security_context_not_hard_dropped():
    t = "Samdech Techo congratulates the army after border clash"
    assert bot.pre_decide(bot.CAMBO_TAG, item(t, "khmertimeskh.com", False)) is not False


def test_normal_leader_news_untouched():
    t = "Samdech Techo meets Thai officials on border demarcation"
    assert bot.pre_decide(bot.CAMBO_TAG, item(t, "khmertimeskh.com", False)) is not False


def test_boss_keep_fuel_price_survives_ai_outage_fallback():
    assert bot.fallback_ok(item("Fuel prices drop in Cambodia starting today", "khmertimeskh.com", False)) is True


def test_red_cross_activity_is_routine_in_fallback():
    assert bot.fallback_ok(item("Cambodian Red Cross distributes relief to vulnerable families in Pursat", "t.me", True)) is False


def test_congratulation_about_substantive_treaty_is_not_hard_dropped():
    title = "Hun Manet Congratulates Chinese Counterpart on Signing Cambodia-China Investment Protection Treaty"
    candidate = item(title, "freshnewsasia.com", False)
    assert bot.is_courtesy_letter_only(candidate) is False
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is not False


def test_tourist_arrivals_economic_signal_reaches_ai_gate():
    candidate = item("Cambodia's international tourist arrivals plunge 42.6 per cent to 2.72 million in Jan-Oct 2026", "thestar.com.my", False)
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is None
    assert bot.fallback_ok(candidate) is True


def test_red_cross_hiv_social_activity_is_not_hard_kept():
    title = "សម្តេចកិត្តិព្រឹទ្ធបណ្ឌិត ប៊ុន រ៉ានី ហ៊ុនសែន ប្រធានកាកបាទក្រហមកម្ពុជា និងជា\u200bឥស្សរជនឆ្នើម ឆ្លើយតបមេរោគអេដស៍ ជំងឺអេដស៍ និងការអភិវឌ្ឍ"
    candidate = item(title, "t.me", True)
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is False
    assert bot.fallback_ok(candidate) is False


def test_routine_red_cross_relief_is_hard_dropped():
    candidate = item("Cambodian Red Cross distributes relief to vulnerable families in Pursat", "t.me", True)
    assert bot.is_routine_red_cross_activity(candidate) is True
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is False


def test_red_cross_border_security_activity_is_not_hard_dropped():
    candidate = item("Cambodian Red Cross supports evacuation of border communities after security clash", "freshnewsasia.com", False)
    assert bot.is_routine_red_cross_activity(candidate) is False
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is not False


def test_congratulates_with_tariff_change_is_not_hard_dropped():
    title = "Trump congratulates Hun Manet as US cuts tariff on Cambodian goods to 19%"
    candidate = item(title, "reuters.com", False)
    assert bot.is_courtesy_letter_only(candidate) is False
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is not False


def test_congratulates_on_fatf_grey_list_removal_is_not_hard_dropped():
    title = "US congratulates Cambodia on removal from FATF grey list"
    candidate = item(title, "state.gov", True)
    assert bot.is_courtesy_letter_only(candidate) is False
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is not False


def test_ceremonial_re_election_congratulation_is_dropped():
    title = "Hun Sen congratulates Lao leader on unanimous re-election"
    candidate = item(title, "freshnewsasia.com", False)
    assert bot.is_courtesy_letter_only(candidate) is True
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is False
    assert bot.fallback_ok(candidate) is False


def test_khmer_zero_width_space_does_not_bypass_thank_you_letter_rule():
    title = "លិខិតថ្លែងអំណរ\u200bគុណរបស់សម្តេច ហ៊ុន សែន ជូនប្រធានព្រឹទ្ធសភា"
    candidate = item(title)
    assert bot.is_courtesy_letter_only(candidate) is True
    assert bot.pre_decide(bot.CAMBO_TAG, candidate) is False


def test_substantive_words_use_word_boundaries_not_substrings():
    assert bot._courtesy_has_term("unanimous", "mou") is False
    assert bot._courtesy_has_term("accordance", "accord") is False
    assert bot._courtesy_has_term("Cambodia signs an MOU", "mou") is True
    assert bot._courtesy_has_term("new bilateral accord", "accord") is True


def test_thai_and_chinese_courtesy_phrases_are_detected():
    assert bot.is_courtesy_letter_only(item("ส่งสารแสดงความยินดีแก่ผู้นำลาว", "freshnewsasia.com", False)) is True
    assert bot.is_courtesy_letter_only(item("向老挝领导人致贺电", "freshnewsasia.com", False)) is True
    assert bot.is_courtesy_letter_only(item("Samdech sends greetings to Lao counterpart", "freshnewsasia.com", False)) is True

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

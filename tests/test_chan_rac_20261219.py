"""3 bản sửa Boss duyệt 19/12 sau soát tin rác sáng 19/12: luật cứng tặng quà/tiếp đoàn/họp dự thảo/mời thầu/lễ hội,
loại tin nước thứ ba và báo lá cải, giới hạn tin cùng sự kiện lãnh đạo trong ngày. Tiêu đề lấy từ tin bot đã gửi sáng 19/12."""
from datetime import datetime

import pytest

import bot
import filter_rules as fr

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"
SEARCH_TAG = "🔎 Campuchia: chính trị – quân sự – ngoại giao – kinh tế"

JUNK_1912 = [
    pytest.param({"title": "ជំនួបពិភាក្សាការងារជាមួយគណៈប្រតិភូក្រុមហ៊ុន Fujian Weihai Trading Co., Ltd. មកពីខេត្តហ្វូជៀន សាធារណរដ្ឋប្រជាមានិតចិន", "source": "Hội đồng Phát triển Camp", "link": "https://cdc.gov.kh/recent-news/%e1%9e%87%e1%9f%86%e1%9e%93%e1%9e%bd%e1%9e%94%e1%9e%96%e1%9e%b7%e1%9e%97%e1%9e%b6%e1%9e%80%e1%9f%92%e1%9e%9f%e1%9e%b6%e1%9e%80%e1%9e%b6%e", "domain": "cdc.gov.kh"}, id='S3'),
    pytest.param({"title": "8 ព័ត៌មានជាតិ ក្រសួងការងារ បន្តផ្សព្វផ្សាយឱកាសការងារ ក្នុងស្រុកជាង ៩ម៉ឺនកន្លែង និងការបណ្តុះបណ្តាលជំនាញវិជ្ជាជីវៈ ដោយឥតគិតថ្លៃ ដល់អតីតពលករ និងយុវជនកំពុងរកការងារធ្វើ ក្នុងខេត្តកោះកុង", "source": "DAP News", "link": "https://dap-news.com/national/2026/12/18/655630/", "domain": "dap-news.com"}, id='S6'),
    pytest.param({"title": "លោក សុខ សូកេន ចុះសួរសុខទុក្ខ និងនាំយកអំណោយជូនកងកម្លាំងការពារព្រំដែនគោក និងទឹកនៅខេត្តកោះកុង អំពាវនាវឱ្យបន្តជឿជាក់លើរាជរដ្ឋាភិបាលក្នុងការដោះស្រាយជម្លោះព្រំដែនកម្ពុជា-ថៃ", "source": "Fresh News", "link": "https://freshnews.com.kh/localnews/451570-2026-12-18-17-01-36-435", "domain": "freshnews.com.kh"}, id='S7'),
    pytest.param({"title": "សម្តេចបវរធិបតី ហ៊ុន ម៉ាណែត អំពាវនាវដល់ប្រជាពលរដ្ឋខ្មែរ ភ្ញៀវទេសចរអន្តរជាតិ ទៅលេងបុណ្យសមុទ្រនៅខេត្តព្រះសីហនុ ឱ្យបានច្រើនកុះករ (Video inside)", "source": "Fresh News", "link": "https://freshnews.com.kh/localnews/451587-2026-12-18-20-47-40-676", "domain": "freshnews.com.kh"}, id='S10'),
    pytest.param({"title": "អ៊ុយក្រែនវាយប្រហារស្ពានគ្រីមេ មិនដល់មួយសប្តាហ៍មុនបទឈប់បាញ់បុណ្យចុងឆ្នាំ ដែលលោក ត្រាំ ជាអ្នកចរចា", "source": "Fresh News", "link": "https://freshnews.com.kh/internationalnews/451593-2026-12-18-21-39-32-542", "domain": "freshnews.com.kh"}, id='S12'),
    pytest.param({"title": "[MPWT] - កិច្ចប្រជុំពិភាក្សាលើសេចក្តីព្រាងអនុក្រឹត្យស្តីពីការបែងចែកមុខងារ និងភារកិច្ចលើការគ្រប់គ្រងប្រព័ន្ធលូ និងប្រព័ន្ធប្រព្រឹត្តកម្មទឹកកខ្វក់ និងសេចក្តីព្រាងប្រកាសស្តីពីបែបបទ និងនីតិវិធីនៃការធ្វើអធ", "source": "MPWT News – bản tin tổng", "link": "https://t.me/mpwtnews/36907", "domain": "t.me"}, id='S22'),
    pytest.param({"title": "《海外に売られた”元トー横女性”告白》「やる気ないと臓器売られるぞ！！」”海外風俗”のはずが特殊詐欺拠点に…東南 ...", "source": "news-postseven.com", "link": "https://www.news-postseven.com/archives/20261219_2149306.html/2", "domain": "www.news-postseven.com"}, id='S30'),
    pytest.param({"title": "《東南アジアに売られ“詐欺ランキング2位”に》「詐欺マニュアルを“写経”、録音を延々と聞かされる『懲罰』も…」”元トー ...", "source": "news-postseven.com", "link": "https://www.news-postseven.com/archives/20261219_2149307.html/2", "domain": "www.news-postseven.com"}, id='S31'),
    pytest.param({"title": "19 ព័ត៌មានជាតិ អគ្គិសនីកម្ពុជា នឹងដាក់ឲ្យដេញថ្លៃ ការផ្គត់ផ្គង់ គ្រឿងបន្លាស់ម៉ាស៊ីន Mitsubishi ចំនួន ៤៨មុខ សម្រាប់ផែនការ ឆ្នាំ២០២៦ និង ៥៣មុខ សម្រាប់ផែនការឆ្នាំ២០២៥ ជូនរោងចក្រអគ្គិសនីទី៥", "source": "DAP News", "link": "https://dap-news.com/national/2026/12/18/655566/", "domain": "dap-news.com"}, id='S37'),
    pytest.param({"title": "សម្តេច ហ៊ុន ម៉ាណែត សន្យាចូលរួមព្រឹត្តិការណ៍ Angkor Trail ខួប ១០ឆ្នាំ", "source": "Thmey Thmey", "link": "https://thmeythmey.com/detail/165350", "domain": "thmeythmey.com"}, id='S38'),
    pytest.param({"title": "លោក ជា វុទ្ធី ជំរុញឱ្យប្រតិភូក្រុមហ៊ុនចិន គិតគូរលើការវិនិយោគផ្នែកវារីវប្បកម្មនៅកម្ពុជា ទាំងវារីវប្បកម្មទឹកសាប និងទឹកប្រៃ", "source": "Fresh News", "link": "https://freshnews.com.kh/business/451603-2026-12-19-07-40-23-196", "domain": "freshnews.com.kh"}, id='S41'),
]

KEEP_1912 = [
    pytest.param({"title": "Cambodia to Hold Court Hearings on Billion-Dollar Online Scam Assets in January 2027", "source": "AKP – Thông tấn xã Campu", "link": "https://akp.gov.kh/post/detail/390038", "domain": "akp.gov.kh"}, id='K4'),
    pytest.param({"title": "ព័ត៌មានជាតិ សម្ដេចធិបតី ៖ ត្រូវរួមគ្នាដាច់ខាតកុំឱ្យស្រមោលខ្មៅ ពពកខ្មៅ ត្រឡប់មកវិញនៅក្នុងក្រុងព្រះសីហនុ", "source": "DAP News", "link": "https://dap-news.com/national/2026/12/18/655714/", "domain": "dap-news.com"}, id='K5'),
    pytest.param({"title": "ពីឆ្នាំ២០២៤ ខេត្តព្រះសីហនុទាក់ទាញទុនវិនិយោគជាង៨ពាន់លានដុល្លារ", "source": "Thmey Thmey", "link": "https://thmeythmey.com/detail/165359", "domain": "thmeythmey.com"}, id='K8'),
    pytest.param({"title": "Royal Group Invests $1.3B in 900MW LNG Power Plant in Koh Kong", "source": "Fresh News English", "link": "https://t.me/freshnewsinternational/42685", "domain": "t.me"}, id='K11'),
    pytest.param({"title": "PM Hun Manet Says Scam Crackdown Slowed Sihanoukville's Economy", "source": "Fresh News English", "link": "https://t.me/freshnewsinternational/42692", "domain": "t.me"}, id='K14'),
    pytest.param({"title": "ផ្លូវជាតិលេខ៩២ ផ្លូវក្រវ៉ាត់ព្រំដែនកម្ពុជា-ឡាវ ក្នុងខេត្តព្រះវិហារ សម្រេចការស្ថាបនាបាន១០០%, ថ្ងៃនេះថ្នាក់ដឹកនាំក្រសួងសាធារណការ ដឹកនាំក្រុមការងារចុះពិនិត្យវាយតម្លៃគុណភាពផ្លូវ", "source": "Fresh News", "link": "https://freshnews.com.kh/localnews/451527-2026-12-18-14-34-38-359", "domain": "freshnews.com.kh"}, id='K16'),
    pytest.param({"title": "Cambodia, Australia Pledge Closer Ties to Boost 2027 Investment", "source": "AKP – Thông tấn xã Campu", "link": "https://akp.gov.kh/post/detail/390024", "domain": "akp.gov.kh"}, id='K19'),
    pytest.param({"title": "A Year After Cambodia-Thailand Border Clashes, Displaced Families Struggle to Rebuild Their Lives", "source": "Kiripost", "link": "https://kiripo.st/W48CTn", "domain": "kiripo.st"}, id='K21'),
    pytest.param({"title": "柬埔寨强烈抗议泰军在克纳寺开展活动", "source": "柬华日报", "link": "https://www.jianhuadaily.com/20261218/383179", "domain": "www.jianhuadaily.com"}, id='K33'),
    pytest.param({"title": "前11月柬埔寨主要农产品出口强劲增长", "source": "柬华日报", "link": "https://www.jianhuadaily.com/20261218/383187", "domain": "www.jianhuadaily.com"}, id='K34'),
    pytest.param({"title": "前11月柬埔寨与RCEP成员国贸易额达433.8亿美元", "source": "柬华日报", "link": "https://www.jianhuadaily.com/20261218/383202", "domain": "www.jianhuadaily.com"}, id='K35'),
    pytest.param({"title": "RCEP orders drive steady jobs and wages at Cambodian garment factory", "source": "Khmer Times Breaking New", "link": "https://t.me/khmertimesbreakingnews/100816", "domain": "t.me"}, id='K40'),
    pytest.param({"title": "Philippines seeks to deepen ties with Cambodia in key sectors", "source": "Khmer Times Breaking New", "link": "https://t.me/khmertimesbreakingnews/100818", "domain": "t.me"}, id='K43'),
]


@pytest.mark.parametrize("it", JUNK_1912)
@pytest.mark.parametrize("tag", [bot.CAMBO_TAG, SEARCH_TAG])
def test_junk_sent_on_19_12_is_dropped_before_ai(it, tag):
    assert bot.pre_decide(tag, dict(it)) is False
    assert bot.fallback_ok(dict(it)) is False


def test_tourism_promo_dropped_for_cambodia_topic():
    it = {"title": "Cambodia Steps Up Efforts to Promote Preah Sihanouk and Its Islands as International Tourism Destinations", "source": "Kampucheathmey Daily", "link": "https://en.kampucheathmey.com/economy/1153657/", "domain": "en.kampucheathmey.com"}
    assert bot.pre_decide(bot.CAMBO_TAG, dict(it)) is False


@pytest.mark.parametrize("it", KEEP_1912)
def test_real_news_sent_on_19_12_is_not_dropped_by_new_rules(it):
    it = dict(it)
    assert not fr.is_routine_kh_courtesy_event(it)
    assert not fr.is_third_country_only_news(it)
    assert not fr.is_blocked_tabloid_domain(it)
    assert bot.pre_decide(bot.CAMBO_TAG, it) is not False


def test_border_word_does_not_rescue_gift_visit_but_clash_does():
    gift = {"title": "លោក សុខ សូកេន ចុះសួរសុខទុក្ខ និងនាំយកអំណោយជូនកងកម្លាំងការពារព្រំដែន", "desc": "ការឈប់បាញ់"}
    clash = {"title": "កងទ័ពថៃបាញ់ប្រហារ ពេលមន្ត្រីនាំយកអំណោយជូនកងកម្លាំងការពារព្រំដែន", "desc": ""}
    assert fr.is_routine_kh_courtesy_event(gift)
    assert not fr.is_routine_kh_courtesy_event(clash)


def test_company_delegation_with_big_investment_is_kept():
    it = {"title": "ជំនួបពិភាក្សាការងារជាមួយគណៈប្រតិភូក្រុមហ៊ុនចិន វិនិយោគ ៥០០ លានដុល្លារ", "desc": ""}
    assert not fr.is_routine_kh_courtesy_event(it)


def test_international_section_judged_by_title_only():
    it = {"title": "អ៊ុយក្រែនវាយប្រហារស្ពានគ្រីមេ", "desc": "កម្ពុជា និងថៃ",
          "link": "https://www.freshnews.com.kh/internationalnews/1.html"}
    assert fr.is_pure_international_news(it)


def test_third_country_with_cambodia_or_mekong_is_kept():
    assert not fr.is_third_country_only_news({"title": "Myanmar scam centres move to Cambodia", "desc": ""})
    assert not fr.is_third_country_only_news({"title": "缅甸 湄公河 水坝", "desc": ""})


# 3. Mỗi (lãnh đạo, tỉnh) trong ngày tối đa 2 tin
@pytest.fixture
def _state(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setattr(bot, "_summary_cache", {})


def _it(i, title, ts=NOW):
    return {"id": i, "title": title, "source": "t", "link": f"https://example.com/{i}", "ts": ts}


def test_leader_event_cap_counts_sent_and_batch(_state):
    bot.STATE["items"]["old"] = {"id": "old", "title": "PM Hun Manet in Sihanoukville", "to": {CID: NOW - 3600}}
    batch = [(_it("a", "សម្ដេចធិបតី ហ៊ុន ម៉ាណែត ក្រុងព្រះសីហនុ", NOW - 60), set()),
             (_it("b", "Hun Manet: Sihanoukville economy slowed", NOW - 30), set()),
             (_it("c", "Hun Manet visits Siem Reap"), set())]
    assert bot._leader_event_cap_ids(CID, batch, NOW) == {"b"}


def test_leader_event_cap_resets_next_day_and_ignores_phnom_penh(_state):
    bot.STATE["items"]["o1"] = {"id": "o1", "title": "Hun Manet Sihanoukville", "to": {CID: NOW - 86400}}
    bot.STATE["items"]["o2"] = {"id": "o2", "title": "Hun Manet Sihanoukville", "to": {CID: NOW - 86400}}
    pp = [(_it(f"p{n}", "Hun Manet Phnom Penh meeting"), set()) for n in range(4)]
    assert bot._leader_event_cap_ids(CID, [(_it("x", "Hun Manet Sihanoukville"), set())] + pp, NOW) == set()


def test_leader_event_cap_can_be_disabled(_state, monkeypatch):
    monkeypatch.setenv("LEADER_EVENT_CAP", "0")
    batch = [(_it(str(n), "Hun Manet Sihanoukville"), set()) for n in range(4)]
    assert bot._leader_event_cap_ids(CID, batch, NOW) == set()

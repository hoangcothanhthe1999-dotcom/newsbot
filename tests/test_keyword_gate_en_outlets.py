"""Test offline: cổng từ khóa của collect_keyword không chặn tin của báo/kênh tiếng Anh chuyên về Campuchia
(Cambodianess, Khmer Times Breaking…) chỉ vì tiêu đề thiếu chữ 'Cambodia'. AI ai_relevant vẫn là người quyết định."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KW = "Campuchia: chính trị – quân sự – ngoại giao – kinh tế"
KX = {"smart": True, "title": "t", "vi": ["campuchia + chính trị", "campuchia + ngoại giao"],
      "gq": [], "en": ["Cambodia politics", "Cambodia military"], "desc": "d", "lang": "vi", "native": [], "v": 2}


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["kx"][KW] = dict(KX)
    mod.SESSION_STATS.pop("kw_gate", None)
    yield mod
    sys.path.remove(ROOT)


def item(now, title, domain, link, source="Nguồn", lang=None, vn=False):
    return {"id": title[:8], "title": title, "desc": "", "link": link, "source": source, "domain": domain,
            "ts": now - 600, "gnews": False, "vn": vn, "lang": lang or bot_lang(title), "official": False}


def bot_lang(title):
    return "km" if any("ក" <= c <= "៿" for c in title) else "en"


def run(bot, rows):
    now = 1_000_000.0
    its = [item(now, *r) for r in rows]
    return [i["title"] for i in bot.collect_keyword(KW, {"tgch:x": its}, now)]


def test_cambodianess_funan_techo_title_without_cambodia_word_passes_gate(bot):
    got = run(bot, [("Work Expands on Funan Techo Canal as Questions Remain Over Management",
                     "cambodianess.com", "https://cambodianess.com/article/work-expands-on-funan-techo-canal")])
    assert got == ["Work Expands on Funan Techo Canal as Questions Remain Over Management"]


def test_khmer_times_breaking_telegram_channel_passes_gate(bot):
    got = run(bot, [("VIDEO: Funan Techo Canal construction begins at 11 sites", "t.me",
                     "https://t.me/khmertimesbreakingnews/99800"),
                    ("Nearly 20,000 Yet to Return Home as Border Conflict Anniversary Nears", "t.me",
                     "https://t.me/s/freshnewsinternational/42500")])
    assert len(got) == 2


def test_unlisted_telegram_channel_and_foreign_outlet_still_blocked(bot):
    got = run(bot, [("VIDEO: Funan Techo Canal construction begins at 11 sites", "t.me", "https://t.me/otherchannel/1"),
                    ("Bangladesh garment workers return to factories as protests ease", "straitstimes.com",
                     "https://www.straitstimes.com/asia/south-asia/x")])
    assert got == []
    assert bot.SESSION_STATS["kw_gate"]


def test_khmer_language_items_of_listed_outlets_are_not_bypassed(bot):
    """Tin tiếng Khmer vẫn đi theo đường cũ (#137 lo phạm vi chat); sửa này chỉ cho tiếng Anh."""
    got = run(bot, [("ក្រសួងកសិកម្ម ជំរុញការនេសាទ", "cambodianess.com", "https://cambodianess.com/kh/1")])
    assert got == []


def test_vietnamese_press_never_bypassed(bot):
    got = run(bot, [("Chuyen bay moi", "cambodianess.com", "https://cambodianess.com/a", "Nguồn", "en", True)])
    assert got == []


def test_keyword_match_still_works_for_other_outlets(bot):
    got = run(bot, [("Cambodia politics heat up", "straitstimes.com", "https://www.straitstimes.com/a")])
    assert got == ["Cambodia politics heat up"]


def test_plain_keyword_does_not_bypass_gate_for_listed_outlets(bot):
    """Từ khóa thường (không 'smart') của chat khác: tin báo Anh ngữ chuyên Campuchia vẫn phải khớp chữ."""
    kw = "Bitcoin"
    bot.STATE["kx"][kw] = {"smart": False, "title": "t", "vi": [], "gq": [], "en": [], "desc": "d", "lang": "en",
                           "native": [], "v": 2}
    now = 1_000_000.0
    its = [item(now, "Girl wins national chess title", "khmertimeskh.com", "https://khmertimeskh.com/x"),
           item(now, "Dengue cases rise in Phnom Penh", "t.me", "https://t.me/khmertimesbreakingnews/1")]
    assert bot.collect_keyword(kw, {"tgch:x": its}, now) == []


def test_kiripost_short_domain_is_listed(bot):
    got = run(bot, [("Funan Techo canal works advance", "kiripo.st", "https://kiripo.st/abc")])
    assert got == ["Funan Techo canal works advance"]


def test_cambodia_smart_keyword_passes_relevant_khmer_press_items(bot):
    got = run(bot, [
        ("សហភាពអឺរ៉ុបថាគម្រោងទឹកស្អាតបាក់ខែងតម្លៃ៦០០លានអឺរ៉ូដែលខ្លួនអភិវឌ្ឍគឺសម្រាប់បម្រើពលរដ្ឋជាង២លាននាក់នៅភ្នំពេញនិងក្រុងតាខ្មៅ",
         "t.me", "https://t.me/kiripostkhmer/6798"),
        ("BREAKING៖ លោក ហ៊ុន ម៉ាណែត បញ្ជាឱ្យអន្តរាគមន៍សង្គ្រោះពលរដ្ឋកម្ពុជាដែលត្រូវបានបង្ខំឱ្យចូលរួមក្នុងសង្គ្រាមនៅអ៊ុយក្រែន",
         "t.me", "https://t.me/kiripostkhmer/6808"),
        ("លោកនាយករដ្ឋមន្ត្រី ហ៊ុន ម៉ាណែត បានបញ្ជាឱ្យអាជ្ញាធរជួយសង្គ្រោះពលរដ្ឋខ្មែរជាបន្ទាន់ ដែលត្រូវបានបោកបញ្ឆោតដោយបណ្តាញជ្រើសរើសបុគ្គលិកក្លែងក្លាយនៅប",
         "t.me", "https://t.me/kiripostkhmer/6810"),
        ("លោក Igor Driesmans ឯកអគ្គរដ្ឋទូតសហភាពអឺរ៉ុប បានប្រកាន់ជំហរដែលអះអាងថា រុស្ស៊ីកំពុងជ្រើសរើសពលរដ្ឋកម្ពុជាឱ្យទៅប្រយុទ្ធនៅអ៊ុយក្រែន ដោយលើកភស្តុតា",
         "t.me", "https://t.me/kiripostkhmer/6811"),
        ("រដ្ឋមន្ត្រីសាធារណការ និងអភិបាលខេត្តស្វាយរៀង ចុះពិនិត្យហេដ្ឋារចនាសម្ព័ន្ធតាមបណ្តោយព្រំដែនកម្ពុជា-វៀតណាម",
         "kampucheathmey.com", "https://www.kampucheathmey.com/local-news/1224671"),
        ("កងទ័ពជើងទឹកនិងអាកាស កម្ពុជា-ចិន បិទបញ្ចប់សមយុទ្ធនាគមាស ឆ្នាំ២០២៦ ដោយជោគជ័យ",
         "dap-news.com", "https://dap-news.com/national/2026/12/06/142"),
        ("លោក ដូណាល់ ត្រាំ ស្នើដំឡើងពន្ធគយថ្មីលើប្រទេសដៃគូពាណិជ្ជកម្ម ១៤ រួមទាំងកម្ពុជា ដើម្បីការពារឧស្សាហកម្មអាមេរិក",
         "dap-news.com", "https://dap-news.com/economy/2026/12/06/751"),
        ("សម្តេច ហ៊ុន សែន រំលឹកពីការដកថវិកាជាតិទិញអាវុធ រថក្រោះ និងដ្រូន ត្រៀមយថាហេតុ",
         "thmeythmey.com", "https://thmeythmey.com/2026/12/06/78809"),
        ("លោក វង្សី វិស្សុត៖ អ្វីដែលកម្ពុជាចង់បាន គឺគុណភាពនៃការវិនិយោគជួយធ្វើទំនើបកម្មឧស្សាហកម្ម",
         "thmeythmey.com", "https://thmeythmey.com/2026/12/06/b85076c7"),
        ("សម្តេចធិបតី ហ៊ុន ម៉ាណែត បញ្ជាឱ្យសង្គ្រោះពលរដ្ឋកម្ពុជាដែលត្រូវបានបោកបញ្ឆោតឱ្យទៅប្រយុទ្ធនៅអ៊ុយក្រែន",
         "t.me", "https://t.me/freshnewsasia/6818"),
    ])
    assert len(got) == 10


def test_cambodia_smart_keyword_keeps_unrelated_khmer_items_out_of_ai_queue(bot):
    got = run(bot, [
        ("ក្លឹបធរណីវិទ្យាកម្ពុជារៀបចំកម្មវិធីប្រកួតប្រជែងរូបវិទ្យាឆ្នាំ២០២៦លើកទី២",
         "t.me", "https://t.me/kiripostkhmer/6799"),
        ("កូកា-កូឡា ខ្មែរ ជួយគាំទ្រដល់គ្រួសារខ្មែរចំនួន ៣,០០០ គ្រួសារ",
         "t.me", "https://t.me/kiripostkhmer/6801"),
        ("ការតាំងពិព័រណ៍គ្រឿងអលង្ការដែលមានអាយុកាលជាង ២ ៣០០ ឆ្នាំ នៅសារមន្ទីរជាតិកម្ពុជា",
         "t.me", "https://t.me/kiripostkhmer/6807"),
        ("កោះរ៉ុងហាមឃាត់ការជក់បារីនៅតាមឆ្នេរខ្សាច់ និងទីតាំងផ្សេងទៀត",
         "t.me", "https://t.me/kiripostkhmer/6812"),
        ("ពលរដ្ឋ៣សហគមន៍នៅភ្នំពេញទទូចអាជ្ញាធរពន្លឿនការចេញបណ្ណកម្មសិទ្ធិដីធ្លី",
         "t.me", "https://t.me/kiripostkhmer/6802"),
        ("មានគេផ្តល់ការងារនៅក្រៅប្រទេស? ពិនិត្យជាមុនសិន មុនពេលចេញដំណើរ។",
         "t.me", "https://t.me/kiripostkhmer/6815"),
        ("ទីភ្នាក់ងារសារព័ត៌មានរដ្ឋវៀតណាម បានរាយការណ៍ថា តុលាការមួយនៅក្នុងប្រទេសវៀតណាម បានកាត់ទោសដាក់ពន្ធនាគារលើអ្នកនិពន្ធ និងអ្នកបោះពុម្ព",
         "t.me", "https://t.me/kiripostkhmer/6800"),
        ("បទល្មើសពាក់ព័ន្ធនឹងវិស័យព្រៃឈើមានចំនួនច្រើនជាងគេ ក្នុងចំណោមបទល្មើសធនធានធម្មជាតិសរុប ២០៥៦ ករណី",
         "t.me", "https://t.me/kiripostkhmer/6816"),
        ("អង្គការសង្គមស៊ីវិលចំនួន ៧១ ស្ថាប័ន កំពុងជំរុញឱ្យអាជ្ញាធរចាប់ខ្លួនអតីតមន្ត្រីនគរបាលម្នាក់ ដែលត្រូវបានកាត់ទោសពីបទរំលោភក្មេងស្រី",
         "t.me", "https://t.me/kiripostkhmer/6817"),
        ("ឯកអគ្គរដ្ឋទូតអាម៉េរិកថ្មីមើលឃើញសក្តានុពលវិស័យ AI ពាណិជ្ជកម្មអនឡាញ និងអាកាសចរណ៍នៅកម្ពុជា តែមិនបាននិយាយពីការដំឡើងពន្ធនាំចូល",
         "t.me", "https://t.me/kiripostkhmer/6809"),
        ("លោក Hegseth ជំរុញការអនុម័តផ្ដល់កញ្ចប់ថវិកាយោធា១,៥ទ្រីលានដុល្លារ ក្នុងឆ្នាំ២០២៧",
         "thmeythmey.com", "https://thmeythmey.com/2026/12/06/hegseth"),
        ("ក្រុមជួញដូរគ្រឿងញៀនប្រើយន្តហោះយោធាម៉ាឡេស៊ី ២១លើក ដើម្បីរត់ពន្ធម៉ាទឹកកក ៣ តោន",
         "thmeythmey.com", "https://thmeythmey.com/2026/12/06/malaysia"),
        ("សម្ដេចធិបតី ហ៊ុន ម៉ាណែត ត្រូវបន្តស្វែងរកអ្នកផ្ទុកមេរោគអេដស៍ ជាង២ពាន់នាក់ មកទទួលសេវាព្យាបាល",
         "dap-news.com", "https://dap-news.com/2026/12/06/hiv"),
        ("សម្តេចធិបតី ហ៊ុន ម៉ាណែត និងលោកជំទាវ អញ្ជើញចូលរួមពិធីអបអរសាទរអាពាហ៍ពិពាហ៍ខ្មែរ",
         "freshnewsasia.com", "https://freshnewsasia.com/2026/12/06/wedding"),
        ("មិត្តហ្វូន ដាក់ឱ្យដំណើរការសេវាអ៊ីនធឺណិត 5G FWA ថ្មី សម្រាប់គ្រួសារនៅកម្ពុជា",
         "dap-news.com", "https://dap-news.com/2026/12/06/5g"),
        ("ប្រមុខការទូតអ៉ីរ៉ង់-អារ៉ាប៊ីសាអូឌីត ជួបពិភាក្សាគ្នាក្នុងទីក្រុងដូហា",
         "freshnewsasia.com", "https://freshnewsasia.com/2026/12/06/iran-saudi"),
        ("នាយក CIA អាមេរិក៖ រុស្ស៉ីទំនងជានឹងមិនពិចារណាលើការបិទបញ្ចប់សង្រ្គាមអ៊ុយក្រែនទេ រហូតដល់រដូវផ្ការីកឆ្នាំក្រោយ",
         "freshnewsasia.com", "https://freshnewsasia.com/2026/12/06/cia-russia-ukraine"),
        ("អ្នកនេសាទខ្មែរ\u200bម្នាក់\u200bសរសេរលិខិតថ្លែងអំណរគុណដល់កងកម្លាំងសមយុទ្ធនាគមាស ដែលបានជួយសង្គ្រោះរូបលោក",
         "postkhmer.com", "https://postkhmer.com/2026/12/06/fisherman-thanks"),
        ("ការស្ទង់មតិ៖ តើអ្នកទុកចិត្តប្រទេសណាខ្លាំងបំផុតក្នុងនាមជាដៃគូរបស់កម្ពុជា?",
         "t.me", "https://t.me/kiripostkhmer/6813"),
        ("នៅពេលដែលការលក់សំបុត្រចូលទស្សនារមណីយដ្ឋានអង្គរនៅតែបន្តធ្លាក់ចុះ អ្នកជំនាញម្នាក់បានព្រមានថា ស្ថានភាពនេះកំពុងបង្កផលប៉ះពាល់ផ្នែកសេដ្ឋកិច្ចកាន់តែ",
         "t.me", "https://t.me/kiripostkhmer/6814"),
        ("មហាសន្និបាតធុរជនចិនទៀជីវពិភពលោក លើកទី១១ នៅកម្ពុជា នឹងពង្រីកបណ្តាញវិនិយោគពីតំបន់មេគង្គទៅកាន់ពិភពលោក",
         "thmeythmey.com", "https://thmeythmey.com/2026/12/06/2f186b69"),
        ("កម្ពុជា នឹងបើកជើងហោះហើរលើកដំបូងទៅកាន់ប្រទេសរុស្ស៊ី នៅថ្ងៃទី២៤ ខែធ្នូ ឆ្នាំ២០២៦ខាងមុខ",
         "freshnewsasia.com", "https://freshnewsasia.com/2026/12/06/099e8211"),
    ])
    assert got == []


def test_khmer_anchor_recovers_additional_national_interest_ledger_items(bot):
    got = run(bot, [
        ("យុវជនខ្មែរម្នាក់ទៀត ត្រូវបានសាច់ញាតិអះអាងថា កំពុងចាញ់បោកមេខ្យល់ទៅរុស្ស៊ី និងអំពាវនាវឲ្យថ្នាក់ដឹកនាំជួយអន្តរាគមន៍វិលត្រឡប់មកវិញ",
         "freshnewsasia.com", "https://freshnewsasia.com/2026/12/06/russia-recruitment"),
        ("ក្រសួងការបរទេស បញ្ជាក់ឡើងវិញនូវការប្តេជ្ញាចិត្តឥតងាករេរបស់កម្ពុជា ចំពោះសេចក្តីថ្លែងការណ៍រួមទីក្រុងគូឡាឡាំពួ",
         "dap-news.com", "https://dap-news.com/2026/12/06/kuala-lumpur-joint-statement"),
        ("កម្ពុជា ពង្រឹងវិធានការទប់ស្កាត់ ការនាំចូល ការស្តុកទុក និងកែច្នៃសំណល់បរិក្ខារអគ្គិសនី និងអេឡិចត្រូនិក",
         "dap-news.com", "https://dap-news.com/2026/12/06/e-waste-import"),
        ("១១ខែ ពន្ធដារប្រមូលចំណូលឱ្យជាតិ បាន ៣ ៦៧៨លានដុល្លារ ស្មើជិត៩៧ភាគរយនៃផែនការ",
         "thmeythmey.com", "https://thmeythmey.com/2026/12/06/tax-revenue"),
        ("គយ សម្រេចកែសម្រួលការបិទត្រាពន្ធគយលើមុខទំនិញមួយចំនួន",
         "thmeythmey.com", "https://thmeythmey.com/2026/12/06/customs-tax-stamp"),
        ("សម្តេចតេជោ ហ៊ុន សែន៖ កម្ពុជា ចាកចេញពីចំណាត់ក្រុមប្រទេសអភិវឌ្ឍន៍តិចតួចនៅឆ្នាំ២០២៩ គឺដើម្បីពង្រឹងភាពធន់របស់ខ្លួន",
         "cnc.com.kh", "https://cnc.com.kh/2026/12/06/ldc-graduation"),
        ("សម្តេចតេជោ ហ៊ុន សែន កោតសរសើរ រាជរដ្ឋាភិបាល ដែលប្រឹងប្រែងធានាស្ថិរភាព និងភាពធន់នៃសាច់ប្រាក់ ខណៈកម្ពុជាជួបសភាពការណ៍ចល័តជាច្រើន ទាំងវិបត្តិហិរញ្ញវត្ថុ",
         "cnc.com.kh", "https://cnc.com.kh/2026/12/06/liquidity-resilience"),
        ("សម្តេចធិបតី ហ៊ុន ម៉ាណែត ណែនាំឱ្យបន្តចាត់ទុកសុវត្ថិភាព និងសន្តិសុខអាកាសចរណ៍ជាអាទិភាពចម្បង",
         "dap-news.com", "https://dap-news.com/2026/12/06/aviation-security"),
    ])
    assert len(got) == 7


def test_khmer_anchor_recovers_trade_security_and_senior_official_items(bot):
    got = run(bot, [
        ("សមាគមអ្នកចិញ្ចឹមសត្វកម្ពុជា គាំទ្រយ៉ាងពេញទំហឹងចំពោះវិធានការផ្អាកជាបណ្តោះអាសន្ននូវការផ្តល់គុណវុឌ្ឍិនាំចូលសាច់បង្កក",
         "tvk.gov.kh", "https://tvk.gov.kh/2026/12/06/frozen-meat-import"),
        ("សម្ដេចធិបតី ណែនាំឱ្យបន្តចាត់ទុកសុវត្ថិភាព និងសន្តិសុខអាកាសចរណ៍ជាអាទិភាពចម្បង",
         "dap-news.com", "https://dap-news.com/2026/12/06/aviation-security"),
        ("ឧបនាយករដ្ឋមន្រ្តីប្រចាំការ វង្សី វិស្សុត អញ្ជើញទៅបំពេញទស្សនកិច្ចការងារនៅសិង្ហបុរី",
         "freshnewsasia.com", "https://freshnewsasia.com/2026/12/06/vongsy-singapore"),
    ])
    assert len(got) == 3


def test_khmer_anchor_does_not_bypass_unlisted_channel_or_plain_keyword(bot):
    title = "លោក ហ៊ុន ម៉ាណែត បញ្ជាឱ្យអន្តរាគមន៍សង្គ្រោះពលរដ្ឋកម្ពុជា"
    got = run(bot, [(title, "t.me", "https://t.me/unlistedchannel/1")])
    assert got == []

    kw = "Bitcoin"
    bot.STATE["kx"][kw] = {"smart": False, "title": "Bitcoin", "vi": [], "gq": [], "en": ["Bitcoin"],
                           "desc": "Bitcoin", "lang": "en", "native": [], "v": 2}
    now = 1_000_000.0
    it = item(now, title, "t.me", "https://t.me/kiripostkhmer/6808")
    assert bot.collect_keyword(kw, {"tgch:x": [it]}, now) == []

def test_khmer_anchor_requires_smart_cambodia_and_approved_source(bot):
    title = "លោក ហ៊ុន ម៉ាណែត បញ្ជាឱ្យអន្តរាគមន៍សង្គ្រោះពលរដ្ឋកម្ពុជានៅអ៊ុយក្រែន"
    now = 1_000_000.0

    # Nội dung khớp neo nhưng website không thuộc nguồn Khmer tier 2.
    untrusted = item(now, title, "random-example.net", "https://random-example.net/story")
    assert bot.collect_keyword(KW, {"src:random-example.net": [untrusted]}, now) == []

    # Cùng tiêu đề trên kênh Telegram được duyệt vẫn qua cổng.
    approved = item(now, title, "t.me", "https://t.me/freshnewsasia/6818")
    assert [x["title"] for x in bot.collect_keyword(KW, {"tgch:freshnewsasia": [approved]}, now)] == [title]

    # Smart query khác Campuchia không được kích hoạt bộ neo này.
    other_kw = "Thái Lan: chính trị – quân sự"
    bot.STATE["kx"][other_kw] = dict(KX)
    assert bot.collect_keyword(other_kw, {"tgch:freshnewsasia": [approved]}, now) == []


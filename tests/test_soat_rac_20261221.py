"""Soát rác 21/12 (khung 24h đến 10:19 21/12): 48 tin gửi, ~15 rác (31%), trùng 2 (4%).
Luật mới: tin nội bộ Thái không dính Campuchia/biên giới/quân sự/Mekong/ASEAN; bảng tỷ giá hằng ngày;
báo Việt Nam (kể cả lối ưu tiên lãnh đạo/biên giới của PR 450). Tin dưới đây là tin thật đã gửi."""
import pytest

import bot
import filter_rules as fr

CAMBO = bot.CAMBO_TAG
WATCH = "👁 Phát biểu của Thủ tướng Hun Manet"

JUNK_2112 = [
    pytest.param({"title": "THAILAND DEPLOYS AI CAMERAS TO TACKLE NORTHERN HAZE", "desc": "The government is preparing to tackle forest fires and PM2.5 pollution in upper northern Thailand ahead of the expected peak in February 2027, using newly developed Thai thermal imaging technology supported by AI and satellite data.", "domain": "youtube.com", "link": "https://www.youtube.com/watch?v=wepw9Sv96dg", "source": "NBT World"}, id='W24'),
    pytest.param({"title": "บุกรวบหนุ่มอินเดีย 2 แก๊งคอลเซ็นเตอร์ หนีหมายจับสหรัฐฯ ซุกโรงแรมพัทยา 21.12.26 | 09:35 น.", "desc": "", "domain": "matichon.co.th", "link": "https://www.matichon.co.th/local/news_6020883", "source": "Matichon"}, id='W45'),
    pytest.param({"title": "(คลิป)เปิดร่างเขตคุมมลพิษข้ามแดนลุ่มน้ำเชียงใหม่-เชียงราย ก่อนนัดรับฟังความเห็นพรุ่งนี้(22 ธ.ค.)", "desc": "เชียงใหม่ / เชียงราย - กระทรวงทรัพย์ฯ เตรียมเปิดเวทีพรุ่งนี้(22 ธ.ค.) รับฟังความเห็นก่อนกำหนดเขตควบคุมมลพิษลุ่มน้ำกก-น้ำสาย-น้ำรวก ตั้งแต่แม่อาย เชียงใหม่-เชียงแสน เชียงราย เผยร่างเบื้องต้นขีดเส้น 20 กว่าตำบล 8 อำเภอ เป็นพื้นที่เส", "domain": "mgronline.com", "link": "https://mgronline.com/local/detail/9690000119594", "source": "Manager Online (MGR)"}, id='W46'),
    pytest.param({"title": "Foreign Exchange Rates in Cambodia", "desc": "", "domain": "akp.gov.kh", "link": "https://akp.gov.kh/post/detail/390138", "source": "AKP – Thông tấn xã Campuchia"}, id='W39'),
    pytest.param({"title": "Campuchia dự kiến chi 300 triệu USD mua xe tăng và UAV", "desc": "ANTD.VN - Chủ tịch Thượng viện Hun Sen cho biết Campuchia đang thúc đẩy kế hoạch phân bổ 300 triệu USD mua sắm xe tăng, UAV, đạn dược và các khí tài quân sự khác nhằm chuẩn bị cho những tình huống cấp ...", "domain": "anninhthudo.vn", "link": "https://www.anninhthudo.vn/campuchia-du-kien-chi-300-trieu-usd-mua-xe-tang-va-uav-post678339.antd", "source": "anninhthudo.vn"}, id='W10'),
]

# 21/12: tin chính trị nội bộ Thái không phải biến động lớn (xem test_thai_noi_bo_20261221.py).
THAI_POLITICS_TO_AI = [
    pytest.param({"title": "สิ้นตำนาน &#039;บิ๊กจิ๋ว&#039; พล.อ.ชวลิต ยงใจยุทธ อดีตนายกฯ ถึงแก่อสัญกรรมวัย 95 ปี", "desc": "", "domain": "bangkokbiznews.com", "link": "https://www.bangkokbiznews.com/news/1265498", "source": "Krungthep Turakij"}, id='W22'),
    pytest.param({"title": "เท้ง ขอบคุณปชช. โหวตนิด้าโพลหนุนนั่งนายกฯ-เลือกปชน.ที่ 1 พร้อมทำงานหนักขึ้น ให้ฝันเป็นจริง 21.12.26 | 07:52 น.", "desc": "", "domain": "matichon.co.th", "link": "https://www.matichon.co.th/politics/news_6020835", "source": "Matichon"}, id='W26'),
    pytest.param({"title": "About politics: PP risks losing Pheu Thai; Klatham waits for deal", "desc": "", "domain": "bangkokpost.com", "link": "https://www.bangkokpost.com/thailand/politics/3376105/about-politics-pp-risks-losing-pheu-thai-klatham-waits-for-deal", "source": "Bangkok Post"}, id='W35'),
]

KEEP_2112 = [
    pytest.param({"title": "Lo sợ đụng độ lần 3: người dân nghe tiếng súng, tin đồn กัมพูชา di chuyển", "desc": "", "domain": "amarintv.com", "source": "amarintv.com", "link": "https://www.amarintv.com/news/1"}, id='th-cambodia'),
    pytest.param({"title": "รมว.กลาโหม ย้ำคัดเลือกทหารกองประจำการต้องราบรื่น", "desc": "", "domain": "matichon.co.th", "source": "Matichon", "link": "https://www.matichon.co.th/politics/1"}, id='th-military'),
    pytest.param({"title": "คลิป วางระเบิดใหม่ ใกล้แนวลาดตระเวน", "desc": "", "domain": "pptvhd36.com", "source": "PPTV", "link": "https://www.pptvhd36.com/news/1"}, id='th-mine'),
    pytest.param({"title": "Anutin rejects reopening checkpoints until conditions met", "desc": "The border crossings remain closed.", "domain": "bangkokpost.com", "source": "Bangkok Post", "link": "https://www.bangkokpost.com/thailand/1"}, id='bp-border'),
    pytest.param({"title": "សម្តេចធិបតី ៖ កម្ពុជាគ្មានការចាំបាច់ទៅលួចវប្បធម៌ប្រពៃណីពីប្រទេសណាឡើយ", "desc": "", "domain": "t.me", "source": "Khaosod/CNC", "link": "https://t.me/cnc/1"}, id='kh-title-thai-source'),
    pytest.param({"title": "Foreign minister says more than 20 Thais recruited as mercenaries", "desc": "", "domain": "bangkokpost.com", "source": "Bangkok Post", "link": "https://www.bangkokpost.com/1"}, id='mercenaries-left-to-ai'),
    pytest.param({"title": "NBC cuts reserve requirement amid riel exchange rate pressure", "desc": "", "domain": "khmertimeskh.com", "source": "Khmer Times", "link": "https://www.khmertimeskh.com/1"}, id='fx-policy'),
]

@pytest.mark.parametrize("item", JUNK_2112)
def test_junk_2112_dropped_before_ai(item):
    assert bot.pre_decide(CAMBO, dict(item)) is False
    # cả khi tin mang tag 👁 (bảng tỷ giá, báo VN từng lọt qua tag này)
    if item["domain"] in ("akp.gov.kh", "anninhthudo.vn"):
        assert bot.pre_decide(WATCH, dict(item)) is False

@pytest.mark.parametrize("item", THAI_POLITICS_TO_AI)
def test_thai_politics_chatter_dropped_before_ai(item):
    # 21/12 tối (Boss: quá nhiều rác Thái): cáo phó, thăm dò, đồn đoán đảng không phải biến động lớn -> bỏ trước AI
    it = dict(item)
    assert bot.pre_decide(CAMBO, it) is False
    assert fr.thai_item_needs_cambodia_link(it)


@pytest.mark.parametrize("item", KEEP_2112)
def test_keep_2112_not_dropped_by_new_rules(item):
    it = dict(item)
    assert not fr.is_thai_domestic_only_news(it)
    assert not fr.is_daily_fx_table(it)
    assert bot.pre_decide(CAMBO, it) is not False

def test_keyword_priority_gate_skips_vietnamese_press():
    import inspect
    src = inspect.getsource(bot)
    assert 'elif x.get("smart") and not it.get("vn") and is_keyword_gate_priority(it):' in src


# Gốc rễ (21/12): gemini-flash-lite chấm 99% lượt và xếp cấp B cho tin nước ngoài không nhắc Campuchia.
# 21/12 chiều: tin báo Thái không xét neo từ khóa nữa mà xét lý do tác động AI nêu (test_thai_noi_bo_20261221.py).
LEVEL_B_NO_ANCHOR = [
    {"title": "2026: Thailand navigates new political chapter amid economic, security challenges", "desc": "", "domain": "thestar.com.my", "source": "The Star", "link": "https://www.thestar.com.my/1"},
    {"title": "Malaysia expands 5G network coverage to rural Sabah", "desc": "", "domain": "thestar.com.my", "source": "The Star", "link": "https://www.thestar.com.my/2"},
]
LEVEL_B_ANCHORED = [
    {"title": "How long can communities cope with the economic impact of Cambodia-Thailand border closure?", "desc": "", "domain": "t.me", "source": "Khmer Times Breaking News", "link": "https://t.me/khmertimesbreakingnews/1"},
    {"title": "ทหารพรานสระแก้ว รวบแรงงานกัมพูชา 5 ราย ลอบเข้าไทยทำงาน", "desc": "", "domain": "77kaoded.news", "source": "77kaoded.news", "link": "https://www.77kaoded.news/1"},
    {"title": "ฝ่ายค้านยื่นญัตติอภิปรายไม่ไว้วางใจนายกฯ", "desc": "", "domain": "matichon.co.th", "source": "Matichon", "link": "https://www.matichon.co.th/1"},
    {"title": "柬泰边境局势紧张", "desc": "", "domain": "news.cn", "source": "Xinhua", "link": "https://www.news.cn/1"},
    {"title": "ឯកឧត្តម ជួបពិភាក្សាជាមួយវិនិយោគិនកូរ៉េ", "desc": "", "domain": "t.me", "source": "Senate", "link": "https://t.me/senate/1"},
]


@pytest.mark.parametrize("item", LEVEL_B_NO_ANCHOR)
def test_level_b_without_cambodia_anchor_is_dropped(item):
    assert fr.level_b_lacks_anchor(dict(item))


@pytest.mark.parametrize("item", LEVEL_B_ANCHORED)
def test_level_b_with_anchor_or_cambodian_source_is_kept(item):
    assert not fr.level_b_lacks_anchor(dict(item))


def test_ai_relevant_applies_level_b_anchor_check(monkeypatch):
    it = dict(LEVEL_B_NO_ANCHOR[0], id="lvlb-1")
    tag = bot.tag_criterion(CAMBO)
    monkeypatch.setattr(bot, "gemini", lambda prompt, *a, **k: '[{"i":1,"ok":true,"c":"hi","s":5,"level":"B","domain":1,"r":"Chính trị Thái"}]')
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    ok, _unknown = bot.ai_relevant([(it, tag)])
    assert ("lvlb-1", tag) not in ok


def test_ai_relevant_keeps_same_item_without_anchor_check(monkeypatch):
    # đối chứng: tắt kiểm neo thì AI giữ tin này, nên test trên thật sự đo kiểm neo
    it = dict(LEVEL_B_NO_ANCHOR[0], id="lvlb-2")
    tag = bot.tag_criterion(CAMBO)
    monkeypatch.setattr(bot, "level_b_lacks_anchor", lambda _it: False)
    monkeypatch.setattr(bot, "gemini", lambda prompt, *a, **k: '[{"i":1,"ok":true,"c":"hi","s":5,"level":"B","domain":1,"r":"Chính trị Thái"}]')
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    ok, _unknown = bot.ai_relevant([(it, tag)])
    assert ("lvlb-2", tag) in ok

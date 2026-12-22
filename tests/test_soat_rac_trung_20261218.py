"""5 bản sửa Boss duyệt 18/12: chặn hành chính/EOI/hội thảo/bổ nhiệm cấp vụ, thời tiết + chúc mừng xã giao,
siết prompt AI, giữ tin nghi trùng khi AI soát trùng lỗi, gộp cụm sự kiện cùng loạt (TAFTAC)."""
import inspect
import json
from datetime import datetime

import pytest

import ai_pipeline
import bot

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"
SEARCH_TAG = "🔎 Campuchia: chính trị – quân sự – ngoại giao – kinh tế"

JUNK_1812 = [
    pytest.param({"title": "ឯកឧត្តមឧបនាយករដ្ឋមន្ត្រី ហ៊ុន ម៉ានី អបអរសាទរស្នាដៃនវានុវត្តន៍ថ្នាល verify.gov.kh របស់ក្រសួងប្រៃសណីយ៍និងទូរគមនាគមន៍ ព្រមទាំងជំរុញឱ្យខ្មែរចេះឱ្យតម្លៃ ឱ្យពិន្ទុ និងសាទរអ្វីដែលកូនខ្មែរធ្វើបាន", "desc": "ក្នុងពិធីបើក «វេទិកាចែករំលែកចំណេះដឹង និងបទពិសោធរបស់អតីតសិក្ខាកាម នៃវគ្គភាពជាអ្នកដឹកនាំ និងនវានុវត្តន៍ របស់សាលាភូមិន្ទរដ្ឋបាល» នាព្រឹកថ្ងៃទី១៧ ខែធ្នូ ឆ្នាំ២០២៦ នៅសាកលវិទ្យាល័យការពារជាតិ ឯកឧត្តម ហ៊ុន ម៉ានី ឧបនាយករដ្ឋមន្ត្រី រដ្ឋមន្ត្រីក្រសួងមុខងារសាធារណៈ បានថ្លែងអំណរគុណដល់ឯកឧត្តម ជា វ៉ាន់ដេត រដ្ឋមន្ត្", "domain": "t.me", "link": "https://t.me/mcsgovkh/30500"}, id='W0'),
    pytest.param({"title": "ឯកឧត្តម ចាន់ សុធា អញ្ជើញដឹកនាំកិច្ចប្រជុំបូកសរុបលទ្ធផល និងបិទបញ្ចប់បេសកកម្មរបស់ធនាគារពិភពលោក ក្នុងការរៀបចំគម្រោងជំរុញការអភិវឌ្ឍសេដ្ឋកិច្ចមូលដ្ឋានធន់នឹងការប្រែប្រួលអាកាសធាតុប្រកបដោយចីរភាព (SCALED)", "desc": ".................................................. ទទួលបានព័ត៌មានថ្មីៗ ពាក់ព័ន្ធនឹងក្រសួងមហាផ្ទៃ សូមតាមដាននៅលើឆាណែលតេឡេក្រាម និង platform ខាងក្រោម៖", "domain": "t.me", "link": "https://t.me/moi_news/19165"}, id='W16'),
    pytest.param({"title": "សេចក្តីប្រកាសព័ត៌មាន ស្ដីពីលទ្ធផល អ.ប.ព. ចូលរួមសិក្ខាសាលាគំរូប្រចាំឆ្នាំ២០២៦ របស់ APG 2026 កូឡាឡាំពួរ ថ្ងៃទី១៤-១៦ ខែធ្នូ ឆ្នាំ២០២៦។ NEW", "desc": "", "domain": "acu.gov.kh", "link": "https://acu.gov.kh/index.php?6f4922f45568161a8cdf4ad2299f6d23=2197"}, id='W41'),
    pytest.param({"title": "柬埔寨未来一个多月夜间及清晨降温伴雾", "desc": "【本报消息】柬埔寨水源气象部17日发布通告称，受东北季风增强影响，12月21日至2027年2月5日期间，全国部分地区夜间及清晨将出现降温，并伴随大雾天气，或对交通出行造成影响。 通告指出，在此期间平原地区包括卜迭棉芷省、马德望省、暹粒省、菩萨省、磅清扬省、磅通省、磅湛省、特本克蒙省、波罗勉省、干拉省、柴桢省、茶胶省及金边市最低气温22℃，最高34℃。 高原地区包括奥多棉芷省、拜林省、柏威夏省、桔井省、拉达那基里省、蒙多基里省、实居省、上丁省，以及豆蔻山脉和扁担山脉地区最低气温20℃，最高31℃。 沿海地区包括国公省、西哈努克省、贡不省、白马省及卜哥山脉地区最低气温21℃，最高34℃，整体气温略", "domain": "jianhuadaily.com", "link": "https://www.jianhuadaily.com/20261218/383154"}, id='W67'),
    pytest.param({"title": "1 English REQUEST FOR EXPRESSIONS OF INTEREST Technical Study of Distribution Extension and Strengthening in Cambodia Individual Consultant (Time-Based Contract)", "desc": "", "domain": "dap-news.com", "link": "https://dap-news.com/en/2026/12/18/655416/"}, id='W71'),
    pytest.param({"title": "ADB appoints Safdar Parvez to oversee SEA operations", "desc": "December 18, 2026 #Business The Asian Development Bank (ADB) on Wednesday appointed Safdar Parvez as director-general of its Southeast Asia Department, placing him in charge of the bank’s operations across the region, including Cambodia. READ HERE: https://www.khmertimeskh.com/502074863/adb-appoints", "domain": "t.me", "link": "https://t.me/khmertimesbreakingnews/100771"}, id='W79'),
]

@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "event_merge_calls", {})
    monkeypatch.setitem(bot.STATE, "event_merged", [])
    monkeypatch.setitem(bot.STATE, "event_merge_seen", {})
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "log_dropped", lambda *a, **k: None)
    for k in ("FINAL_DEDUPE", "EVENT_MERGE", "EVENT_MERGE_MAX_CALLS", "DEDUPE_HOLD"):
        monkeypatch.delenv(k, raising=False)

@pytest.fixture(autouse=True)
def _loi_soat_trung_cu(monkeypatch):
    """Các ca ở tệp này kiểm lối soát trùng cũ, còn giữ làm đường lui khi đặt FINAL_GATE=0."""
    monkeypatch.setenv("FINAL_GATE", "0")


# 1-2. Tin rác thật hôm 18/12 (W0 W16 W41 W67 W71 W79)
@pytest.mark.parametrize("it", JUNK_1812)
@pytest.mark.parametrize("tag", [bot.CAMBO_TAG, SEARCH_TAG])
def test_junk_1812_dropped(it, tag):
    assert bot.pre_decide(tag, it) is False
    assert bot.fallback_ok(it) is False


def test_watch_tag_not_dropped_by_new_rules():
    it = {"title": "ADB appoints Safdar Parvez to oversee SEA operations", "desc": "appointed as director-general"}
    assert bot.pre_decide("👁 ADB", it) is not False


@pytest.mark.parametrize("it", [
    {"title": "ADB approves $50 million loan for Cambodia water supply", "desc": ""},
    {"title": "World Bank mission wrap-up: $100 million loan for rural roads agreed", "desc": ""},
    {"title": "King appoints new Defence Minister", "desc": "appointed as minister, former director-general"},
    {"title": "Cambodia appoints new ambassador to Thailand", "desc": "former director of department"},
    {"title": "Weather department warns of floods in five provinces", "desc": ""},
    {"title": "Hot weather hampers troops at Thai border", "desc": ""},
    {"title": "FAO warns of 2027 rainfall deficit as El Nino weakens", "desc": ""},
    {"title": "Cold war rhetoric returns to ASEAN forum", "desc": ""},
    # tiêu đề có số: lễ kỷ niệm 30 năm TAFTAC (Boss giữ 17/12) và xuất khẩu gạo >1 triệu tấn (golden gk02)
    {"title": "រសៀលនេះ សម្តេចធិបតី ហ៊ុន ម៉ាណែត នឹងអញ្ជើញជាអធិបតីក្នុងពិធីអបអរសាទរខួបគម្រប់៣០ឆ្នាំ របស់សមាគម TAFTAC", "desc": ""},
    {"title": "រដ្ឋមន្រ្តី ឌិត ទីណា អបអរសាទរការសម្រេចបាននូវការនាំចេញអង្ករលើសពី ១លានតោន", "desc": ""},
    {"title": "ថ្នាក់ដឹកនាំ អបអរសាទរកិច្ចព្រមព្រៀងព្រំដែន", "desc": ""},
])
def test_substantive_items_not_caught(it):
    assert not bot.is_routine_admin_notice(it)
    assert not bot.is_routine_weather_notice(it)
    assert not bot.is_pure_courtesy_title(it)


# 3. prompt lọc
def test_relevance_prompt_rejects_petty_items_but_protects_transnational():
    src = inspect.getsource(bot.ai_relevant)
    assert "nuôi ong" in src and "DN nhỏ, bia" in src and "nội bộ Thái/Myanmar" in src
    assert "tổng kết bắt giữ, " in src


# 4. giữ tin nghi trùng khi AI soát trùng không dùng được
def _item(item_id, title_vi, **kw):
    bot._summary_cache[item_id] = {"summary": "", "title_vi": title_vi}
    return {"id": item_id, "title": title_vi, "title_vi": title_vi, "desc": "", "source": kw.pop("source", "t"),
            "link": f"https://example.com/{item_id}", "ts": kw.pop("ts", NOW), **kw}


def _sent(item_id, title_vi, hours_ago=20):
    bot.STATE["items"][item_id] = {"id": item_id, "title": "orig", "title_vi": title_vi, "summary": "",
                                   "to": {CID: NOW - hours_ago * 3600}}


FINAL_MARK = "soát tin trùng lần cuối"


def _ai(monkeypatch, *merge_answers, final=()):
    """final: trả lời cho soát trùng lần cuối; merge_answers: lần lượt cho gộp sự kiện. Hết hàng => AI lỗi (None)."""
    queue, calls = list(merge_answers), []

    def fake(prompt):
        calls.append(prompt)
        if FINAL_MARK in prompt:
            return None if final is None else json.dumps(list(final) if isinstance(final, tuple) else final)
        a = queue.pop(0) if queue else None
        return None if a is None else json.dumps(a)

    monkeypatch.setattr(bot, "gemini", fake)
    return calls


def _screen(entries, cs, now=NOW):
    return [it["id"] for it, _ in bot._pre_send_screen(CID, cs, entries, now)]


FAIR = "Khai mạc Hội chợ Thương mại Campuchia lần thứ 19"


@pytest.mark.parametrize("answer", [None, {"bad": 1}])
def test_ai_error_holds_suspected_duplicate(monkeypatch, answer):
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc")
    _ai(monkeypatch, final=answer)
    cs = {"pending": {"new": {}}, "translation_pending": {"new": {}}}
    assert _screen([(_item("new", FAIR), set()), (_item("x", "Quốc hội thông qua ngân sách 2027"), set())], cs) == ["x"]
    assert cs["dedupe_hold"]["new"] == NOW
    assert "new" in cs["pending"] and "new" in cs["translation_pending"] and "new" not in cs.get("sent", {})


def test_no_ai_configured_sends_as_before(monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc")
    cs = {}
    assert _screen([(_item("new", FAIR), set())], cs) == ["new"] and not cs.get("dedupe_hold")


def test_hold_expires_then_sends(monkeypatch):
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc", hours_ago=10)
    _ai(monkeypatch, final=None)
    cs = {"dedupe_hold": {"new": NOW - bot.DEDUPE_HOLD_MAX_SEC}}
    assert _screen([(_item("new", FAIR), set())], cs) == ["new"]


def test_hold_kill_switch(monkeypatch):
    monkeypatch.setenv("DEDUPE_HOLD", "0")
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc")
    _ai(monkeypatch, final=None)
    assert _screen([(_item("new", FAIR), set())], {}) == ["new"]


# 5. gộp cụm sự kiện trong cùng loạt (cụm TAFTAC 06:01)
T1 = "Thủ tướng Hun Manet nêu 8 hướng ưu tiên tại lễ kỷ niệm 30 năm TAFTAC"
T2 = "Thủ tướng Hun Manet kêu gọi nâng cấp ngành dệt may tại lễ kỷ niệm 30 năm TAFTAC"
SAME = [{"i": 1, "v": "same", "of": "C1"}]


def test_in_batch_same_event_is_merged_into_earlier(monkeypatch):
    calls = _ai(monkeypatch, SAME, SAME)
    a = _item("a", T1, ts=NOW - 60, source="AKP")
    b = _item("b", T2, source="Fresh News English")
    assert _screen([(b, set()), (a, set())], {}) == ["a"]
    assert len([c for c in calls if FINAL_MARK not in c]) == 2
    assert a["_merged_sources"][0]["source"] == "Fresh News English"


@pytest.mark.parametrize("answer", [[{"i": 1, "v": "update", "of": "C1"}], [{"i": 1, "v": "new"}]])
def test_in_batch_update_with_own_figures_is_sent(monkeypatch, answer):
    _ai(monkeypatch, answer)
    a = _item("a", T1, ts=NOW - 60)
    b = _item("b", T2)
    assert _screen([(a, set()), (b, set())], {}) == ["a", "b"]
    assert "_merged_sources" not in a


def test_in_batch_merge_ai_error_holds_later_item(monkeypatch):
    _ai(monkeypatch)                     # soát cuối trả [], gộp sự kiện lỗi
    a = _item("a", T1, ts=NOW - 60)
    b = _item("b", T2)
    cs = {}
    assert _screen([(a, set()), (b, set())], cs) == ["a"]
    assert "b" in cs["dedupe_hold"] and "b" not in bot.STATE["event_merge_seen"]


def test_event_prompt_treats_speech_angles_as_same():
    p = ai_pipeline.build_event_shadow_prompt("TIN 1: x")
    assert "CÙNG một bài phát biểu" in p and "update" in p

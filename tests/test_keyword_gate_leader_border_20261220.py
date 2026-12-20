"""20/12 (đo bỏ sót 8–18/12): tin nhắc Hun Manet/Hun Sen hoặc địa danh biên giới Campuchia–Thái không bị cổng
từ khóa loại trước AI. Hai tin thật đã lọt: lời Hun Manet bằng tiếng Khmer (CNC 9/12) và Ban Nong Chan (Nation 10/12)."""
import bot
import filter_rules as fr

HUN_MANET_KH = "សម្តេចធិបតី ៖ កម្ពុជាគ្មានការចាំបាច់ទៅលួចវប្បធម៌ប្រពៃណីពីប្រទេសណាឡើយ"
NONG_CHAN = "Thai army reviews border security as Ban Nong Chan farmers return"


def _it(title, **kw):
    base = {"id": "x", "title": title, "desc": "", "source": "CNC News", "domain": "cnc.com.kh",
            "link": "https://example.com/a", "vn": False, "ts": 0}
    base.update(kw)
    return base


def test_leader_and_border_items_are_priority():
    assert fr.is_keyword_gate_priority(_it(HUN_MANET_KH))
    assert fr.is_keyword_gate_priority(_it(NONG_CHAN, source="The Nation Thailand"))
    assert fr.is_keyword_gate_priority(_it("ทหารตรวจชายแดน บ้านหนองจาน สระแก้ว"))
    assert fr.is_keyword_gate_priority(_it("Hun Sen says Cambodia will not perish"))


def test_unrelated_items_are_not_priority():
    assert not fr.is_keyword_gate_priority(_it("Bangkok weather forecast for Dec 14"))
    assert not fr.is_keyword_gate_priority(_it("Nakhon Pathom fertiliser factories face checks"))
    # chữ "ព្រះវិហារ" đơn lẻ (điện thờ trong chùa) không phải địa danh biên giới
    assert not fr.is_keyword_gate_priority(_it("ពិធីសម្ពោធព្រះវិហារវត្តថ្មី"))


def test_collect_keyword_passes_priority_items_to_ai(monkeypatch):
    traces = []
    monkeypatch.setattr(bot, "trace", lambda *a, **k: traces.append(a[:3]))
    monkeypatch.setattr(bot, "kw_expansion", lambda kw: {"en": [], "vi": [], "native": [], "smart": True})
    monkeypatch.setattr(bot, "kw_translations", lambda kw, langs: {})
    monkeypatch.setattr(bot, "keyword_gnews_urls", lambda *a, **k: [])
    monkeypatch.setattr(bot, "item_tier", lambda it: 2)
    monkeypatch.setattr(bot, "is_priority_economic_item", lambda it: False)
    monkeypatch.setattr(bot, "fresh", lambda it, now, max_age=None: True)
    leader = _it(HUN_MANET_KH, id="a")
    border = _it(NONG_CHAN, id="b", source="The Nation Thailand")
    other = _it("Bangkok weather forecast for Dec 14", id="c")
    out = bot.collect_keyword("zzz", {"u": [leader, border, other]}, 0)
    assert [it["id"] for it in out] == ["a", "b"]
    assert ("keyword", "passed", "leader_or_border_priority") in traces
    assert ("keyword", "dropped", "keyword_mismatch") in traces


def test_thai_border_army_and_province_items_are_priority():
    # Spacebar 19/12 và Matichon 10/12: không nhắc chữ "Campuchia"
    assert fr.is_keyword_gate_priority(_it("ทบ. ตั้ง ‘ฉก.ใหม่’ เสริม RDF ชายแดน - ปรับกำลัง ทภ.2 สถานการณ์ระดับ 1.5"))
    assert fr.is_keyword_gate_priority(_it("กองกำลังบูรพา เฝ้าระวังเข้ม"))
    assert fr.is_keyword_gate_priority(_it("ทหารเพิ่มกำลังแนวชายแดน จ.ศรีสะเกษ"))
    # tên tỉnh đơn lẻ (tin địa phương) không đủ
    assert not fr.is_keyword_gate_priority(_it("ศรีสะเกษ จัดงานเทศกาลดอกไม้"))
    assert not fr.is_keyword_gate_priority(_it("ตราด ฝนตกหนัก น้ำท่วมถนน"))

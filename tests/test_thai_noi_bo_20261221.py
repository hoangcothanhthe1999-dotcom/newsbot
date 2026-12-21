"""21/12 chiều, Boss: tin nội bộ Thái cũng quan trọng vì Thái–Campuchia đang tranh chấp; để AI suy nghĩ kỹ, tin nào
ảnh hưởng Campuchia thì cho qua. Tin chính trị/chính phủ/an ninh/thương mại Thái nay tới AI; AI chỉ được giữ tin
không nhắc Campuchia khi nêu được tác động cụ thể ("tac"). Tin đời sống, thể thao, hình sự địa phương vẫn bỏ trước AI."""
import json

import pytest

import bot
import filter_rules as fr

CAMBO = bot.CAMBO_TAG


def _th(title, domain="matichon.co.th", source="Matichon", desc=""):
    return {"title": title, "desc": desc, "domain": domain, "source": source, "link": f"https://www.{domain}/1"}


TO_AI = [
    _th("ทักษิณ แจงปมยื่นร้องนิรโทษกรรมคดีการเมือง"),
    _th("Deputy PM Pakorn court meeting plan draws flak", "bangkokpost.com", "Bangkok Post"),
    _th("ชลน่าน รับเพื่อไทยกังวล ขึ้นเวทีฝ่ายค้าน แต่ไม่ปิดกั้น"),
    _th("Cabinet approves 2027 budget bill", "bangkokpost.com", "Bangkok Post"),
]
STILL_BLOCKED = [
    _th("อาร์เตตา รับ อาร์เซนอล ยังมีจุดต้องปรับแม้เฉือนชัย แมนยู"),
    _th("ไฟไหม้โรงงาน จ.สมุทรสาคร เร่งตรวจสอบจุดต้นเพลิง โชคดีไร้เจ็บ"),
    _th("หนาวจับใจ! ‘ยอดภูเรือ’ เช้านี้ต่ำสุด 9 องศาฯ นักท่องเที่ยวแห่ชมทะเลหมอก"),
    _th("Two busts yield almost 500kg of crystal meth", "bangkokpost.com", "Bangkok Post"),
]


@pytest.mark.parametrize("item", TO_AI)
def test_thai_politics_reaches_ai(item):
    assert not fr.is_thai_domestic_only_news(dict(item))
    assert bot.pre_decide(CAMBO, dict(item)) is not False
    assert fr.thai_item_needs_cambodia_link(dict(item))


@pytest.mark.parametrize("item", STILL_BLOCKED)
def test_thai_soft_news_still_dropped_before_ai(item):
    assert fr.is_thai_domestic_only_news(dict(item))
    assert bot.pre_decide(CAMBO, dict(item)) is False


def test_boundary_marker_inspection_is_not_blocked_and_needs_no_link():
    it = _th("'นายกฯ' ลุยตรวจหลักเขต73-เขื่อนดักตะกอน 23 ธ.ค. จับตาเขตแดนทางทะเล")
    assert not fr.is_thai_domestic_only_news(it)
    assert not fr.thai_item_needs_cambodia_link(it)


@pytest.mark.parametrize("link", [
    "Anutin mất ghế sẽ làm đổi chính sách mở cửa khẩu biên giới với Campuchia",
    "Tư lệnh quân khu 2 mới do phe cứng rắn chỉ huy, ảnh hưởng an ninh biên giới Campuchia",
    "Đảng dân tộc chủ nghĩa thắng thế, lập trường cứng rắn về tranh chấp biên giới với Campuchia",
])
def test_concrete_link_accepted(link):
    assert fr.thai_cambodia_link_ok(link)


@pytest.mark.parametrize("link", [
    "",
    "Gián tiếp ảnh hưởng Campuchia",
    "Có thể ảnh hưởng ổn định khu vực và Campuchia",
    "Chính trị Thái biến động, tác động tình hình khu vực",
    "Ô nhiễm không khí miền Bắc Thái Lan kéo dài nhiều tuần liền",
])
def test_vague_or_missing_link_rejected(link):
    assert not fr.thai_cambodia_link_ok(link)


def _run(monkeypatch, item, answer):
    tag = bot.tag_criterion(CAMBO)
    monkeypatch.setattr(bot, "gemini", lambda prompt, *a, **k: json.dumps([answer], ensure_ascii=False))
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    ok, _unknown = bot.ai_relevant([(item, tag)])
    return (item["id"], tag) in ok


def test_ai_keep_without_link_is_dropped(monkeypatch):
    it = dict(TO_AI[0], id="th-nolink")
    ans = {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 1, "r": "Chính trị Thái quan trọng"}
    assert not _run(monkeypatch, it, ans)


def test_ai_keep_with_vague_link_is_dropped(monkeypatch):
    it = dict(TO_AI[0], id="th-vague")
    ans = {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "B", "domain": 1, "r": "Chính trị Thái",
           "tac": "Gián tiếp ảnh hưởng ổn định khu vực"}
    assert not _run(monkeypatch, it, ans)


def test_ai_keep_with_concrete_link_is_kept_and_reason_shown(monkeypatch):
    it = dict(TO_AI[0], id="th-link")
    ans = {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "B", "domain": 1, "r": "Chính trị Thái",
           "tac": "Thaksin đứng sau chính phủ, thay đổi lập trường đàm phán biên giới với Campuchia"}
    assert _run(monkeypatch, it, ans)
    row = bot._relevance_audit[(it["id"], bot.tag_criterion(CAMBO))]
    assert row["rationale"].startswith("Tác động CPC: ")


def test_prompt_asks_for_tac_field(monkeypatch):
    seen = []
    monkeypatch.setattr(bot, "gemini", lambda p: seen.append(p))
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    bot.ai_relevant([(dict(_th("ครม.อนุมัติงบ"), id="p1", ts=0), "Campuchia")])
    assert "TIN NỘI BỘ THÁI" in seen[0] and '"tac"' in seen[0]
    assert len(seen[0]) < 5800


def test_flash_lite_cannot_keep_thai_internal_news(monkeypatch):
    it = dict(TO_AI[0], id="th-lite")
    tag = bot.tag_criterion(CAMBO)
    ans = {"i": 1, "ok": True, "c": "hi", "s": 5, "level": "B", "domain": 1, "r": "Chính trị Thái",
           "tac": "Thaksin đứng sau chính phủ, thay đổi lập trường đàm phán biên giới với Campuchia"}

    def fake(prompt, *a, **k):
        bot._tls.ai_attempts.append({"provider": "gemini", "model": "gemini-flash-lite-latest", "ok": True})
        return json.dumps([ans], ensure_ascii=False)

    monkeypatch.setattr(bot, "gemini", fake)
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    ok, _unknown = bot.ai_relevant([(it, tag)])
    assert (it["id"], tag) not in ok
    assert "flash-lite" in bot._relevance_audit[(it["id"], tag)]["rationale"]

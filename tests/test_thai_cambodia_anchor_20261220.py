"""20/12 (đo bỏ sót): tin báo Thái nhắc Campuchia không bị cổng từ khóa chủ đề loại trước AI."""
import bot

TH_TITLES = [
    "สหรัฐฯ คว่ำบาตรพันเอกกัมพูชา-5 บริษัท",
    "ทภ.2 เผยชายแดนไทย-กัมพูชา ยังปกติ พบโดรนบิน 1 ครั้ง",
    "IMF หั่นจีดีพี 'กัมพูชา' ลงแรง",
]


def test_thai_anchors_added_for_cambodia_topic():
    anchors = bot.en_anchors(["Cambodia politics", "Cambodia military"])
    assert "Khmer" in anchors and "กัมพูชา" in anchors
    assert "กัมพูชา" not in bot.en_anchors(["Ukraine war", "Ukraine aid"])


def test_collect_keyword_keeps_thai_cambodia_items(monkeypatch):
    traces = []
    monkeypatch.setattr(bot, "trace", lambda *a, **k: traces.append(a[:3]))
    monkeypatch.setattr(bot, "kw_expansion", lambda kw: {
        "en": ["Cambodia politics", "Cambodia military"], "vi": [], "native": [], "smart": True})
    monkeypatch.setattr(bot, "kw_translations", lambda kw, langs: {"th": ["กัมพูชา: การเมือง การทหาร การทูต เศรษฐกิจ"]})
    monkeypatch.setattr(bot, "keyword_gnews_urls", lambda *a, **k: [])
    monkeypatch.setattr(bot, "item_tier", lambda it: 2)
    monkeypatch.setattr(bot, "is_priority_economic_item", lambda it: False)
    monkeypatch.setattr(bot, "fresh", lambda it, now, max_age=None: True)
    items = [{"id": str(i), "title": t, "desc": "", "source": "Thai Rath", "domain": "thairath.co.th",
              "link": f"https://example.com/{i}", "vn": False, "ts": 0} for i, t in enumerate(TH_TITLES)]
    items.append({"id": "x", "title": "ราคาทองวันนี้ปรับขึ้น", "desc": "", "source": "Thai Rath",
                  "domain": "thairath.co.th", "link": "https://example.com/x", "vn": False, "ts": 0})
    out = bot.collect_keyword("Campuchia: chính trị", {"u": items}, 0, langs=("th",))
    assert [it["id"] for it in out] == ["0", "1", "2"]

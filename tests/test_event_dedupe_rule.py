import bot


def test_tap_tran_hai_tieu_de_khac_nhau_la_trung():
    a = "Cambodia and China to launch 15-day Golden Dragon military exercise"
    b = "Cambodia, China to Begin Joint Military Exercises on November 25"
    assert bot.same_event_rule(a, b)
    assert bot.same_event_rule(b, "Cambodia, China to Hold Golden Dragon Military Exercise in Late November")


def test_khong_nuot_tin_khac_su_kien():
    a = "Cambodia and China to launch 15-day Golden Dragon military exercise"
    assert not bot.same_event_rule(a, "Cambodia and Japan hold joint military exercise")      # nước khác
    assert not bot.same_event_rule(a, "Cambodia and China sign trade agreement")             # không phải tập trận
    assert not bot.same_event_rule(a, "Thailand army exercise near border")                  # chỉ 1 nước
    assert not bot.same_event_rule("Cambodia hosts exercise", "Cambodia hosts exercise")     # <2 nước: để AI quyết


def test_filter_new_bo_ban_den_sau(monkeypatch):
    cs = {"_id": "1", "sent": {}, "titles": [[["x"], __import__("time").time(), "Cambodia and China to launch 15-day Golden Dragon military exercise"]]}
    it = {"id": "n1", "title": "Cambodia, China to Begin Joint Military Exercises on November 25", "ts": None, "desc": "",
          "source": "Cambodianess", "link": "l", "domain": "cambodianess.com"}
    monkeypatch.setattr(bot, "drop_irrelevant", lambda e, _review=None: (e, []))
    monkeypatch.setattr(bot, "ai_dedupe", lambda e, s, history=(): (e, []))
    assert bot.filter_new(cs, {}, [(it, {"t"})], __import__("time").time()) == []
    it2 = {**it, "id": "n2", "title": "Cambodia and Japan hold joint military exercise"}
    assert len(bot.filter_new(cs, {}, [(it2, {"t"})], __import__("time").time())) == 1


def test_same_monthly_cambodia_international_trade_total_is_duplicate_across_languages():
    khmer_a = (
        "ពាណិជ្ជកម្មអន្តរជាតិរបស់កម្ពុជារយៈពេល ១១ខែ កើនដល់ជិត ៧០ ពាន់លានដុល្លារ"
    )
    khmer_b = (
        "រយៈពេល ១១ខែ ឆ្នាំ២០២៦ ទំហំពាណិជ្ជកម្មអន្តរជាតិរបស់កម្ពុជា "
        "កើនឡើងជាង ២០% ដោយសម្រេចបានជិត ៧០ពាន់លានដុល្លារ"
    )
    english = "Cambodia international trade rises to nearly $70 billion in 11 months of 2026"
    assert bot.same_event_rule(khmer_a, khmer_b)
    assert bot.same_event_rule(khmer_b, english)
    assert not bot.same_event_rule(
        khmer_b,
        "Cambodia international trade rises to $75 billion in 12 months of 2026",
    )


def test_same_thai_border_control_claim_and_20000_displaced_is_duplicate():
    khmer = (
        "កងទ័ពថៃអះអាងពីគ្រប់គ្រងតំបន់ព្រំដែនកាន់តែច្រើន "
        "ខណៈពលរដ្ឋកម្ពុជា ២ ម៉ឺននាក់នៅតែមិនទាន់អាចត្រឡប់ទៅផ្ទះវិញ"
    )
    english = (
        "Thai army claims wider border control as 20,000 Cambodians remain displaced"
    )
    assert bot.same_event_rule(khmer, english)
    assert not bot.same_event_rule(
        khmer,
        "Thai army announces a new deployment near the Cambodia border",
    )

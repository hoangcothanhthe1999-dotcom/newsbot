import bot
import sources


def test_khmer_thai_chinese_anchors_pass_gate():
    flt = sources.TOPICS["campuchia"]["filter"]
    for text in ["ហ៊ុន ម៉ាណែត ជួបពិភាក្សាអំពីព្រំដែន", "គម្រោងប្រឡាយហ្វូណនតេជោ", "សម្តេចតេជោ ហ៊ុន សែន ថ្លែង",
                 "泰柬边境冲突", "扶南运河进展", "โครงการฟูนัน เตโช"]:
        assert bot.any_match_ml(flt, text), text


def test_gate_still_rejects_unrelated():
    flt = sources.TOPICS["campuchia"]["filter"]
    assert not bot.any_match_ml(flt, "Japan central bank holds rates steady")


def test_ai_dedupe_prompt_keeps_new_developments(monkeypatch):
    seen = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "k")
    monkeypatch.setattr(bot, "gemini", lambda prompt: seen.append(prompt) or "[]")
    monkeypatch.setattr(bot, "ai_json", lambda x: [])
    entries = [({"id": "1", "title": "Cambodia Thailand ceasefire collapses", "source": "x"}, {"t"})]
    bot.ai_dedupe(entries, ["Cambodia Thailand agree ceasefire"])
    assert seen and "DIỄN BIẾN MỚI" in seen[0] and "chọn KHÔNG trùng" in seen[0]


def test_fallback_reviews_funan_techo_canal_in_khmer_thai_chinese():
    for title in ["គម្រោងប្រឡាយហ្វូណនតេជោ បានចាប់ផ្តើមសាងសង់", "柬埔寨扶南运河项目进展", "โครงการคลองฟูนัน เตโช กัมพูชา"]:
        it = {"title": title, "desc": "", "source": "x", "domain": "x", "link": "", "vn": False, "id": "t"}
        assert bot.fallback_decision(it) in ("KEEP", "REVIEW"), title


def test_fallback_still_drops_festival_noise():
    it = {"title": "Cambodia holds tourism festival at Angkor", "desc": "", "source": "x", "domain": "x", "link": "", "vn": False, "id": "t"}
    assert bot.fallback_decision(it) == "DROP"
KHMER_FALLBACK_CASES = [('gk02', 'រដ្ឋមន្រ្តី ឌិត ទីណា អបអរសាទរការសម្រេចបាននូវការនាំចេញអង្ករលើសពី ១លានតោន ជាលើកដំបូងរបស់កម្ពុជាទៅកាន់ពិភពលោក', True), ('gk04', 'រដ្ឋមន្រ្តីក្រសួងពាណិជ្ជកម្ម ជំរុញឱ្យបង្កើនតម្លៃបន្ថែម និងធានាគុណភាពអង្ករកម្ពុជា ដើម្បីពង្រឹងទំនុកចិត្តទីផ្សារ និងលើកកម្ពស់ជីវភាពកសិករ', True), ('gk06', 'ធនាគារ ARDB បញ្ចេញថវិកាប្រមាណ ២១៥លានដុល្លារ ដើម្បីគាំទ្រវិស័យស្រូវ-អង្ករ និងរក្សាលំនឹងថ្លៃស្រូវជូនកសិករ', True), ('gk07', 'កម្ពុជាពីប្រទេសខ្វះស្បៀងអាហារ ប្រែក្លាយខ្លួន ទៅជាប្រទេសធានាបាននូវសន្តិសុខស្បៀងពេញលេញមានអតិរេកស្រូវរាប់ លានតោន ក្លាយជាប្រទេសនាំចេញអង្ករដ៏សំខាន់មួយនៅលើពិភពលោក', True), ('gk16', 'រដ្ឋមន្ត្រី ហួត ហាក់៖ «ពន្លឺរាត្រីអង្គរ» ផលិតផលទេសចរណ៍ថ្មី ជួយផ្សព្វផ្សាយកិត្តិនាម សក្តានុពលទេសចរណ៍ និងវប្បធម៌កម្ពុជាទៅកាន់ពិភពលោក', False)]


def test_khmer_economy_fallback_keeps_rice_export_and_drops_tourism_product():
    for _id, title, expected in KHMER_FALLBACK_CASES:
        it = {"id": _id, "title": title, "desc": "", "domain": "freshnews.com.kh", "source": "freshnews.com.kh", "official": False, "link": ""}
        assert bot.fallback_ok(it) is expected, title

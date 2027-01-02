"""Deterministic scope, noise-filtering, and protected-news signal rules for Newsbot."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urljoin, urlparse

from sources import (
    CAMBODIA_EN_CHANNELS,
    CAMBODIA_EN_OUTLETS,
    DEFAULT_CHANNELS,
    FOREIGN_OFFICIAL_DOMAINS,
    MAINSTREAM_KH,
    TOPICS,
)

VN_DOMAINS_EXTRA = ("vnexpress.net", "baomoi.com", "soha.vn")
_KH_WORDS = [
    "cambodia", "khmer", "phnom penh", "hun manet", "hun sen",
    "campuchia", "កម្ពុជា", "กัมพูชา", "เขมร", "柬埔寨",
]
_TG_CHANNEL_RE = re.compile(r"^https?://t\.me/(?:s/)?([A-Za-z0-9_]+)/", re.IGNORECASE)
_KHMER_DIGITS_MAP = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")


def _item_text(it: dict, key: str) -> str:
    """Return a stable string for optional/incorrectly typed item text fields."""
    value = it.get(key, "")
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def domain_of(url: str) -> str:
    try:
        d = urlparse(url).netloc.lower()
        # Normalize default HTTP/HTTPS ports so redirects like :443 retain official domain status.
        d = re.sub(r":(?:80|443)$", "", d)
        return d.removeprefix("www.")
    except Exception:
        return ""


def is_vn(domain: str) -> bool:
    return domain.endswith(".vn") or any(domain == d or domain.endswith("." + d) for d in VN_DOMAINS_EXTRA)


def is_vietnamese_edition(it: dict) -> bool:
    """Bản tiếng Việt trên trang tổng hợp quốc tế (msn.com/vi-vn/...)."""
    for key in ("real_link", "link"):
        link = str(it.get(key) or "")
        d = domain_of(link)
        if (d == "msn.com" or d.endswith(".msn.com")) and urlparse(link).path.lower().startswith("/vi-vn/"):
            return True
    return False


def domain_in(domain: str, lst) -> bool:
    value = str(domain or "").strip().lower().rstrip(".")
    return any(value == d or value.endswith("." + d) for d in lst)


def _cambo_text(it: dict) -> str:
    return (_item_text(it, "title") + " " + _item_text(it, "desc")[:300]).lower()


def _strip_publisher_suffix(title: str) -> str:
    """Remove trailing ' - Publisher' or ' | Publisher' so publisher names don't trigger junk words."""
    return re.sub(r"\s+(?:-|\|)\s+[^-|]{2,60}$", "", str(title or "")).strip()


# ---------------------------------------------------------------------------
# Priority economic & timely report detectors
# ---------------------------------------------------------------------------

def is_priority_economic_item(item: dict) -> bool:
    """Tin kinh tế Campuchia có giá trị kéo dài: 5 nhóm (tài chính QT, XNK, thương mại, vĩ mô, đầu tư)."""
    text = (
        " ".join(str(item.get(k) or "") for k in ("title", "desc", "source", "domain", "link"))
        .translate(_KHMER_DIGITS_MAP)
        .casefold()
    )
    raw_dom = str(item.get("domain") or "").strip().lower()
    domain = re.sub(r":(?:80|443)$", "", raw_dom).removeprefix("www.") if raw_dom else domain_of(str(item.get("link") or ""))
    has_cambodia = (
        bool(re.search(r"(?<![a-z0-9])(?:cambodia|cambodian|campuchia|khmer)(?![a-z0-9])", text))
        or any(marker in text for marker in ("កម្ពុជា", "กัมพูชา", "เขมร", "柬埔寨"))
        or domain.endswith((".gov.kh", ".org.kh"))
    )
    if not has_cambodia:
        return False
    is_nbc_news = "nbc news" in text or "nbcnews.com" in domain
    is_us_cdc = (
        domain == "cdc.gov"
        or domain.endswith(".cdc.gov")
        or "centers for disease control" in text
        or bool(re.search(r"\bu\.?s\.?\s+cdc\b", text))
    )
    inst_pattern = (
        r"(?<![a-z0-9])(?:adb|asian development bank|world bank|imf|international monetary fund|"
        r"aiib|asian infrastructure investment bank|jica|gdce|general department of customs and excise|"
        + ("" if is_nbc_news else r"nbc|")
        + r"national bank of cambodia|nis|national institute of statistics|"
        + ("" if is_us_cdc else r"cdc|")
        + r"council for the development of cambodia|mef|dataef|moc|ministry of commerce)(?![a-z0-9])"
    )
    has_institution = (
        bool(re.search(inst_pattern, text))
        or any(marker in text for marker in (
            "世行", "世界银行", "亚行", "亚洲开发银行", "亚投行", "亚洲基础设施投资银行",
            "ธนาคารโลก", "ธนาคารพัฒนาเอเชีย", "ធនាគារពិភពលោក", "ធនាគារអភិវឌ្ឍន៍អាស៊ី",
            "ធនាគារជាតិនៃកម្ពុជា", "ក្រុមប្រឹក្សាអភិវឌ្ឍន៍កម្ពុជា", "ក្រសួងសេដ្ឋកិច្ច និងហិរញ្ញវត្ថុ",
        ))
    )
    has_financing = (
        bool(re.search(
            r"(?<![a-z0-9])(?:loan|loans|concessional|financing|funding|grant|grants|disbursement|deploy|deploys|lends?)(?![a-z0-9])",
            text,
        ))
        or any(marker in text for marker in (
            "贷款", "融资", "赠款", "援助", "资金支持",
            "เงินกู้", "สินเชื่อ", "เงินทุน", "เงินสนับสนุน", "เงินช่วยเหลือ",
            "ប្រាក់កម្ចី", "ឥណទាន", "ហិរញ្ញប្បទាន", "ជំនួយឥតសំណង",
        ))
    )
    has_macro_update = (
        bool(re.search(
            r"(?<![a-z0-9])(?:economic growth|growth forecast|growth slowing|growth slows|economic forecasts?|"
            r"economic outlook|economic update|economic reforms?|gdp|inflation|public debt|national budget|"
            r"exchange rate|banking|banks|monetary|fiscal|productivity|poverty report|jobs report|អង្កេត)(?![a-z0-9])",
            text,
        ))
        or any(marker in text for marker in (
            "经济增长", "经济展望", "经济预测", "国内生产总值", "通货膨胀",
            "เศรษฐกิจ", "การเติบโตทางเศรษฐกิจ", "แนวโน้มเศรษฐกิจ",
            "កំណើនសេដ្ឋកិច្ច", "ផលិតផលក្នុងស្រុកសរុប", "អតិផរណា", "ទស្សនវិស័យសេដ្ឋកិច្ច",
            "អត្រាប្តូរប្រាក់", "បំណុលសាធារណៈ", "អង្កេត",
        ))
    )
    has_investment_or_trade = (
        bool(re.search(
            r"(?<![a-z0-9])(?:fdi|foreign direct investment|investment project|investment approval|"
            r"qualified investment project|qip|special economic zone|sez|trade balance|"
            r"trade volume|total trade|trade agreement|free trade|eba|tariff)(?![a-z0-9])",
            text,
        ))
        or any(marker in text for marker in (
            "វិនិយោគ", "តំបន់សេដ្ឋកិច្ចពិសេស", "ពាណិជ្ជកម្ម",
            "外资", "投资项目", "自由贸易", "关税", "การลงทุน", "การค้า",
        ))
    )
    if has_institution and (has_financing or has_macro_update or has_investment_or_trade):
        return True
    is_official_economic_source = (
        domain.endswith((
            "akp.gov.kh", "customs.gov.kh", "cdc.gov.kh", "nbc.gov.kh",
            "nis.gov.kh", "moc.gov.kh", "mef.gov.kh",
        ))
        or "gdce" in str(item.get("source") or "").casefold()
    )
    has_trade_update = (
        bool(re.search(
            r"(?<![a-z0-9])(?:trade statistics|international trade|trade volume|trade turnover|"
            r"total trade|exports?|imports?|customs statistics)(?![a-z0-9])",
            text,
        ))
        or any(marker in text for marker in (
            "贸易统计", "国际贸易", "贸易额", "出口", "进口", "海关统计",
            "การค้าระหว่างประเทศ", "การส่งออก", "การนำเข้า", "มูลค่าการค้า",
            "ពាណិជ្ជកម្ម", "ការនាំចេញ", "ការនាំចូល",
        ))
    )
    has_major_usd = bool(
        re.search(r"(?:\$|\b)\d+(?:[.,]\d+)?\s*(?:million|billion|mn|bn)\b", text)
        or re.search(r"\d+(?:[.,]\d+)?\s*(?:ពាន់លាន|លាន)\s*(?:ដុល្លារ|usd)", text)
    )
    # Nguồn không chính thức: chữ "export/import" trần + một số tiền lớn (bài hạ tầng "$1.7bn ... export routes")
    # không đủ để hưởng hạn tuổi 7 ngày; phải là tin đầu tư hoặc số liệu thương mại rõ ràng (lỗi 17/12).
    has_trade_statistics = bool(re.search(
        r"(?<![a-z0-9])(?:trade statistics|international trade|trade volume|trade turnover|total trade|customs statistics|"
        r"(?:exports?|imports?) (?:to|from|rose|fell|grew|reached|hit|up|down|surged|declined|increased|decreased))(?![a-z0-9])",
        text,
    )) or any(marker in text for marker in (
        "贸易统计", "国际贸易", "贸易额", "出口", "进口", "海关统计",
        "การค้าระหว่างประเทศ", "การส่งออก", "การนำเข้า", "มูลค่าการค้า",
        "ពាណិជ្ជកម្ម", "ការនាំចេញ", "ការនាំចូល",
    ))
    return (is_official_economic_source and (has_trade_update or has_investment_or_trade or has_macro_update)) or (
        (has_investment_or_trade or has_trade_statistics) and has_major_usd
    )


_NON_CAMBODIA_COUNTRY_MARKERS = (
    "nepal", "bangladesh", "pakistan", "sri lanka", "india", "bhutan",
    "indonesia", "philippines", "malaysia", "myanmar", "laos", "mongolia",
    "kazakhstan", "uzbekistan", "georgia", "armenia", "ukraine", "kenya",
)


def _source_country_context(it: dict) -> str:
    """Xác định quốc gia hoặc tổ chức nguồn tin từ domain/link (không suy đoán từ tiêu đề)."""
    dom = str(it.get("domain") or domain_of(str(it.get("real_link") or it.get("link") or ""))).lower().removeprefix("www.")
    link = str(it.get("real_link") or it.get("link") or "").lower()
    src = str(it.get("source") or "").lower()
    if dom.endswith((".gov.kh", ".org.kh", ".com.kh", ".edu.kh", ".net.kh")) or domain_in(dom, MAINSTREAM_KH) or domain_in(dom, CAMBODIA_EN_OUTLETS):
        return "Campuchia"
    m = _TG_CHANNEL_RE.match(link)
    if m and m.group(1).lower() in (CAMBODIA_EN_CHANNELS + [c["u"].lower() for c in DEFAULT_CHANNELS]):
        return "Campuchia"
    if dom.endswith((".go.th", ".co.th", ".or.th", ".ac.th", ".mi.th")) or domain_in(dom, ("thailand.go.th", "thaigov.go.th", "prd.go.th")) or any(
        k in dom for k in ("thailand", "khaosod", "matichon", "thairath", "bangkokpost", "thaipbs")
    ):
        return "Thái Lan"
    if dom.endswith((".gov.cn", ".com.cn")) or any(k in dom for k in ("xinhuanet", "news.cn", "globaltimes", "cgtn", "chinadaily")):
        return "Trung Quốc"
    if domain_in(dom, ("adb.org", "worldbank.org", "imf.org", "aiib.org", "ifad.org", "asean.org", "un.org", "ohchr.org", "unodc.org", "icj-cij.org", "interpol.int", "fatf-gafi.org")):
        return "Tổ chức quốc tế / khu vực"
    if dom.endswith((".gov.vn", ".vn")) or it.get("vn"):
        return "Việt Nam"
    if dom.endswith(".gov") or "usembassy.gov" in dom:
        return "Mỹ"
    if any(k in src for k in ("campuchia", "cambodia", "khmer")):
        return "Campuchia"
    return "Quốc tế / chưa xác định"


def is_protected_timely_report(item: dict) -> bool:
    """Ngoại lệ tuổi tin cho báo cáo chính thức, thống kê định kỳ, văn bản chính sách, diễn biến mới."""
    text = " ".join(str(item.get(k) or "") for k in ("title", "desc", "source", "domain")).casefold()
    dom = str(item.get("domain") or domain_of(str(item.get("link") or ""))).lower().removeprefix("www.")
    has_kh = (
        bool(re.search(r"(?<![a-z0-9])(?:cambodia|cambodian|campuchia|khmer)(?![a-z0-9])", text))
        or any(m in text for m in ("កម្ពុជា", "กัมพูชา", "เขมร", "柬埔寨"))
        or dom.endswith((".gov.kh", ".org.kh"))
    )
    if not has_kh:
        return False
    # Bỏ chuỗi trần "stat" (khớp nhầm "statement", "station", "United States", "estate");
    # thống kê và các mốc ngắn dễ trùng chuỗi con ("prakash", "new lawsuit") khớp theo ranh giới từ.
    if re.search(
        r"(?<![a-z0-9])(?:statistics|statistical|prakas|new laws?)(?![a-z0-9])",
        text,
    ):
        return True
    if re.search(
        r"(?<![a-z])(?:new|national|government|economic|monetary|fiscal|trade|foreign|tax|visa|investment|draft|official)"
        r" (?:polic(?:y|ies)|legislation)(?![a-z])"
        r"|(?<![a-z])(?:policy (?:paper|framework|directive|change|shift)|legislation (?:passed|approved|adopted))(?![a-z])",
        text,
    ):
        return True
    return any(w in text for w in (
        "royal decree", "sub-decree",
        "official report", "monthly report", "quarterly report", "annual report",
        "completion report", "project report",
        "economic update", "economic outlook", "ceasefire",
        "ព្រះរាជក្រឹត្យ", "អនុក្រឹត្យ", "របាយការណ៍", "ស្ថិតិ", "គោលនយោបាយ",
    ))


# ---------------------------------------------------------------------------
# Topic & keyword constants
# ---------------------------------------------------------------------------

_GENERIC_GEO_KEYWORDS = frozenset({
    "campuchia", "cam-pu-chia", "cambodia", "cambodian", "khmer", "phnom penh",
    "thái lan", "thailand", "thai", "trung quốc", "china", "asean",
    "việt nam", "vietnam", "lào", "laos", "myanmar",
})

HARD_WORDS = [
    "tranh chấp biên giới", "căng thẳng biên giới", "xung đột biên giới",
    "đụng độ biên giới", "vi phạm biên giới", "tuần tra biên giới",
    "phân giới cắm mốc", "cột mốc biên giới", "cửa khẩu", "ngừng bắn",
    "border dispute", "border tension", "border tensions", "border clash", "border conflict",
    "border incident", "border violation", "border patrol", "border checkpoint",
    "border crossing", "border talks", "border demarcation", "border security", "border row",
    "ceasefire", "cease-fire", "trừng phạt", "sanction",
    "ច្រកព្រំដែន", "ជម្លោះព្រំដែន", "ភាពតានតឹងតាមព្រំដែន",
    "ការប៉ះទង្គិចតាមព្រំដែន", "ការរំលោភព្រំដែន", "ល្បាតតាមព្រំដែន",
    "បញ្ជូនកម្លាំងទៅព្រំដែន", "ការឈប់បាញ់", "បទឈប់បាញ់", "ទណ្ឌកម្ម",
    "ข้อพิพาทชายแดน", "ความตึงเครียดชายแดน", "ปะทะชายแดน",
    "ด่านชายแดน", "ลาดตระเวนชายแดน", "กำลังที่ชายแดน", "ทหารเตรียมกำลังที่ชายแดน",
    "หยุดยิง", "คว่ำบาตร",
    "边境争端", "边境冲突", "边境紧张", "边境口岸", "边境巡逻",
    "柬泰边境", "制裁", "停火",
]

THAI_GOV_SELF_DOMAINS = ["thailand.go.th", "thaigov.go.th", "prd.go.th"]

CAMBO_TAG = TOPICS["campuchia"]["name"]
REGION_KEYS = ("vukhi", "quansu_thailan", "anninh_khuvuc", "hatang_chienluoc", "kinhte_taichinh", "doingoai_songphuong")
REGION_TAGS = {TOPICS[k]["name"] for k in REGION_KEYS if k in TOPICS}

CORE_WORDS = [
    "biên giới", "cửa khẩu", "ngừng bắn", "trừng phạt", "border", "ceasefire", "cease-fire", "sanction",
    "hun manet", "hun sen", "minister", "bộ trưởng", "រដ្ឋមន្ត្រី", "รัฐมนตรี", "部长", "deputy prime minister",
    "samdech", "sar kheng", "prak sokhonn", "sun chanthol", "neth savoeun", "vongsey vissoth",
    "aun pornmoniroth", "tea seiha", "tea banh", "vong pisen", "khuon sudary", "heng samrin",
    "say chhum", "sihamoni", "hun many", "hun to", "anutin", "phó thủ tướng", "chủ tịch thượng viện",
    "chủ tịch quốc hội", "quốc vương", "techo", "thủ tướng", "ហ៊ុន ម៉ាណែត", "ហ៊ុន សែន", "សម្តេច",
    "นายกรัฐมนตรี", "สมเด็จ", "总理", "senate", "national assembly", "ព្រំដែន", "ទណ្ឌកម្ម", "ឈប់បាញ់", "ชายแดน",
    "หยุดยิง", "边境", "制裁", "停火", "洪玛奈", "洪森",
]
THEME_WORDS = CORE_WORDS + [
    "kinh tế", "vốn vay", "viện trợ", "thương mại", "thuế", "hải quan", "quân sự", "quốc phòng",
    "ngoại giao", "lừa đảo", "buôn người", "economy", "economic", "loan", "aid", "tariff",
    "trade", "investment", "gdp", "bond", "central bank", "borrow", "debt", "budget", "currency",
    "tax", "customs", "military", "army", "defense", "defence", "diplomat", "money laundering",
    "anti-money laundering", "aml", "fatf", "financial crime", "foreign minister", "scam",
    "trafficking", "politic", "election", "prime minister",
    "เศรษฐกิจ", "ทหาร", "การทูต", "经济", "军事", "外交", "诈骗", "សេដ្ឋកិច្ច", "យោធា", "ការទូត",
]
JUNK_TITLE_WORDS = [
    "football", "soccer", "sea games", "bóng đá", "ฟุตบอล", "足球", "boxing", "muay thai", "miss grand",
    "miss universe", "concert", "horoscope", "lottery", "recipe", "ហ្វុតបុល", "ផលិតផលទេសចរណ៍",
    "vaccin", "cancer", "hospital", "health", "wellness", "student", "teacher", "school", "festival",
    "tourism", "tourist", "painting", "stamps", "exhibition", "wedding", "pagoda", "cuisine", "fashion",
    "beauty", "vovinam", "kun khmer", "marathon", "golf", "weather", "temperature", "road accident",
    "traffic accident", "drowned", "charity", "donates", "scholarship", "pho ", "mother's", "recipe",
]
STRONG_CORE_WORDS = [
    "tranh chấp biên giới", "căng thẳng biên giới", "xung đột biên giới",
    "đụng độ biên giới", "vi phạm biên giới", "tuần tra biên giới",
    "phân giới cắm mốc", "cột mốc biên giới", "cửa khẩu", "ngừng bắn",
    "border dispute", "border tension", "border tensions", "border clash", "border conflict",
    "border incident", "border violation", "border patrol", "border checkpoint",
    "border crossing", "border talks", "border demarcation", "border security", "border row", "border police",
    "ceasefire", "cease-fire", "trừng phạt", "sanction",
    "ច្រកព្រំដែន", "ជម្លោះព្រំដែន", "ភាពតានតឹងតាមព្រំដែន",
    "ការប៉ះទង្គិចតាមព្រំដែន", "ការរំលោភព្រំដែន", "ល្បាតតាមព្រំដែន",
    "បញ្ជូនកម្លាំងទៅព្រំដែន", "ការឈប់បាញ់", "បទឈប់បាញ់", "ទណ្ឌកម្ម",
    "ข้อพิพาทชายแดน", "ความตึงเครียดชายแดน", "ปะทะชายแดน",
    "ด่านชายแดน", "ลาดตระเวนชายแดน", "กำลังที่ชายแดน", "ทหารเตรียมกำลังที่ชายแดน",
    "หยุดยิง", "คว่ำบาตร",
    "边境争端", "边境冲突", "边境紧张", "边境口岸", "边境巡逻",
    "柬泰边境", "制裁", "停火",
]

GREETING_TITLE_WORDS = ["happy birthday", "birthday", "sinh nhật", "ខួបកំណើត"]
GREETING_SAFE_WORDS = [
    "border", "military", "army", "troop", "war ", "attack", "clash", "ceasefire", "thai",
    "biên giới", "quân", "ព្រំដែន", "កងទ័ព",
]


def is_greeting_only(it: dict) -> bool:
    t = _item_text(it, "title").lower()
    return any(w in t for w in GREETING_TITLE_WORDS) and not any(w in t for w in GREETING_SAFE_WORDS)


DRUG_ACTION_WORDS = (
    "seize", "seizes", "seized", "seizing",
    "confiscate", "confiscates", "confiscated", "confiscating",
    "arrest", "arrests", "arrested", "arresting",
    "detain", "detains", "detained", "detaining",
    "raid", "raids", "raided", "raiding",
    "intercept", "intercepts", "intercepted", "intercepting",
    "nab", "nabs", "nabbed", "net", "nets", "netted",
    "បង្ក្រាប", "ចាប់ខ្លួន", "រឹបអូស", "ឃាត់ខ្លួន",
    "จับกุม", "ยึด", "ตรวจยึด", "ปราบปราม",
    "查获", "缴获", "抓获", "逮捕",
)
DRUG_SUBSTANCE_WORDS = (
    "drug", "drugs", "narcotics", "ketamine", "methamphetamine",
    "cocaine", "heroin", "គ្រឿងញៀន", "ថ្នាំញៀន",
    "ยาเสพติด", "ยาไอซ์", "毒品",
)


def _drug_term_present(text: str, term: str) -> bool:
    if term.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None
    return term in text


DRUG_CASE_EXCEPTIONS = (
    "transnational", "cross-border", "cross border", "international drug network",
    "transnational network", "transnational networks", "cross-border network", "cross-border networks",
    "drug syndicate", "drug syndicates", "drug cartel", "drug cartels",
    "organized crime network", "organized crime networks",
    "organized criminal network", "organized criminal networks", "cambodia-thailand",
    "cambodia-vietnam", "border security", "border area", "border crossing",
    "protection racket", "official protection", "high-level corruption",
    "national campaign", "national campaigns", "nationwide campaign", "nationwide campaigns",
    "national strategy", "national strategies", "national policy", "national policies",
    "new policy", "policy on", "policy for", "policy to", "drug policy", "narcotics policy",
    "new law", "draft law", "amended law", "amendment to the law", "amendment of the law",
    "amendment to law", "amendment of law", "law on drug control", "drug control law",
    "amended legislation", "amendment to the law on drug control",
    "amendment of the law on drug control", "law reform", "law amendment", "new legislation",
    "draft legislation", "legislation on", "new regulation", "new regulations",
    "regulations on", "regulation of", "new rule", "new rules", "rules governing",
    "rules on", "rules for", "procedure for", "procedures for", "guidelines on",
    "guidelines for", "protocol for", "drug treatment", "addiction treatment",
    "methamphetamine treatment", "drug rehabilitation", "substance abuse treatment",
    "addiction rehabilitation", "drug treatment program", "addiction treatment program",
    "drug rehabilitation program", "addiction rehabilitation program",
    "drug addiction services", "drug addiction research",
    "public health policy on drug use", "public health response to drug abuse",
    "health policy on addiction", "health policy on substance use",
    "medical research on drug use", "medical research on narcotics",
    "clinical research on addiction",
    "គោលនយោបាយថ្មីស្តីពីការគ្រប់គ្រងគ្រឿងញៀន", "គោលនយោបាយស្តីពីគ្រឿងញៀន",
    "ច្បាប់ថ្មីស្តីពីគ្រឿងញៀន", "សេចក្តីព្រាងច្បាប់ស្តីពីគ្រឿងញៀន",
    "វិសោធនកម្មច្បាប់ស្តីពីគ្រឿងញៀន", "បទប្បញ្ញត្តិថ្មីស្តីពីគ្រឿងញៀន",
    "យុទ្ធសាស្ត្រប្រឆាំងគ្រឿងញៀន", "ការព្យាបាលគ្រឿងញៀន", "ការស្តារនីតិសម្បទា",
    "นโยบายยาเสพติด", "ร่างกฎหมายยาเสพติด", "แก้ไขกฎหมายยาเสพติด",
    "กฎระเบียบยาเสพติดใหม่", "ยุทธศาสตร์ยาเสพติด", "การบำบัดยาเสพติด", "ฟื้นฟูผู้ติดยา",
    "禁毒政策", "毒品政策", "禁毒新法", "修订禁毒法律", "禁毒新规",
    "药物成瘾治疗", "戒毒治疗", "戒毒康复",
    "ឆ្លងដែន", "ព្រំដែន", "បណ្តាញឧក្រិដ្ឋកម្ម", "ពុករលួយ",
    "ข้ามชาติ", "ชายแดน", "เครือข่ายข้ามชาติ", "ทุจริต",
    "跨国", "跨境", "边境", "腐败",
)


DRUG_AGENCY_TERMS = (
    "anti-drug authority", "national authority for combating drugs", "nacd", "អាជ្ញាធរជាតិប្រយុទ្ធប្រឆាំងគ្រឿងញៀន",
)
DRUG_SUMMARY_TERMS = ("annual review", "annual report", "annual meeting", "campaign plan", "បូកសរុប", "ប្រចាំឆ្នាំ", "ផែនការ")


def is_routine_drug_enforcement(it: dict) -> bool:
    text = _cambo_text(it)
    if not any(_drug_term_present(text, w) for w in DRUG_ACTION_WORDS):
        return False
    if not any(_drug_term_present(text, w) for w in DRUG_SUBSTANCE_WORDS):
        return False
    if any(w in text for w in DRUG_AGENCY_TERMS) and any(w in text for w in DRUG_SUMMARY_TERMS):
        return False  # Boss 24/12: tổng kết/kế hoạch của cơ quan chống ma túy quốc gia
    return not any(_drug_term_present(text, w) for w in DRUG_CASE_EXCEPTIONS)


TRAFFICKING_RESCUE_TERMS = (
    "human trafficking", "trafficking victims", "trafficked victims", "trafficking survivor",
    "buôn người", "buon nguoi", "ការជួញដូរមនុស្ស", "ค้ามนุษย์", "人口贩运",
)
TRAFFICKING_RESCUE_ACTIONS = (
    "rescue", "rescues", "rescued", "rescuing", "freed", "liberated",
    "repatriate", "repatriated", "ជួយសង្គ្រោះ", "សង្គ្រោះ", "ช่วยเหลือ", "解救",
)
TRAFFICKING_SYSTEMIC_EXCEPTIONS = (
    "trafficking network", "human trafficking network", "organized trafficking",
    "organised trafficking", "trafficking syndicate", "transnational trafficking network",
    "large-scale trafficking", "large scale trafficking", "national campaign",
    "national strategy", "anti-trafficking policy", "anti-trafficking law",
    "high-level protection", "official protection", "high-level corruption",
    "mass rescue", "dozens of victims", "hundreds of victims", "thousands of victims",
    "ជាបណ្តាញជួញដូរមនុស្ស", "เครือข่ายค้ามนุษย์", "人口贩运团伙",
)


# Quy mô lớn: từ 20 người trở lên, kể cả số có dấu phân cách hàng nghìn ("1,000", "1.200"),
# và danh từ chỉ nhóm người nước ngoài ("300 Chinese nationals", "1,200 foreigners").
_LARGE_COUNT_PREFIX = r"\b(?:\d{1,3}(?:[,.]\d{3})+|[2-9]\d|[1-9]\d{2,})\s+(?:\w+\s+){0,2}"
_LARGE_GROUP_NOUNS = "victims|people|workers|persons|nationals|foreigners|individuals|migrants|citizens"
_LARGE_GROUP_RE = re.compile(_LARGE_COUNT_PREFIX + rf"(?:{_LARGE_GROUP_NOUNS})\b")
_LARGE_SCAM_GROUP_RE = re.compile(_LARGE_COUNT_PREFIX + rf"(?:suspects|{_LARGE_GROUP_NOUNS})\b")


def is_routine_trafficking_rescue(it: dict) -> bool:
    text = _cambo_text(it)
    has_case = any(w in text for w in TRAFFICKING_RESCUE_TERMS)
    # Ranh giới từ cho từ ASCII: tránh "freed" khớp "freedom".
    has_rescue = any(_drug_term_present(text, w) for w in TRAFFICKING_RESCUE_ACTIONS)
    systemic = any(w in text for w in TRAFFICKING_SYSTEMIC_EXCEPTIONS)
    systemic = systemic or bool(_LARGE_GROUP_RE.search(text))
    return has_case and has_rescue and not systemic


SCAM_ENFORCEMENT_TERMS = (
    "online scam", "cyber scam", "scam centre", "scam center", "call center scam", "call centre scam", "scam compound",
    "fraud centre", "fraud center", "lừa đảo trực tuyến", "đường dây lừa đảo",
    "ការឆបោកតាមអ៊ីនធឺណិត", "ศูนย์สแกม", "诈骗园区",
)
SCAM_ENFORCEMENT_ACTIONS = (
    "arrest", "arrests", "arrested", "detain", "detained", "raid", "raided",
    "dismantle", "dismantled", "bust", "busted", "shut down", "closed",
    "rescue", "rescues", "rescued",
    "បង្ក្រាប", "จับกุม", "ทลาย", "捣毁", "逮捕",
)
SCAM_SCALE_OR_SYSTEMIC_MARKERS = (
    "dozens", "several dozen", "hundreds", "thousands", "large-scale", "large scale",
    "large transnational scam network", "transnational scam network",
    "cross-border scam network", "organized scam network", "organised scam network",
    "major scam network", "high-level protection", "state protection",
    "official protection", "national campaign", "national crackdown",
    "mass rescue", "hàng chục", "vài chục", "hàng trăm", "hàng nghìn",
    "រាប់សិប", "หลายสิบ", "数十", "数百",
)

FALLBACK_CAMBODIA_MARKERS = (
    "cambodia", "cambodian", "campuchia", "khmer", "phnom penh", "hun manet", "hun sen",
    "funan techo", "ardb",
    "កម្ពុជា", "กัมพูชา", "เขมร", "柬埔寨",
)


def is_routine_scam_enforcement(it: dict) -> bool:
    text = _cambo_text(it)
    has_case = any(w in text for w in SCAM_ENFORCEMENT_TERMS)
    # Ranh giới từ cho từ ASCII: tránh "closed"/"raid"/"bust" khớp "disclosed"/"afraid"/"robust".
    has_action = any(_drug_term_present(text, w) for w in SCAM_ENFORCEMENT_ACTIONS)
    thai_official_network = (
        (domain_in(str(it.get("domain", "")).lower(), THAI_GOV_SELF_DOMAINS)
         or domain_in(str(it.get("domain", "")).lower(), FOREIGN_OFFICIAL_DOMAINS))
        and any(w in text for w in FALLBACK_CAMBODIA_MARKERS)
        and any(w in text for w in ("network", "syndicate", "đường dây", "បណ្តាញ", "เครือข่าย", "团伙"))
    )
    if thai_official_network:
        return False
    if re.search(r"\b(?:fbi|interpol|europol|homeland security|national crime agency)\b", text):
        return False
    significant = any(w in text for w in SCAM_SCALE_OR_SYSTEMIC_MARKERS)
    significant = significant or bool(_LARGE_SCAM_GROUP_RE.search(text))
    return has_case and has_action and not significant


OUT_OF_SCOPE_HEALTH_TITLE_MARKERS = (
    "public healthcare", "healthcare models", "healthcare delivery",
    "healthcare institutions", "private health", "private healthcare",
    "private health care", "private medical services",
    "digital health platform", "healthcare platform", "health care platform",
    "health services platform", "medical services platform",
)
OUT_OF_SCOPE_HEALTH_BODY_MARKERS = (
    "private health services", "private healthcare services",
    "private health care services", "private medical services",
    "private healthcare providers", "private health care providers",
)
TOURISM_PROMOTION_MARKERS = (
    "tourism potential", "tourism roadshow", "tourism promotion",
    "travel trade representatives",
    "attract chinese visitors",
    "ctb, siem reap airport host roadshow", "700 chinese agents",
)
TOURISM_POLICY_EXCEPTIONS = (
    "national tourism policy", "tourism development master plan",
    "tourism infrastructure investment", "tourism investment policy",
)
TOURISM_DIPLOMACY_EXCEPTIONS = (
    "bilateral talks", "bilateral meeting",
    "memorandum of understanding", "foreign minister",
)
STRATEGIC_ENV_RESOURCE_MARKERS = (
    "mekong", "water resources", "transboundary water", "hydropower", "renewable energy",
    "solar power", "power plant", "energy policy", "climate policy", "climate finance",
    "green energy", "carbon credit", "environmental impact", "mrc", "mekong river commission",
    "មេគង្គ", "ធនធានទឹក", "វារីអគ្គិសនី", "ថាមពល", "แม่น้ำโขง", "湄公河",
)
CULTURE_EVENT_TITLE_MARKERS = (
    "temple restoration", "restoration of beng mealea",
    "traditional wedding", "intangible cultural heritage",
    "cultural pageant", "cultural festival",
    "អាពាហ៍ពិពាហ៍ខ្មែរ", "បេតិកភណ្ឌវប្បធម៌អរូបី",
)
FOREIGN_ASSISTANCE_MARKERS = (
    "china-funded", "chinese-funded", "lancang-mekong cooperation", "lmc special fund",
    "foreign aid", "development assistance", "grant from",
    "loan from", "funded by the government of",
)
PRODUCT_PROMOTION_EVENT_MARKERS = (
    "product launch", "product-launch", "launch of its product",
    "launch of a new product", "launches its product", "launches a new product",
    "launches new products", "unveils new product", "unveiling a new product",
    "new product unveiling", "product unveiling", "product showcase", "product exhibition",
)
BUSINESS_EVENT_SUBSTANCE_MARKERS = (
    "trade agreement", "export agreement", "export contract", "export deal",
    "market access", "investment agreement", "investment project",
    "foreign direct investment", "bilateral trade agreement",
    "trade cooperation agreement", "industrial cooperation",
    "joint venture", "production facility", "manufacturing plant",
    "large-scale manufacturing", "commercial contract", "supply contract",
    "military equipment", "defense system", "defence system",
    "weapons system", "military technology",
)
PROVINCIAL_COURTESY_ACTOR_MARKERS = (
    "provincial administration", "provincial governor", "provincial delegation",
    "provincial leader", "provincial chief", "provincial authorities",
)
PROVINCIAL_COURTESY_EVENT_MARKERS = (
    "agricultural products festival",
)
PROVINCIAL_EVENT_SUBSTANCE_MARKERS = (
    "investment agreement", "trade agreement", "security agreement",
    "border management agreement", "investment project", "market access",
    "trade corridor", "industrial cooperation", "joint infrastructure",
    "policy decision", "joint patrol",
)
ROUTINE_TAX_COMPLIANCE_MARKERS = (
    "monthly tax return", "monthly tax filing", "monthly tax payment",
    "monthly tax declaration", "filing of monthly tax", "payment of monthly tax",
    "declaration and payment of monthly tax", "tax filing and payment",
    "tax return deadline", "deadline for monthly tax",
    "khai thuế và thanh toán thuế hàng tháng", "nộp hồ sơ khai thuế và thanh toán thuế",
    "kê khai thuế hàng tháng", "nộp thuế hàng tháng",
    "បង់ពន្ធប្រចាំខែ", "ដាក់លិខិតប្រកាសពន្ធប្រចាំខែ",
    "ការដាក់លិខិតប្រកាសនិងបង់ពន្ធប្រចាំខែ", "ប្រកាសពន្ធប្រចាំខែ",
    "ប្រកាសនិងបង់ពន្ធប្រចាំខែ", "ប្រកាស និងបង់ពន្ធប្រចាំខែ",
    "ការប្រកាស និងបង់ពន្ធប្រចាំខែ", "ការប្រកាសនិងបង់ពន្ធប្រចាំខែ",
    "ការបង់ពន្ធប្រចាំខែ", "លិខិតប្រកាសពន្ធប្រចាំខែ", "ពន្ធប្រចាំខែ",
)
TAX_POLICY_EXCEPTIONS = (
    "new tax rate", "tax reform", "new tax law", "tax policy",
    "tax exemption", "tax incentive", "tax code amendment",
    "tax revenue", "tax collection",
    "អត្រាពន្ធថ្មី", "កំណែទម្រង់ពន្ធ", "គោលនយោបាយពន្ធ",
    "ចំណូលពន្ធ", "ប្រមូលចំណូលពន្ធ", "ប្រាក់ចំណូលពន្ធ",
)
TAX_POLICY_BODY_EXCEPTIONS = (
    "new tax rate", "tax reform", "new tax law", "tax rate increase",
    "tax rate reduction", "national tax reform", "tax code amendment",
    "nationwide tax rate", "revised national tax rate",
    "tax revenue", "tax collection",
    "អត្រាពន្ធថ្មី", "កំណែទម្រង់ពន្ធ",
    "ចំណូលពន្ធ", "ប្រមូលចំណូលពន្ធ", "ប្រាក់ចំណូលពន្ធ",
)

COURTESY_PHRASES = (
    "letter of thanks", "thank-you letter", "thank you letter", "message of thanks",
    "congratulatory letter", "congratulatory message", "សារលិខិតអបអរសាទរ", "sends greetings",
    "sends congratulations", "send congratulations", "điện chúc mừng",
    "condolence letter", "letter of condolence", "message of condolence", "sends condolences",
    "thư chia buồn", "điện chia buồn", "សារលិខិតរំលែកទុក្ខ", "លិខិតរំលែកទុក្ខ",
    "gửi điện mừng", "trao điện mừng", "thư cảm ơn", "thư chúc mừng",
    "លិខិតថ្លែងអំណរគុណ", "សារថ្លែងអំណរគុណ", "សារអបអរសាទរ",
    "ส่งสารแสดงความยินดี", "จดหมายแสดงความยินดี", "致贺电", "贺信", "感谢信", "唁电",
)
# Động từ chúc mừng đứng riêng (không phải tiếng Anh: tiếng Anh vẫn cần mốc lễ/cụm thư như cũ).
COURTESY_CONGRATS_VERBS = ("អបអរសាទរ", "chúc mừng", "祝贺", "祝賀", "แสดงความยินดี")
# 19/12 (soát mã): chúc mừng lãnh đạo MỚI/vừa đắc cử là tin đối ngoại, không để luật chúc mừng trơn chặn trước AI.
COURTESY_NEW_LEADER_MARKERS = (
    "នាយករដ្ឋមន្ត្រីថ្មី", "ប្រធានាធិបតីថ្មី", "ជាប់ឆ្នោត", "ឡើងកាន់តំណែង", "តែងតាំងជានាយករដ្ឋមន្ត្រី",
    "tân thủ tướng", "thủ tướng mới", "tổng thống mới", "đắc cử", "tái đắc cử", "nhậm chức",
    "新任", "当选", "就任", "นายกรัฐมนตรีคนใหม่", "ได้รับเลือก",
)
COURTESY_CEREMONY_MARKERS = (
    "national day", "independence day", "birthday", "re-election", "reelection",
    "anniversary", "new year", "inauguration", "วันชาติ", "วันเอกราช",
    "ថ្ងៃបុណ្យជាតិ", "ទិវាឯករាជ្យ", "国庆", "独立日", "新年",
    "ngày quốc khánh", "ngày độc lập", "sinh nhật", "kỷ niệm",
)
COURTESY_SUBSTANTIVE_MARKERS = (
    "border", "demarcation", "boundary", "sovereignty", "ceasefire", "military",
    "army", "troops", "prisoner of war", "prisoners of war", "tariff",
    "tax", "trade", "loan", "funding", "investment", "agreement", "treaty",
    "sanction", "fatf", "scam", "fraud", "trafficking", "security", "defense",
    "defence", "policy", "law", "legislation", "hydropower", "project",
    "aid", "assistance", "support", "cooperation", "crackdown", "arrest",
    "កិច្ចព្រមព្រៀង", "ព្រំដែន", "អធិបតេយ្យ", "ឥណទាន", "ពន្ធ",
    "ชายแดน", "ภาษี", "เงินกู้", "ความมั่นคง", "边境", "关税", "贷款",
    "政策", "协议", "主权",
    "biên giới", "phân giới", "thuế", "khoản vay", "vay vốn", "an ninh",
    "thỏa thuận", "hiệp định", "chính sách", "hỗ trợ", "hợp tác",
)



def _courtesy_marker_pattern(marker: str) -> re.Pattern[str]:
    """Mốc ASCII ngắn (≤3 ký tự: tax, law, aid) khớp theo ranh giới từ để không trúng "taxi", "lawn", "said"."""
    if marker.isascii() and len(marker) <= 3:
        return re.compile(r"(?<![a-z0-9])" + re.escape(marker) + r"(?:s|es)?(?![a-z0-9])")
    return re.compile(re.escape(marker))


COURTESY_SUBSTANTIVE_PATTERNS = tuple(_courtesy_marker_pattern(m) for m in COURTESY_SUBSTANTIVE_MARKERS)


def _has_courtesy_substantive(text: str) -> bool:
    return any(p.search(text) for p in COURTESY_SUBSTANTIVE_PATTERNS)


RED_CROSS_MARKERS = ("red cross", "international committee of the red cross", "icrc", "កាកបាទក្រហម", "កាកបាទក្រហមកម្ពុជា")
RED_CROSS_ROUTINE_ACTIONS = (
    "blood donation", "blood drive", "donation drive", "fundraising", "fund-raising",
    "charity event", "charity campaign", "distributes relief supplies", "relief distribution",
    "hands over relief supplies", "donates supplies", "donation of supplies",
    "marks its anniversary", "celebrates its anniversary", "anniversary ceremony",
    "hiv/aids response", "hiv aids response", "aids response", "hiv response",
    "មេរោគអេដស៍", "ជំងឺអេដស៍", "ឆ្លើយតបមេរោគអេដស៍",
    "បរិច្ចាគឈាម", "បរិច្ចាគ", "កម្មវិធីសប្បុរសធម៌",
)
RED_CROSS_PROTECTED_CONTEXT = (
    "border", "prisoner of war", "prisoners of war", "soldier", "soldiers",
    "detained", "held in thailand", "military", "army", "troops", "security", "ceasefire",
    "conflict", "thailand", "cambodia-thailand", "displaced", "evacuation", "human trafficking",
    "transnational", "scam", "sovereignty", "national emergency", "កងទ័ព", "ព្រំដែន", "ថៃ",
    "ชายแดน", "ทหาร", "边境", "战俘",
)

GENERIC_RECRUITMENT_WARNING_MARKERS = (
    "warns citizens", "warns the public", "warns against", "warning against",
    "warns of fake", "urges citizens", "urges the public",
    "calls on citizens", "calls on the public", "remain vigilant", "stay vigilant",
    "be vigilant", "public warning", "public awareness", "awareness notice",
    "cảnh báo người dân", "khuyến cáo người dân", "kêu gọi người dân cảnh giác",
    "សូមប្រុងប្រយ័ត្ន", "ប្រុងប្រយ័ត្ន", "ព្រមានប្រជាពលរដ្ឋ",
    "អំពាវនាវឱ្យប្រជាពលរដ្ឋ", "ក្រើនរំលឹកប្រជាពលរដ្ឋ",
)
RECRUITMENT_FRAUD_CONTEXT_MARKERS = (
    "fraudulent recruitment", "fake recruitment", "recruitment scam",
    "job scam", "fake overseas job", "fake jobs abroad", "overseas employment",
    "overseas recruitment", "work abroad", "working abroad", "foreign employment",
    "high salary", "high salaries", "lucrative salary",
    "tuyển dụng lao động đi nước ngoài", "việc làm ở nước ngoài", "lương cao",
    "ការជ្រើសរើសពលករ", "ទៅធ្វើការនៅក្រៅប្រទេស", "ការងារនៅក្រៅប្រទេស",
    "ប្រាក់ខែខ្ពស់", "បោកប្រាស់", "ការបោកប្រាស់", "ឆបោក",
)
RECRUITMENT_SUBSTANTIVE_MARKERS = (
    "arrest", "arrested", "detain", "detained", "raid", "raided",
    "rescue", "rescued", "investigation", "investigates", "investigated",
    "charged", "prosecuted", "court", "dismantled", "shut down",
    "crackdown", "workers rescued", "victims rescued", "victims repatriated",
    "repatriation", "new law", "new regulation", "new policy",
    "licensing rules", "official statistics", "official data", "figures show",
    "bilateral agreement", "bilateral cooperation", "ចាប់ខ្លួន", "ឆ្មក់",
    "ជួយសង្គ្រោះ", "ស៊ើបអង្កេត", "ច្បាប់ថ្មី", "គោលនយោបាយថ្មី",
    "ស្ថិតិ", "ទិន្នន័យ",
)

FOREIGN_INCIDENT_COUNTRIES = (
    "japan", "japanese", "tokyo", "osaka", "sri lanka", "nepal", "kenya",
    "nigeria", "pakistan", "india", "indian", "united states", "u.s.",
    "united kingdom", "britain", "france", "germany", "italy", "spain",
    "australia", "canada", "south korea", "north korea", "taiwan",
)
FOREIGN_INCIDENT_CRIME_MARKERS = (
    "shooting", "shot dead", "gunfire", "murder", "homicide", "robbery",
    "dental clinic", "school attack", "stabbing", "dead in", "killed in",
)
BOOK_HISTORY_PROMOTION_MARKERS = (
    "book on", "new book", "book highlights", "historical memory",
    "historical account", "history book", "publication about",
)
BOOK_HISTORY_SUBSTANTIVE_EXCEPTIONS = (
    "new evidence", "court ruling", "tribunal ruling", "new indictment",
    "new prosecution", "new verdict", "new judgment", "new judgement",
)
SMALL_MIGRANT_SMUGGLING_MARKERS = (
    "broker", "migrant workers", "workers across the border",
    "មេខ្យល់", "ពលករ", "ឆ្លងដែន",
)
SMALL_MIGRANT_SMUGGLING_SYSTEMIC_EXCEPTIONS = (
    "trafficking network", "organized network", "organised network",
    "transnational", "cross-border network", "syndicate", "dozens of victims",
    "large-scale", "national campaign", "policy", "law",
    "បណ្តាញជួញដូរមនុស្ស", "ឆ្លងដែនជាបណ្តាញ",
)
SMALL_MIGRANT_SMUGGLING_CASE_MARKERS = (
    "4 workers", "four workers", "4 cambodian workers", "one broker", "a broker",
    "៤នាក់", "ម្នាក់",
)
SMALL_MIGRANT_SMUGGLING_ACTION_MARKERS = ("arrest", "detain", "held", "ឃាត់ខ្លួន", "ចាប់ខ្លួន")
LOCAL_RELIEF_MARKERS = (
    "distributes emergency food aid", "food aid to flood victims",
    "distributes food aid", "emergency food assistance", "relief supplies",
    "flood victims", "storm victims", "drought victims",
)
LOCAL_RELIEF_ACTORS = (
    "provincial governor", "governor of", "district governor", "governor",
    "provincial authorities", "provincial administration",
)
LOCAL_RELIEF_NATIONAL_EXCEPTIONS = (
    "national emergency", "nationwide relief program", "national relief programme",
    "national disaster response policy", "international aid package",
    "adb", "world bank", "united nations", "jica", "foreign-funded",
    "border", "cambodia-thailand", "thai-cambodian", "displaced", "evacuation",
    "ព្រំដែន", "ជម្លៀស", "ជនភៀសសឹក",
)
PETTY_CONSUMER_FRAUD_MARKERS = (
    "car for $1", "vehicle for $1", "selling a car for $1",
    "fake car listing", "fraudulent car listing", "online car sale",
    "រថយន្ត ១ដុល្លារ", "រថយន្តតម្លៃ ១ដុល្លារ",
)
PETTY_CONSUMER_FRAUD_SYSTEMIC_EXCEPTIONS = (
    "organized network", "organised network", "transnational", "cross-border",
    "large-scale", "national campaign", "national crackdown", "syndicate",
    "បណ្តាញឆបោក", "ឆ្លងដែន", "ទ្រង់ទ្រាយធំ",
)
ROUTINE_SYSTEM_PROGRESS_MEETING_MARKERS = (
    "meeting to review progress", "reviews progress of", "progress review meeting",
    "កិច្ចប្រជុំត្រួតពិនិត្យវឌ្ឍនភាព", "កិច្ចប្រជុំពិនិត្យវឌ្ឍនភាព",
)
ROUTINE_SYSTEM_MARKERS = (
    "civil registration system", "registration system", "crs v2.0",
    "ប្រព័ន្ធចុះបញ្ជីអត្រានុកូលដ្ឋាន",
)
ROUTINE_SYSTEM_SUBSTANCE_EXCEPTIONS = (
    "launched", "launches", "nationwide rollout", "rolled out nationwide",
    "implemented nationwide", "new law", "new regulation", "new policy",
    "signed agreement", "approved budget", "secured funding", "loan approved",
    "ចាប់ផ្តើមដាក់ឱ្យប្រើប្រាស់", "អនុវត្តទូទាំងប្រទេស", "ច្បាប់ថ្មី",
    "គោលនយោបាយថ្មី", "អនុម័តថវិកា",
)

_IMAGE_URL_RE = re.compile(r"\.(?:jpe?g|png|gif|webp|bmp|svg)(?:[?#].*)?$", re.IGNORECASE)
_IMAGE_TITLE_RE = re.compile(r"^\s*image\s*\d+\s*:", re.IGNORECASE)
_INTL_NEWS_PATH_RE = re.compile(
    r"/(?:internationalnews|international-news|world-news|worldnews|world|global-news)/",
    re.IGNORECASE,
)
_REGIONAL_RELEVANCE_MARKERS = tuple(_KH_WORDS) + (
    "cambodian", "funan techo", "preah vihear", "siem reap", "sihanoukville",
    "ភ្នំពេញ", "ហ៊ុន ម៉ាណែត", "ហ៊ុន សែន", "ខ្មែរ",
    "thailand", "thái lan", "ថៃ", "ไทย", "泰国", "bangkok", "បាងកក",
    "asean", "អាស៊ាន", "อาเซียน", "东盟",
    "mekong", "មេគង្គ", "แม่น้ำโขง", "湄公河",
    "vietnam", "vietnamese", "việt nam", "វៀតណាម", "เวียดนาม", "越南",
    "laos", "លាវ", "ឡាវ", "ลาว", "老挝",
    "south china sea", "biển đông", "សមុទ្រចិនខាងត្បូង", "南海",
    "myanmar", "មីយ៉ាន់ម៉ា", "เมียนมา", "缅甸",
)
CEREMONIAL_LEADER_RE = re.compile(
    r"\b(?:courtesy (?:call|meeting|visit)|receives? (?:the )?(?:\w+\s+){0,2}ambassador|"
    r"recounts?|reminisces?|commemorat\w*|anniversary of)\b"
)

FALLBACK_FINANCE_GEO_MARKERS = (
    "siem reap", "battambang", "kampong cham", "kampong speu", "sihanoukville", "preah sihanouk",
    "bavet", "poipet", "svay rieng", "kandal", "takeo", "pursat", "kampot", "kep",
    "mondulkiri", "ratanakiri", "stung treng", "preah vihear", "oddar meanchey",
    "banteay meanchey", "kratie", "tbong khmum", "prey veng", "kampong thom", "koh kong", "pailin",
    "សៀមរាប", "បាត់ដំបង", "កំពង់ចាម", "កំពង់ស្ពឺ", "ព្រះសីហនុ", "បាវិត", "ប៉ោយប៉ែត",
)
FALLBACK_DEVELOPMENT_FINANCE_MARKERS = (
    "loan", "loans", "concessional loan", "soft loan", "financing", "development finance",
    "project finance", "project funding", "funding", "grant", "grants", "disbursement",
    "budget support", "credit line", "development assistance", "foreign aid", "deploy", "deploys",
    "ប្រាក់កម្ចី", "ឥណទាន", "ហិរញ្ញប្បទាន", "ជំនួយឥតសំណង", "ជំនួយ", "ថវិកាគាំទ្រ",
    "เงินกู้", "สินเชื่อ", "เงินทุน", "เงินสนับสนุน", "เงินช่วยเหลือ",
    "贷款", "融资", "赠款", "援助", "资金支持",
)
FALLBACK_FINANCE_INSTITUTION_MARKERS = (
    "adb", "asian development bank", "world bank", "international monetary fund",
    "imf", "aiib", "asian infrastructure investment bank", "jica",
    "japan international cooperation agency", "afdb", "african development bank",
    "isdb", "islamic development bank", "usaid", "united nations",
    "european union", "european investment bank", "eib", "korea eximbank",
    "kexim", "french development agency", "afd",
    "ធនាគារពិភពលោក", "ធនាគារអភិវឌ្ឍន៍អាស៊ី",
)
FALLBACK_MACROECONOMIC_MARKERS = (
    "economic growth", "growth forecast", "economic forecast", "economic outlook", "economic update",
    "productivity", "better jobs", "jobs outlook", "job creation",
    "gdp", "gross domestic product", "macroeconomic", "inflation", "employment outlook",
    "កំណើនសេដ្ឋកិច្ច", "ផលិតផលក្នុងស្រុកសរុប", "អតិផរណា", "ទស្សនវិស័យសេដ្ឋកិច្ច",
    "เศรษฐกิจ", "การเติบโตทางเศรษฐกิจ", "แนวโน้มเศรษฐกิจ", "经济增长", "经济展望", "国内生产总值", "通货膨胀",
)
FALLBACK_FINANCE_AMOUNT_RE = re.compile(
    r"(?:\$|\b)(?:[0-9][0-9,.]{0,30}|[០-៩]{1,30})\s*"
    r"(?:million|billion|mn|bn|m|b|triệu|tỷ)\b|"
    # Khmer/Thái/Trung viết liền chữ, "\b" không khớp ("១០០ លានដុល្លារ", "10 ล้านบาท", "贷款5亿美元"): dùng lookaround.
    r"(?<![a-z0-9០-៩])(?:[0-9][0-9,.]{0,30}|[០-៩]{1,30})\s*(?:ពាន់លាន|លាន|พันล้าน|ล้าน|百万|亿)|"
    r"\b(?:usd|us dollars|u\.s\. dollars)\s*[0-9][0-9,.]{0,30}",
    re.IGNORECASE,
)
FALLBACK_TOPIC_WORDS = tuple(THEME_WORDS) + (
    "policy", "law", "legislation", "regulation", "prakas", "sub-decree",
    "royal decree", "national strategy", "national plan", "foreign affairs",
    "international relations", "sovereignty", "territorial integrity",
    "export", "exports", "import", "imports", "imported", "tariffs", "trade balance", "reserve requirement",
    "growth slowing", "growth slows", "duty-free", "textile quota", "apparel", "diversification",
    "cptpp", "cpttp", "certificate of origin", "banking system", "liquidity", "bakong", "អង្កេត",
    "canal", "hydropower", "waterway", "strategic infrastructure",
    "fuel price", "fuel prices", "tourist arrivals", "prisoner of war", "prisoners of war",
    "soldier", "soldiers", "detained by thailand", "held in thailand",
    "ទាហាន", "ឃុំខ្លួន", "เชลยศึก", "ทหาร", "战俘",
    "នាំចេញ", "អង្ករ", "ស្រូវ", "ពាណិជ្ជកម្ម", "ស្បៀង",
)
FALLBACK_ROUTINE_ADMIN_WORDS = (
    "red cross", "កាកបាទក្រហម",
    "training", "workshop", "seminar", "capacity building", "capacity-building",
    "staff development", "orientation", "tourism", "exhibition", "festival",
    "cultural", "culture", "school", "student", "sports", "charity", "donation",
    "birthday", "celebration", "goodwill", "courtesy call", "ទេសចរណ៍",
    "tax filing", "electronic tax filing", "tax declaration", "tax return",
    "monthly tax guide", "routine tax procedure", "hướng dẫn kê khai thuế",
    "kê khai thuế điện tử", "hướng dẫn nộp thuế", "thủ tục kê khai thuế",
)


NATIONAL_TOURISM_TERMS = (
    "ministry of tourism", "tourism ministry", "national tourism", "international arrivals", "ក្រសួងទេសចរណ៍",
)


def has_fallback_routine_admin_word(text: str) -> bool:
    """Mốc hành chính thường kỳ theo ranh giới từ bên trái: "culture" không khớp "agriculture",
    "sports" không khớp "transports"/"passports"; vẫn nhận dạng số nhiều ("students", "workshops")."""
    national_tourism = any(w in text for w in NATIONAL_TOURISM_TERMS)  # Boss 24/12: giữ số liệu, chính sách quốc gia
    for marker in FALLBACK_ROUTINE_ADMIN_WORDS:
        if national_tourism and marker in ("tourism", "ទេសចរណ៍"):
            continue
        if marker.isascii():
            if re.search(r"(?<![a-z0-9])" + re.escape(marker), text):
                return True
        elif marker in text:
            return True
    return False


FALLBACK_PRIORITY_WORDS = (
    "new policy", "policy change", "new law", "draft law", "legislation",
    "new regulation", "prakas", "sub-decree", "royal decree", "national strategy",
    "national plan", "national budget", "budget", "tax rate", "tariff",
    "customs duty", "trade agreement", "free trade", "investment law",
    "tourist arrivals", "ភ្ញៀវទេសចរណ៍", "fuel price", "fuel prices", "prisoner of war", "prisoners of war",
    "soldier", "soldiers", "detained by thailand", "held in thailand",
    "ទាហាន", "ឃុំខ្លួន", "เชลยศึก", "ทหาร", "战俘", "foreign investment", "strategic investment",
    "energy project", "port project", "logistics infrastructure", "digital infrastructure",
    "money laundering", "anti-money laundering", "aml", "fatf", "financial crime",
    "high-risk jurisdiction", "sanction", "border", "military", "defense", "defence",
    "security", "sovereignty", "ceasefire", "army", "troops", "weapon",
    "procurement", "diplomacy", "foreign affairs", "foreign minister", "ambassador",
    "envoy", "delegation", "bilateral", "diplomatic", "prime minister",
    "deputy prime minister", "hun manet", "hun sen", "កងទ័ព", "ព្រំដែន",
    "រដ្ឋមន្ត្រី", "หยุดยิง", "ชายแดน", "制裁", "边境",
)
THAI_MILITARY_FALLBACK_WORDS = (
    "defense procurement", "defence procurement", "defense equipment", "defence equipment",
    "military equipment", "weapon", "weapons", "arms", "tank", "artillery",
    "rocket", "rocket launcher", "rocket system",
    "fighter", "aircraft", "f-16", "f16", "gripen", "jas 39", "drone", "missile",
    "radar", "air defense", "air defence", "howitzer", "armored vehicle", "armoured vehicle",
    "troop", "troops", "deployment", "deploy", "border", "ceasefire",
    "military exercise", "warship", "submarine",
    "อาวุธ", "รถถัง", "ชายแดน", "หยุดยิง", "ซ้อมรบ", "ฝึกซ้อม",
)
PROTECTED_SIGNAL_RE = re.compile(
    r"\b(?:border|borders|ceasefire|cease-fire|troop|troops|soldier|soldiers|military|army|"
    r"prisoners? of war|pows?|missing soldiers?|detained soldiers?|fbi|interpol|europol|frontier|tanks?|artillery|commanders?|maritime|naval|warships?|"
    r"thai (?:prime minister|government|cabinet|parliament)|"
    r"(?:thailand|thai|anutin).{0,50}(?:no-confidence vote|vote of confidence|motion of no confidence|"
    r"dissolve parliament|dissolves parliament|general election|cabinet reshuffle|prime minister resigns)|"
    r"(?:no-confidence vote|vote of confidence|motion of no confidence|dissolve parliament|dissolves parliament|"
    r"general election|cabinet reshuffle|prime minister resigns).{0,50}(?:thailand|thai|anutin))\b"
    r"|ព្រំដែន|កងទ័ព|ទាហាន|បទឈប់បាញ់|ชายแดน|หยุดยิง|ทหาร|เชลยศึก|边境|停火|战俘"
    r"|อภิปรายไม่ไว้วางใจ|ลงมติไม่ไว้วางใจ|ญัตติไม่ไว้วางใจ|ลงมติไว้วางใจ|ยุบสภา|เลือกตั้งทั่วไป|ปรับคณะรัฐมนตรี"
    r"|不信任投票|解散国会|大选|内阁改组"
    r"|ហ្វូណន|ប្រឡាយ|ฟูนัน|คลองฟูนัน|扶南|运河"
)
STRONG_SIGNAL_RE = re.compile(
    r"\b(?:ceasefire|cease-fire|pows?|prisoners? of war|missing soldiers?|detained soldiers?|troops?|tanks?|artillery)\b"
    r"|បទឈប់បាញ់|หยุดยิง|เชลยศึก|停火|战俘"
)
LARGE_RESCUE_RE = _LARGE_GROUP_RE


# ---------------------------------------------------------------------------
# Pure predicates
# ---------------------------------------------------------------------------

def has_positive_marker(text: str, markers) -> bool:
    """Match substantive markers only when they are not negated in the same clause."""
    clauses = re.split(r"[.!?;]+|\bbut\b|\bhowever\b|\balthough\b", text.lower())
    prefix_negation = re.compile(
        r"\b(?:no|not|without|none|neither|never|absence of|lack of)(?:[\s,]+\w+){0,3}\s*$"
    )
    # Các động từ phủ định cứng rắn về biên giới/quân sự ("must not violate ceasefire", "will not withdraw troops",
    # "did not fire first", "does not accept") là tín hiệu khủng hoảng THẬT, không phải phủ định sự tồn tại chủ đề.
    prefix_crisis_neg = re.compile(
        r"\b(?:not|never|won't|wouldn't|can't|couldn't|shouldn't|didn't|doesn't|don't)\s+"
        r"(?:violate|breach|withdraw|retreat|back\s+down|fire|cede|surrender|accept|tolerate|allow|permit)\b"
    )
    suffix_negation = re.compile(
        r"^\s*(?:[\w'-]+\s+){0,2}(?:"
        r"(?:is|are|was|were|has|have|had|did|does|do|will|would|can|could|should|may|might|must)\s+not\b"
        r"|(?:isn't|aren't|wasn't|weren't|hasn't|haven't|hadn't|didn't|doesn't|don't|won't|wouldn't|can't|couldn't|shouldn't)\b"
        r"|never\b|not\s+(?:signed|approved|agreed|adopted|concluded|established|implemented|secured|created)\b"
        r")"
    )
    for clause in clauses:
        for marker in markers:
            if isinstance(marker, re.Pattern):
                matches = marker.finditer(clause)
            elif marker.isascii():
                matches = re.finditer(r"(?<![a-z0-9])" + re.escape(marker) + r"(?![a-z0-9])", clause)
            else:
                matches = re.finditer(re.escape(marker), clause)
            for match in matches:
                prefix = clause[:match.start()].replace("not only", "")
                suffix = clause[match.end():match.end() + 40]
                if (prefix_negation.search(prefix) and not prefix_crisis_neg.search(prefix)) or (
                    suffix_negation.search(suffix) and not prefix_crisis_neg.search(suffix)
                ):
                    continue
                return True
    return False


def is_out_of_scope_cambo_content(it: dict) -> bool:
    title = str(it.get("title", "")).lower()
    text = _cambo_text(it)
    foreign_assistance = has_positive_marker(text, FOREIGN_ASSISTANCE_MARKERS)
    if (
        any(w in title for w in OUT_OF_SCOPE_HEALTH_TITLE_MARKERS)
        or any(w in text for w in OUT_OF_SCOPE_HEALTH_BODY_MARKERS)
    ) and not foreign_assistance:
        return True
    product_promotion = any(w in title or w in text for w in PRODUCT_PROMOTION_EVENT_MARKERS)
    if (
        product_promotion
        and not has_positive_marker(text, BUSINESS_EVENT_SUBSTANCE_MARKERS)
        and not foreign_assistance
    ):
        return True
    if any(w in title for w in CULTURE_EVENT_TITLE_MARKERS) and not foreign_assistance and not has_positive_marker(text, COURTESY_SUBSTANTIVE_PATTERNS):
        return True
    if any(w in text for w in ("wedding parties", "private wedding", "military barracks")) and not STRONG_SIGNAL_RE.search(text) and not has_positive_marker(text, ("border", "weapon", "weapons", "deployment", "exercise", "procurement")):
        return True
    if (
        any(w in text for w in PROVINCIAL_COURTESY_ACTOR_MARKERS)
        and any(w in text for w in PROVINCIAL_COURTESY_EVENT_MARKERS)
        and not has_positive_marker(text, PROVINCIAL_EVENT_SUBSTANCE_MARKERS)
        and not foreign_assistance
    ):
        return True
    if any(w in text for w in ROUTINE_TAX_COMPLIANCE_MARKERS):
        title_has_policy = any(w in title for w in TAX_POLICY_EXCEPTIONS)
        body_tax_policy = any(w in text for w in TAX_POLICY_BODY_EXCEPTIONS)
        funded_tax_policy = foreign_assistance and any(w in text for w in TAX_POLICY_EXCEPTIONS)
        return not (title_has_policy or body_tax_policy or funded_tax_policy)
    ambassador_meeting = (
        "ambassador" in text
        and (
            re.search(r"\bmet\b", text) is not None
            or any(w in text for w in ("meeting", "held talks", "discussed", "consultation"))
        )
    )
    formal_mou = re.search(r"\bmou\b", text) is not None
    tourism_diplomacy = (
        any(w in text for w in TOURISM_DIPLOMACY_EXCEPTIONS)
        or ambassador_meeting
        or formal_mou
    )
    return (
        any(w in text for w in TOURISM_PROMOTION_MARKERS)
        and not any(w in text for w in TOURISM_POLICY_EXCEPTIONS)
        and not tourism_diplomacy
        and not foreign_assistance
    )


def has_strategic_env_or_resource_signal(it: dict) -> bool:
    """True when an item involves Mekong/water/energy/climate policy or international aid."""
    text = _cambo_text(it)
    has_resource = has_positive_marker(text, STRATEGIC_ENV_RESOURCE_MARKERS)
    if not has_resource:
        return False
    has_policy_or_aid = (
        has_positive_marker(text, FOREIGN_ASSISTANCE_MARKERS)
        or has_positive_marker(text, FALLBACK_FINANCE_INSTITUTION_MARKERS)
        or has_positive_marker(text, (
            "policy", "agreement", "treaty", "project", "investment", "loan", re.compile(r"\bgrants?\b"),
            "strategy", "commission", "ministry", re.compile(r"\bdams?\b"), "canal", "grid", "megawatt", "mw",
            "គោលនយោបាយ", "កិច្ចព្រមព្រៀង", "គម្រោង",
        ))
    )
    return has_policy_or_aid


def has_cambo_scope_override(it: dict) -> bool:
    text = _cambo_text(it)
    title = str(it.get("title", "")).lower()
    foreign_assistance = has_positive_marker(text, FOREIGN_ASSISTANCE_MARKERS)
    ambassador_meeting = (
        "ambassador" in text
        and (
            re.search(r"\bmet\b", text) is not None
            or any(w in text for w in ("meeting", "held talks", "discussed", "consultation"))
        )
    )
    formal_mou = re.search(r"\bmou\b", text) is not None
    tourist_arrivals = any(w in title for w in (
        "tourist arrivals", "international tourist arrivals", "tourism arrivals",
    ))
    return (
        foreign_assistance
        or has_strategic_env_or_resource_signal(it)
        or ambassador_meeting
        or formal_mou
        or tourist_arrivals
        or any(w in title for w in TAX_POLICY_EXCEPTIONS)
        or any(w in text for w in TAX_POLICY_BODY_EXCEPTIONS)
        or any(w in text for w in TOURISM_POLICY_EXCEPTIONS)
        or any(w in text for w in TOURISM_DIPLOMACY_EXCEPTIONS)
        or any(w in text for w in PROVINCIAL_EVENT_SUBSTANCE_MARKERS)
    )


def is_pure_courtesy_title(it: dict) -> bool:
    title = unicodedata.normalize("NFKC", str(it.get("title", ""))).casefold()
    title = title.replace("\u200b", "").replace("\u2060", "").replace("\ufeff", "")
    title = re.sub(r"\s+", " ", title).strip()
    if not title:
        return False
    # 18/12: "អបអរសាទរស្នាដៃ..." (W0). Tiêu đề có con số (៣០ឆ្នាំ, ១លានតោន) là lễ kỷ niệm/số liệu, không xét ở đây.
    if any(m in title for m in COURTESY_NEW_LEADER_MARKERS):
        return False       # 19/12: chúc mừng lãnh đạo mới/đắc cử -> để AI chấm
    bare_congrats = any(v in title for v in COURTESY_CONGRATS_VERBS) and not re.search(r"[0-9០-៩]", title)
    has_courtesy = bare_congrats or any(phrase in title for phrase in COURTESY_PHRASES) or re.search(
        r"(?<![a-z])congratulat(?:e|es|ed|ions)(?![a-z])", title
    ) is not None
    if not has_courtesy:
        return False
    evidence_text = title + " " + unicodedata.normalize("NFKC", str(it.get("desc", ""))[:300]).casefold()
    if has_positive_marker(evidence_text, COURTESY_SUBSTANTIVE_PATTERNS):
        return False
    return bare_congrats or any(marker in title for marker in COURTESY_CEREMONY_MARKERS) or any(
        phrase in title for phrase in COURTESY_PHRASES
    )


def has_protected_red_cross_context(it: dict) -> bool:
    text = unicodedata.normalize("NFKC", (str(it.get("title", "")) + " " + str(it.get("desc", ""))[:300])).casefold()
    return any(m in text for m in RED_CROSS_MARKERS) and any(m in text for m in RED_CROSS_PROTECTED_CONTEXT)


def is_routine_red_cross_activity(it: dict) -> bool:
    text = unicodedata.normalize("NFKC", (str(it.get("title", "")) + " " + str(it.get("desc", ""))[:300])).casefold()
    if not any(m in text for m in RED_CROSS_MARKERS):
        return False
    if any(m in text for m in RED_CROSS_PROTECTED_CONTEXT):
        return False
    return any(m in text for m in RED_CROSS_ROUTINE_ACTIONS)


def is_generic_recruitment_warning(it: dict) -> bool:
    text = _cambo_text(it)
    if not (any(m in text for m in GENERIC_RECRUITMENT_WARNING_MARKERS) and any(m in text for m in RECRUITMENT_FRAUD_CONTEXT_MARKERS)):
        return False
    return not any(m in text for m in RECRUITMENT_SUBSTANTIVE_MARKERS)


_TAG_INDEX_PATH_RE = re.compile(
    r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:tag|tags)(?:/[^/?#]*)?/?$",
    re.IGNORECASE,
)


_DOMESTIC_MURDER_CRIME_MARKERS = (
    "涉嫌杀害", "杀害", "杀妻", "杀夫", "murder", "murdered", "killing", "killed",
    "sát hại", "សម្លាប់", "ฆ่า",
)
_DOMESTIC_MURDER_PARTNER_MARKERS = (
    "女友", "男友", "妻子", "丈夫", "girlfriend", "boyfriend", "wife", "husband",
    "bạn gái", "bạn trai", "vợ", "chồng", "មិត្តស្រី", "ប្រពន្ធ", "ប្តី", "แฟน",
)
_DOMESTIC_MURDER_EXCEPTIONS = (
    "scam", "fraud", "trafficking", "border", "military", "minister", "senate",
    "parliament", "sanction", "extradition", "diplomat", "embassy", "opposition", "mp",
    "lawmaker", "activist", "assassination", "soldier", "troops", "general",
    "นายกรัฐมนตรี", "รัฐมนตรี", "สมาชิกสภา", "ฝ่ายค้าน", "ตำรวจ", "ทหาร", "សមាជិកសភា", "រដ្ឋមន្ត្រី", "នគរបាល", "军方", "部长", "议员",
    "电诈", "诈骗", "ឆបោក", "ជួញដូរ", "ព្រំដែន",
)
_CULINARY_PROMO_MARKERS = (
    "cooking show", "culinary identity", "culinary tourism",
    "food festival", "chương trình nấu ăn", "lễ hội ẩm thực",
)
_CULINARY_PROMO_CONTEXT = ("promot", "showcase", "identity", "quảng bá", "festival", "tourism")
_CULINARY_ECON_EXCEPTIONS = (
    "export", "exports", "trade", "fdi", "investment", "gdp", "billion", "million",
    "adb", "world bank", "imf", "border", "tariff", "customs", "xuất khẩu", "thương mại", "នាំចេញ",
)


def is_clear_non_news_noise(it: dict) -> bool:
    raw_url = str(it.get("real_link") or it.get("link") or "").strip()
    if raw_url:
        try:
            url_path = urlparse(raw_url).path
        except ValueError:
            url_path = ""
        if url_path and _TAG_INDEX_PATH_RE.match(url_path):
            return True
    title = unicodedata.normalize("NFKC", str(it.get("title", ""))).casefold()
    text = unicodedata.normalize("NFKC", _cambo_text(it)).casefold()
    if (
        any(_marker_matches(text, m) for m in _DOMESTIC_MURDER_CRIME_MARKERS)
        and any(_marker_matches(text, p) for p in _DOMESTIC_MURDER_PARTNER_MARKERS)
        and not any((word_in if ex == "mp" else str.__contains__)(text, _norm_text(ex)) for ex in _DOMESTIC_MURDER_EXCEPTIONS)
    ):
        return True
    if (
        any(m in text for m in _CULINARY_PROMO_MARKERS)
        and any(c in text for c in _CULINARY_PROMO_CONTEXT)
        and not any(ex in text for ex in _CULINARY_ECON_EXCEPTIONS)
    ):
        return True
    # xét cả mô tả, nhưng bỏ câu chân trang của báo ("For more Cambodia news, follow Khmer Times")
    desc_body = re.sub(
        r"(?:for more|read more|follow|subscribe)\b[^.!?]*|khmer times", " ",
        unicodedata.normalize("NFKC", str(it.get("desc") or "")[:300]).casefold(),
    )
    has_cambodia = any(marker in title + " " + desc_body for marker in (
        "cambodia", "cambodian", "campuchia", "khmer", "phnom penh",
        "hun manet", "hun sen", "កម្ពុជា", "កម្ពុជ", "柬埔寨",
    ))
    has_border_context = any(marker in title for marker in (
        "cambodia-thailand", "thai-cambodian border", "border dispute",
        "border clash", "ceasefire", "ព្រំដែន", "ជម្លោះព្រំដែន",
    ))
    # Tin biên giới Thái – Campuchia (lính Thái tử vong do mìn gần Sisaket...) không phải "vụ án nước ngoài"
    # dù phần mô tả nhắc Nhật/Mỹ: xét cả tiêu đề lẫn mô tả.
    thai_border_context = bool(
        re.search(r"(?<![a-z])thai(?:land|s)?(?![a-z])|ไทย|ថៃ", text)
        and re.search(
            r"(?<![a-z])(?:border|landmines?|land mines?|sisaket|si sa ket|surin|buriram|ubon ratchathani|"
            r"sa kaeo|oddar meanchey|preah vihear|banteay meanchey|pailin|ta muen thom|ta moan thom|ta krabey)(?![a-z])"
            r"|ชายแดน|ทุ่นระเบิด|ព្រំដែន",
            text,
        )
    )
    if (
        any(country in text for country in FOREIGN_INCIDENT_COUNTRIES)
        and any(marker in text for marker in FOREIGN_INCIDENT_CRIME_MARKERS)
        and not has_cambodia and not has_border_context
        and not thai_border_context and not PROTECTED_SIGNAL_RE.search(text)
    ):
        return True
    if (
        any(marker in title for marker in BOOK_HISTORY_PROMOTION_MARKERS)
        and any(marker in title for marker in ("khmer rouge", "tribunal", "historical", "history"))
        and not any(marker in text for marker in BOOK_HISTORY_SUBSTANTIVE_EXCEPTIONS)
    ):
        return True
    if (
        any(marker in text for marker in LOCAL_RELIEF_MARKERS)
        and any(marker in text for marker in LOCAL_RELIEF_ACTORS)
        and not any(marker in text for marker in LOCAL_RELIEF_NATIONAL_EXCEPTIONS)
    ):
        return True
    if (
        any(marker in text for marker in PETTY_CONSUMER_FRAUD_MARKERS)
        and not any(marker in text for marker in PETTY_CONSUMER_FRAUD_SYSTEMIC_EXCEPTIONS)
    ):
        return True
    if (
        any(marker in text for marker in ROUTINE_SYSTEM_PROGRESS_MEETING_MARKERS)
        and any(marker in text for marker in ROUTINE_SYSTEM_MARKERS)
        and not any(marker in text for marker in ROUTINE_SYSTEM_SUBSTANCE_EXCEPTIONS)
    ):
        return True
    if (
        ("អាពាហ៍ពិពាហ៍" in text or "wedding" in text)
        and any(marker in text for marker in ("មូលដ្ឋានកងទ័ព", "បន្ទាយទាហាន", "military base", "barracks"))
        and not has_border_context
        and not any(marker in text for marker in ("ព្រំដែន", "បទឈប់បាញ់", "សព្វាវុធ", "weapons"))
    ):
        return True
    if (
        "សារលិខិត" in text
        and "អបអរសាទរ" in text
        and not _has_courtesy_substantive(text)
    ):
        return True
    if (
        any(marker in text for marker in ("ការបំផ្លាញដើមឈើ", "កាប់បំផ្លាញព្រៃឈើ", "ការពារព្រៃឈើ"))
        and any(marker in text for marker in ("ក្រសួងបរិស្ថាន", "តំបន់ការពារធម្មជាតិ", "សេចក្តីណែនាំ"))
        and not any(marker in text for marker in ("ព្រំដែន", "អន្តរជាតិ", "adb", "world bank", "imf", "export", "tariff", "sanction"))
    ):
        return True
    if (
        not has_cambodia
        and not has_border_context
        and (
            ("social media rules" in text and ("troops" in text or "defence" in text or "military" in text))
            or ("mercenaries" in text and "russia" in text)
            or ("war recruits" in text and ("moscow" in text or "russia" in text))
            or (("tourist fee" in text or "entry fee" in text) and "thailand" in text)
            or ("asian stocks" in text and ("tech rally" in text or "equities" in text or "stocks" in text))
            or (("เวียดนาม" in text or "vietnam" in text) and ("ทรัมป์" in text or "trump" in text) and ("boeing" in text or "โบอิง" in text or "tariff" in text or "ภาษี" in text))
        )
    ):
        return True
    return (
        any(marker in text for marker in SMALL_MIGRANT_SMUGGLING_MARKERS)
        and any(marker in text for marker in SMALL_MIGRANT_SMUGGLING_CASE_MARKERS)
        and any(marker in text for marker in SMALL_MIGRANT_SMUGGLING_ACTION_MARKERS)
        and ("thailand" in text or "ថៃ" in text)
        and not any(marker in text for marker in SMALL_MIGRANT_SMUGGLING_SYSTEMIC_EXCEPTIONS)
    )


# 18/12 (Boss duyệt đề xuất 1): thông báo hành chính, mời bày tỏ quan tâm/tuyển tư vấn, dự hội thảo,
# họp bế mạc phái đoàn, bổ nhiệm cấp vụ. Giữ tin có khoản vay/số tiền (ADB/WB).
ADMIN_NOTICE_TITLE_MARKERS = (
    "request for expressions of interest", "request for expression of interest",
    "expressions of interest", "expression of interest", "individual consultant",
    "terms of reference", "invitation for bids", "invitation to bid", "procurement notice",
    "ជ្រើសរើសទីប្រឹក្សា", "tuyển tư vấn", "bày tỏ quan tâm", "招聘顾问",
    "ចូលរួមសិក្ខាសាលា", "attends workshop", "attend workshop", "attended a workshop",
    "participates in workshop", "participated in the workshop", "tham dự hội thảo", "tham gia hội thảo",
    "参加研讨会", "出席研讨会",
    "បិទបញ្ចប់បេសកកម្ម", "wrap-up meeting", "mission wrap-up", "bế mạc phái đoàn",
)
ADMIN_NOTICE_MONEY_MARKERS = (
    "loan", "grant", "financing", "usd", "us$", "$", "million", "billion",
    "ឥណទាន", "កម្ចី", "លានដុល្លារ", "khoản vay", "vay vốn", "triệu usd", "tỷ usd", "贷款", "美元",
)
APPOINTMENT_VERBS = ("appoints", "appointed", "names new", "named as", "តែងតាំង", "bổ nhiệm", "任命")
APPOINTMENT_DEPT_RANKS = (
    "director-general", "director general", "director", "head of department", "country manager",
    "អគ្គនាយក", "ប្រធាននាយកដ្ឋាន", "giám đốc", "vụ trưởng", "cục trưởng", "司长", "局长", "总干事",
)
APPOINTMENT_SENIOR_EXCEPTIONS = (
    "minister", "ambassador", "commander", "commissioner", "chief of", "army", "military", "general staff",
    "secretary of state", "governor", "election", "រដ្ឋមន្ត្រី", "ឯកអគ្គរដ្ឋទូត", "មេបញ្ជាការ", "កងទ័ព",
    "អភិបាល", "bộ trưởng", "đại sứ", "tư lệnh", "thủ tướng", "thống đốc", "部长", "大使", "司令", "总理",
)
WEATHER_TITLE_MARKERS = (
    "weather", "temperature", "cold spell", "cold snap", "fog",
    "thời tiết", "nhiệt độ", "sương mù", "không khí lạnh",
    "អាកាសធាតុ", "ធាតុអាកាស", "សីតុណ្ហភាព", "អ័ព្ទ", "天气", "气温", "降温", "大雾",
)
WEATHER_SEVERE_EXCEPTIONS = (
    "flood", "storm", "typhoon", "cyclone", "drought", "landslide", "disaster", "el nino", "la nina",
    "killed", "dead", "border", "lũ", "bão", "hạn hán", "thiên tai", "biên giới",
    "ទឹកជំនន់", "ព្យុះ", "រាំងស្ងួត", "គ្រោះមហន្តរាយ", "ព្រំដែន", "洪水", "台风", "干旱", "灾害", "暴雨", "边境",
)


def _norm_text(value) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or "")).casefold())


def is_routine_admin_notice(it: dict) -> bool:
    """Thông báo hành chính (EOI, tuyển tư vấn, dự hội thảo, bế mạc phái đoàn) hoặc bổ nhiệm cấp vụ."""
    title = _norm_text(it.get("title"))
    text = title + " " + _norm_text(str(it.get("desc") or "")[:300])
    if any(m in title for m in ADMIN_NOTICE_TITLE_MARKERS):
        return not any(m in text for m in ADMIN_NOTICE_MONEY_MARKERS) and not any(
            _norm_text(w) in text for w in STRONG_CORE_WORDS)
    return (
        any(v in title for v in APPOINTMENT_VERBS)
        and any(r in text for r in APPOINTMENT_DEPT_RANKS)
        and not any(x in title for x in APPOINTMENT_SENIOR_EXCEPTIONS)
    )


# 19/12: rác lọt AI sáng 19/12 (tặng quà lính biên giới, tiếp đoàn công ty, họp dự thảo, mời thầu, Lễ hội Biển)
KH_GIFT_VISIT_MARKERS = (
    "នាំយកអំណោយ", "ប្រគល់អំណោយ", "ចែកអំណោយ",
    "brings gifts", "donates gifts", "distributes gifts", "trao quà", "tặng quà", "赠送慰问品",
)
KH_COMPANY_DELEGATION_MARKERS = ("គណៈប្រតិភូក្រុមហ៊ុន", "ប្រតិភូក្រុមហ៊ុន", "company delegation", "đoàn doanh nghiệp", "企业代表团")
KH_DRAFT_MEETING_MARKERS = (
    "ពិភាក្សាលើសេចក្តីព្រាង", "ពិភាក្សាលើសេចក្ដីព្រាង", "consultation meeting on the draft", "consultation on draft",
    "họp góp ý dự thảo", "thảo luận dự thảo",
)
KH_TENDER_MARKERS = (
    "ដាក់ឲ្យដេញថ្លៃ", "ដាក់ឱ្យដេញថ្លៃ", "invitation for bids", "invitation to bid", "request for quotation",
    "request for bids", "mời thầu", "招标公告",
)
KH_FESTIVAL_MARKERS = ("បុណ្យសមុទ្រ", "sea festival", "lễ hội biển", "海洋节", "angkor trail")
KH_JOB_PROMO_MARKERS = ("ផ្សព្វផ្សាយឱកាសការងារ",)
KH_CLASH_MARKERS = (
    "ប៉ះទង្គិច", "បាញ់ប្រហារ", "វាយប្រហារ", "clash", "attack", "shelling", "đụng độ", "tấn công", "冲突", "交火",
    "ឃុំខ្លួន", "ចាប់ខ្លួន", "detained", "prisoner", "tù binh", "bị bắt giữ", "被扣押", "战俘",
)
TABLOID_BLOCKED_DOMAINS = ("news-postseven.com",)
THIRD_COUNTRY_ONLY_MARKERS = (
    "ukraine", "ukrainian", "crimea", "kremlin", "gaza", "israel", "iran", "cuba", "venezuela", "myanmar",
    "អ៊ុយក្រែន", "គ្រីមេ", "រុស្ស៊ី", "ហ្គាហ្សា", "អ៊ីស្រាអែល", "អ៊ីរ៉ង់", "គុយបា", "មីយ៉ាន់ម៉ា",
    "เมียนมา", "ยูเครน", "乌克兰", "克里米亚", "缅甸", "加沙", "伊朗",
    "ukraina", "crưm", "dải gaza",
)
_MALAYSIA_NAMES = ("malaysia", "ម៉ាឡេស៊ី", "马来西亚", "安华", "anwar")
_MALAYSIA_DOMESTIC_TOPICS = ("សន្តិសុខសាយប័រ", "dissolve parliament", "dissolution", "解散国会", "giải tán quốc hội")
THIRD_COUNTRY_KEEP_EXCEPTIONS = (
    "cambodia", "cambodian", "khmer", "kampuchea", "campuchia", "កម្ពុជា", "ខ្មែរ", "กัมพูชา", "เขมร", "柬埔寨", "柬",
    "asean", "អាស៊ាន", "อาเซียน", "东盟", "mekong", "មេគង្គ", "แม่โขง", "湄公",
    # Thái Lan để AI chấm (Boss giữ chính trị Thái, lính đánh thuê Thái…); lãnh đạo Campuchia gặp nước thứ ba
    "thai", "thái lan", "ថៃ", "ไทย", "泰国", "hun manet", "hun sen", "ហ៊ុន ម៉ាណែត", "ហ៊ុន សែន", "洪玛奈", "洪森",
)


# 19/12 Boss: đặc biệt quan tâm phát biểu/phát trực tiếp của Hun Manet, Hun Sen.
TOP_LEADER_MARKERS = (
    "ហ៊ុន ម៉ាណែត", "ហ៊ុន សែន", "សម្ដេចធិបតី", "សម្តេចធិបតី", "សម្ដេចមហាបវរធិបតី", "សម្តេចមហាបវរធិបតី",
    "សម្តេចបវរធិបតី", "សម្ដេចបវរធិបតី", "សម្ដេចតេជោ", "សម្តេចតេជោ",
    "hun manet", "hun sen", "洪玛奈", "洪马内", "洪森",
)
TOP_LEADER_SOURCE_MARKERS = ("hun manet", "hun sen", "hunmanet", "hunsen")
LIVE_MARKERS = (
    "ផ្សាយបន្តផ្ទាល់", "ផ្សាយផ្ទាល់", "[live]", "live:", "live ៖", "🔴 live", "livestream", "live stream",
    "trực tiếp:", "phát trực tiếp", "直播",
)
LIVE_PLACEHOLDER_RE = re.compile(r"^\s*live stream (?:finished|started|scheduled)\b", re.IGNORECASE)
_YT_LIVE_URL_RE = re.compile(r"(?:www\.|m\.)?youtube\.com/live/[A-Za-z0-9_-]{11}", re.IGNORECASE)
GOV_STATEMENT_MARKERS = ("សេចក្តីថ្លែងការណ៍", "សេចក្ដីថ្លែងការណ៍", "statement", "tuyên bố", "声明")
BORDER_MARKERS = ("ព្រំដែន", "border", "biên giới", "边境", "ชายแดน")
LEADER_SPEECH_MARKERS = (
    "ថ្លែង", "ប្រសាសន៍", "អំពាវនាវ", "បញ្ជាក់", "ស្នើ", "says", "said", "urges", "calls on", "speech",
    "phát biểu", "kêu gọi", "khẳng định", "表示", "称", "呼吁",
)

# 19/12 (soát mã): dấu ":"/"៖" chỉ là lời của lãnh đạo khi đứng ngay sau tên/danh xưng ("សម្ដេចធិបតី ៖ ...",
# "Hun Manet: ..."). Dấu hai chấm ở chỗ khác ("ព័ត៌មានជាតិ៖", "Sihanoukville: Hun Manet tours...") không phải phát biểu.
_LEADER_QUOTE_RE = re.compile(
    "(?:" + "|".join(re.escape(m.casefold()) for m in sorted(TOP_LEADER_MARKERS, key=len, reverse=True)) + r")\s*[:៖]")


_PDF_LINK_RE = re.compile(r"https?://[^\s\"'<>]+?\.pdf(?:[?#][^\s\"'<>]*)?(?=$|[\s\"'<>)\]])", re.IGNORECASE)
_HTML_HREF_RE = re.compile(r"<a\b[^>]*?\bhref\s*=\s*([\"'])(.*?)\1", re.IGNORECASE | re.DOTALL)
_BOILERPLATE_PDF_RE = re.compile(
    r"(?:privacy|terms|cookie|accessibility|disclaimer|license|sitemap|code-of-conduct|user-guide|manual)",
    re.IGNORECASE,
)


def _same_registrable_host(url_a: str, url_b: str) -> bool:
    host_a = (urlparse(url_a).hostname or "").lower().removeprefix("www.")
    host_b = (urlparse(url_b).hostname or "").lower().removeprefix("www.")
    if not host_a or not host_b:
        return False
    if host_a == host_b or host_a.endswith("." + host_b) or host_b.endswith("." + host_a):
        return True
    parts_a = host_a.split(".")
    parts_b = host_b.split(".")
    # So khớp 2 nhãn cuối (vd data.adb.org <-> www.adb.org) và 3 nhãn cuối cho tên miền kép (.gov.kh, .org.kh).
    suffix_len = 3 if len(parts_b) >= 3 and len(parts_b[-1]) == 2 and parts_b[-2] in ("gov", "org", "co", "com", "edu", "net", "ac") else 2
    return len(parts_a) >= suffix_len and len(parts_b) >= suffix_len and parts_a[-suffix_len:] == parts_b[-suffix_len:]


def html_has_pdf_link(html_text: str, page_url: str = "") -> bool:
    """True khi trang HTML có thẻ <a href='...pdf'> cùng tên miền tổ chức (loại tệp pháp lý/footer)."""
    if not html_text:
        return False
    for _, raw_href in _HTML_HREF_RE.findall(html_text):
        href = raw_href.strip()
        if not href:
            continue
        abs_url = urljoin(page_url, href) if page_url else href
        try:
            parsed = urlparse(abs_url)
        except ValueError:
            continue
        if parsed.scheme not in ("http", "https"):
            continue
        path = parsed.path or ""
        if not path.lower().endswith(".pdf"):
            continue
        if _BOILERPLATE_PDF_RE.search(path):
            continue
        if page_url and not _same_registrable_host(abs_url, page_url):
            continue
        return True
    return False


def has_pdf_attachment(it: dict) -> bool:
    """19/12 Boss: bài kèm file PDF (tệp PDF trên Telegram, link thẳng tới PDF, link PDF trong mô tả)."""
    if it.get("pdf"):
        return True
    for key in ("real_link", "link"):
        try:
            path = urlparse(str(it.get(key) or "")).path
        except ValueError:
            path = ""
        if path.lower().endswith(".pdf"):
            return True
    return bool(_PDF_LINK_RE.search(str(it.get("desc") or "")))


def is_top_leader_item(it: dict) -> bool:
    text = _norm_text(it.get("title")) + " " + _norm_text(str(it.get("desc") or "")[:300])
    source = _norm_text(it.get("source"))
    return any(m.casefold() in text for m in TOP_LEADER_MARKERS) or any(m in source for m in TOP_LEADER_SOURCE_MARKERS)


# 20/12 (đo bỏ sót): địa danh biên giới Campuchia–Thái; tin nhắc tên lãnh đạo hoặc địa danh này không bị cổng
# từ khóa loại trước AI (vẫn qua luật rác, lọc tin cũ và AI chấm như mọi tin khác).
BORDER_PLACE_MARKERS = (
    "preah vihear", "ta moan", "ta muen", "ta krabey", "ta kwai", "nong chan", "an ses", "choam ksan",
    "chong chom", "chong bok", "hat lek", "aranyaprathet", "sa kaeo", "koh kut", "ban khlong phaeng",
    "ប្រាសាទព្រះវិហារ", "ប្រាសាទតាមាន់", "ប្រាសាទតាក្របី", "អានសេះ", "ជាំក្សាន្ត", "ព្រំដែនកម្ពុជា-ថៃ",
    # 31/12 (W17): từ gốc Khmer "ភៀសសឹក" (người tản cư / di tản, vd "ពលរដ្ឋភៀសសឹក") để bắt sớm bản gốc trước cổng từ khóa.
    "ភៀសសឹក",
    "พระวิหาร", "ตาเมือน", "ตาควาย", "หนองจาน", "ช่องจอม", "ช่องบก", "บ้านหาดเล็ก", "อรัญประเทศ",
    "สระแก้ว", "เกาะกูด", "ชายแดนไทย-กัมพูชา", "ชายแดนกัมพูชา",
    # 20/12 (đo bỏ sót lượt 2): đơn vị quân đội Thái phụ trách biên giới Campuchia; tin Thái hay không nhắc chữ
    # "Campuchia" (Spacebar 19/12 "ทบ. ตั้ง ฉก.ใหม่ ... ปรับกำลัง ทภ.2", Matichon 10/12 "ทภ.2 เผยชายแดน...").
    "กองทัพภาคที่ 2", "ทภ.2", "กองกำลังบูรพา", "กองกำลังสุรนารี", "กองกำลังจันทบุรีและตราด",
)
# Tỉnh Thái giáp Campuchia: tên tỉnh quá rộng (tin địa phương) nên chỉ tính khi đi kèm chữ "biên giới".
THAI_BORDER_PROVINCES = ("บุรีรัมย์", "สุรินทร์", "ศรีสะเกษ", "อุบลราชธานี", "จันทบุรี", "ตราด")
THAI_BORDER_WORDS = ("ชายแดน", "แนวชายแดน")


# So khớp sau cùng một chuẩn hóa NFKC với văn bản (NFKC tách "ำ" tiếng Thái thành hai ký tự).
_BORDER_PLACE_NORM = tuple(_norm_text(m) for m in BORDER_PLACE_MARKERS)
_THAI_BORDER_PROVINCES_NORM = tuple(_norm_text(m) for m in THAI_BORDER_PROVINCES)
_THAI_BORDER_WORDS_NORM = tuple(_norm_text(m) for m in THAI_BORDER_WORDS)


def is_border_place_item(it: dict) -> bool:
    text = (_norm_text(it.get("title")) + " " + _norm_text(str(it.get("desc") or "")[:300])).replace("\u200b", "").replace("\u200c", "")
    if any(m in text for m in _BORDER_PLACE_NORM):
        return True
    return any(w in text for w in _THAI_BORDER_WORDS_NORM) and any(p in text for p in _THAI_BORDER_PROVINCES_NORM)


_REBROADCAST_TITLE_RE = re.compile(
    r"^\s*(?:[\[【(]?\s*)?(?:ផ្សាយឡើងវិញ|ចាក់ផ្សាយឡើងវិញ|rebroadcast|re-broadcast)\b"
    r"|(?:ផ្សាយឡើងវិញ|ចាក់ផ្សាយឡើងវិញ)\s*[:៖\-–—]",
    re.IGNORECASE,
)


def is_rebroadcast_bulletin(it: dict) -> bool:
    """Bản tin truyền hình phát lại ('ផ្សាយឡើងវិញ ៖ ព័ត៌មានជាតិ ម៉ោង ៧យប់…'): bản tin gộp cũ phát lại, không gửi."""
    title = _norm_text(it.get("title"))
    return bool(title and _REBROADCAST_TITLE_RE.search(title))


def is_keyword_gate_priority(it: dict) -> bool:
    """20/12: tin nhắc Hun Manet/Hun Sen hoặc địa danh biên giới Campuchia–Thái được đưa tới AI chấm thay vì bị
    cổng từ khóa loại (đo bỏ sót 8–18/12: lời Hun Manet bằng tiếng Khmer và tin Ban Nong Chan bị loại ở đây)."""
    if is_image_only_item(it) or is_calendar_only_title(it) or is_rebroadcast_bulletin(it):
        return False
    return is_top_leader_item(it) or is_border_place_item(it)


def is_leader_live_item(it: dict) -> bool:
    """Phát trực tiếp của Hun Manet/Hun Sen (kênh của hai ông hoặc nhắc tên) hoặc tuyên bố chính phủ về biên giới."""
    title = _norm_text(it.get("title"))
    if not title or LIVE_PLACEHOLDER_RE.match(title) or is_rebroadcast_bulletin(it):
        return False
    url = str(it.get("real_link") or it.get("link") or "")
    if not any(m in title for m in LIVE_MARKERS) and not _YT_LIVE_URL_RE.search(url):
        return False
    if is_top_leader_item(it):
        return True
    return any(m.casefold() in title for m in GOV_STATEMENT_MARKERS) and any(m.casefold() in title for m in BORDER_MARKERS)


def is_top_leader_speech(it: dict) -> bool:
    """Phát biểu/lời của Hun Manet, Hun Sen (kể cả phát trực tiếp): không để luật lễ hội/tặng quà/giới hạn chặn."""
    if is_leader_live_item(it):
        return True
    if not is_top_leader_item(it):
        return False
    title = _norm_text(it.get("title"))
    return any(m.casefold() in title for m in LEADER_SPEECH_MARKERS) or bool(_LEADER_QUOTE_RE.search(title))


def is_routine_kh_courtesy_event(it: dict) -> bool:
    """Tặng quà/thăm hỏi, tiếp đoàn công ty, họp dự thảo, mời thầu, lễ hội, quảng bá việc làm: tin thường lệ."""
    if is_top_leader_speech(it):
        return False       # 19/12: phát biểu của Hun Manet/Hun Sen (kể cả ở Lễ hội Biển) không bị luật này chặn
    title = _norm_text(it.get("title"))
    text = title + " " + _norm_text(str(it.get("desc") or "")[:300])
    if any(m.casefold() in title for m in KH_CLASH_MARKERS):
        return False
    if any(m.casefold() in title for m in KH_GIFT_VISIT_MARKERS):
        return True        # chữ "biên giới" không cứu tin tặng quà (Sok Sokhen tặng quà lính biên giới Koh Kong)
    if any(m.casefold() in title for m in KH_FESTIVAL_MARKERS + KH_JOB_PROMO_MARKERS + KH_DRAFT_MEETING_MARKERS):
        return not any(_norm_text(w) in text for w in STRONG_CORE_WORDS)
    if any(m.casefold() in title for m in KH_TENDER_MARKERS):
        return True        # mời thầu/mua sắm phụ tùng (EDC Mitsubishi 48 món)
    if any(m.casefold() in title for m in KH_COMPANY_DELEGATION_MARKERS):
        return not any(m in text for m in ADMIN_NOTICE_MONEY_MARKERS) and "ពាន់លាន" not in text
    return False


def is_blocked_tabloid_domain(it: dict) -> bool:
    link = str(it.get("real_link") or it.get("link") or "")
    try:
        host = (urlparse(link).hostname or "").lower()
    except ValueError:
        host = ""
    host = host or str(it.get("domain") or "").lower()
    return any(host == d or host.endswith("." + d) for d in TABLOID_BLOCKED_DOMAINS)


def is_third_country_only_news(it: dict) -> bool:
    """Tin chỉ về nước thứ ba (Ukraine, Myanmar, Trung Đông…) mà tiêu đề và mô tả không nhắc Campuchia/Thái/Mekong.
    Trang chính phủ nước ngoài vẫn để AI chấm như cũ."""
    domain = str(it.get("domain") or "").lower()
    if it.get("official") or re.search(r"\.(?:gov|go\.th|gov\.[a-z]{2}|gouv\.[a-z]{2}|mil)$", domain):
        return False
    text = _norm_text(it.get("title")) + " " + _norm_text(str(it.get("desc") or "")[:400])
    title = _norm_text(it.get("title"))
    # 21/12: Malaysia chỉ chặn việc nội bộ rõ ràng (W23, W57); hợp tác quốc phòng, thăm công ty Malaysia vẫn giữ
    malaysia_domestic = (any(m in title for m in _MALAYSIA_NAMES) and any(m in title for m in _MALAYSIA_DOMESTIC_TOPICS))
    if not malaysia_domestic and not any(_marker_matches(text, m) for m in THIRD_COUNTRY_ONLY_MARKERS):
        return False
    return not any(m.casefold() in text for m in THIRD_COUNTRY_KEEP_EXCEPTIONS)


# 21/12 soát rác: 6/15 tin rác trong 24h là tin nội bộ Thái không dính Campuchia (Chavalit qua đời, Nida Poll,
# đảng PP/Pheu Thai, camera AI chống khói bụi, bắt người Ấn ở Pattaya, vùng kiểm soát ô nhiễm Chiang Mai).
# Boss đã chọn BỎ tin nội bộ Thái (24/11, 26/11); tin Thái có Campuchia/biên giới/quân sự vẫn để AI chấm.
THAI_OUTLET_DOMAINS = (
    "bangkokpost.com", "nationthailand.com", "mgronline.com", "bangkokbiznews.com", "amarintv.com",
    "thaipbsworld.com", "khaosodenglish.com", "pptvhd36.com", "ch3plus.com", "prachachat.net", "sanook.com",
    "thestandard.co", "77kaoded.news", "thansettakij.com", "workpointtoday.com", "komchadluek.net",
    "naewna.com", "posttoday.com", "thaiger.com", "khaosod.co.th", "thairath.co.th", "matichon.co.th",
)
THAI_OUTLET_SOURCE_MARKERS = (
    "bangkok post", "nation thailand", "nbt world", "thai pbs", "khaosod", "matichon", "thairath",
    "manager online", "krungthep turakij", "amarin", "pptv", "prachachat", "the standard",
)
THAI_DOMESTIC_KEEP_MARKERS = (
    # Campuchia và lãnh đạo
    "cambodia", "cambodian", "khmer", "kampuchea", "phnom penh", "hun manet", "hun sen",
    "กัมพูชา", "เขมร", "ฮุน มาเนต", "ฮุนมาเนต", "ฮุน เซน", "ฮุนเซน", "พนมเปญ", "campuchia", "កម្ពុជា", "ខ្មែរ",
    # biên giới, ngừng bắn, đền tranh chấp, mìn
    "border", "ceasefire", "landmine", "preah vihear", "ta muen", "ta moan", "chong chom", "chong sangam",
    "ชายแดน", "ด่าน", "หยุดยิง", "ทุ่นระเบิด", "ปราสาท", "พระวิหาร", "ช่องจอม", "ช่องสะงำ", "ช่องบก",
    "สามเหลี่ยมมรกต", "ปะทะ", "jbc", "gbc", "rbc",
    # 21/12 chiều: mốc/đường biên, biển (Anutin kiểm tra mốc 73 bị chặn nhầm vì thiếu các từ này)
    "boundary", "maritime", "หลักเขต", "เขตแดน", "เขตทางทะเล", "mou 44", "mou44", "เกาะกูด",
    # quân sự Thái (chủ đề Boss theo dõi)
    "army", "military", "defence", "defense", "navy", "air force", "troops", "soldier", "soldiers", "weapon",
    "weapons", "drone", "drones", "borders", "mercenary", "mercenaries", "ระเบิด",
    "กองทัพ", "ทหาร", "กลาโหม", "ทัพเรือ", "ทัพอากาศ", "ทัพภาค", "อาวุธ", "โดรน", "กองกำลัง",
    # Mekong, ASEAN
    "mekong", "แม่โขง", "แม่น้ำโขง", "asean", "อาเซียน",
)
_THAI_SCRIPT_RE = re.compile(r"[\u0E00-\u0E7F]")
_KHMER_SCRIPT_RE = re.compile(r"[\u1780-\u17FF]")


def is_thai_outlet(it: dict) -> bool:
    if _KHMER_SCRIPT_RE.search(str(it.get("title") or "")):
        return False
    domain = str(it.get("domain") or domain_of(str(it.get("real_link") or it.get("link") or ""))).lower()
    if domain.endswith(".th") or domain_in(domain, THAI_OUTLET_DOMAINS):
        return True
    source = _norm_text(it.get("source"))
    if any(m in source for m in THAI_OUTLET_SOURCE_MARKERS):
        return True
    return bool(_THAI_SCRIPT_RE.search(str(it.get("title") or "")))


# 21/12 chiều, Boss: "tình hình nội bộ Thái cũng quan trọng, vì Thái với Campuchia đang tranh chấp; để AI suy nghĩ
# thật kỹ xem tin nào ảnh hưởng Campuchia thì cho qua". Tin Thái có neo Campuchia/biên giới/quân sự đi qua AI như cũ.
# 21/12 tối, Boss: "quá nhiều tin rác về Thái Lan" -> PR 472 mở cho MỌI tin chính trị Thái (Anutin phát biểu, thượng
# viện tranh cãi, Thaksin, đảng PP/Pheu Thai…), trong khi bài không nhắc Campuchia thì AI chỉ có thể suy diễn tác động.
# Siết: tin Thái không neo chỉ tới AI khi là BIẾN ĐỘNG CHÍNH PHỦ LỚN ĐÃ XẢY RA hoặc biện pháp thương mại cấp quốc gia.
THAI_GOV_UPHEAVAL_MARKERS = (
    # biến động chính phủ lớn (đã xảy ra hoặc chính thức)
    "no-confidence", "dissolution", "dissolves", "dissolved", "resigns", "resigned", "resignation", "reshuffle",
    "sworn in", "new prime minister", "new pm", "quits coalition", "leaves coalition", "withdraws from coalition",
    "coalition collapse", "ousted", "removed from office", "coup", "martial law", "state of emergency",
    "general election", "election date",
    "ไม่ไว้วางใจ", "ยุบสภา", "ลาออก", "ปรับ ครม", "ปรับครม", "ถอนตัวรัฐบาล", "ถอนตัวจากรัฐบาล", "ถอนตัวร่วมรัฐบาล",
    "พ้นตำแหน่ง", "พ้นจากตำแหน่ง", "รัฐประหาร", "กฎอัยการศึก", "ภาวะฉุกเฉิน", "นายกฯ คนใหม่", "นายกรัฐมนตรีคนใหม่",
    "เลือกตั้งทั่วไป", "ตั้งรัฐบาล", "โปรดเกล้า",
)
THAI_MAJOR_CHANGE_MARKERS = THAI_GOV_UPHEAVAL_MARKERS + (
    # biện pháp thương mại cấp quốc gia
    "tariff", "sanction", "sanctions", "export ban", "import ban", "ภาษีศุลกากร", "คว่ำบาตร", "ห้ามส่งออก", "ห้ามนำเข้า",
)


_GENERIC_BORDER_MARKERS = (
    "border", "borders", "ceasefire", "landmine",
    "ชายแดน", "ด่าน", "หยุดยิง", "ทุ่นระเบิด", "ปะทะ", "ระเบิด",
)
_OTHER_THAI_NEIGHBOR_MARKERS = (
    "myanmar", "burma", "laos", "malaysia",
    "เมียนมา", "พม่า", "ลาว", "มาเลเซีย", "缅甸", "老挝", "马来西亚",
)


def is_thai_domestic_only_news(it: dict) -> bool:
    """Báo Thái đưa tin nội bộ Thái KHÔNG đáng gửi AI: tiêu đề và mô tả không nhắc Campuchia, biên giới, quân sự,
    Mekong, ASEAN, và cũng không phải biến động chính phủ lớn/biện pháp thương mại quốc gia (tin đó để AI cân nhắc)."""
    if not is_thai_outlet(it):
        return False
    domain = str(it.get("domain") or domain_of(str(it.get("real_link") or it.get("link") or ""))).lower()
    text = _norm_text(it.get("title")) + " " + _norm_text(str(it.get("desc") or "")[:600])
    is_foreign_gov = bool(it.get("official") or domain.endswith(".go.th"))
    has_other_neighbor = any(_marker_matches(text, n) for n in _OTHER_THAI_NEIGHBOR_MARKERS)
    keep_markers = (
        tuple(m for m in THAI_DOMESTIC_KEEP_MARKERS if m not in _GENERIC_BORDER_MARKERS)
        if (has_other_neighbor and not is_foreign_gov)
        else THAI_DOMESTIC_KEEP_MARKERS
    )
    return not any(_marker_matches(text, m) for m in keep_markers + THAI_MAJOR_CHANGE_MARKERS)


_ASEAN_ONLY_MARKERS = ("asean", "อาเซียน")


def thai_item_needs_cambodia_link(it: dict) -> bool:
    """Tin báo Thái mà tiêu đề/mô tả không nhắc Campuchia, biên giới, quân sự, Mekong, ASEAN: AI chỉ được giữ khi
    nêu được cơ chế tác động cụ thể tới Campuchia (xem thai_cambodia_link_ok)."""
    if not is_thai_outlet(it):
        return False
    text = _norm_text(it.get("title")) + " " + _norm_text(str(it.get("desc") or "")[:600])
    has_other_neighbor = any(_marker_matches(text, n) for n in _OTHER_THAI_NEIGHBOR_MARKERS)
    excluded = _ASEAN_ONLY_MARKERS + (_GENERIC_BORDER_MARKERS if has_other_neighbor else ())
    # 21/12: chỉ chữ ASEAN chưa đủ làm neo; 22/12: chữ "biên giới"/"ชายแดน" đi kèm Myanmar/Lào/Malaysia không phải neo Campuchia
    return not any(_marker_matches(text, m) for m in THAI_DOMESTIC_KEEP_MARKERS if m not in excluded)


# Cơ chế tác động hợp lệ (Boss 21/12): phải TRỰC TIẾP tới Campuchia (biên giới, quân sự, quan hệ song phương, chính
# sách với Campuchia) hoặc nêu biến động chính phủ lớn đã xảy ra. Lý do có từ phỏng đoán ("có thể", "nếu", "ổn định"…)
# là AI tự suy diễn: tối 21/12 các tin Anutin phát biểu, thượng viện tranh cãi đều lọt kiểu "ổn định chính phủ → biên giới".
_THAI_LINK_CAMBODIA_WORDS = ("campuchia", "biên giới", "khmer", "hun manet", "hun sen", "phnom penh", "cửa khẩu", "đường biên")
_THAI_LINK_MECHANISM_WORDS = (
    "đàm phán", "ngừng bắn", "đóng cửa khẩu", "mở cửa khẩu", "quân đội", "quân sự", "chỉ huy", "tư lệnh", "song phương",
    "chính sách với campuchia", "chính sách biên giới", "lập trường về campuchia", "lập trường biên giới",
    "thương mại biên giới", "mou", "mốc", "jbc", "gbc", "bất tín nhiệm", "giải tán", "từ chức", "cải tổ", "đảo chính",
    "rút khỏi liên minh", "rút khỏi chính phủ", "thủ tướng mới", "thuế", "cấm xuất khẩu", "cấm nhập khẩu", "trừng phạt",
)
_THAI_LINK_VAGUE = (
    "gián tiếp", "tiềm ẩn", "tiềm năng", "có thể", "nếu", "ổn định", "tình hình khu vực", "ảnh hưởng chung",
    "bối cảnh", "nói chung",
)


def is_thai_gov_upheaval(it: dict) -> bool:
    """Tiêu đề/mô tả nêu biến động chính phủ Thái lớn (bất tín nhiệm, giải tán QH, TTg từ chức, cải tổ nội các…)."""
    text = _norm_text(it.get("title")) + " " + _norm_text(str(it.get("desc") or "")[:600])
    return any(_marker_matches(text, m) for m in THAI_GOV_UPHEAVAL_MARKERS)


def thai_cambodia_link_ok(link: object, gov_upheaval: bool = False) -> bool:
    """Lý do AI nêu cho tin nội bộ Thái phải cụ thể và trực tiếp: có đối tượng Campuchia/biên giới, một cơ chế trực
    tiếp, và không có từ phỏng đoán (lỗi flash-lite 20-21/12, lỗi "ổn định chính phủ" tối 21/12).
    gov_upheaval=True (bài nêu biến động chính phủ lớn): tác động tới Campuchia của việc này vốn là dự báo, nên
    không loại chỉ vì lý do có "có thể"/"nếu" (kiểm toán 21/12, lỗi 2); vẫn phải nêu Campuchia và một cơ chế."""
    text = _norm_text(link)
    if len(text.split()) < 6:
        return False
    if not any(w in text for w in _THAI_LINK_CAMBODIA_WORDS):
        return False
    if not gov_upheaval and any(re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", text) for v in _THAI_LINK_VAGUE):
        return False
    return any(re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", text) for w in _THAI_LINK_MECHANISM_WORDS)


# 21/12 (tìm gốc rác): 99% lượt chấm liên quan do gemini-flash-lite; nó xếp cấp B ("gián tiếp tác động Campuchia")
# cho tin nội bộ Thái/nước khác mà bài không hề nhắc Campuchia (khói bụi miền Bắc Thái, Nida Poll, đảng PP, DSI, Coins TH),
# tức là tự suy diễn tác động. Tin cấp B nguồn nước ngoài phải có neo nhìn thấy được trong tiêu đề/mô tả.
LEVEL_B_EXTRA_ANCHORS = (
    "柬埔寨", "柬", "湄公", "东盟", "ព្រំដែន", "ថៃ", "កម្ពុជា",
    # ngoại lệ chính trị Thái trong prompt (sự kiện chính thức cấp quốc gia), để AI tự quyết
    "no-confidence", "confidence vote", "censure", "ไม่ไว้วางใจ", "ยุบสภา", "dissolution", "dissolve", "general election",
    "เลือกตั้งทั่วไป", "ปรับ ครม", "ปรับครม", "reshuffle", "ลาออก", "resign", "โปรดเกล้า",
    "sanction", "tariff", "ภาษีศุลกากร", "scam", "สแกมเมอร์", "แก๊งคอลเซ็นเตอร์ข้ามชาติ",
)


def level_b_lacks_anchor(it: dict) -> bool:
    """True khi tin nguồn nước ngoài được AI xếp cấp B nhưng tiêu đề/mô tả không có neo Campuchia, biên giới,
    quân sự, Mekong, ASEAN hay sự kiện chính trị cấp quốc gia. Tin nguồn Campuchia không xét."""
    title = str(it.get("title") or "")
    if _KHMER_SCRIPT_RE.search(title) or _source_country_context(it) == "Campuchia":
        return False
    if is_thai_outlet(it):
        return False       # 21/12 chiều: tin báo Thái xét bằng lý do tác động AI nêu (thai_cambodia_link_ok)
    text = _norm_text(title) + " " + _norm_text(str(it.get("desc") or "")[:600])
    return not any(_marker_matches(text, m) for m in THAI_DOMESTIC_KEEP_MARKERS + LEVEL_B_EXTRA_ANCHORS)


_FX_TABLE_TITLE_RE = re.compile(
    r"^\s*(?:foreign\s+)?exchange\s+rates?(?:\s+in\s+cambodia)?(?:\s+(?:today|on\s+.{0,25}))?\s*$"
    r"|^\s*អត្រាប្តូរប្រាក់(?:បរទេស)?(?:ប្រចាំថ្ងៃ)?[^a-z]{0,40}$"
)


def is_daily_fx_table(it: dict) -> bool:
    """Bảng tỷ giá hằng ngày (AKP "Foreign Exchange Rates in Cambodia"): không phải tin; tin chính sách tỷ giá vẫn giữ."""
    return bool(_FX_TABLE_TITLE_RE.match(unicodedata.normalize("NFKC", str(it.get("title") or "")).casefold()))


def word_in(text: str, marker: str) -> bool:
    """Từ ASCII khớp nguyên từ, nhận cả số nhiều -s/-es với từ từ 4 chữ ("tariff" khớp "tariffs", "rocket" không
    khớp "skyrocket"); chữ khác khớp chuỗi con."""
    marker = marker.strip()
    if not marker.isascii():
        return marker in text
    plural = r"(?:s|es)?" if len(marker) >= 4 else ""
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(marker) + plural + r"(?![a-z0-9])", text))


def has_junk_title(title: str) -> bool:
    """Từ rác theo ranh giới từ (21/12 kiểm toán T9: "concerted" không phải "concert")."""
    for w in JUNK_TITLE_WORDS:
        w = w.strip()
        if not w.isascii():
            hit = w in title
        elif w == "weather":          # "weathers the storm" là động từ
            hit = re.search(r"(?<![a-z])weather(?![a-z])", title) is not None
        elif w == "marathon":         # "marathon talks": đàm phán kéo dài, không phải chạy bộ
            hit = re.search(r"(?<![a-z])marathons?(?![a-z])(?!\s+(?:talks?|negotiations?|sessions?|meetings?))", title) is not None
        elif w == "vaccin":           # gốc từ: vaccine, vaccination
            hit = re.search(r"(?<![a-z])vaccin", title) is not None
        else:
            hit = re.search(r"(?<![a-z])" + re.escape(w) + r"(?:s|es|er|ers)?(?![a-z])", title) is not None
        if hit:
            return True
    return False


def _marker_matches(text: str, marker: str) -> bool:
    marker = _norm_text(marker)  # cùng chuẩn hóa với văn bản: NFKC tách "ำ" thành hai ký tự
    if marker.isascii() and marker.isalpha():
        plural = r"(?:s|es)?" if len(marker) >= 4 else ""
        return bool(re.search(r"(?<![a-z])" + re.escape(marker) + plural + r"(?![a-z])", text))
    return marker in text


# 21/12 (Boss duyệt): việc thường ngày lọt AI flash-lite. Chỉ xét tiêu đề, mẫu hẹp.
ROUTINE_MINOR_TITLE_MARKERS = (
    "ឡធ្យូង",                                                        # phá lò đốt than
    "ប្រវត្តិរូបសង្ខេប", "curriculum vitae", "tiểu sử tóm tắt",       # tiểu sử, lý lịch
    "product registration campaign",                                  # đợt đăng ký sản phẩm
    "វេជ្ជសាស្ត្របុរាណ", "traditional medicine",                      # y học cổ truyền
    "សិក្ខាសាលាផ្សព្វផ្សាយ",                                          # hội thảo phổ biến
    "วิ่งรำลึก", "ร่วมวิ่ง", "charity run", "fun run",                # chạy bộ
)
_ROUTINE_MINOR_TITLE_RES = (
    re.compile(r"ប្រចាំបញ្ជាវេន|trực ban ca"),                        # phân công trực ban
    re.compile(r"\barrested in\b.{0,40}\bcasino raid\b"),              # đột kích sòng bạc địa phương
)


# Kiểm toán 21/12 (lỗi 4): ký kết/văn bản chính sách không phải việc thường ngày, kể cả khi tiêu đề có "traditional
# medicine" (MoU y học cổ truyền giữa hai chính phủ bị chặn nhầm).
_ROUTINE_MINOR_POLICY_EXCEPTIONS = (
    "mou", "memorandum", "agreement", "sign", "signs", "signed", "signing", "law", "policy", "strategy",
    "អនុស្សរណៈ", "កិច្ចព្រមព្រៀង", "ចុះហត្ថលេខា", "ច្បាប់ស្តីពី", "គោលនយោបាយ", "យុទ្ធសាស្ត្រ",
    "biên bản ghi nhớ", "thỏa thuận", "hiệp định", "ký kết", "chính sách", "chiến lược",
    "บันทึกความเข้าใจ", "ลงนาม", "ข้อตกลง", "谅解备忘录", "协议", "签署",
)


def is_routine_minor_item(it: dict) -> bool:
    if is_top_leader_speech(it):
        return False
    title = _norm_text(it.get("title"))
    if any(_marker_matches(title, m) for m in _ROUTINE_MINOR_POLICY_EXCEPTIONS):
        return False
    return (any(_norm_text(m) in title for m in ROUTINE_MINOR_TITLE_MARKERS)
            or any(r.search(title) for r in _ROUTINE_MINOR_TITLE_RES))


_GENERIC_TITLES = frozenset({
    "press release", "news release", "press statement", "statement", "announcement", "unofficial translation",
    "thông cáo báo chí", "thông báo", "សេចក្តីប្រកាសព័ត៌មាន", "សេចក្ដីប្រកាសព័ត៌មាន", "សេចក្តីជូនដំណឹង", "新闻稿",
})
_STATEMENT_PREAMBLE_RE = re.compile(r"(?:as follows\s*:|មេត្តាជ្រាបថា\s*៖|ជ្រាបថា\s*៖)\s*", re.IGNORECASE)


def is_generic_title(title: object) -> bool:
    return _norm_text(title).strip(" .:៖។-–—|[]()") in _GENERIC_TITLES


def descriptive_title(lines: list) -> str:
    """Tiêu đề bài Telegram: dòng đầu; dòng đầu chỉ là "Thông cáo báo chí"/"Press Release" thì ghép thêm nội dung
    (bỏ câu mào đầu "…as follows:") để khâu soát trùng nhìn thấy sự kiện (21/12: W75, W78)."""
    if not lines:
        return ""
    if not is_generic_title(lines[0]):
        return lines[0][:200]
    body = " ".join(line for line in lines[1:] if not is_generic_title(line))
    parts = _STATEMENT_PREAMBLE_RE.split(body, maxsplit=1)
    body = parts[-1].strip()
    return f"{lines[0]}: {body}"[:200] if body else lines[0][:200]


def is_routine_weather_notice(it: dict) -> bool:
    """Dự báo/thông báo thời tiết thường ngày; giữ thiên tai lớn, El Nino, tin có biên giới."""
    title = _norm_text(it.get("title"))
    text = title + " " + _norm_text(str(it.get("desc") or "")[:300])
    has_weather = any(
        re.search(r"(?<![a-z])" + re.escape(m) + r"(?![a-z])", title) if m.isascii() else m in title
        for m in WEATHER_TITLE_MARKERS
    )
    return has_weather and not any(m in text for m in WEATHER_SEVERE_EXCEPTIONS)


def is_image_only_item(it: dict) -> bool:
    link = str(it.get("real_link") or it.get("link") or "").strip()
    return bool(_IMAGE_URL_RE.search(link) or _IMAGE_TITLE_RE.match(str(it.get("title", ""))))


def is_pure_international_news(it: dict) -> bool:
    link = str(it.get("real_link") or it.get("link") or "").strip()
    if not link:
        return False
    try:
        path = urlparse(link).path or link
    except ValueError:
        path = link
    if not _INTL_NEWS_PATH_RE.search(path):
        return False
    # 19/12: chỉ xét tiêu đề. Mô tả mục quốc tế hay nhắc Campuchia thoáng qua (Ukraine đánh cầu Crimea lọt AI)
    text = _cambo_text({"title": it.get("title", "")})
    if any(w in text for w in _REGIONAL_RELEVANCE_MARKERS) or re.search(r"(?<![a-z0-9])ream(?![a-z0-9])", text):
        return False
    return re.search(r"\bthai(?:s)?\b", text) is None


def is_ceremonial_leader_item(it: dict) -> bool:
    title = str(it.get("title", "")).casefold()
    if not CEREMONIAL_LEADER_RE.search(title):
        return False
    evidence = title + " " + str(it.get("desc", ""))[:300].casefold()
    return not _has_courtesy_substantive(evidence)


def is_calendar_only_title(it: dict) -> bool:
    title = re.sub(r"\s+", " ", str(it.get("title", ""))).strip()
    if not title:
        return False
    if re.fullmatch(r"posts?\s+published\s+on\s+[a-z]+\s+\d{1,2},?\s+\d{4}\.?", title, re.IGNORECASE):
        return True
    pattern = (
        r"\u1790\u17d2\u1784\u17c3(?:\u1785\u1793\u17d2\u1791|\u17a2\u1784\u17d2\u1782\u17b6\u179a|"
        r"\u1796\u17bb\u1792|\u1796\u17d2\u179a\u17a0\u179f\u17d2\u1794\u178f\u17b7\u17cd|"
        r"\u179f\u17bb\u1780\u17d2\u179a|\u179f\u17c5\u179a\u17cd|\u17a2\u17b6\u1791\u17b7\u178f\u17d2\u1799)"
        r"\s+.{0,90}?\u1796\u17bb\u1791\u17d2\u1792\u179f\u1780\u179a\u17b6\u1787"
        r"\s*[0-9\u17e0-\u17e9]+\s+"
        r"\u178f\u17d2\u179a\u17bc\u179c\u1793\u17b9\u1784\u1790\u17d2\u1784\u17c3\u1791\u17b8"
        r"[0-9\u17e0-\u17e9]+\s+\u1781\u17c2[\u1780-\u17ff]+"
        r"\s+\u1786\u17d2\u1793\u17b6\u17c6[0-9\u17e0-\u17e9]{4}[\u17d4.!]?"
    )
    return re.fullmatch(pattern, title) is not None


def _has_fallback_marker(text: str, markers) -> bool:
    for marker in markers:
        if marker.isascii():
            if re.search(r"(?<![a-z0-9])" + re.escape(marker) + r"(?![a-z0-9])", text):
                return True
        elif marker in text:
            return True
    return False


def _has_qualified_development_finance(text: str) -> bool:
    if not _has_fallback_marker(text, FALLBACK_DEVELOPMENT_FINANCE_MARKERS):
        return False
    return (
        _has_fallback_marker(text, FALLBACK_FINANCE_INSTITUTION_MARKERS)
        or bool(FALLBACK_FINANCE_AMOUNT_RE.search(text))
    )


def _has_qualified_macro_update(text: str) -> bool:
    institutional_update = (
        _has_fallback_marker(text, FALLBACK_FINANCE_INSTITUTION_MARKERS)
        and _has_fallback_marker(text, FALLBACK_MACROECONOMIC_MARKERS)
    )
    domestic_macro_update = (
        _has_fallback_marker(text, ("nbc", "national bank of cambodia", "nis", "national institute of statistics", "mef", "dataef"))
        and _has_fallback_marker(text, FALLBACK_MACROECONOMIC_MARKERS)
    )
    country_jobs_update = (
        _has_fallback_marker(text, ("productivity",))
        and _has_fallback_marker(text, ("better jobs",))
    )
    return institutional_update or domestic_macro_update or country_jobs_update


def _has_qualified_investment_or_trade(text: str) -> bool:
    has_inv_marker = _has_fallback_marker(text, (
        "cdc", "council for the development of cambodia", "fdi", "foreign direct investment",
        "investment project", "investment projects", "investment approval", "investment agreements",
        "qualified investment project", "qualified investment projects",
        "special economic zone", "sez", "sezs", "projects",
        "វិនិយោគ", "ក្រុមប្រឹក្សាអភិវឌ្ឍន៍កម្ពុជា", "外资", "投资项目",
    ))
    has_trade_marker = _has_fallback_marker(text, (
        "total trade", "trade balance", "trade volume", "merchandise trade", "customs statistics",
        "garment exports", "rice exports", "free trade agreement", "eba", "tariff", "tariffs",
        "ពាណិជ្ជកម្ម", "ការនាំចេញ", "ការនាំចូល",
    ))
    return (has_inv_marker or has_trade_marker) and (
        bool(FALLBACK_FINANCE_AMOUNT_RE.search(text))
        or _has_fallback_marker(text, (
            "cdc", "gdce", "moc", "customs.gov.kh", "cdc.gov.kh", "moc.gov.kh",
            "qualified investment project", "qualified investment projects",
            "special economic zone", "investment agreements",
        ))
    )


def has_protected_news_signal(it: dict) -> bool:
    """Nhận diện 7 nhóm tin trọng yếu (Mục V) để không bị bộ lọc từ khóa cứng loại trước AI."""
    if is_image_only_item(it) or is_calendar_only_title(it):
        return False
    text = " ".join(str(it.get(k) or "") for k in ("title", "desc", "source", "domain", "link")).casefold()
    dom = str(it.get("domain") or domain_of(str(it.get("link") or ""))).lower().removeprefix("www.")
    if is_priority_economic_item(it):
        return True
    if dom.endswith((".gov.kh", ".org.kh")) and not is_out_of_scope_cambo_content(it):
        return True
    has_intl_org = bool(re.search(r"(?<![a-z0-9])(?:adb|asian development bank|world bank|imf|aiib|ifad|jica|asean|fatf|unodc|ohchr|un\s+agencies|undp|uncdf|amk)(?![a-z0-9])", text)) or any(
        m in text for m in ("ធនាគារអភិវឌ្ឍន៍អាស៊ី", "ធនាគារពិភពលោក", "អាស៊ាន", "亚行", "世行", "东盟")
    )
    has_non_kh = any(re.search(rf"(?<![a-z0-9]){re.escape(c)}(?![a-z0-9])", text) for c in _NON_CAMBODIA_COUNTRY_MARKERS)
    has_econ_term = any(w in text for w in (
        "loan", "financing", "tariff", "tariffs", "customs", "trade", "export",
        "fdi", "investment", "gdp", "inflation", "public debt", "budget", "ប្រាក់កម្ចី", "ឥណទាន",
        "ពាណិជ្ជកម្ម", "វិនិយោគ", "ការនាំចេញ", "ภาษี", "เงินกู้", "การค้า", "贷款", "关税", "贸易",
    ))
    has_econ_term = has_econ_term or re.search(r"\b(?:grants?|import(?:s|ed|ers?|ing)?)\b", text) is not None
    has_amount = bool(FALLBACK_FINANCE_AMOUNT_RE.search(text))
    has_intl_substance = has_econ_term or has_amount or any(
        w in text for w in (
            "cambodia", "campuchia", "statement", "summit", "minister", "agreement", "framework",
            "ceasefire", "border", "security", "decision", "report", "forecast", "outlook",
            "communique", "communiqué", "sanction", "observer", "code of conduct",
        )
    )
    if has_intl_org and has_intl_substance and not has_non_kh:
        return True
    if (has_amount and has_econ_term and not has_non_kh) or (
        any(w in text for w in ("tariff", "tariffs", "thuế quan", "ពន្ធគយ"))
        and any(w in text for w in ("cambodia", "southeast asia", "asean", "garment", "apparel", "textile", "ដេរ", "សម្លៀកបំពាក់"))
    ):
        return True
    if PROTECTED_SIGNAL_RE.search(text):
        return True
    if any(w in text for w in ("royal decree", "sub-decree", "prakas", "ព្រះរាជក្រឹត្យ", "អនុក្រឹត្យ", "funan techo", "ហ្វូណន")):
        return True
    has_kh_leader = any(w in text for w in ("hun manet", "hun sen", "sihamoni", "ហ៊ុន ម៉ាណែត", "ហ៊ុន សែន", "សម្តេចតេជោ", "洪玛奈", "洪森"))
    return bool(has_kh_leader and any(w in text for w in ("policy", "agreement", "border", "military", "defense", "defence", "trade", "investment", "loan", "aid", "visit", "talks", "កិច្ចព្រមព្រៀង", "គោលនយោបាយ")))


# 22/12 soát rác (Boss duyệt 22/12, đề xuất 1 và 3). Tin nước ngoài không nhắc Campuchia và việc thường ngày
# lọt AI; nhiều tin đi qua tag 👁 (luật cũ bỏ qua tag này) nên các luật dưới đây áp cho mọi tag, trừ phát biểu lãnh đạo.
_CAMBODIA_ANCHORS = tuple(_KH_WORDS) + (
    "cambodian", "funan techo", "preah vihear", "siem reap", "sihanoukville", "ភ្នំពេញ", "ខ្មែរ",
    "mekong", "មេគង្គ", "แม่น้ำโขง", "湄公河", "biên giới", "border", "ព្រំដែន", "ชายแดน", "边境",
)
_FOREIGN_ONLY_KEEP_EXCEPTIONS = (
    "sanction", "ranking", "trừng phạt", "ទណ្ឌកម្ម", "制裁", "ลงโทษ", "ความสัมพันธ์", "diplomatic", "ambassador",
    "ឯកអគ្គរាជទូត", "ទំនាក់ទំនង", "thailand", "thai ", "ថៃ", "ไทย", "泰国", "แม่โขง", "ล้านช้าง", "lancang", "lan thương", "澜沧",
)


def is_foreign_only_without_cambodia_anchor(it: dict) -> bool:
    """Bài ở mục quốc tế của báo (đường dẫn /international/...) mà tiêu đề và mô tả không nhắc Campuchia, biên giới hay
    Mekong. Luật cũ is_pure_international_news chỉ chạy cho tag 🇰🇭 và loại cả tin Việt Nam/ASEAN/Myanmar; luật này chạy
    cho mọi tag (W16 chip Mỹ, W38 thương mại Việt Nam, 22/12). Giữ ngoại lệ trừng phạt/xếp hạng/ngoại giao/Mekong."""
    if is_top_leader_item(it) or is_top_leader_speech(it):
        return False
    link = str(it.get("real_link") or it.get("link") or "").strip()
    try:
        path = urlparse(link).path or link
    except ValueError:
        path = link
    if not link or not (_INTL_NEWS_PATH_RE.search(path) or re.search(r"/international/", path, re.IGNORECASE)):
        return False
    text = _norm_text(it.get("title")) + " " + _norm_text(str(it.get("desc") or "")[:400])
    if any(_norm_text(a) in text for a in _CAMBODIA_ANCHORS):
        return False
    return not any(
        (
            bool(re.search(r"(?<![a-z0-9])" + re.escape(_norm_text(m).strip()) + r"(?![a-z0-9])", text))
            if m.isascii() and m.strip() == m
            else _norm_text(m) in text
        )
        for m in _FOREIGN_ONLY_KEEP_EXCEPTIONS
    )


ROUTINE_DAILY_EVENT_MARKERS = (
    "សិក្ខាសាលាឆ្លុះបញ្ចាំង", "annual review workshop", "annual reflection workshop",   # hội thảo tổng kết dự án
    "ហាមចាក់ត្រី", "ហាមចាក់សំណល់",                                                   # cấm đổ cá/phế phẩm
    "បោះឆ្នោតជ្រើសរើសជាប្រធានសមាគម", "elected chairman of the", "elected president of the association",  # bầu chủ tịch hiệp hội
    "សមាគមអតីតយុទ្ធជនទស្សនកិច្ច", "veterans association visits",                      # hội cựu chiến binh thăm công ty
    "ការស្តារព្រៃឈើ", "forest restoration", "forest rehabilitation",                  # phục hồi rừng
    "sea festival", "មហោស្រពសមុទ្រ",                                                   # lễ hội, lượt khách
)
_ROUTINE_DAILY_MONEY_EXCEPTIONS = ("usd", "us$", "$", "ដុល្លារ", "loan", "ប្រាក់កម្ចី", "khoản vay", "million", "billion", "លាន")


# 22/12 tối (Boss duyệt): tin rác flash-lite giữ. Mẫu hẹp, chỉ xét tiêu đề (đã bỏ ký tự rỗng tiếng Khmer).
_ROUTINE_LOCAL_TITLE_RES = (
    re.compile(r"^(?=.*ប្រឡង)(?=.*មន្(ត្រ|រ្ត)ី).*បេក្ខជន.{0,80}ជាប់"),        # kết quả thi tuyển công chức (không chặn bầu cử, tú tài)
    re.compile(r"ធ្វើជំរឿនមន្(ត្រ|្រ្ត|រ្ត)ី"),                                    # rà soát/tổng điều tra viên chức
    re.compile(r"公共海滩度假区"),                                          # dự án bãi biển/khu nghỉ cấp tỉnh
    re.compile(r"\bpromote cambodian tourism\b"),                           # quảng bá du lịch
)


def is_routine_local_item(it: dict) -> bool:
    if is_top_leader_speech(it):
        return False
    title = _norm_text(it.get("title")).replace("\u200b", "")
    return any(r.search(title) for r in _ROUTINE_LOCAL_TITLE_RES)


def is_offtopic_watch(tag: str, it: dict) -> bool:
    """Chủ đề theo dõi "Phát biểu của ... Hun Manet" mà bài không nhắc ông: model nhẹ hay gắn bừa."""
    if not (tag.startswith("👁 ") and "hun manet" in tag.casefold()):
        return False
    text = _norm_text(" ".join(str(it.get(k) or "") for k in ("title", "desc", "source"))).replace("\u200b", "")
    for deputy in ("deputy prime minister", "phó thủ tướng", "副总理", "副首相"):
        text = text.replace(deputy, " ")
    return not any(a in text for a in ("prime minister", "thủ tướng", "总理", "首相", "សម្តេចធិបតី", "សម្ដេចធិបតី", "manet", "ម៉ាណែត", "玛奈", "马奈", "มาเนต", "มาแนต"))


# 31/12 (W46): bài tổng hợp/hướng dẫn du lịch đăng lại danh mục cấm theo nghị định cũ (vd Anukret No. 370 năm 2023)
# mà không có động thái mới (ký/ban hành/sửa đổi/thu giữ/hiệu lực 2026-2027).
_EVERGREEN_LIST_TITLE_RE = re.compile(
    r"\b(?:full|complete)\s+(?:prohibited|banned|restricted)(?:\s+\w+){0,2}\s+(?:list|guide)\b"
    r"|\b(?:complete|full)\s+guide\s+to\s+(?:prohibited|banned|restricted)\b",
    re.IGNORECASE,
)
_EVERGREEN_DECREE_REF_RE = re.compile(
    r"\bunder\s+(?:anukret|sub-?decree|royal\s+decree)(?:\s+no\.?\s*\d+)?\b"
    r"|\b(?:covering|items?)\s+(?:many\s+)?travell?ers?\b"
    r"|\bbefore\s+(?:travelling|traveling|visiting)\b",
    re.IGNORECASE,
)
_DECREE_NEW_ACTION_RE = re.compile(
    r"\b(?:new|newly|amend\w*|updat\w*|revis\w*|expand\w*|signed|issued|enact\w*|approv\w*|"
    r"announc\w*|warn\w*|seiz\w*|intercept\w*|crackdown|starting|effective\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|202[6-9]|today|now)|"
    r"202[6-9])\b",
    re.IGNORECASE,
)


def is_evergreen_decree_explainer(it: dict) -> bool:
    """True nếu là bài hướng dẫn/danh mục cấm đăng lại theo nghị định cũ, không có hành động/mốc mới."""
    title = _norm_text(it.get("title"))
    if not title or not _EVERGREEN_LIST_TITLE_RE.search(title):
        return False
    text = title + " " + _norm_text(str(it.get("desc") or "")[:400])
    if _DECREE_NEW_ACTION_RE.search(text):
        return False
    return bool(_EVERGREEN_DECREE_REF_RE.search(text))


def is_routine_daily_event(it: dict) -> bool:
    """Việc thường ngày (hội thảo tổng kết, cấm đổ phế phẩm, bầu chủ tịch hiệp hội, đoàn thăm công ty, phục hồi rừng,
    lễ hội, bài danh mục cấm đăng lại theo nghị định cũ). Ngoại lệ: có số tiền/khoản vay, ký kết chính sách, phát biểu lãnh đạo."""
    if is_top_leader_item(it) or is_top_leader_speech(it):
        return False
    if is_evergreen_decree_explainer(it):
        return True
    title = _norm_text(it.get("title"))
    if any(_marker_matches(title, m) for m in _ROUTINE_MINOR_POLICY_EXCEPTIONS):
        return False
    if not any(_norm_text(m) in title for m in ROUTINE_DAILY_EVENT_MARKERS):
        return False
    text = title + " " + _norm_text(str(it.get("desc") or "")[:300])
    return not any(m in text for m in _ROUTINE_DAILY_MONEY_EXCEPTIONS)


# 23/12 (Boss duyệt): bộ ngành Campuchia cùng tổ chức quốc tế KHỞI ĐỘNG chương trình/chính sách (MISTI–UNCTAD 17/12 bị sót).
# Chỉ xét tiêu đề; hội thảo, tập huấn, lễ tổng kết không tính.
_LAUNCH_MINISTRY_RE = re.compile(r"ក្រសួង|\bministry\b|\bmisti\b")
_LAUNCH_ORG_RE = re.compile(
    r"\b(?:unctad|unido|undp|unesco|unicef|escap|wipo|oecd|jica|koica|giz|adb|imf|fao|ilo|un women|world bank|"
    r"asian development bank)(?![a-z])|ធនាគារពិភពលោក|ធនាគារអភិវឌ្ឍន៍អាស៊ី")
_LAUNCH_ACT_RE = re.compile(r"\blaunch(?:es|ed)?\b|ពិគ្រោះយោបល់|ដាក់ឱ្យដំណើរការ|ដាក់ឲ្យដំណើរការ")
_LAUNCH_EVENT_RE = re.compile(r"workshop|seminar|training|forum|celebrat|anniversary|closing|សិក្ខាសាលា|បណ្ដុះបណ្ដាល|បណ្តុះបណ្តាល|វេទិកា")


def is_ministry_intl_launch(it: dict) -> bool:
    title = _norm_text(it.get("title", ""))
    return (bool(_LAUNCH_MINISTRY_RE.search(title) and _LAUNCH_ORG_RE.search(title) and _LAUNCH_ACT_RE.search(title))
            and not _LAUNCH_EVENT_RE.search(title))

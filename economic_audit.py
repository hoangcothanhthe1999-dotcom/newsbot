"""Project 220 economic intelligence helpers (offline-safe, zero paid dependencies).

Provides:
1. Five-category Cambodia economic classification (`intl_finance`, `import_export`,
   `trade`, `macro`, `investment`).
2. Material update delta detection so `title_dedupe` does not drop updated figures,
   new reporting periods, or new loan/project/policy milestones.
3. Lightweight public PDF summary extraction for statistical/official reports.
4. Decision-log (`decisions.jsonl`) aggregation by stage, reason, and economic category.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from io import BytesIO
from pathlib import Path

ECON_CATEGORIES = (
    "intl_finance",
    "import_export",
    "trade",
    "macro",
    "investment",
)

DOMAIN_CATEGORIES = (
    "Chính trị – đối ngoại",
    "Quốc phòng – quân sự – an ninh",
    "Kinh tế – tài chính – ngân hàng – thương mại",
    "Xã hội – giáo dục – y tế – lao động",
    "Pháp luật – nội chính – tội phạm",
    "Hạ tầng – năng lượng – tài nguyên – môi trường",
    "Khoa học – công nghệ – chuyển đổi số",
    "Quốc tế – khu vực",
)

_DOMAIN_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Quốc phòng – quân sự – an ninh",
        (
            "military", "defense", "defence", "army", "navy", "air force", "troop", "troops",
            "soldier", "soldiers", "weapon", "weapons", "arms", "himars", "tank", "artillery",
            "ceasefire", "cease-fire", "border clash", "border security", "maritime security",
            "ream naval base", "mod.gov.kh", "mod.go.th", "rta.mi.th", "nsc.go.th",
            "កងទ័ព", "ទាហាន", "ព្រំដែន", "បទឈប់បាញ់", "ชายแดน", "ทหาร", "หยุดยิง", "军事", "边境",
            "quốc phòng", "quân sự", "tập trận", "vũ khí", "biên giới", "ngừng bắn",
        ),
    ),
    (
        "Hạ tầng – năng lượng – tài nguyên – môi trường",
        (
            "funan techo", "canal", "port", "airport", "railway", "expressway", "highway",
            "hydropower", "power plant", "electricity", "energy", "renewable", "solar",
            "mining", "mineral", "mekong", "water resources", "climate", "flood", "disaster",
            "mpwt.gov.kh", "mme.gov.kh", "moe.gov.kh", "ncdm.gov.kh", "mowram.gov.kh",
            "ព្រែកជីកហ្វូណន", "ប្រឡាយ", "កំពង់ផែ", "ព្រលានយន្តហោះ", "អគ្គិសនី",
            "hạ tầng", "kênh đào", "cảng biển", "sân bay", "điện lực", "năng lượng",
        ),
    ),
    (
        "Khoa học – công nghệ – chuyển đổi số",
        (
            "artificial intelligence", "telecom", "telecommunications", "5g", "cybersecurity",
            "cyber defense", "digital transformation", "digital economy", "semiconductor",
            "fintech", "e-government", "technology transfer", "mptc.gov.kh", "misti.gov.kh",
            "បច្ចេកវិទ្យា", "ឌីជីថល", "សន្តិសុខសាយប័រ",
            "công nghệ", "chuyển đổi số", "viễn thông", "an ninh mạng",
        ),
    ),
    (
        "Pháp luật – nội chính – tội phạm",
        (
            "law", "legislation", "sub-decree", "royal decree", "prakas", "court", "judicial",
            "scam", "cyber scam", "online scam", "human trafficking", "money laundering",
            "aml", "fatf", "sanction", "sanctions", "extradition", "interpol", "fbi",
            "police", "crime", "transnational", "ncct.gov.kh", "amlo.go.th", "dsi.go.th",
            "ច្បាប់", "ព្រះរាជក្រឹត្យ", "អនុក្រឹត្យ", "លាងលុយ", "ជួញដូរមនុស្ស", "ឆបោក",
            "pháp luật", "lừa đảo", "buôn người", "rửa tiền", "trừng phạt", "tội phạm",
        ),
    ),
    (
        "Xã hội – giáo dục – y tế – lao động",
        (
            "labor", "labour", "migrant worker", "migrant workers", "repatriation", "employment",
            "education", "public health", "outbreak", "epidemic", "social policy", "poverty",
            "mlvt.gov.kh", "mosvy.gov.kh", "mowa.gov.kh",
            "ពលករ", "ការងារ", "អប់រំ", "សុខាភិបាល",
            "lao động", "người lao động", "hồi hương", "di cư", "y tế", "giáo dục", "xã hội",
        ),
    ),
    (
        "Chính trị – đối ngoại",
        (
            "prime minister", "king", "foreign minister", "diplomatic", "diplomacy", "bilateral",
            "summit", "joint statement", "state visit", "ambassador", "cabinet", "election",
            "parliament", "senate", "national assembly", "mfaic.gov.kh", "pressocm.gov.kh", "mfa.go.th",
            "នាយករដ្ឋមន្ត្រី", "ព្រះមហាក្សត្រ", "ការទូត", "ទស្សនកិច្ច",
            "thủ tướng", "quốc vương", "ngoại giao", "đối ngoại", "hội đàm", "chính trị",
        ),
    ),
    (
        "Quốc tế – khu vực",
        (
            "asean", "south china sea", "indo-pacific", "us-china", "china-us", "southeast asia",
            "regional", "geopolitic", "asean.org", "មហាសមុទ្រ", "សមុទ្រចិនខាងត្បូង", "អាស៊ាន",
            "biển đông", "khu vực", "đông nam á", "quốc tế",
        ),
    ),
)

_KHMER_DIGITS = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")

_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "intl_finance",
        (
            "adb", "asian development bank", "world bank", "imf",
            "international monetary fund", "aiib", "asian infrastructure investment bank",
            "jica", "concessional loan", "soft loan", "grant", "disbursement",
            "development finance", "project funding", "budget support",
            "vốn vay", "viện trợ", "khoản vay", "giải ngân", "tài trợ",
            "ធនាគារអភិវឌ្ឍន៍អាស៊ី", "ធនាគារពិភពលោក", "ប្រាក់កម្ចី", "ជំនួយឥតសំណង", "ហិរញ្ញប្បទាន",
            "亚行", "亚洲开发银行", "世行", "世界银行", "亚投行", "贷款", "赠款", "融资",
            "เงินกู้", "สินเชื่อ", "เงินช่วยเหลือ",
        ),
    ),
    (
        "import_export",
        (
            "export", "exports", "import", "imports", "gdce",
            "general department of customs and excise", "customs.gov.kh",
            "merchandise trade", "garment exports", "rice exports", "customs statistics",
            "xuất khẩu", "nhập khẩu", "kim ngạch", "hải quan",
            "ការនាំចេញ", "ការនាំចូល", "គយ និងរដ្ឋាករ", "ស្ថិតិពាណិជ្ជកម្ម",
            "出口", "进口", "海关统计", "การส่งออก", "การนำเข้า",
        ),
    ),
    (
        "investment",
        (
            "cdc", "council for the development of cambodia", "cdc.gov.kh",
            "fdi", "foreign direct investment", "investment project",
            "investment approval", "qualified investment project", "qip", "sez",
            "special economic zone", "investment law", "capital investment",
            "đầu tư", "dự án đầu tư", "khu kinh tế đặc biệt",
            "វិនិយោគ", "ក្រុមប្រឹក្សាអភិវឌ្ឍន៍កម្ពុជា", "តំបន់សេដ្ឋកិច្ចពិសេស",
            "外资", "投资项目", "经济特区", "การลงทุน",
        ),
    ),
    (
        "trade",
        (
            "trade", "total trade", "trade balance", "trade deficit", "trade surplus",
            "trade volume", "trade agreement", "free trade", "fta", "tariff",
            "eba", "gsp", "moc.gov.kh", "ministry of commerce", "bilateral trade",
            "thương mại", "cán cân thương mại", "thuế quan", "hiệp định thương mại",
            "ពាណិជ្ជកម្ម", "ក្រសួងពាណិជ្ជកម្ម", "តុល្យភាពពាណិជ្ជកម្ម",
            "贸易", "关税", "自由贸易", "การค้า", "มูลค่าการค้า",
        ),
    ),
    (
        "macro",
        (
            "gdp", "gross domestic product", "inflation", "cpi", "public debt",
            "national debt", "exchange rate", "riel", "dollarization", "bakong",
            "economic growth", "economic outlook", "economic forecast", "economic update",
            "national budget", "fiscal", "monetary policy", "reserve requirement",
            "nbc.gov.kh", "national bank of cambodia", "mef.gov.kh", "data.mef.gov.kh",
            "nis.gov.kh", "national institute of statistics", "pentagonal strategy",
            "kinh tế vĩ mô", "lạm phát", "nợ công", "tỷ giá", "tăng trưởng", "ngân sách",
            "ផលិតផលក្នុងស្រុកសរុប", "អតិផរណា", "បំណុលសាធារណៈ", "អត្រាប្តូរប្រាក់",
            "កំណើនសេដ្ឋកិច្ច", "ធនាគារជាតិនៃកម្ពុជា", "ក្រសួងសេដ្ឋកិច្ច និងហិរញ្ញវត្ថុ",
            "国内生产总值", "通货膨胀", "经济增长", "公共债务", "国家预算",
            "เศรษฐกิจ", "การเติบโตทางเศรษฐกิจ", "เงินเฟ้อ",
        ),
    ),
)

_NUMBER_UNIT_RE = re.compile(
    r"(?:\$?\s*\d+(?:[.,]\d+)?\s*(?:billion|million|mn|bn|thousand|%|percent|tỷ|triệu|លាន|ពាន់លាន|亿|百万)?)",
    re.IGNORECASE,
)
_PERIOD_RE = re.compile(
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|apr(?:il)?|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|"
    r"q[1-4]|h[12]|20\d{2}|(?:1[0-2]|[1-9])\s*(?:months?|tháng|ខែ))\b"
    r"|\b(?:mar(?:ch)?|may)\b(?=\.?\s*,?\s*\d)|(?<=\d\s)\b(?:mar(?:ch)?|may)\b",
    re.IGNORECASE,
)
_MILESTONE_TOKENS = (
    "approved", "approves", "signed", "signs", "disbursed", "disbursement",
    "revised", "revision", "updated", "final", "preliminary", "ratified",
    "enacted", "launched", "completed", "increased", "cut", "raised",
    "phê duyệt", "ký kết", "giải ngân", "điều chỉnh", "chính thức", "sửa đổi",
    "អនុម័ត", "ចុះហត្ថលេខា", "កែសម្រួល",
)


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").translate(_KHMER_DIGITS)).casefold().strip()


_US_CDC_RE = re.compile(r"\b(?:u\.?s\.?\s+cdc|centers?\s+for\s+disease\s+control|cdc\s+(?:warns?|reports?|guidance|vaccine|outbreak|health))\b", re.IGNORECASE)


def _has_marker(text: str, marker: str) -> bool:
    if marker == "cdc" and _US_CDC_RE.search(text) and "council for the development of cambodia" not in text and "cdc.gov.kh" not in text:
        return False
    if marker.isascii():
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(marker) + r"(?![a-z0-9])", text))
    return marker in text


def classify_economic_category(item: dict | str) -> str:
    """Classify an item (or title string) into one of the 5 Project 220 economic categories."""
    if isinstance(item, dict):
        raw = " ".join(
            str(item.get(k) or "") for k in ("title", "desc", "source", "domain", "link")
        )
    else:
        raw = str(item or "")
    text = _norm_text(raw)
    if not text:
        return "none"
    for cat, markers in _CATEGORY_RULES:
        if any(_has_marker(text, m) for m in markers):
            return cat
    return "none"


def classify_domain_category(item: dict | str) -> str:
    """Classify an item into one of the 8 R&D domain categories or 'none'."""
    if isinstance(item, dict):
        raw = " ".join(
            str(item.get(k) or "") for k in ("title", "desc", "source", "domain", "link")
        )
    else:
        raw = str(item or "")
    text = _norm_text(raw)
    if not text:
        return "none"
    econ_cat = classify_economic_category(item)
    for cat, markers in _DOMAIN_RULES:
        if cat == "Chính trị – đối ngoại" and econ_cat != "none":
            return "Kinh tế – tài chính – ngân hàng – thương mại"
        if any(_has_marker(text, m) for m in markers):
            return cat
    if econ_cat != "none":
        return "Kinh tế – tài chính – ngân hàng – thương mại"
    return "none"


def _extract_numeric_tokens(text: str) -> set[str]:
    out = set()
    for m in _NUMBER_UNIT_RE.finditer(text):
        tok = re.sub(r"\s+", "", m.group(0)).strip("$.,")
        if any(ch.isdigit() for ch in tok):
            out.add(tok)
    return out


def _extract_periods(text: str) -> set[str]:
    return {re.sub(r"\s+", "", m.group(0)).lower() for m in _PERIOD_RE.finditer(text)}


def _extract_milestones(text: str) -> set[str]:
    return {m for m in _MILESTONE_TOKENS if _has_marker(text, m)}


_STAGE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("proposal", ("propose", "proposes", "proposed", "plan", "plans", "planned", "draft", "talks", "discuss", "discusses")),
    ("start", ("launch", "launches", "launched", "begin", "begins", "began", "start", "starts", "started", "open", "opens", "opened")),
    ("agreement", ("agree", "agrees", "agreed", "approve", "approves", "approved", "sign", "signs", "signed", "ratify", "ratified")),
    ("execution", ("disburse", "disburses", "disbursed", "disbursement", "implement", "implemented", "deploy", "deployed")),
    ("completion", ("conclude", "concludes", "concluded", "complete", "completes", "completed", "end", "ends", "ended", "close", "closed")),
    ("disruption", ("collapse", "collapses", "collapsed", "violate", "violates", "violated", "suspend", "suspends", "suspended", "halt", "halted", "break", "broken")),
    ("extension", ("extend", "extends", "extended", "resume", "resumes", "resumed", "revise", "revises", "revised")),
)


def _stage_tags(text: str) -> set[str]:
    return {
        stage
        for stage, markers in _STAGE_GROUPS
        if any(_has_marker(text, m) for m in markers)
    }


def has_substantive_stage_transition(item: dict | str, existing_title: str) -> bool:
    """Return True when `item` reflects a distinct outcome/stage vs `existing_title` (e.g. agreed -> collapsed/concluded)."""
    new_title = item.get("title", "") if isinstance(item, dict) else str(item or "")
    t_new = _norm_text(new_title)
    t_old = _norm_text(existing_title)
    if not t_new or not t_old:
        return False
    stages_new = _stage_tags(t_new)
    stages_old = _stage_tags(t_old)
    return bool(stages_new and stages_old and not stages_new.issubset(stages_old))


def has_material_update_delta(item: dict | str, existing_title: str) -> bool:
    """Return True if a candidate item carries a new figure, period, or milestone vs `existing_title`.

    Used to prevent `title_dedupe` from dropping material economic updates before `ai_dedupe`.
    """
    new_title = item.get("title", "") if isinstance(item, dict) else str(item or "")
    t_new = _norm_text(new_title)
    t_old = _norm_text(existing_title)
    if not t_new or not t_old:
        return False

    nums_new = _extract_numeric_tokens(t_new)
    nums_old = _extract_numeric_tokens(t_old)
    if nums_new and nums_old and nums_new != nums_old:
        return True
    if nums_new and not nums_old:
        return True

    per_new = _extract_periods(t_new)
    per_old = _extract_periods(t_old)
    if per_new and per_old and per_new != per_old:
        return True

    ms_new = _extract_milestones(t_new)
    ms_old = _extract_milestones(t_old)
    if ms_new and ms_new != ms_old:
        return True

    # Distinct Khmer survey/statistical subjects (e.g., agriculture vs labor force survey)
    return bool("អង្កេត" in t_new and "អង្កេត" in t_old and t_new != t_old)


def extract_pdf_summary(pdf_bytes: bytes, max_pages: int = 2, max_chars: int = 800) -> str:
    """Extract a bounded text snippet from public PDF bytes; returns '' if unavailable."""
    if not pdf_bytes or not pdf_bytes.lstrip().startswith(b"%PDF"):
        return ""
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except Exception:
        return ""
    try:
        reader = PdfReader(BytesIO(pdf_bytes))
        chunks = []
        for page in reader.pages[:max_pages]:
            txt = (page.extract_text() or "").strip()
            if txt:
                chunks.append(txt)
        joined = re.sub(r"\s+", " ", " ".join(chunks)).strip()
        return joined[:max_chars]
    except Exception:
        return ""


def summarize_decisions_jsonl(path: str | Path) -> dict:
    """Aggregate `decisions.jsonl` counts by stage/reason, status, domain category, source, and `econ_cat`."""
    p = Path(path)
    if not p.exists():
        return {
            "total": 0,
            "by_stage_reason": {},
            "by_status": {},
            "by_reason": {},
            "by_econ_cat": {},
            "by_domain_cat": {},
            "kept_by_domain_cat": {},
            "by_source": {},
            "kept_by_source": {},
            "dedup_rate": 0.0,
        }
    stage_reason: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    econ_cats: Counter[str] = Counter()
    domain_cats: Counter[str] = Counter()
    kept_domain_cats: Counter[str] = Counter()
    sources: Counter[str] = Counter()
    kept_sources: Counter[str] = Counter()
    total = 0
    dedup_drops = 0
    per_item: dict[str, tuple[str, bool]] = {}   # tid -> (nguồn, bước cuối có giữ không)
    for line in p.read_text(encoding="utf-8", errors="replace").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(rec, dict) or rec.get("stage") == "source_stats":
            continue
        total += 1
        stage = str(rec.get("stage", "?"))
        status = str(rec.get("status", "?"))
        reason = str(rec.get("reason", "?"))
        src = str(rec.get("src") or "?")
        dcat = str(rec.get("domain_cat") or rec.get("econ_cat") or "none")
        stage_reason[f"{stage}/{status}/{reason}"] += 1
        statuses[status] += 1
        reasons[reason] += 1
        econ_cats[str(rec.get("econ_cat") or "none")] += 1
        domain_cats[dcat] += 1
        kept = status in ("passed", "sent")
        tid = str(rec.get("tid") or "")
        if tid:
            per_item[tid] = (src, kept)
        else:
            sources[src] += 1
            if kept:
                kept_sources[src] += 1
        if kept:
            kept_domain_cats[dcat] += 1
        if reason in ("duplicate_event", "duplicate_event_rule", "duplicate_title"):
            dedup_drops += 1
    for src, kept in per_item.values():   # theo nguồn: đếm theo tin, không theo bước
        sources[src] += 1
        if kept:
            kept_sources[src] += 1
    return {
        "total": total,
        "by_stage_reason": dict(stage_reason),
        "by_status": dict(statuses),
        "by_reason": dict(reasons),
        "by_econ_cat": dict(econ_cats),
        "by_domain_cat": dict(domain_cats),
        "kept_by_domain_cat": dict(kept_domain_cats),
        "by_source": dict(sources),
        "kept_by_source": dict(kept_sources),
        "dedup_rate": round(dedup_drops / total, 4) if total else 0.0,
    }

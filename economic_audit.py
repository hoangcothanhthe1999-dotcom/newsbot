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
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|"
    r"q[1-4]|h[12]|20\d{2}|(?:1[0-2]|[1-9])\s*(?:months?|tháng|ខែ))\b",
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


def _has_marker(text: str, marker: str) -> bool:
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
    """Aggregate `decisions.jsonl` counts by (stage, status, reason) and by `econ_cat`."""
    p = Path(path)
    if not p.exists():
        return {"total": 0, "by_stage_reason": {}, "by_econ_cat": {}}
    stage_reason: Counter[str] = Counter()
    econ_cats: Counter[str] = Counter()
    total = 0
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        total += 1
        key = f"{rec.get('stage', '?')}/{rec.get('status', '?')}/{rec.get('reason', '?')}"
        stage_reason[key] += 1
        econ_cats[str(rec.get("econ_cat") or "none")] += 1
    return {
        "total": total,
        "by_stage_reason": dict(stage_reason),
        "by_econ_cat": dict(econ_cats),
    }

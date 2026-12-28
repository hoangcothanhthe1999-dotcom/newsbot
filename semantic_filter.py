"""Stage 3 Advanced Filtering Intelligence: multilingual semantic scoring, critical protection, and review routing.

Provides deterministic semantic signals that complement LLM filtering so articles
without literal keywords (e.g. omitting 'ADB' or 'Cambodia' in the headline) are
still recognized, scored separately for Relevance vs Importance, and protected.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

import economic_audit
import filter_rules

_KHMER_DIGITS = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")

_DIRECT_CAMBODIA_CONCEPTS: tuple[str, ...] = (
    "cambodia", "cambodian", "campuchia", "phnom penh", "khmer", "khm",
    "hun manet", "hun sen", "norodom sihamoni", "funan techo", "ream naval",
    "preah vihear", "oddar meanchey", "poipet", "bavet", "sihanoukville", "koh kong",
    "mekong cambodia", "tonle sap", "bakong", "riel", "khr",
    "mef.gov.kh", "nbc.gov.kh", "cdc.gov.kh", "customs.gov.kh", "moc.gov.kh",
    "mod.gov.kh", "mfaic.gov.kh", "pressocm.gov.kh", "akp.gov.kh", "nis.gov.kh",
    "gdce", "prakas", "sub-decree", "royal decree", "council for the development",
    "national bank of cambodia", "royal government of cambodia",
    "កម្ពុជា", "ភ្នំពេញ", "ហ៊ុន ម៉ាណែត", "ហ៊ុន សែន", "ព្រែកជីកហ្វូណន",
    "ព្រះវិហារ", "ប៉ោយប៉ែត", "ព្រះសីហនុ", "ប្រាក់រៀល", "អនុក្រឹត្យ", "ព្រះរាជក្រឹត្យ",
    "กัมพูชา", "พนมเปญ", "ฮุน มาเนต", "ฮุน เซน",
    "柬埔寨", "金边", "洪玛奈", "洪森", "德崇扶南",
)

_MULTILATERAL_FINANCE_CONCEPTS: tuple[str, ...] = (
    "asian development bank", "adb", "world bank", "international monetary fund", "imf",
    "aiib", "asian infrastructure investment bank", "jica",
    "concessional loan", "soft loan", "sovereign loan", "project financing",
    "development credit", "budget support", "economic outlook", "disbursement",
    "khoản vay", "tài trợ", "viện trợ", "giải ngân", "vốn vay ưu đãi",
    "ធនាគារអភិវឌ្ឍន៍អាស៊ី", "ធនាគារពិភពលោក", "ប្រាក់កម្ចី", "ជំនួយឥតសំណង", "ហិរញ្ញប្បទាន",
    "亚洲开发银行", "亚行", "世界银行", "亚投行", "优惠贷款", "赠款",
    "ธนาคารพัฒนาเอเชีย", "ธนาคารโลก", "เงินกู้",
)

_BORDER_SECURITY_CONCEPTS: tuple[str, ...] = (
    "border", "ceasefire", "cease-fire", "troop", "troops", "military", "deployment",
    "artillery", "arms", "naval", "defense", "defence", "gbc", "rbc", "jbc",
    "sa kaeo", "aranyaprathet", "si sa ket", "surin", "trat", "chanthaburi",
    "chong chom", "ban laem", "emerald triangle", "ta muan", "ta krabey",
    "biên giới", "ngừng bắn", "quân sự", "quốc phòng", "triển khai quân",
    "ព្រំដែន", "បទឈប់បាញ់", "កងទ័ព", "យោធា", "ការពារជាតិ",
    "ชายแดน", "หยุดยิง", "ทหาร", "กองทัพ", "สระแก้ว", "อรัญประเทศ", "สุรินทร์", "ศรีสะเกษ",
    "边境", "停火", "军队", "国防",
)

_TRADE_MACRO_CONCEPTS: tuple[str, ...] = (
    "export", "exports", "import", "imports", "customs", "tariff", "tariffs",
    "eba", "everything but arms", "gsp", "fta", "rcep", "gdp", "inflation",
    "public debt", "fiscal", "budget", "monetary", "exchange rate", "fdi", "qip", "sez",
    "garment", "footwear", "travel goods", "rice export", "cashew",
    "xuất khẩu", "nhập khẩu", "thuế quan", "lạm phát", "nợ công", "ngân sách", "tỷ giá",
    "ការនាំចេញ", "ការនាំចូល", "ពន្ធគយ", "អតិផរណា", "បំណុលសាធារណៈ", "វិនិយោគ",
    "出口", "进口", "关税", "通胀", "公共债务", "外汇",
    "ส่งออก", "นำเข้า", "ภาษีศุลกากร", "เงินเฟ้อ",
)

_STRATEGIC_CRIME_CONCEPTS: tuple[str, ...] = (
    "online scam", "cyber scam", "scam compound", "human trafficking", "money laundering",
    "aml", "fatf", "sanction", "sanctions", "transnational crime",
    "lừa đảo trực tuyến", "buôn người", "rửa tiền", "trừng phạt",
    "ឆបោកតាមអនឡាញ", "ជួញដូរមនុស្ស", "លាងលុយកខ្វក់",
    "电信诈骗", "人口贩运", "洗钱", "制裁",
    "สแกมเมอร์", "ค้ามนุษย์", "ฟอกเงิน",
)

_NOISE_MARKERS: tuple[str, ...] = (
    "horoscope", "football", "soccer", "celebrity", "gossip", "beauty pageant",
    "lottery", "concert", "cooking recipe", "weather forecast",
    "xổ số", "bóng đá", "hoa hậu", "ca sĩ", "showbiz",
)

_NUMBER_UNIT_RE = re.compile(
    r"(?:usd|us\$|\$|khr|%|billion|million|tỷ|triệu|លាន|ពាន់លាន)\s*\d|\d{1,15}(?:[.,]\d{1,15})?\s*(?:%|usd|billion|million|tỷ|triệu|លាន|ពាន់លាន)",
    re.IGNORECASE,
)


def _norm_text(item: dict[str, Any]) -> str:
    raw = f"{item.get('title') or ''} {item.get('desc') or ''} {item.get('domain') or ''} {item.get('source') or ''}"
    return re.sub(r"\s+", " ", raw.translate(_KHMER_DIGITS)).strip().lower()


def _word_in(text: str, marker: str) -> bool:
    """ASCII marker khớp theo ranh giới từ ("eba" không khớp "debate"); chữ khác khớp chuỗi con."""
    if marker.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(marker)}(?![a-z0-9])", text) is not None
    return marker in text


def _matched_concepts(text: str, markers: tuple[str, ...]) -> list[str]:
    hits: list[str] = []
    for m in markers:
        if len(m) <= 4 and m.isascii() and m.isalnum():
            if re.search(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", text):
                hits.append(m)
        elif m.isascii():
            if re.search(rf"(?<![a-z0-9]){re.escape(m)}(?:s|es|ed|d|ing|er|ers|n|ns)?(?![a-z0-9])", text):
                hits.append(m)
        elif m in text:
            hits.append(m)
    return hits


def evaluate_semantic_profile(item: dict[str, Any]) -> dict[str, Any]:
    """Compute independent Relevance, Importance, Concept Hits, and Critical Protection flags."""
    text = _norm_text(item)
    direct_hits = _matched_concepts(text, _DIRECT_CAMBODIA_CONCEPTS)
    finance_hits = _matched_concepts(text, _MULTILATERAL_FINANCE_CONCEPTS)
    border_hits = _matched_concepts(text, _BORDER_SECURITY_CONCEPTS)
    macro_hits = _matched_concepts(text, _TRADE_MACRO_CONCEPTS)
    crime_hits = _matched_concepts(text, _STRATEGIC_CRIME_CONCEPTS)
    noise_hits = _matched_concepts(text, _NOISE_MARKERS)

    is_official = bool(item.get("official")) or filter_rules.is_priority_economic_item(item)
    has_num = bool(_NUMBER_UNIT_RE.search(text))
    econ_cat = economic_audit.classify_economic_category(item)
    domain_cat = economic_audit.classify_domain_category(item)

    # Indirect regional/multilateral signal: e.g., loan/trade/border action linked to Cambodia/Thailand/Mekong
    indirect_cambodia = bool(
        not direct_hits
        and (
            (finance_hits and any(_word_in(text, w) for w in ("phnom penh", "mekong", "southeast asia", "khm", "អភិវឌ្ឍន៍", "campuchia")))
            or (border_hits and any(_word_in(text, w) for w in ("thailand", "thai", "ไทย", "ថៃ", "泰国", "mekong")))
            or (macro_hits and any(_word_in(text, w) for w in ("eba", "phnom penh", "garment", "customs", "mekong")))
        )
    )

    # Relevance score (0.0 .. 1.0)
    rel = 0.0
    if direct_hits:
        rel += 0.55 + min(0.30, 0.08 * len(direct_hits))
    elif indirect_cambodia:
        rel += 0.52
    if is_official:
        rel += 0.20
    if finance_hits or macro_hits or border_hits or crime_hits:
        rel += 0.15
    if noise_hits and not (direct_hits and (border_hits or finance_hits or macro_hits)):
        rel -= 0.45
    rel = round(max(0.0, min(1.0, rel)), 3)

    if direct_hits and (rel >= 0.65 or is_official):
        level = "A"
    elif rel >= 0.45 or indirect_cambodia:
        level = "B"
    else:
        level = "C"

    # Importance score (1 .. 5) independent of Cambodia centrality
    imp = 1
    if is_official:
        imp += 1
    if finance_hits or border_hits or econ_cat != "none":
        imp += 1
    if has_num or len(macro_hits) >= 2 or len(crime_hits) >= 1:
        imp += 1
    if (
        any(k in text for k in ("royal decree", "sub-decree", "ceasefire", "disburs", "approved", "gdp", "អនុក្រឹត្យ", "បទឈប់បាញ់"))
        or bool(re.search(r"\bsanctions?\b", text))
    ):
        imp += 1
    if noise_hits:
        imp = min(imp, 2)
    imp = max(1, min(5, imp))

    critical_protected = bool(
        (direct_hits or indirect_cambodia)
        and (
            is_official
            or (finance_hits and has_num)
            or (border_hits and len(border_hits) >= 2)
            or filter_rules.has_protected_news_signal(item)
            or filter_rules.has_strategic_env_or_resource_signal(item)
        )
    )

    concept_tags: list[str] = []
    if finance_hits:
        concept_tags.append("development_finance")
    if border_hits:
        concept_tags.append("border_security")
    if macro_hits or econ_cat != "none":
        concept_tags.append("economic_trade")
    if crime_hits:
        concept_tags.append("transnational_crime")

    return {
        "relevance_score": rel,
        "relevance_level": level,
        "importance_score": imp,
        "direct_hits": direct_hits[:8],
        "indirect_cambodia": indirect_cambodia,
        "concept_tags": concept_tags,
        "econ_category": econ_cat,
        "domain_category": domain_cat,
        "critical_protected": critical_protected,
        "noise_hits": noise_hits,
    }


def is_critical_protected(item: dict[str, Any]) -> bool:
    """True when semantic or deterministic signals indicate critical news that must not be dropped lightly."""
    return bool(evaluate_semantic_profile(item)["critical_protected"])


def _semantic_tokens(text: str) -> set[str]:
    return {
        t for t in re.findall(r"(?:[^\W_]|[\u1780-\u17ff\u0e00-\u0e7f]){2,}", unicodedata.normalize("NFC", text.lower()))
        if t not in {"the", "and", "for", "with", "cambodia", "campuchia", "news", "says"}
    }


def detect_new_information(item: dict[str, Any], prior_items: list[dict[str, Any]]) -> dict[str, Any]:
    """Determine whether an item brings new figures, stages, or concepts vs prior items."""
    text = _norm_text(item)
    tokens = _semantic_tokens(text)
    nums = set(_NUMBER_UNIT_RE.findall(text))
    best_overlap = 0.0
    matched_prior_id = ""
    has_novel_numbers = bool(nums)
    has_stage_transition = False

    for prev in prior_items:
        ptext = _norm_text(prev)
        ptokens = _semantic_tokens(ptext)
        if not tokens or not ptokens:
            continue
        jac = len(tokens & ptokens) / len(tokens | ptokens)
        if jac > best_overlap:
            best_overlap = jac
            matched_prior_id = str(prev.get("id") or "")
        if jac >= 0.45:
            pnums = set(_NUMBER_UNIT_RE.findall(ptext))
            if nums and nums == pnums:
                has_novel_numbers = False
            if economic_audit.has_substantive_stage_transition(item, str(prev.get("title") or "")) or economic_audit.has_material_update_delta(item, str(prev.get("title") or "")):
                has_stage_transition = True

    is_duplicate = best_overlap >= 0.72 and not has_novel_numbers and not has_stage_transition
    return {
        "is_new_information": not is_duplicate,
        "is_duplicate": is_duplicate,
        "max_similarity": round(best_overlap, 3),
        "matched_prior_id": matched_prior_id,
        "has_stage_transition": has_stage_transition,
    }


def route_filtering_decision(
    item: dict[str, Any],
    ai_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Route an item into KEEP, DROP, REVIEW, or FASTTRACK_CRITICAL using semantic + AI signals."""
    profile = evaluate_semantic_profile(item)
    if profile["critical_protected"] and (ai_result is None or not ai_result.get("ok")):
        return {
            "route": "FASTTRACK_CRITICAL" if ai_result is None else "REVIEW",
            "reason": "critical_protected_item",
            "profile": profile,
        }
    if ai_result is not None:
        ok = bool(ai_result.get("ok"))
        conf = str(ai_result.get("c") or "").lower()
        try:
            score = int(ai_result.get("s") or profile["importance_score"])
        except (TypeError, ValueError, OverflowError):
            score = int(profile["importance_score"])
        if ok and conf == "hi" and score >= 4:
            return {"route": "KEEP", "reason": "ai_high_conf_keep", "profile": profile}
        if not ok and conf == "hi" and not profile["critical_protected"] and profile["relevance_score"] < 0.55:
            return {"route": "DROP", "reason": "ai_high_conf_drop", "profile": profile}
        return {"route": "REVIEW", "reason": "uncertain_item_review", "profile": profile}

    if profile["noise_hits"] and profile["relevance_score"] < 0.3:
        return {"route": "DROP", "reason": "semantic_noise", "profile": profile}
    if profile["relevance_score"] >= 0.65 and profile["importance_score"] >= 3:
        return {"route": "KEEP", "reason": "semantic_high_relevance", "profile": profile}
    if profile["relevance_score"] >= 0.40:
        return {"route": "REVIEW", "reason": "semantic_uncertain_needs_ai", "profile": profile}
    return {"route": "DROP", "reason": "semantic_low_relevance", "profile": profile}

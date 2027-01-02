"""R&D-10 Cambodia Economic Intelligence: structured tracking, strict period separation, and change detection."""
from __future__ import annotations

import json
import re
import time
from typing import Any

import economic_audit
import filter_rules

CORE_ECONOMIC_AGENCIES: dict[str, dict[str, Any]] = {
    "MEF": {"domains": ("mef.gov.kh", "data.mef.gov.kh"), "channels": ("mefcambodia",), "cadence_days": 14},
    "GDCE": {"domains": ("stats.customs.gov.kh", "customs.gov.kh"), "channels": ("gdcecambodia",), "cadence_days": 45},
    "NBC": {"domains": ("nbc.gov.kh",), "channels": (), "cadence_days": 14},
    "CDC": {"domains": ("cdc.gov.kh",), "channels": ("cdc_cambodia",), "cadence_days": 14},
    "ADB": {"domains": ("adb.org",), "channels": (), "cadence_days": 30},
    "WB": {"domains": ("worldbank.org", "search.worldbank.org", "webapi.worldbank.org", "documents.worldbank.org"), "channels": (), "cadence_days": 30},
    "IMF": {"domains": ("imf.org",), "channels": (), "cadence_days": 60},
    "UN_COMTRADE": {"domains": ("comtradeapi.un.org", "comtradeplus.un.org"), "channels": (), "cadence_days": 90},
    "AIIB": {"domains": ("aiib.org",), "channels": (), "cadence_days": 60},
    "MOC": {"domains": ("moc.gov.kh",), "channels": ("mocnewsfeed",), "cadence_days": 21},
    "NIS": {"domains": ("nis.gov.kh",), "channels": (), "cadence_days": 45},
}

OFFICIAL_ECON_DOMAINS: tuple[str, ...] = tuple(
    d for spec in CORE_ECONOMIC_AGENCIES.values() for d in spec["domains"]
) + ("akp.gov.kh", "pressocm.gov.kh", "feeds.feedburner.com", "opendevelopmentcambodia.net")

_MONTH_NAMES = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_ROMAN_Q = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "1": 1, "2": 2, "3": 3, "4": 4}
_KHMER_DIGITS = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").translate(_KHMER_DIGITS)).strip()


def _domain_of(item: dict[str, Any]) -> str:
    dom = str(item.get("domain") or filter_rules.domain_of(str(item.get("real_link") or item.get("link") or ""))).lower()
    return dom.removeprefix("www.")


def identify_agency(item: dict[str, Any]) -> str:
    """Identify canonical economic agency from domain, link, or source metadata."""
    dom = _domain_of(item)
    link = str(item.get("real_link") or item.get("link") or "").lower()
    src = str(item.get("source") or "").lower()
    text = f"{item.get('title', '')} {src}".lower()
    for agency, spec in CORE_ECONOMIC_AGENCIES.items():
        if filter_rules.domain_in(dom, spec["domains"]):
            return agency
        if any(f"t.me/{ch}" in link or f"t.me/s/{ch}" in link for ch in spec["channels"]):
            return agency
    if "feedburner.com" in dom and ("adb" in link or "adb" in text):
        return "ADB"
    if "gdce" in src or "hải quan campuchia" in src:
        return "GDCE"
    if "world bank" in src or "ngân hàng thế giới" in src:
        return "WB"
    if "asian development bank" in src or re.search(r"\badb\b", src):
        return "ADB"
    if re.search(r"\b(?:mef|nbc|cdc|imf|aiib)\b", src):
        is_nbc_news = "nbc news" in text or "nbcnews.com" in dom
        is_us_cdc = (
            "cdc.gov" in dom
            or "centers for disease control" in text
            or bool(re.search(r"\bu\.?s\.?\s+cdc\b", text))
        )
        for code in ("MEF", "NBC", "CDC", "IMF", "AIIB"):
            if code == "NBC" and is_nbc_news:
                continue
            if code == "CDC" and is_us_cdc:
                continue
            if re.search(rf"\b{code.lower()}\b", src):
                return code
    if "akp.gov.kh" in dom:
        return "AKP"
    return "OTHER"


def parse_period_info(item: dict[str, Any]) -> dict[str, Any]:
    """Strictly separate monthly, YTD, quarterly, annual, and event-only periods."""
    title = _norm(item.get("title"))
    desc = _norm(item.get("desc"))
    text = f"{title} {desc}"
    low = text.lower()
    is_preliminary = any(w in low for w in ("tạm tính", "preliminary", "provisional", "estimate"))

    explicit_type = str(item.get("period_type") or "").strip().lower()
    explicit_period = str(item.get("data_period") or "").strip()
    if explicit_type in ("monthly", "quarterly", "ytd", "annual") and explicit_period:
        return {"period_type": explicit_type, "data_period": explicit_period, "is_preliminary": is_preliminary}

    # YTD cumulative multi-month reports (e.g. "11 months of 2026", "lũy kế 11 tháng 2026")
    # Exclude non-YTD comparative spans like "highest in 6 months" / "for 6 months" / "past 6 months".
    m_ytd = re.search(
        r"(?:\b|រយៈពេល\s*)([1-9]|1[0-2])\s*(?:months?|month|tháng|ខែ)(?:\s+(?:of|năm|ឆ្នាំ))?\s*(20\d{2})?",
        low,
    )
    if m_ytd and ("ytd" in low or "lũy kế" in low or "months" in low or "រយៈពេល" in low):
        prefix = low[:m_ytd.start()]
        is_explicit_ytd = any(k in low for k in ("ytd", "lũy kế", "រយៈពេល", "first "))
        is_comparative_span = bool(re.search(r"\b(?:in|for|over|past|last|within|after|before|next)\s+(?:the\s+)?(?:past\s+|last\s+)?$", prefix))
        if is_explicit_ytd or not is_comparative_span:
            month_num = int(m_ytd.group(1))
            m_year = re.search(r"\b(20\d{2})\b", low)
            year = m_ytd.group(2) or (m_year.group(1) if m_year else "")
            period = f"{year}-YTD-M{month_num:02d}" if year else f"YTD-M{month_num:02d}"
            return {"period_type": "ytd", "data_period": period, "is_preliminary": is_preliminary}

    # Explicit single month (e.g. "tháng 11/2026", "November 2026", "#2026-11")
    m_vi_month = re.search(r"tháng\s*(1[0-2]|[1-9])\s*[/\-]\s*(20\d{2})", low)
    if m_vi_month:
        return {
            "period_type": "monthly",
            "data_period": f"{m_vi_month.group(2)}-{int(m_vi_month.group(1)):02d}",
            "is_preliminary": is_preliminary,
        }
    m_en_month = re.search(
        r"\b(" + "|".join(_MONTH_NAMES) + r")\b[\s,]*(20\d{2})\b",
        low,
    )
    if m_en_month:
        mm = _MONTH_NAMES[m_en_month.group(1)]
        return {
            "period_type": "monthly",
            "data_period": f"{m_en_month.group(2)}-{mm:02d}",
            "is_preliminary": is_preliminary,
        }

    # Quarterly (e.g. "Q3 2026", "Q3/2026", "quý III/2026")
    m_q = re.search(r"\b(?:q([1-4])|quý\s*(i{1,3}|iv|[1-4]))[\s/\-]*(20\d{2})\b", low)
    if m_q:
        q_raw = (m_q.group(1) or m_q.group(2) or "").lower()
        q_num = _ROMAN_Q.get(q_raw, 0)
        if q_num:
            return {
                "period_type": "quarterly",
                "data_period": f"{m_q.group(3)}-Q{q_num}",
                "is_preliminary": is_preliminary,
            }

    # Annual (explicit year without month/quarter)
    m_yr = re.search(r"\b(20\d{2})\b", low)
    if m_yr and any(w in low for w in ("annual", "full-year", "full year", "năm", "gdp", "forecast", "outlook", "budget", "trade")):
        return {
            "period_type": "annual",
            "data_period": m_yr.group(1),
            "is_preliminary": is_preliminary,
        }

    return {"period_type": "event", "data_period": "", "is_preliminary": is_preliminary}


def _parse_decimal(raw: str) -> float | None:
    s = str(raw or "").strip().replace(" ", "")
    if not s:
        return None
    if "," in s and "." not in s:
        # "1,200" / "12,345,678": dấu phẩy ngăn cách hàng nghìn; "2,5" / "2,75": dấu phẩy thập phân
        if re.fullmatch(r"[+\-]?\d{1,3}(?:,\d{3})+", s):
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    elif "," in s and "." in s:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _extract_metrics(text: str) -> dict[str, float]:
    low = _norm(text).lower()
    metrics: dict[str, float] = {}

    _num_re = r"(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:[.,]\d+)?)"
    # GDCE / Comtrade structured trade values
    m_ex = re.search(rf"(?:xuất khẩu|exports?)\s*(?:đạt|reach(?:es|ed)?|rose to)?\s*{_num_re}\s*(?:tỷ|billion|bn)\s*usd", low)
    if m_ex:
        val = _parse_decimal(m_ex.group(1))
        if val is not None:
            metrics["exports_bn"] = val
    m_ex_chg = re.search(r"(?:xuất khẩu|exports?)[^;]{0,60}?\(([+\-]?\d+(?:[.,]\d+)?)%\s*(?:so cùng kỳ|yoy)?\)", low)
    if m_ex_chg:
        val = _parse_decimal(m_ex_chg.group(1))
        if val is not None:
            metrics["exports_yoy_pct"] = val

    m_im = re.search(rf"(?:nhập khẩu|imports?)\s*(?:đạt|reach(?:es|ed)?|rose to)?\s*{_num_re}\s*(?:tỷ|billion|bn)\s*usd", low)
    if m_im:
        val = _parse_decimal(m_im.group(1))
        if val is not None:
            metrics["imports_bn"] = val
    m_im_chg = re.search(r"(?:nhập khẩu|imports?)[^;]{0,60}?\(([+\-]?\d+(?:[.,]\d+)?)%\s*(?:so cùng kỳ|yoy)?\)", low)
    if m_im_chg:
        val = _parse_decimal(m_im_chg.group(1))
        if val is not None:
            metrics["imports_yoy_pct"] = val

    m_tot = re.search(rf"(?:tổng kim ngạch|total trade)\s*(?:đạt|reach(?:es|ed)?)?\s*{_num_re}\s*(?:tỷ|billion|bn)\s*usd", low)
    if m_tot:
        val = _parse_decimal(m_tot.group(1))
        if val is not None:
            metrics["total_trade_bn"] = val

    # USD amount in millions (loans, grants, FDI approvals)
    m_amt = re.search(rf"(?:\$|usd\s*){_num_re}\s*(billion|bn|million|mn|tỷ|triệu)\b", low)
    if not m_amt:
        m_amt = re.search(rf"{_num_re}\s*(tỷ|triệu)\s*usd\b", low)
    if m_amt:
        num = _parse_decimal(m_amt.group(1))
        unit = m_amt.group(2).lower()
        if num is not None:
            scale = 1000.0 if unit in ("billion", "bn", "tỷ") else 1.0
            metrics["amount_usd_m"] = round(num * scale, 2)

    # Headline percentage (GDP forecast, inflation, public debt ratio, policy rate)
    if "exports_yoy_pct" not in metrics and "imports_yoy_pct" not in metrics:
        m_pct = re.search(r"(?<![\d.,])([+\-]?)(\d+(?:[.,]\d+)?)\s*%", low)
        if m_pct:
            # dấu '-' sau chữ số là khoảng ("5-6%"), không phải số âm
            negative = m_pct.group(1) == "-" and not low[:m_pct.start()].rstrip()[-1:].isdigit()
            val = _parse_decimal(m_pct.group(2))
            if val is not None:
                metrics["pct_value"] = -val if negative else val

    return metrics


def _detect_indicator(item: dict[str, Any], econ_cat: str, period_type: str) -> str:
    text = f"{item.get('title', '')} {item.get('desc', '')}".lower()
    if econ_cat == "import_export" or "gdce" in str(item.get("source") or "").lower() or "comtrade" in text:
        return f"trade_{period_type}" if period_type in ("monthly", "quarterly", "ytd", "annual") else "trade_release"
    if any(w in text for w in ("public debt", "national debt", "debt-to-gdp", "nợ công", "បំណុលសាធារណៈ")):
        return "public_debt"
    if any(w in text for w in ("national budget", "budget law", "fiscal", "ngân sách", "ថវិកាជាតិ")):
        return "national_budget"
    if any(w in text for w in ("gdp", "growth forecast", "economic outlook", "economic update", "economic growth")):
        return "gdp_forecast"
    if econ_cat == "investment":
        return "fdi_approval"
    if econ_cat == "intl_finance":
        return "dev_finance"
    if any(w in text for w in ("exchange rate", "riel", "monetary policy", "reserve requirement", "bakong", "inflation", "lạm phát", "tỷ giá")):
        return "monetary_policy"
    if econ_cat == "trade":
        return "trade_policy"
    return "macro_general"


def _milestone_marker_in(low: str, marker: str) -> bool:
    """ASCII markers match whole words (with simple inflections); other scripts match substrings."""
    if not marker.isascii():
        return marker in low
    return bool(re.search(rf"(?<![a-z]){re.escape(marker)}(?:s|es|ed|d|ing)?(?![a-z])", low))


def _detect_milestone(text: str) -> str:
    low = text.lower()
    for milestone, markers in (
        ("disbursed", ("disburse", "disburses", "disbursed", "disbursement", "giải ngân")),
        ("signed", ("sign", "signs", "signed", "ký kết", "ចុះហត្ថលេខា")),
        ("approved", ("approve", "approves", "approved", "phê duyệt", "អនុម័ត")),
        ("revised", ("revise", "revises", "revised", "revision", "cut", "downgraded", "upgraded", "điều chỉnh", "កែសម្រួល")),
        ("policy_change", ("new policy", "new rate", "new tariff", "new law", "prakas", "sub-decree")),
        ("published", ("publish", "publishes", "published", "release", "releases", "công bố", "report", "statistics")),
    ):
        if any(_milestone_marker_in(low, m) for m in markers):
            return milestone
    return ""


def extract_economic_observation(item: dict[str, Any], now: float | None = None) -> dict[str, Any] | None:
    """Extract a normalized Cambodia economic observation or return None for non-economic items."""
    econ_cat = economic_audit.classify_economic_category(item)
    agency = identify_agency(item)
    if econ_cat == "none" and agency not in CORE_ECONOMIC_AGENCIES:
        return None
    title = _norm(item.get("title"))
    desc = _norm(item.get("desc"))
    period = parse_period_info(item)
    metrics = _extract_metrics(f"{title} {desc}")
    indicator = _detect_indicator(item, econ_cat, period["period_type"])
    obs: dict[str, Any] = {
        "item_id": str(item.get("id") or ""),
        "agency": agency,
        "econ_cat": econ_cat,
        "indicator": indicator,
        "period_type": period["period_type"],
        "data_period": period["data_period"],
        "is_preliminary": period["is_preliminary"],
        "metrics": metrics,
        "milestone": _detect_milestone(f"{title} {desc}"),
        "monthly_status": str(item.get("monthly_status") or ""),
        "official": bool(item.get("official")),
        "source_url": str(item.get("real_link") or item.get("link") or ""),
        "title": title[:200],
        "observed_at": float(now if now is not None else item.get("retrieved_at") or time.time()),
    }
    return obs


def _compute_deltas(prev_metrics: dict[str, float], curr_metrics: dict[str, float]) -> dict[str, float]:
    deltas: dict[str, float] = {}
    for key, curr_val in curr_metrics.items():
        if key not in prev_metrics:
            continue
        prev_val = prev_metrics[key]
        diff = round(curr_val - prev_val, 3)
        if diff != 0:
            deltas[f"{key}_delta"] = diff
            if prev_val and key.endswith("_bn"):
                deltas[f"{key}_pct_change"] = round((diff / prev_val) * 100.0, 2)
    return deltas


def detect_and_record_economic_change(
    store: dict[str, Any],
    item: dict[str, Any],
    now: float | None = None,
) -> dict[str, Any] | None:
    """Record an economic observation and detect period advancement, revisions, or milestone changes.

    Strictly partitions snapshots by `(agency, indicator, period_type)` so annual data never
    overwrites or substitutes for missing monthly observations.
    """
    obs = extract_economic_observation(item, now=now)
    if obs is None:
        return None
    bucket_key = f"{obs['agency']}:{obs['indicator']}:{obs['period_type']}"
    bucket = store.get(bucket_key)
    if not isinstance(bucket, dict):
        bucket = {"latest": None, "history": []}
        store[bucket_key] = bucket

    prev = bucket.get("latest")
    if not isinstance(prev, dict):
        change_type = "new_baseline"
        deltas: dict[str, float] = {}
    else:
        prev_period = str(prev.get("data_period") or "")
        curr_period = str(obs.get("data_period") or "")
        prev_metrics = prev.get("metrics") or {}
        curr_metrics = obs.get("metrics") or {}
        deltas = _compute_deltas(prev_metrics, curr_metrics)
        if curr_period and prev_period and curr_period != prev_period:
            change_type = "new_period"
        elif deltas:
            change_type = "value_updated"
        elif obs["milestone"] and obs["milestone"] != prev.get("milestone", ""):
            change_type = "milestone_progressed"
        elif obs.get("item_id") and obs["item_id"] != prev.get("item_id"):
            change_type = "new_report"
        else:
            change_type = "unchanged"

    result = {
        "bucket_key": bucket_key,
        "change_type": change_type,
        "deltas": deltas,
        "monthly_gap": obs["monthly_status"] == "NO_DATA",
        "observation": obs,
        "previous": prev,
    }
    if change_type != "unchanged":
        bucket["latest"] = obs
        history = bucket.setdefault("history", [])
        if not isinstance(history, list):
            history = []
            bucket["history"] = history
        history.append(obs)
        del history[:-6]
        if len(store) > 200:
            oldest_keys = sorted(
                store.keys(),
                key=lambda k: float(((store[k].get("latest") or {}) if isinstance(store[k], dict) else {}).get("observed_at") or 0),
            )[: len(store) - 200]
            for old_k in oldest_keys:
                store.pop(old_k, None)
    return result


def is_structured_economic_fasttrack(item: dict[str, Any]) -> bool:
    """AI-independent deterministic keep rule for confirmed official Cambodia economic releases."""
    if (
        filter_rules.is_image_only_item(item)
        or filter_rules.is_calendar_only_title(item)
        or filter_rules.is_clear_non_news_noise(item)
        or filter_rules.is_pure_courtesy_title(item)
        or filter_rules.is_out_of_scope_cambo_content(item)
        or filter_rules.is_routine_drug_enforcement(item)
        or filter_rules.is_routine_trafficking_rescue(item)
        or filter_rules.is_routine_scam_enforcement(item)
    ):
        return False
    dom = _domain_of(item)
    is_econ_official = bool(item.get("official")) or filter_rules.domain_in(dom, OFFICIAL_ECON_DOMAINS)
    if not is_econ_official:
        return False
    text = " ".join(str(item.get(k) or "") for k in ("title", "desc", "source", "domain", "link")).casefold()
    has_cambodia = (
        bool(re.search(r"(?<![a-z0-9])(?:cambodia|cambodian|campuchia|khmer)(?![a-z0-9])", text))
        or any(marker in text for marker in ("កម្ពុជា", "กัมพูชา", "เขมร", "柬埔寨"))
        or dom.endswith((".gov.kh", ".org.kh"))
    )
    if not has_cambodia:
        return False
    has_non_kh = any(
        re.search(rf"(?<![a-z0-9]){re.escape(country)}(?![a-z0-9])", text)
        for country in filter_rules._NON_CAMBODIA_COUNTRY_MARKERS
    )
    if has_non_kh and not dom.endswith(".gov.kh"):
        return False
    obs = extract_economic_observation(item)
    if obs is None or obs["econ_cat"] == "none":
        return False
    return filter_rules.is_priority_economic_item(item) or bool(obs["metrics"] or obs["data_period"] or obs["milestone"])


def assess_economic_source_gaps(
    snapshots: dict[str, Any],
    health_state: dict[str, dict[str, Any]] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Summarize freshness and missing-period gaps across core Cambodia economic agencies."""
    ts_now = float(now if now is not None else time.time())
    agency_summary: dict[str, dict[str, Any]] = {}
    alerts: list[str] = []
    for agency, spec in CORE_ECONOMIC_AGENCIES.items():
        matching = [
            row["latest"]
            for key, row in (snapshots or {}).items()
            if isinstance(row, dict)
            and key.startswith(f"{agency}:")
            and isinstance(row.get("latest"), dict)
        ]
        latest = max(matching, key=lambda o: float(o.get("observed_at") or 0), default=None)
        stale_limit = spec["cadence_days"] * 86400
        age_sec = (ts_now - float(latest.get("observed_at") or 0)) if latest else None
        monthly_gap = any(o.get("monthly_status") == "NO_DATA" for o in matching)
        status = "missing"
        if latest is not None:
            status = "stale" if (age_sec is not None and age_sec > stale_limit) else "active"
        if monthly_gap:
            alerts.append(f"{agency}: monthly data unavailable (NO_DATA); annual kept separate")
        elif status == "stale":
            alerts.append(f"{agency}: economic snapshot stale (>{spec['cadence_days']}d)")
        agency_summary[agency] = {
            "status": status,
            "periods": sorted({f"{o.get('period_type')}:{o.get('data_period')}" for o in matching if o.get("data_period")}),
            "monthly_gap": monthly_gap,
            "last_observed_at": latest.get("observed_at") if latest else None,
        }
    return {
        "agencies": agency_summary,
        "alerts": alerts,
        "tracked_buckets": len(snapshots or {}),
    }


def extract_project_ref(item: dict[str, Any], obs: dict[str, Any]) -> str:
    """Derive a stable project/loan reference key so approvals, signings, and disbursements link together."""
    text = f"{item.get('title', '')} {item.get('desc', '')}".lower()
    m_code = re.search(r"\b(?:loan|grant|project|qip|adb|wb)[-\s#:/]*([a-z0-9]{3,12})\b", text)
    if m_code and any(ch.isdigit() for ch in m_code.group(1)):
        return f"{obs['agency']}:{m_code.group(1).upper()}"
    sector = next(
        (s for s in ("water", "road", "railway", "port", "energy", "power", "grid", "health", "education", "agriculture", "canal", "irrigation")
         if re.search(rf"\b{s}\b", text)),
        "",
    )
    amt = obs.get("metrics", {}).get("amount_usd_m")
    if obs["econ_cat"] in ("intl_finance", "investment") and (sector or amt):
        amt_tag = f"{round(amt)}m" if amt else "na"
        return f"{obs['agency']}:{sector or obs['indicator']}:{amt_tag}"
    return ""


class EconomicIntelligencePlatform:
    """GĐ 8 Long-term SQLite-backed Economic Intelligence Platform (no 180d/200-bucket truncation)."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def record_observation(
        self,
        item: dict[str, Any],
        *,
        article_id: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        obs = extract_economic_observation(item, now=now)
        if obs is None:
            return None
        proj_ref = extract_project_ref(item, obs)
        import hashlib as _hashlib
        item_fp = _hashlib.sha1(f"{obs['item_id']}|{article_id or ''}".encode()).hexdigest()[:12]
        obs_id = f"econ_{obs['agency']}_{obs['indicator']}_{obs['period_type']}_{obs['data_period'] or int(obs['observed_at'])}_{item_fp}"

        with self.db._lock:
            prev_row = self.db.conn.execute(
                """
                SELECT * FROM econ_observation
                WHERE agency = ? AND indicator = ? AND period_type = ?
                ORDER BY observed_at DESC LIMIT 1
                """,
                (obs["agency"], obs["indicator"], obs["period_type"]),
            ).fetchone()
            self.db.conn.execute(
                """
                INSERT OR REPLACE INTO econ_observation(
                    obs_id, agency, indicator, period_type, data_period,
                    project_ref, milestone, metrics_json, article_id, observed_at, is_preliminary
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    obs_id, obs["agency"], obs["indicator"], obs["period_type"],
                    obs["data_period"], proj_ref, obs["milestone"],
                    json.dumps(obs["metrics"], ensure_ascii=False),
                    article_id, obs["observed_at"], 1 if obs["is_preliminary"] else 0,
                ),
            )
            self.db.conn.commit()

        deltas = {}
        if prev_row:
            try:
                prev_metrics = json.loads(prev_row["metrics_json"] or "{}")
                curr_metrics = dict(obs["metrics"])
                if obs["indicator"] == "macro_general":   # % ở bucket này là các đại lượng khác nhau
                    curr_metrics.pop("pct_value", None)
                deltas = _compute_deltas(prev_metrics, curr_metrics)
            except (ValueError, TypeError):
                deltas = {}
        return {
            "obs_id": obs_id,
            "agency": obs["agency"],
            "indicator": obs["indicator"],
            "period_type": obs["period_type"],
            "data_period": obs["data_period"],
            "project_ref": proj_ref,
            "milestone": obs["milestone"],
            "metrics": obs["metrics"],
            "deltas": deltas,
        }

    def get_project_lifecycle(self, project_ref: str) -> list[dict[str, Any]]:
        """Track a loan or investment project across proposed -> approved -> signed -> disbursed."""
        with self.db._lock:
            rows = self.db.conn.execute(
                """
                SELECT eo.*, a.title AS article_title, a.canonical_url
                FROM econ_observation eo
                LEFT JOIN article a ON a.article_id = eo.article_id
                WHERE eo.project_ref = ?
                ORDER BY eo.observed_at ASC
                """,
                (project_ref,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
            out.append(d)
        return out

    def compare_series(self, agency: str, indicator: str, period_type: str = "monthly") -> dict[str, Any]:
        """Compare current period vs prior period (MoM/YoY/forecast revision) over full stored history."""
        with self.db._lock:
            rows = self.db.conn.execute(
                """
                SELECT * FROM econ_observation
                WHERE agency = ? AND indicator = ? AND period_type = ?
                ORDER BY data_period ASC, observed_at ASC
                """,
                (agency, indicator, period_type),
            ).fetchall()
        points = []
        for r in rows:
            d = dict(r)
            d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
            points.append(d)
        if len(points) < 2:
            return {"agency": agency, "indicator": indicator, "period_type": period_type, "count": len(points), "points": points, "latest_deltas": {}}
        latest = points[-1]
        prev = points[-2]
        return {
            "agency": agency,
            "indicator": indicator,
            "period_type": period_type,
            "count": len(points),
            "latest_period": latest["data_period"],
            "previous_period": prev["data_period"],
            "latest_deltas": _compute_deltas(prev["metrics"], latest["metrics"]),
            "points": points,
        }

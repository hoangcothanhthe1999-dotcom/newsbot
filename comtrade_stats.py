"""UN Comtrade Cambodia Trade Statistics fetcher (free public preview API).

Note: Live verification (2026-12-13) confirmed Cambodia (reporterCode=116) publishes
annual HS TOTAL records (C/A/HS), while monthly (C/M/HS) currently returns 0 records
(monthly_status="NO_DATA"). This module never fabricates or substitutes monthly data;
it explicitly labels annual records with period_type="annual", data_period, and
separate published_at vs retrieved_at timestamps.
"""
from __future__ import annotations

import hashlib
import time
from typing import Any

import item_time

HOST = "comtradeapi.un.org"
API_URL = (
    "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
    "?reporterCode=116&partnerCode=0&cmdCode=TOTAL&partner2Code=0&motCode=0&customsCode=C00&maxRecords=10"
)
PORTAL_URL = "https://comtradeplus.un.org/"


def is_comtrade_api(url: str) -> bool:
    return HOST in (url or "") and "/public/v1/preview/" in (url or "")


def _usd_bn(usd_val: float) -> str:
    return f"{usd_val / 1_000_000_000:.2f}".replace(".", ",")


def _is_canonical_total_row(row: dict[str, Any]) -> bool:
    """Guard against double-counting sub-breakdowns (only accept World/All-MOT/C00/TOTAL)."""
    if row.get("partnerCode") not in (None, 0, "0"):
        return False
    if row.get("partner2Code") not in (None, 0, "0"):
        return False
    if row.get("motCode") not in (None, 0, "0"):
        return False
    if row.get("customsCode") not in (None, "C00"):
        return False
    return row.get("cmdCode") in (None, "TOTAL")


def parse_records(
    payload: dict[str, Any],
    source_name: str = "UN Comtrade (Campuchia)",
    *,
    period_type: str = "annual",
    monthly_status: str = "NO_DATA",
) -> list[dict[str, Any]]:
    """Aggregate UN Comtrade TOTAL rows by period into Newsbot items (newest period first).

    Flow codes in UN Comtrade:
      - ``X``: Exports (USD)
      - ``M``: Imports (USD)
      - ``RM``: Re-imports (excluded from total trade sum to avoid double counting)
    """
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        return []

    by_period: dict[str, dict[str, float]] = {}
    for row in rows:
        if not isinstance(row, dict) or not _is_canonical_total_row(row):
            continue
        period = str(row.get("period") or "").strip()
        flow = str(row.get("flowCode") or "").strip().upper()
        val = row.get("primaryValue")
        if not period or flow not in ("X", "M") or not isinstance(val, (int, float)):
            continue
        slot = by_period.setdefault(period, {})
        # Keep a single canonical value per (period, flowCode); never sum duplicates.
        slot.setdefault(flow, float(val))

    if not by_period:
        return []

    now = time.time()
    newest = max(by_period.keys())
    slot = by_period[newest]
    parts: list[str] = []
    if "X" in slot:
        parts.append(f"xuất khẩu {_usd_bn(slot['X'])} tỷ USD")
    if "M" in slot:
        parts.append(f"nhập khẩu {_usd_bn(slot['M'])} tỷ USD")
    if not parts:
        return []

    total = slot.get("X", 0.0) + slot.get("M", 0.0)
    if "X" in slot and "M" in slot:
        parts.append(f"tổng kim ngạch {_usd_bn(total)} tỷ USD")

    period_label = "tháng" if period_type == "monthly" else "năm"
    title = f"UN Comtrade công bố số liệu thương mại {period_label} {newest} của Campuchia: " + "; ".join(parts)
    link = f"{PORTAL_URL}#cambodia-{period_type}-{newest}"
    desc = (
        f"Nguồn: UN Comtrade Public Preview API (period_type={period_type}, data_period={newest}, "
        f"monthly_status={monthly_status}, currency=USD, retrieved_at={int(now)})."
    )
    it: dict[str, Any] = {
        "id": hashlib.sha1(link.encode("utf-8")).hexdigest()[:16],
        "title": title,
        "link": PORTAL_URL,
        "desc": desc,
        "source": source_name,
        "domain": HOST,
        "gnews": False,
        "vn": False,
        "lang": "en",
        "official": True,
        "period_type": period_type,
        "data_period": newest,
        "monthly_status": monthly_status,
        "retrieved_at": now,
    }
    item_time.stamp_feed_entry(it, None, None, now)
    return [it]


def fetch_items(http_get: Any, url: str = API_URL, source_name: str = "UN Comtrade (Campuchia)") -> list[dict[str, Any]]:
    """Fetch Cambodia TOTAL trade statistics from UN Comtrade public preview API."""
    r = http_get(url, timeout=20, headers={"Accept": "application/json"})
    r.raise_for_status()
    return parse_records(r.json(), source_name=source_name, period_type="annual", monthly_status="NO_DATA")

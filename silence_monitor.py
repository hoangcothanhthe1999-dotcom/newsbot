"""Silence & Anomaly Monitor for strategic NewsBot sources."""
from __future__ import annotations

import time
from typing import Any

_STRATEGIC_MARKERS = (
    ".gov.kh",
    "mef",
    "customs",
    "mfaic",
    "mod.gov",
    "nbc.gov",
    "cdc.gov",
    "akp.gov",
    "apminebanconvention",
    "icj-cij",
    "pca-cpa",
    "itlos",
    "un.org/depts/los",
)


def _is_strategic_source(source_key: str) -> bool:
    low = (source_key or "").lower()
    return any(marker in low for marker in _STRATEGIC_MARKERS)


def detect_silent_sources(
    health_state: dict[str, Any],
    *,
    now: float | None = None,
    strategic_only: bool = True,
    min_silence_hours: float = 48.0,
) -> list[dict[str, Any]]:
    """Detect sources that stopped succeeding or went silent beyond threshold."""
    if not isinstance(health_state, dict):
        return []
    ts_now = float(now if now is not None else time.time())
    threshold_sec = float(min_silence_hours) * 3600.0
    alerts: list[dict[str, Any]] = []

    for key, rec in health_state.items():
        if not isinstance(key, str) or not isinstance(rec, dict):
            continue
        if strategic_only and not _is_strategic_source(key):
            continue
        try:
            last_ok = float(rec.get("last_ok") or 0)
        except (TypeError, ValueError, OverflowError):
            last_ok = 0.0
        last_status = str(rec.get("last_status") or "")
        # bot.py health records count consecutive failures under "fail" (reset by mark_ok).
        try:
            errs = int(rec.get("err_streak") or rec.get("consecutive_errors") or rec.get("fail") or 0)
        except (TypeError, ValueError, OverflowError):
            errs = 0
        if last_ok <= 0:
            if errs < 3:
                continue
            silent_hours = None
        else:
            silence_sec = ts_now - last_ok
            if silence_sec < threshold_sec:
                continue
            silent_hours = round(silence_sec / 3600.0, 1)

        alerts.append({
            "source_key": key,
            "silent_hours": silent_hours,
            "last_status": last_status or "unknown",
            "err_streak": errs,
            "error": str(rec.get("err") or "")[:120],
        })

    alerts.sort(key=lambda a: (a["silent_hours"] is None, -(a["silent_hours"] or 0), -a["err_streak"]))
    return alerts


def format_silence_report(alerts: list[dict[str, Any]], *, min_silence_hours: float = 48.0) -> str:
    """Format silence anomaly alerts into a concise Telegram-safe summary."""
    if not alerts:
        return f"Không phát hiện nguồn chiến lược nào im lặng quá {int(min_silence_hours)} giờ."
    lines = [f"Cảnh báo nguồn chiến lược im lặng (> {int(min_silence_hours)}h):"]
    for idx, item in enumerate(alerts[:12], 1):
        hrs = f"{item['silent_hours']}h" if item["silent_hours"] is not None else "chưa từng OK"
        err_part = f" | err={item['error']}" if item["error"] else ""
        lines.append(f"{idx}. {item['source_key']} — {hrs} (status={item['last_status']}, streak={item['err_streak']}{err_part})")
    return "\n".join(lines)

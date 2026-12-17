"""Forward OSINT Lookahead Calendar built from dynamic_watchlist and recurring cycles."""
from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any


def _recurring_cambodia_milestones(now_dt: datetime, horizon_days: int) -> list[dict[str, Any]]:
    """Compute upcoming recurring Cambodia macro/statistical release windows."""
    end_dt = now_dt + timedelta(days=horizon_days)
    milestones: list[dict[str, Any]] = []

    # GDCE monthly trade statistics typically publish around the 10th-15th of each month.
    for month_offset in (0, 1):
        year = now_dt.year + (now_dt.month - 1 + month_offset) // 12
        month = (now_dt.month - 1 + month_offset) % 12 + 1
        gdce_dt = datetime(year, month, 12, 9, 0, tzinfo=UTC)
        if gdce_dt <= end_dt and now_dt <= gdce_dt + timedelta(days=3):   # gồm cửa sổ đang diễn ra
            milestones.append({
                "title": f"GDCE Monthly Trade Statistics ({year}-{month:02d} window)",
                "institution_id": "KH_GDCE",
                "url": "https://stats.customs.gov.kh/en",
                "event_start_ts": gdce_dt.timestamp(),
                "event_end_ts": (gdce_dt + timedelta(days=3)).timestamp(),
                "status": "recurring_window",
            })
    return milestones


def build_forward_lookahead(
    state: dict[str, Any],
    *,
    now: float | None = None,
    horizon_days: int = 7,
) -> list[dict[str, Any]]:
    """Collect active and upcoming events within [now, now + horizon_days]."""
    ts_now = float(now if now is not None else time.time())
    horizon_end = ts_now + horizon_days * 86400.0
    entries: list[dict[str, Any]] = []

    watchlist = state.get("dynamic_watchlist")
    if isinstance(watchlist, dict):
        for url, rec in watchlist.items():
            if not isinstance(rec, dict):
                continue
            start_raw = rec.get("event_start_ts")
            end_raw = rec.get("event_end_ts")
            if start_raw is None:
                continue
            try:
                start_ts = float(start_raw)
                end_ts = float(end_raw) if end_raw is not None else start_ts
            except (TypeError, ValueError):
                continue
            ongoing = start_ts <= ts_now <= end_ts
            upcoming = ts_now < start_ts <= horizon_end
            if not (ongoing or upcoming):
                continue
            entries.append({
                "title": str(rec.get("reason_title") or rec.get("source_name") or url),
                "institution_id": str(rec.get("institution_id") or "WATCHLIST"),
                "url": str(rec.get("url") or url),
                "event_start_ts": start_ts,
                "event_end_ts": end_ts,
                "status": "ongoing" if ongoing else "upcoming",
            })

    now_dt = datetime.fromtimestamp(ts_now, tz=UTC)
    entries.extend(_recurring_cambodia_milestones(now_dt, horizon_days))
    entries.sort(key=lambda e: float(e.get("event_start_ts") or 0))
    return entries


def format_lookahead_text(entries: list[dict[str, Any]], *, horizon_days: int = 7) -> str:
    """Format lookahead events into a concise human-readable briefing."""
    if not entries:
        return f"Không có sự kiện hoặc mốc công bố nào được ghi nhận trong {horizon_days} ngày tới."
    lines = [f"Lịch đón đầu OSINT ({horizon_days} ngày tới):"]
    for idx, entry in enumerate(entries[:12], 1):
        dt_str = datetime.fromtimestamp(float(entry["event_start_ts"]), tz=UTC).strftime("%Y-%m-%d")
        tag = "ĐANG DIỄN RA" if entry.get("status") == "ongoing" else entry.get("status", "upcoming").upper()
        lines.append(
            f"{idx}. [{tag}] {dt_str} | {entry['institution_id']} — {entry['title']}\n   {entry['url']}"
        )
    return "\n".join(lines)

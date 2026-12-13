"""End-to-end latency telemetry for Newsbot (Foundation v1.0).

Measures real elapsed time from article publication/discovery to Telegram delivery
without fabricating timestamps when a source does not provide publication time.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any


def _valid_ts(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    fval = float(val)
    if not math.isfinite(fval) or fval <= 0:
        return None
    return fval


def compute_item_latency(
    item: dict[str, Any],
    *,
    sent_at: float | None = None,
) -> dict[str, float | None]:
    """Compute non-negative stage latencies (seconds) for one delivered item."""
    send_ts = _valid_ts(sent_at) or time.time()
    pub_ts = _valid_ts(item.get("published_at"))
    if pub_ts is None and item.get("time_basis") in ("published", "exact"):
        pub_ts = _valid_ts(item.get("ts"))
    disc_ts = _valid_ts(item.get("discovered_at")) or _valid_ts(item.get("fetched_at"))

    pub_to_send = round(max(0.0, send_ts - pub_ts), 2) if pub_ts is not None else None
    pub_to_fetch = (
        round(max(0.0, disc_ts - pub_ts), 2)
        if (pub_ts is not None and disc_ts is not None)
        else None
    )
    fetch_to_send = round(max(0.0, send_ts - disc_ts), 2) if disc_ts is not None else None
    return {
        "publish_to_send_sec": pub_to_send,
        "publish_to_fetch_sec": pub_to_fetch,
        "fetch_to_send_sec": fetch_to_send,
    }


def _percentile(sorted_vals: list[float], pct: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    idx = (len(sorted_vals) - 1) * pct
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(sorted_vals[lo], 2)
    frac = idx - lo
    return round(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac, 2)


class LatencyTracker:
    """Bounded, thread-safe latency accumulator for session RUNSUM reporting."""

    def __init__(self, max_samples: int = 2000) -> None:
        self._lock = threading.Lock()
        self._max_samples = max(10, int(max_samples))
        self._pub_to_send: list[float] = []
        self._fetch_to_send: list[float] = []
        self._total_recorded = 0

    def reset(self) -> None:
        with self._lock:
            self._pub_to_send.clear()
            self._fetch_to_send.clear()
            self._total_recorded = 0

    def record(self, item: dict[str, Any], *, sent_at: float | None = None) -> dict[str, float | None]:
        metrics = compute_item_latency(item, sent_at=sent_at)
        with self._lock:
            self._total_recorded += 1
            p2s = metrics["publish_to_send_sec"]
            if p2s is not None:
                self._pub_to_send.append(p2s)
                if len(self._pub_to_send) > self._max_samples:
                    del self._pub_to_send[: len(self._pub_to_send) - self._max_samples]
            f2s = metrics["fetch_to_send_sec"]
            if f2s is not None:
                self._fetch_to_send.append(f2s)
                if len(self._fetch_to_send) > self._max_samples:
                    del self._fetch_to_send[: len(self._fetch_to_send) - self._max_samples]
        return metrics

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            p2s = sorted(self._pub_to_send)
            f2s = sorted(self._fetch_to_send)
            total = self._total_recorded
        return {
            "delivered_count": total,
            "pub_to_send_count": len(p2s),
            "p50_sec": _percentile(p2s, 0.50),
            "p95_sec": _percentile(p2s, 0.95),
            "max_sec": round(p2s[-1], 2) if p2s else None,
            "fetch_to_send_count": len(f2s),
            "fetch_to_send_p50_sec": _percentile(f2s, 0.50),
            "fetch_to_send_p95_sec": _percentile(f2s, 0.95),
        }

#!/usr/bin/env python3
"""Canary kiểm tra sống cho 4 đầu mối chính thức của World Bank và ADB.

Chạy trong kiểm chứng hằng ngày (08:30 VN / 21:00 VN) để phát hiện sớm:
- Lỗi HTTP / timeout / chặn mạng
- Đổi schema JSON/RSS (trả 0 bài)
- Đóng băng nội dung (HTTP 200 nhưng không có bài mới quá ngưỡng ngày)
"""
from __future__ import annotations

import calendar
import datetime
import pathlib
import sys
import time
from typing import Any

import feedparser
import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import item_time
import silence_monitor
import wb_news

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NewsBot-Canary/1.0)"}


def _req(method: str, url: str, **kw: Any) -> requests.Response:
    hdrs = dict(HEADERS)
    extra = kw.pop("headers", None)
    if isinstance(extra, dict):
        hdrs.update(extra)
    return requests.request(method, url, headers=hdrs, **kw)


def _check_wb(url: str, label: str, max_days: float) -> tuple[bool, str]:
    try:
        items = wb_news.fetch_items(
            lambda u, **kw: _req("GET", u, **kw),
            url=url,
            source_name=label,
            http_post=lambda u, **kw: _req("POST", u, **kw),
        )
    except Exception as exc:
        return False, f"FAIL {label}: {type(exc).__name__}: {exc}"
    if not items:
        return False, f"FAIL {label}: 0 items (schema change or empty payload)"
    latest = max((float(it.get("published_at") or 0) for it in items), default=0.0)
    if latest <= 0:
        return False, f"FAIL {label}: {len(items)} items but missing valid timestamps"
    age_days = (time.time() - latest) / 86400.0
    iso = datetime.datetime.fromtimestamp(latest, tz=datetime.timezone.utc).strftime("%Y-%m-%d")
    if age_days > max_days:
        return False, f"FAIL {label}: CONTENT FROZEN ({age_days:.1f}d > {max_days:.0f}d, latest={iso})"
    return True, f"PASS {label}: {len(items)} items, latest={iso} ({age_days:.1f}d)"


def _check_rss(url: str, label: str, max_days: float) -> tuple[bool, str]:
    try:
        resp = _req("GET", url, timeout=20)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
        entries: list[Any] = list(getattr(parsed, "entries", []) or [])
    except Exception as exc:
        return False, f"FAIL {label}: {type(exc).__name__}: {exc}"
    if not entries:
        return False, f"FAIL {label}: 0 entries"
    now = time.time()
    latest = 0.0
    for entry in entries:
        it: dict[str, Any] = {}
        raw = entry.get("published") or entry.get("updated") or ""
        pp = entry.get("published_parsed") or entry.get("updated_parsed")
        parsed_ts = float(calendar.timegm(pp)) if isinstance(pp, time.struct_time) else None
        item_time.stamp_feed_entry(it, raw, parsed_ts, now)
        ts = float(it.get("published_at") or 0)
        if ts <= 0 and it.get("time_basis") != "discovered":
            ts = float(it.get("effective_published_at") or 0)
        latest = max(latest, ts)
    if latest <= 0:
        return False, f"FAIL {label}: {len(entries)} entries but missing valid timestamps"
    age_days = (now - latest) / 86400.0
    iso = datetime.datetime.fromtimestamp(latest, tz=datetime.timezone.utc).strftime("%Y-%m-%d")
    if age_days > max_days:
        return False, f"FAIL {label}: CONTENT FROZEN ({age_days:.1f}d > {max_days:.0f}d, latest={iso})"
    return True, f"PASS {label}: {len(entries)} entries, latest={iso} ({age_days:.1f}d)"


def main() -> int:
    targets = [
        ("wb", wb_news.AEM_API_URL, "WB AEM News (Cambodia)", 45.0),
        ("wb", wb_news.WDS_API_URL, "WB WDS v3 Reports (Cambodia)", 90.0),
        ("rss", "https://feeds.feedburner.com/adb_news", "ADB News RSS", 30.0),
        ("rss", "https://feeds.feedburner.com/adb_publications", "ADB Publications RSS", 30.0),
    ]
    all_ok = True
    for kind, url, label, default_days in targets:
        max_days = silence_monitor._content_freeze_days("src:" + url) or default_days
        ok, msg = _check_wb(url, label, max_days) if kind == "wb" else _check_rss(url, label, max_days)
        print(msg)
        if not ok:
            all_ok = False
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Phép đo chất lượng hằng ngày trên tin ĐÃ GỬI (22/12, Boss duyệt sửa tận gốc cũ/rác/trùng). Không gọi AI, không gọi mạng.

Đọc state.json rồi đếm những lỗi máy tự xác định được, để lỗi tái phát là lộ ngay, không chờ người soát:
- cũ: ngày sự việc ở câu mở đầu của tóm tắt cũ hơn hôm qua so với ngày gửi (luật Boss 18/12);
- trùng link: cùng một đường dẫn (bỏ tham số) được gửi hơn một lần;
- trùng sự kiện: tin mà bot tự chấm "same" sau khi đã gửi;
- thiếu tóm tắt: cổng cuối chỉ thấy tiêu đề (chỉ thông tin, không báo động).
Rác cần người hoặc AI đọc nên không đo ở đây; xem tác vụ soát 16:10.

Dùng: python quality_metrics.py --state state.json [--day 2026-12-22]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

import event_age

VN = timezone(timedelta(hours=7))
DUP_LOOKBACK_SEC = 72 * 3600
WINDOW_HOUR = 21      # khớp daily_alert.report_day: cửa sổ 21:00 hôm trước -> 21:00 ngày báo cáo


def window(day: str) -> tuple[float, float]:
    end = datetime.strptime(day, "%Y-%m-%d").replace(hour=WINDOW_HOUR, tzinfo=VN)
    return (end - timedelta(days=1)).timestamp(), end.timestamp()


_TRACKING_RE = re.compile(r"^(?:utm_\w+|fbclid|gclid|mc_cid|mc_eid|ref|ref_src|oc)$", re.IGNORECASE)


def link_key(link) -> str:
    """Đường dẫn bỏ tham số theo dõi; giữ tham số nhận diện bài (youtube watch?v=, ?id=)."""
    parts = urlsplit(str(link or "").strip())
    query = sorted((k, v) for k, v in parse_qsl(parts.query) if not _TRACKING_RE.match(k))
    base = f"{parts.netloc}{parts.path}".rstrip("/").casefold()
    return base + ("?" + urlencode(query) if query else "")


def _sent_at(item) -> float | None:
    times = [v for v in (item.get("to") or {}).values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return min(times) if times else None


def measure(state: dict, start: float, end: float) -> dict:
    """Trả {"sent": n, "stale": [...], "dup_link": [...], "dup_event": [...], "no_summary": n}; mỗi phần tử là tin."""
    rows = []
    for item in (state.get("items") or {}).values():
        at = _sent_at(item) if isinstance(item, dict) else None
        if at is not None:
            rows.append((at, item))
    rows.sort(key=lambda r: r[0])
    out: dict = {"sent": 0, "stale": [], "dup_link": [], "dup_event": [], "no_summary": 0}
    last_link: dict[str, float] = {}
    for at, item in rows:
        key = link_key(item.get("link"))
        prev = last_link.get(key)
        if key:
            last_link[key] = at
        if not start < at <= end:
            continue
        out["sent"] += 1
        today = datetime.fromtimestamp(at, VN).date()
        if event_age.is_old(event_age.summary_lead_date(item.get("summary"), today), today):
            out["stale"].append(item)
        if key and prev is not None and at - prev < DUP_LOOKBACK_SEC:
            out["dup_link"].append(item)
        if any(isinstance(v, dict) and v.get("v") == "same" for v in (item.get("ev") or {}).values()):
            out["dup_event"].append(item)
        if not str(item.get("summary") or "").strip():
            out["no_summary"] += 1
    return out


def _title(item) -> str:
    return " ".join(str(item.get("title_vi") or item.get("title") or "?").split())[:70]


def report_lines(m: dict) -> list[str]:
    """Dòng báo cáo; 🔴 thì daily_alert nhắn Telegram cho chủ bot."""
    n = m["sent"]
    counts = (f"cũ {len(m['stale'])}, trùng link {len(m['dup_link'])}, "
              f"trùng sự kiện {len(m['dup_event'])}, thiếu tóm tắt {m['no_summary']}")
    out = [f"ℹ Chất lượng {n} tin đã gửi: {counts}"]
    if m["stale"]:
        out.append(f"🔴 {len(m['stale'])} tin CŨ đã gửi, ví dụ: {_title(m['stale'][0])}")
    if m["dup_link"]:
        out.append(f"🔴 {len(m['dup_link'])} tin TRÙNG LINK đã gửi, ví dụ: {_title(m['dup_link'][0])}")
    if n and len(m["dup_event"]) / n > 0.03:
        out.append(f"🔴 Trùng sự kiện {len(m['dup_event'])}/{n} tin (đích ≤3%), ví dụ: {_title(m['dup_event'][0])}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", required=True)
    ap.add_argument("--day", default=datetime.now(VN).strftime("%Y-%m-%d"))
    a = ap.parse_args(argv)
    with open(a.state, encoding="utf-8") as f:
        state = json.load(f)
    print("\n".join(report_lines(measure(state, *window(a.day)))))
    return 0


if __name__ == "__main__":
    sys.exit(main())

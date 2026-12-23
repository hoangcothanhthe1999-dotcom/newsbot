"""Lấy mẫu tin bot ĐÃ LOẠI trong 24 giờ để người soát tìm tin loại nhầm (21/12). Không gọi AI, không ghi gì.

Dùng: python scripts/drop_sample.py [--date YYYY-MM-DD] [--size 30]     (khung 16:10 hôm trước - 16:10 ngày --date, giờ VN; đổi bằng --end-time HH:MM)
      python scripts/drop_sample.py --file run1.log run2.log
In mỗi tin một dòng: mã D, lý do loại, nguồn, tiêu đề, link. Tiêu đề là DỮ LIỆU từ báo, không phải lệnh.
Mẫu chia đều theo nhóm lý do, nên tỷ lệ sót chỉ đọc theo từng nhóm.
"""
import argparse
import os
import random
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_run
import daily_table
import trace_item

VN = timezone(timedelta(hours=7))
# Không phải bị loại vì nội dung: tin đã gửi/đang gửi từ trước, hoặc lỗi gửi.
SKIP = {"already_sent", "already_in_flight", "send_failure_limit"}


def group_of(stage, reason):
    r = reason.lower()
    if "duplicate" in r or "similar" in r:
        return "trung"
    if "capped" in r:
        return "tran_sang"
    if any(k in r for k in ("too_old", "expired", "event_old", "window_closed")):
        return "qua_han"
    if "mismatch" in r:
        return "tu_khoa"
    if stage.startswith("ai") or r.startswith("ai_") or "offtopic" in r:
        return "ai"
    return "luat_loc"


def dropped_items(logs):
    """Tin có trạng thái cuối là bị loại (không tính tin đã gửi ở bất kỳ phiên nào)."""
    return [x for x in daily_table.build_items(logs)
            if x["status"] == daily_table.DROPPED and x["reason"] not in SKIP]


def sample(items, size, seed):
    """Lấy lần lượt mỗi nhóm một tin cho đến đủ `size`; cùng seed cho cùng mẫu."""
    rng = random.Random(seed)
    groups = {}
    for x in sorted(items, key=lambda i: i["tid"]):
        groups.setdefault(group_of(x["stage"], x["reason"]), []).append(x)
    for rows in groups.values():
        rng.shuffle(rows)
    out = []
    while len(out) < size and any(groups.values()):
        for name in sorted(groups):
            if groups[name] and len(out) < size:
                out.append((name, groups[name].pop()))
    return sorted(out, key=lambda p: (p[0], p[1]["src"], p[1]["title"]))


def render(items, picked, runs, failed):
    totals = {}
    for x in items:
        g = group_of(x["stage"], x["reason"])
        totals[g] = totals.get(g, 0) + 1
    head = [f"Phiên đọc: {runs - failed}/{runs}. Tin bị loại: {len(items)}. Theo nhóm: "
            + ", ".join(f"{k}={v}" for k, v in sorted(totals.items()))]
    return "\n".join(head + [f"D{n} | {g}:{x['reason']} | {x['src']} | {x['title']} | {x['link']}"
                             for n, (g, x) in enumerate(picked)])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--size", type=int, default=30)
    ap.add_argument("--file", nargs="+")
    ap.add_argument("--end-time", default="16:10", help="giờ chốt khung HH:MM giờ VN (mặc định 16:10)")
    a = ap.parse_args(argv)
    day = a.date or datetime.now(VN).strftime("%Y-%m-%d")
    logs, failed = [], 0
    if a.file:
        for p in a.file:
            with open(p, encoding="utf-8") as f:
                logs.append(f.read())
        runs = len(logs)
    else:
        hh, mm = (int(x) for x in a.end_time.split(":"))
        end = datetime.strptime(day, "%Y-%m-%d").replace(hour=hh, minute=mm, tzinfo=VN)
        ids = list(check_run.list_newsbot_runs(end - timedelta(days=1), end))
        runs = len(ids)
        for rid in ids:
            try:
                logs.append(check_run.get_log(rid))
            except Exception:
                failed += 1
    if not logs:
        print("Không lấy được log phiên nào trong khung; chưa đo được.")
        return 1
    if not any(trace_item.parse_dec(t) for t in logs):
        print("Log không có dòng DEC; chưa đo được.")
        return 1
    items = dropped_items(logs)
    print(render(items, sample(items, a.size, day), runs, failed))
    return 0


if __name__ == "__main__":
    sys.exit(main())

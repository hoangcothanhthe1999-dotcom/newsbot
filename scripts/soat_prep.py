"""Chuẩn bị bản rút gọn cho lần soát tin rác và tin trùng hằng ngày, để AI đọc ít hơn.

Dùng: python scripts/soat_prep.py --state <state.json> [--date 18/12/2026]
In mỗi tin đã gửi trong khung 16:10 hôm trước – 16:10 ngày --date (mặc định hôm nay, giờ VN; đổi giờ chốt bằng --end-time HH:MM) trên một dòng:
mã W, giờ, nguồn, tiêu đề tiếng Việt, tóm tắt ngắn, các tin gửi trước nghi trùng (mã W/P), nút Boss đã bấm.
"Nghi" chỉ là gợi ý theo từ chung; kết luận trùng vẫn do người soát đọc và quyết.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot

VN = timezone(timedelta(hours=7))
SOAT_END_TIME = "16:10"   # giờ chốt khung soát (Boss 17/12/2026); khác NIGHT_START_HOUR của bot (21:00, chốt ngày báo cáo)
FEEDBACK = {"junk": "BOSS BẤM RÁC", "dup": "BOSS BẤM TRÙNG", "bad": "BOSS THẢ 👎 (RÁC HOẶC TRÙNG)", "good": "BOSS THẢ ❤ (QUAN TRỌNG)"}


def frame_end(date, end_time=SOAT_END_TIME):
    """Mốc kết thúc khung soát (epoch giây) từ ngày dd/mm/yyyy và giờ HH:MM, giờ VN."""
    hh, mm = (int(x) for x in end_time.split(":"))
    return datetime.strptime(date, "%d/%m/%Y").replace(hour=hh, minute=mm, tzinfo=VN).timestamp()


def split(state, end):
    start = end - 86400
    win, prev = [], []
    for x in state["items"].values():
        ts = [v for v in (x.get("to") or {}).values() if isinstance(v, (int, float))]
        if ts and start < min(ts) <= end:
            win.append((min(ts), x))
        elif ts and start - 72 * 3600 < min(ts) <= start:
            prev.append((min(ts), x))
    win.sort(key=lambda a: a[0])
    prev.sort(key=lambda a: a[0])
    return prev, win


def lines(state, end, suspects=3):
    prev, win = split(state, end)
    out = [f"Tổng {len(win)} tin trong khung; {len(prev)} tin trong 72h trước (mã P)."]
    pool = [(f"P{i}", t, bot._final_dedupe_text(x), x) for i, (t, x) in enumerate(prev)]
    for w, (t, x) in enumerate(win):
        text = bot._final_dedupe_text(x)
        earlier = [r for r in pool if t - r[1] < 72 * 3600]
        codes = {r[2]: r for r in reversed(earlier)}
        cands = bot._final_dedupe_candidates([text], [r[2] for r in earlier])[0][:suspects]
        row = f"W{w} {datetime.fromtimestamp(t, VN):%H:%M} [{x.get('source', '?')}] {text[:230]}"
        seen, pub = x.get("discovered_at"), x.get("published_at")
        if isinstance(seen, (int, float)):          # mốc bot thấy tin lần đầu (từ 23/12); tin cũ hơn không có
            lag = f"; nguồn đăng {datetime.fromtimestamp(pub, VN):%d/%m %H:%M}" if isinstance(pub, (int, float)) else ""
            row += f"\n    thấy {datetime.fromtimestamp(seen, VN):%d/%m %H:%M}{lag}; gửi sau thấy {int((t - seen) // 60)} phút"
        for c in cands:
            ref = codes.get(c)
            if ref:
                title = ref[3].get("title_vi") or ref[3].get("title") or ""
                row += f"\n    nghi {ref[0]}: {title[:110]}"
        if x.get("fb") in FEEDBACK:
            row += f"\n    {FEEDBACK[x['fb']]}"
        out.append(row)
        pool.append((f"W{w}", t, text, x))
    merged = [m for m in state.get("event_merged") or [] if end - 86400 < m.get("at", 0) <= end]
    if merged:
        out.append(f"\nTIN BỊ GỘP, KHÔNG GỬI ({len(merged)}). Kiểm từng cặp; cặp nào là diễn biến mới thì báo Boss là gộp nhầm:")
        for m in merged:
            out.append(f"  bỏ: {m.get('text', '')[:230]}\n    link: {m.get('link', '')}\n    coi là trùng với: {m.get('of', '')[:230]}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", required=True)
    ap.add_argument("--date", default=datetime.now(VN).strftime("%d/%m/%Y"))
    ap.add_argument("--end-time", default=SOAT_END_TIME, help="giờ chốt khung HH:MM giờ VN (mặc định 16:10)")
    a = ap.parse_args()
    end = frame_end(a.date, a.end_time)
    with open(a.state, encoding="utf-8") as f:
        print("\n".join(lines(json.load(f), end)))


if __name__ == "__main__":
    main()

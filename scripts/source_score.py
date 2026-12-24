"""Chấm điểm nguồn tin từ các ca soát đã tích lũy (tệp do scripts/soat_cases.py --out ghi).

Dùng: python scripts/source_score.py <soat_cases.jsonl> [--days 7] [--min 10]
Chỉ tính tin đã được soát là ổn, cũ, rác hoặc trùng (không tính lưng chừng). Chỉ in bảng và đề xuất, không sửa nguồn nào.
"""
import argparse
import json


def score(rows, days=7, minimum=10):
    dates = sorted({r["date"] for r in rows}, key=lambda d: d.split("/")[::-1])[-days:]
    table = {}
    for r in rows:
        if r["date"] not in dates:
            continue
        src = r.get("source") or r.get("item", {}).get("source") or ""
        if src:
            table.setdefault(src, {"ok": 0, "stale": 0, "junk": 0, "dup": 0})[r["kind"]] += 1
    out = []
    for src, c in table.items():
        n = sum(c.values())
        junk, dup = 100 * c["junk"] / n, 100 * c["dup"] / n
        if n < minimum:
            advice = "chưa đủ mẫu"
        elif junk >= 40:
            advice = "xem xét chặn hoặc hạ ưu tiên"
        elif dup >= 70:
            advice = "chủ yếu chép lại: xem xét hạ ưu tiên"
        else:
            advice = "giữ"
        out.append({"source": src, "n": n, **c, "junk_pct": round(junk), "dup_pct": round(dup), "advice": advice})
    return dates, sorted(out, key=lambda x: (-x["n"], x["source"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cases")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--min", type=int, default=10)
    a = ap.parse_args()
    with open(a.cases, encoding="utf-8") as f:
        dates, out = score([json.loads(x) for x in f if x.strip()], a.days, a.min)
    if not dates:
        print("Chưa có ca soát nào.")
        return
    print(f"{len(dates)} ngày soát: {dates[0]} – {dates[-1]}")
    print("| Nguồn | Tin | Ổn | Cũ | Rác | Trùng | Đề xuất |\n|---|---|---|---|---|---|---|")
    for x in out:
        print(f"| {x['source']} | {x['n']} | {x['ok']} | {x['stale']} | {x['junk']} ({x['junk_pct']}%) | {x['dup']} ({x['dup_pct']}%) | {x['advice']} |")


if __name__ == "__main__":
    main()

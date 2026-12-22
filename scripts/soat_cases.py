"""Biến kết quả soát tin rác/trùng hằng ngày thành ca kiểm thử hồi quy (golden/soat_cases.jsonl).

Dùng:
  python scripts/soat_cases.py --report <SOAT_TIN_RAC_HANG_NGAY.md> --state <state.json> --date 17/12/2026
  (thêm --out <tệp.jsonl> để ghi ra tệp khác, ví dụ tệp tích lũy trong repo private)

Đọc mục của ngày đó trong báo cáo soát (dòng "Trùng với P", "Trùng trong khung", "Rác", "Cũ", "Lưng chừng"),
ghép mã W/P với tin trong state.json rồi ghi:
  dup  : cặp (tin trùng, bản gốc); found = bước chọn ứng viên soát trùng có tìm thấy bản gốc không
  junk : tin rác; blocked = luật cứng hiện tại có chặn không
  stale: tin cũ; blocked = chốt ngày của mã hiện tại có chặn không
  ok   : tin ổn; blocked phải là false (luật cứng không được chặn nhầm)
Tin lưng chừng không đưa vào. Chạy lại cùng ngày sẽ thay các ca của ngày đó.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bot

PATH = os.path.join(ROOT, "golden", "soat_cases.jsonl")
VN = timezone(timedelta(hours=7))
ITEM_KEYS = ("title", "title_vi", "summary", "desc", "domain", "source", "link", "published_at", "time_basis")


def load(path=PATH):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def blocked(case):
    """Luật cứng (không gọi AI) có chặn tin này không."""
    it = dict(case["item"], id="")
    if bot._undated_content_is_old(it, case["at"]):
        return True
    tags = case["tags"]
    return bool(tags) and all(bot.pre_decide(t, it) is False for t in tags)


def found(case, rows):
    """Bản gốc có nằm trong các ứng viên gửi AI soát trùng không. Kho = mọi bản gốc cùng ngày soát."""
    history = sorted({r["orig"] for r in rows
                      if r["kind"] == "dup" and r["date"] == case["date"] and r["orig"] != case["dup"]})
    return case["orig"] in bot._final_dedupe_candidates([case["dup"]], history)[0]


def section(report, date):
    for part in report.split("\n## "):
        if part.startswith(date):
            return part
    sys.exit(f"Không thấy mục ngày {date} trong báo cáo soát.")


def window(head, year):
    m = re.search(r"khung (\d+):(\d+) (\d+)/(\d+) – (\d+):(\d+) (\d+)/(\d+)", head)
    if not m:
        sys.exit("Không đọc được khung giờ ở dòng tiêu đề mục soát.")
    h1, n1, d1, m1, h2, n2, d2, m2 = map(int, m.groups())
    end = datetime(year, m2, d2, h2, n2, tzinfo=VN)
    start = datetime(year - (m1 > m2), m1, d1, h1, n1, tzinfo=VN)
    return start.timestamp(), end.timestamp()


def line(text, prefix):
    m = re.search(rf"^- {prefix}:(.*)$", text, re.MULTILINE)
    return m[1].strip() if m else ""


def ids(s, letter="W"):
    return [int(x) for x in re.findall(rf"{letter}(\d+)", s)]


def build(report, state, date):
    text = section(report, date)
    start, end = window(text.splitlines()[0], int(date[-4:]))
    win, prev = [], []
    for x in state["items"].values():
        ts = [v for v in (x.get("to") or {}).values() if isinstance(v, (int, float))]
        if ts and start < min(ts) <= end:
            win.append((min(ts), x))
        elif ts and start - 72 * 3600 < min(ts) <= start:
            prev.append((min(ts), x))
    win.sort(key=lambda a: a[0])
    prev.sort(key=lambda a: a[0])
    total = re.search(r"Tổng (\d+) tin", text)
    if not total or int(total[1]) != len(win):
        sys.exit(f"Báo cáo ghi {total and total[1]} tin, state.json có {len(win)} tin trong khung: mã W sẽ lệch, dừng.")
    pairs = []
    for g in filter(None, line(text, "Trùng với P").split(";")):
        a, b = g.split("←")
        pairs += [(w, prev[ids(b, "P")[0]][1]) for w in ids(a)]
    for g in filter(None, line(text, "Trùng trong khung").split(";")):
        a, b = g.split("←")
        pairs += [(w, win[ids(a)[0]][1]) for w in ids(b)]
    for g in filter(None, line(text, r"Trùng \(bản gốc←bản trùng\)").split(";")):   # dạng ghi ngày 16/12
        a, b = g.split("←")
        orig = (prev if a.strip().startswith("P") else win)[ids(a, a.strip()[0])[0]][1]
        pairs += [(w, orig) for w in ids(b)]
    junk, border = set(ids(line(text, "Rác"))), set(ids(line(text, "Lưng chừng")))
    stale = set(ids(line(text, "Cũ")))      # 22/12: tin cũ là nhóm riêng, không được tính là tin ổn
    dup = {w for w, _ in pairs}
    rows = [{"date": date, "kind": "dup", "source": win[w][1].get("source", ""), "dup": bot._final_dedupe_text(win[w][1]),
             "orig": bot._final_dedupe_text(o)} for w, o in pairs]
    for w, (t, x) in enumerate(win):
        if w in stale:
            tags = sorted({g for v in (x.get("tags") or {}).values() for g in v})
            row = {"date": date, "kind": "stale", "at": int(t), "tags": tags, "item": {k: x[k] for k in ITEM_KEYS if x.get(k)}}
            row["blocked"] = bot._event_date_is_old(dict(row["item"], id=""), t) or blocked(row)
            rows.append(row)
            continue
        if w in junk or w not in dup | border:
            tags = sorted({g for v in (x.get("tags") or {}).values() for g in v})
            row = {"date": date, "kind": "junk" if w in junk else "ok", "at": int(t), "tags": tags,
                   "item": {k: x[k] for k in ITEM_KEYS if x.get(k)}}
            row["blocked"] = blocked(row)
            rows.append(row)
    for r in rows:
        if r["kind"] == "dup":
            r["found"] = found(r, rows)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--date", required=True, help="dd/mm/yyyy, đúng như tiêu đề mục soát")
    ap.add_argument("--out", default=PATH)
    a = ap.parse_args()
    with open(a.report, encoding="utf-8") as f:
        report = f.read()
    with open(a.state, encoding="utf-8") as f:
        new = build(report, json.load(f), a.date)
    rows = [r for r in load(a.out) if r["date"] != a.date] + new
    with open(a.out, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    d = [r for r in new if r["kind"] == "dup"]
    j = [r for r in new if r["kind"] == "junk"]
    o = [r for r in new if r["kind"] == "ok"]
    print(f"{a.date}: trùng {len(d)} (tìm thấy bản gốc {sum(r['found'] for r in d)}) | "
          f"rác {len(j)} (luật cứng chặn {sum(r['blocked'] for r in j)}) | "
          f"ổn {len(o)} (luật cứng chặn nhầm {sum(r['blocked'] for r in o)})")


if __name__ == "__main__":
    main()

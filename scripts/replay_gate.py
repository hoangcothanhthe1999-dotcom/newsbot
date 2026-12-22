"""Phát lại tin ĐÃ GỬI có nhãn qua các chốt xác định (không gọi AI) của mã hiện tại, để so trước/sau mỗi bản sửa.

Dùng: python scripts/replay_gate.py <nhãn.jsonl> [--show ổn]
Mỗi dòng nhãn: {"at": giờ gửi, "label": "ổn|rác|trùng|cũ|lưng chừng", "item": {...như state.json...}, "tags": [...]}
Tệp nhãn 7 ngày nằm ở repo riêng tư newsbot-ops (do_bo_sot/nhan_7_ngay_22-12.jsonl), không chép vào repo công khai.
--show NHÃN: in các tin nhãn đó bị chặn (soi chặn nhầm).
"""
import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot


def verdict(row):
    """Tên chốt chặn tin này với mã hiện tại, hoặc '' nếu vẫn đi tiếp."""
    it, at, tags = dict(row["item"]), float(row["at"]), row.get("tags") or []
    if bot._event_date_is_old(it, at):
        return "ngày sự kiện"
    if bot._undated_content_is_old(it, at):
        return "nội dung cũ"
    if tags and all(bot.pre_decide(t, it) is False for t in tags):
        return "luật cứng"
    return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path")
    ap.add_argument("--show")
    a = ap.parse_args()
    table = collections.defaultdict(collections.Counter)
    with open(a.path, encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            v = verdict(row)
            table[row["label"]][v or "đi tiếp"] += 1
            if v and a.show == row["label"]:
                print(f"  [{v}] {row['item'].get('source', '?')} | {str(row['item'].get('title_vi') or '')[:100]}")
    for label, c in sorted(table.items()):
        print(f"{label}: {sum(c.values())} tin | " + ", ".join(f"{k} {n}" for k, n in c.most_common()))


if __name__ == "__main__":
    main()

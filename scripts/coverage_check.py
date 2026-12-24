"""Đo độ phủ 4 mảng bổ sung 24/12: bộ lọc của bot giữ được bao nhiêu tin công khai mẫu.

Chỉ đo khâu LỌC (luật cứng rồi AI), KHÔNG đo khâu tìm nguồn. Không có khóa AI thì chỉ chạy luật cứng.
  python scripts/coverage_check.py
"""
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "0:eval")


def main() -> int:
    import bot

    with open(os.path.join(ROOT, "golden", "coverage_topics.jsonl"), encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    crit = bot.tag_criterion(bot.CAMBO_TAG)
    items = [{**r, "source": r["domain"], "link": ""} for r in rows]
    pre = {it["id"]: bot.pre_decide(bot.CAMBO_TAG, it) for it in items}
    to_ai = [it for it in items if pre[it["id"]] is None]
    has_ai = bool(bot.GEMINI_KEY or bot.GROQ_KEY or bot.OPENROUTER_KEY or bot.CF_KEY)
    ok, unknown = bot.ai_relevant([(it, crit) for it in to_ai]) if has_ai else ([], [])
    kept = {i for i, _ in ok} | {i for i, v in pre.items() if v}
    total, hit = defaultdict(int), defaultdict(int)
    for r in rows:
        total[r["group"]] += 1
        hit[r["group"]] += r["id"] in kept
        if pre[r["id"]] is False or (has_ai and r["id"] not in kept):
            print(f"  LOẠI [{r['group']}] {r['title']}")
    if not has_ai:
        print(f"Không có khóa AI: chỉ chạy luật cứng, {len(to_ai)} tin còn chờ AI chấm.")
        return 0
    if unknown:
        print(f"AI chưa chấm được {len(unknown)} tin; chạy lại sau.")
    for group in total:
        print(f"{group}: giữ {hit[group]}/{total[group]}")
    return 1 if unknown else 0


if __name__ == "__main__":
    sys.exit(main())

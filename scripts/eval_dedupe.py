"""Đo ai_dedupe bằng AI thật trên golden/dedupe_pairs.jsonl. Chạy: python scripts/eval_dedupe.py (cần khóa AI trong môi trường).
Thoát 1 nếu bỏ sót tin trùng hoặc loại nhầm diễn biến mới."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "golden", "dedupe_pairs.jsonl")


def load():
    with open(PATH, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def main():
    import bot
    if not (bot.GEMINI_KEY or bot.GROQ_KEY or bot.OPENROUTER_KEY or bot.CF_KEY):
        print("Thiếu khóa AI: không chạy được.")
        return 2
    bad = 0
    for r in load():
        entry = ({"id": r["id"], "title": r["new"], "source": "eval"}, ["t"])
        _, dropped = bot.ai_dedupe([entry], list(r["sent"]))
        got = bool(dropped)
        flag = "OK " if got == r["dup"] else "SAI"
        bad += got != r["dup"]
        print(f"{flag} {r['id']} mong đợi dup={r['dup']} nhận dup={got} | {r['note'][:60]}")
    print(f"Sai {bad}/{len(load())}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

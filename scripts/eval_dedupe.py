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


def batch(n_runs=5):
    """Lô nhiều tin + 50 tiêu đề đã gửi như run thật: lặp n_runs lần, đếm số lần AI bắt đúng tin trùng và không loại nhầm tin khác."""
    import bot
    with open(os.path.join(os.path.dirname(PATH), "dedupe_batch.json"), encoding="utf-8") as f:
        d = json.load(f)
    hit = false_drop = 0
    for k in range(n_runs):
        entries = [({"id": f"b{i}", "title": t, "source": "eval"}, ["t"]) for i, t in enumerate(d["new"])]
        _, dropped = bot.ai_dedupe(entries, list(d["sent"]))
        ids = {it["id"] for it in dropped}
        ok = f"b{d['expect_dup_index']}" in ids
        extra = len(ids - {f"b{d['expect_dup_index']}"})
        hit += ok
        false_drop += extra
        print(f"lần {k + 1}: bắt đúng tin trùng={ok} | loại nhầm tin khác={extra}")
    print(f"Bắt đúng {hit}/{n_runs}; loại nhầm tổng {false_drop}")
    return 1 if hit < n_runs or false_drop else 0


def main():
    if "--batch" in sys.argv:
        return batch()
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

"""Evaluate Newsbot relevance pipeline against the 108-case R&D benchmark suite.

Supports:
  python scripts/eval_rnd108_live.py --dry-run
      Offline check of pre_decide, fresh(), and fallback_decision() across all 108+ cases.
  python scripts/eval_rnd108_live.py --min-recall 0.98 --min-precision 0.92
      Live multi-provider evaluation via Gemini / Groq / OpenRouter / Cloudflare Workers AI.
      Exits 2 when no AI key is configured.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FIXTURE = ROOT / "tests" / "fixtures" / "rnd_filter_suite_108.jsonl"


def load_cases(path: Path = DEFAULT_FIXTURE) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Missing R&D benchmark fixture: {path}")
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def build_item(row: dict, now: float) -> dict:
    age_h = float(row.get("age_hours", 1.0))
    dom = str(row.get("domain", "") or "")
    return {
        "id": row["id"],
        "title": row["title"],
        "desc": row.get("desc", ""),
        "domain": dom,
        "source": row.get("source", dom),
        "official": bool(row.get("official", False)),
        "vn": bool(row.get("vn", False)),
        "lang": row.get("lang", "en"),
        "link": row.get("link") or f"https://{dom or 'example.com'}/article/{row['id']}",
        "ts": now - age_h * 3600.0,
        "timestamp_type": "gdelt_seen" if age_h >= 48 else "rss",
    }


def _score_bucket(rows: list[dict], kept_ids: set[str]) -> dict:
    tp = sum(1 for r in rows if r["expected_keep"] and r["id"] in kept_ids)
    fn = [r for r in rows if r["expected_keep"] and r["id"] not in kept_ids]
    fp = [r for r in rows if not r["expected_keep"] and r["id"] in kept_ids]
    pos = tp + len(fn)
    kept = tp + len(fp)
    return {
        "n": len(rows),
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "recall": tp / pos if pos else 1.0,
        "precision": tp / kept if kept else 1.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run 108-case R&D benchmark (dry-run or live AI).")
    parser.add_argument("--dry-run", action="store_true", help="Run offline gate/fresh/fallback audit only.")
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE, help="Path to JSONL fixture.")
    parser.add_argument("--min-recall", type=float, default=0.98, help="Minimum recall for live AI run.")
    parser.add_argument("--min-precision", type=float, default=0.92, help="Minimum precision for live AI run.")
    args = parser.parse_args(argv)

    os.environ.setdefault("TELEGRAM_BOT_TOKEN", "0:rnd108-eval")
    tmp_dir = tempfile.mkdtemp(prefix="rnd108_eval_")
    # Gán cứng: biến kế thừa từ shell có thể trỏ vào state/log thật của bot.
    os.environ["STATE_FILE"] = (str(Path(tmp_dir) / "state.json"))
    os.environ["DECISIONS_FILE"] = (str(Path(tmp_dir) / "decisions.jsonl"))
    sys.path.insert(0, str(ROOT))
    import bot

    rows = load_cases(args.fixture)
    now = time.time()
    items = [build_item(r, now) for r in rows]

    pre_map = {it["id"]: bot.pre_decide(bot.CAMBO_TAG, it) for it in items}
    fresh_map = {it["id"]: bot.fresh(it, now) for it in items}

    if args.dry_run:
        missed_pre = [
            r for r in rows
            if r["expected_keep"] and (pre_map[r["id"]] is False or not fresh_map[r["id"]])
        ]
        fb_decisions = {
            it["id"]: bot.fallback_decision(it)
            for it in items
            if pre_map[it["id"]] is None and fresh_map[it["id"]]
        }
        dropped_fb = [
            r for r in rows
            if r["expected_keep"] and fb_decisions.get(r["id"]) == "DROP"
        ]
        print(
            f"[dry-run] {len(rows)} cases | pre_false_drop={len(missed_pre)} "
            f"| fallback_keep_drop={len(dropped_fb)}"
        )
        for r in missed_pre:
            print(f"  PRE/FRESH MISS [{r['id']}] {r['title'][:75]}")
        for r in dropped_fb:
            print(f"  FALLBACK DROP [{r['id']}] {r['title'][:75]}")
        return 1 if (missed_pre or dropped_fb) else 0

    if not (bot.GEMINI_KEY or bot.GROQ_KEY or bot.CEREBRAS_KEY or bot.OPENROUTER_KEY or bot.CF_KEY):
        print("No AI provider key configured in environment; skipping live eval (exit 2).")
        return 2

    crit = bot.tag_criterion(bot.CAMBO_TAG)
    bot._relevance_cache.clear()
    to_ai = [it for it in items if fresh_map[it["id"]] and pre_map[it["id"]] is None]
    ok_pairs, unknown_pairs = bot.ai_relevant([(it, crit) for it in to_ai])
    kept_ids = {iid for iid, _ in ok_pairs} | {
        it["id"] for it in items if fresh_map[it["id"]] and pre_map[it["id"]] is True
    }

    overall = _score_bucket(rows, kept_ids)
    print(
        f"[live] {overall['n']} cases | recall={overall['recall']:.1%} "
        f"| precision={overall['precision']:.1%} | unknown={len(unknown_pairs)}"
    )
    by_level: dict[str, list[dict]] = defaultdict(list)
    by_domain: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_level[str(r.get("relevance_level", "?"))].append(r)
        by_domain[str(r.get("domain_category", "?"))].append(r)
    for lvl in sorted(by_level):
        s = _score_bucket(by_level[lvl], kept_ids)
        print(f"  Level {lvl}: n={s['n']} recall={s['recall']:.1%} precision={s['precision']:.1%}")
    for dom in sorted(by_domain):
        s = _score_bucket(by_domain[dom], kept_ids)
        print(f"  Domain {dom}: n={s['n']} recall={s['recall']:.1%} precision={s['precision']:.1%}")
    for r in overall["fn"]:
        print(f"  MISSED [{r['id']}] {r['title'][:75]}")
    for r in overall["fp"]:
        print(f"  JUNK   [{r['id']}] {r['title'][:75]}")

    failed = (
        bool(unknown_pairs)
        or overall["recall"] < args.min_recall
        or overall["precision"] < args.min_precision
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

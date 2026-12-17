"""CLI entrypoint for Newsbot Cambodia OSINT Assistant & Golden Event Update benchmark."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import early_warning
import entity_graph
import event_intelligence
import osint_assistant
from intelligence_db import IntelligenceDB


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Query Cambodia OSINT Intelligence Platform.")
    parser.add_argument("--db", help="Path to IntelligenceDB SQLite file.")
    parser.add_argument("--ask", help="Natural-language OSINT query.")
    parser.add_argument("--entity", help="Lookup entity profile in Cambodia Entity Graph.")
    parser.add_argument("--warnings", action="store_true", help="Run and print Early Warning evaluation.")
    parser.add_argument("--eval-event-golden", action="store_true", help="Evaluate Event Update Engine against golden/event_update_golden_16.jsonl.")
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args(argv)

    if args.eval_event_golden:
        res = event_intelligence.evaluate_event_update_golden(ROOT / "golden" / "event_update_golden_16.jsonl")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if not args.db:
        parser.error("--db is required unless --eval-event-golden is used")
    if not Path(args.db).is_file():
        parser.error(f"--db file not found: {args.db}")

    with IntelligenceDB(args.db) as db:
        if args.entity:
            prof = entity_graph.query_entity_profile(db, args.entity)
            print(json.dumps(prof or {"error": "Entity not found"}, ensure_ascii=False, indent=2, default=str))
            return 0
        if args.warnings:
            alerts = early_warning.evaluate_early_warnings(db, persist=False)
            print(json.dumps(alerts, ensure_ascii=False, indent=2, default=str))
            return 0
        if args.ask:
            asst = osint_assistant.OSINTAssistant(db)
            out = asst.answer_query(args.ask, days=args.days)
            print(out["answer"])
            return 0
        print(json.dumps(db.stats(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

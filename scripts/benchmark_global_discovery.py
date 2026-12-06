"""Compare source-discovery event coverage against a manually curated golden set.

Input files are UTF-8 JSONL:
  golden:    {"event_id": "...", "topic": "...", "priority": "high"}
  baseline:  {"event_id": "...", "source": "...", "url": "..."}
  discovery: {"event_id": "...", "source": "...", "url": "..."}
Optional candidate field `relevant` enables article-level precision reporting.
Event IDs must be assigned by a reviewer; this tool does not guess event identity.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise TypeError(f"{path}:{line_number}: each JSONL row must be an object")
            rows.append(row)
    return rows


def _event_ids(rows: list[dict[str, Any]]) -> set[str]:
    return {\n        event_id\n        for row in rows\n        if (event_id := str(row.get("event_id") or "").strip())\n    }


def _article_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    domains = {
        str(row.get("source") or "").strip().lower()
        for row in rows
        if str(row.get("source") or "").strip()
    }
    labels = [row["relevant"] for row in rows if isinstance(row.get("relevant"), bool)]
    precision = sum(labels) / len(labels) if rows and len(labels) == len(rows) else None
    return {
        "articles": len(rows),
        "distinct_publishers": len(domains),
        "article_relevance_precision": round(precision, 4) if precision is not None else None,
        "relevance_labeled_articles": len(labels),
    }


def evaluate(
    golden_rows: list[dict[str, Any]],
    baseline_rows: list[dict[str, Any]],
    discovery_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    golden = _event_ids(golden_rows)
    if not golden:
        raise ValueError("golden set must contain at least one non-empty event_id")
    baseline = _event_ids(baseline_rows)
    discovery = _event_ids(discovery_rows)
    baseline_found = golden & baseline
    discovery_found = golden & discovery
    combined_found = golden & (baseline | discovery)
    added = combined_found - baseline_found
    by_topic: dict[str, set[str]] = {}
    for row in golden_rows:
        event_id = str(row.get("event_id") or "").strip()
        if event_id:
            by_topic.setdefault(str(row.get("topic") or "unspecified"), set()).add(event_id)
    topic_report = {}
    for topic, ids in sorted(by_topic.items()):
        topic_report[topic] = {
            "golden_events": len(ids),
            "baseline_found": len(ids & baseline),
            "combined_found": len(ids & (baseline | discovery)),
        }
    return {
        "golden_events": len(golden),
        "baseline": {
            "events_found": len(baseline_found),
            "event_recall": round(len(baseline_found) / len(golden), 4),
            **_article_stats(baseline_rows),
        },
        "discovery": {
            "golden_events_found": len(discovery_found),
            "new_golden_events_vs_baseline": len(discovery_found - baseline_found),
            "events_overlapping_baseline": len(discovery_found & baseline_found),
            **_article_stats(discovery_rows),
        },
        "combined": {
            "events_found": len(combined_found),
            "event_recall": round(len(combined_found) / len(golden), 4),
            "incremental_event_recall": round(len(added) / len(golden), 4),
            "newly_covered_event_ids": sorted(added),
        },
        "by_topic": topic_report,
        "unmapped_candidate_articles": {
            "baseline": sum(1 for row in baseline_rows if not row.get("event_id")),
            "discovery": sum(1 for row in discovery_rows if not row.get("event_id")),
        },
        "interpretation": (
            "Event recall is valid only when the golden set and candidate event_id labels "
            "have been independently curated. Unlabeled candidates are not counted as misses "
            "or irrelevant. Article precision is reported only when every row has a boolean "
            "relevant label."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", required=True, help="curated required events JSONL")
    parser.add_argument("--baseline", required=True, help="existing configured-source results JSONL")
    parser.add_argument("--discovery", required=True, help="Google News/GDELT discovery results JSONL")
    args = parser.parse_args()
    report = evaluate(
        read_jsonl(args.golden),
        read_jsonl(args.baseline),
        read_jsonl(args.discovery),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

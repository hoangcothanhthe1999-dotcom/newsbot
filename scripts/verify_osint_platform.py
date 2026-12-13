"""One-shot verification gate for Newsbot Cambodia OSINT Platform (GĐ 1–10).

Runs offline deterministic checks across lint, compile, filtering dry-run,
golden event updates, and an end-to-end synthetic IntelligenceDB pipeline.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import early_warning
import entity_graph
import event_intelligence
import latency_metrics
import osint_assistant
import semantic_filter
import source_intelligence
import strategic_intelligence


def main() -> int:
    # 1. R&D-108 deterministic gate
    p108 = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "eval_rnd108_live.py"), "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    if p108.returncode != 0:
        print(p108.stdout, p108.stderr)
        return 1

    # 2. Golden-16 event update gate
    g16 = event_intelligence.evaluate_event_update_golden(ROOT / "golden" / "event_update_golden_16.jsonl")
    if g16["accuracy"] < 0.9:
        print("Golden-16 accuracy below threshold:", g16)
        return 1

    # 3. Source Intelligence & Coverage Matrix
    reg = source_intelligence.build_source_registry()
    cov = source_intelligence.build_coverage_matrix()

    # 4. End-to-End OSINT Pipeline smoke test (GĐ 3–10)
    now = time.time()
    with tempfile.TemporaryDirectory(prefix="osint_verify_") as td:
        db_path = Path(td) / "verify.db"
        with osint_assistant.OSINTPipeline(db_path) as pipe:
            sample_items = [
                {
                    "id": "v1",
                    "title": "Asian Development Bank approves $30 million loan for Phnom Penh water supply",
                    "link": "https://adb.org/v1",
                    "domain": "adb.org",
                    "source": "ADB",
                    "official": True,
                    "published_at": now - 3600,
                    "ts": now - 3600,
                },
                {
                    "id": "v2",
                    "title": "Cambodia MOD reports border talks in Preah Vihear",
                    "link": "https://mod.gov.kh/v2",
                    "domain": "mod.gov.kh",
                    "source": "MOD Cambodia",
                    "official": True,
                    "published_at": now - 1800,
                    "ts": now - 1800,
                },
                {
                    "id": "v3",
                    "title": "Thailand MFA denies border clash claim and calls for GBC meeting",
                    "link": "https://mfa.go.th/v3",
                    "domain": "mfa.go.th",
                    "source": "MFA Thailand",
                    "official": True,
                    "published_at": now - 900,
                    "ts": now - 900,
                },
            ]
            for it in sample_items:
                prof = semantic_filter.evaluate_semantic_profile(it)
                if not prof["critical_protected"]:
                    raise RuntimeError(f"Expected critical_protected=True for {it['id']}")
                pipe.ingest_item(it, now=now)

            alerts = pipe.run_early_warnings(now=now)
            contradictions = strategic_intelligence.detect_contradictions(pipe.db)
            adb_prof = entity_graph.query_entity_profile(pipe.db, "ADB")
            asst = osint_assistant.OSINTAssistant(pipe.db)
            ans = asst.answer_query("Tình hình biên giới và khoản vay ADB", days=30, now=now)
            issues = pipe.db.verify_provenance_integrity()
            if issues or ans["evidence_count"] < 2 or not adb_prof:
                print("Provenance or retrieval check failed:", issues, ans["context_counts"])
                return 1
            stats = pipe.db.stats()

    lat = latency_metrics.compute_item_latency({"published_at": now - 120, "discovered_at": now - 30}, sent_at=now)
    summary = {
        "rnd108_dry_run": p108.stdout.strip(),
        "golden16_accuracy": g16["accuracy"],
        "source_registry_count": len(reg),
        "coverage_topics": len(cov),
        "db_stats": stats,
        "contradictions": len(contradictions),
        "early_warnings": [a["level"] for a in alerts],
        "assistant_citations": ans["evidence_count"],
        "latency_sample_sec": lat["publish_to_send_sec"],
        "early_warning_levels_supported": list(early_warning.WARNING_LEVELS),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

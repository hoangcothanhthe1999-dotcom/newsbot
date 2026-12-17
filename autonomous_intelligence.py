"""Stage 4 Autonomous News Intelligence: source value scoring, blind-spot proposals, and self-audit."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import economic_audit
import source_intelligence


def score_sources_by_value(
    health_report: dict[str, Any],
    decisions_summary: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Score configured sources by reliability, access health, and kept/dropped yield."""
    dec = decisions_summary or {}
    by_src = dec.get("by_source") or {}
    kept_src = dec.get("kept_by_source") or {}
    rows = health_report.get("rows") or []
    scored: list[dict[str, Any]] = []
    for row in rows:
        sid = str(row.get("source_id") or "")
        sname = str(row.get("source_name") or "")
        status = str(row.get("access_status") or "NOT_VERIFIED")
        stype = str(row.get("source_type") or "press")
        keys = (sname, sid, sname[:40], sid[:40])   # sổ quyết định cắt tên nguồn còn 40 ký tự
        key = next((k for k in keys if k and by_src.get(k)), "")
        seen_count = int(by_src.get(key) or 0)
        kept_count = int(kept_src.get(key) or 0)
        yield_rate = round(kept_count / seen_count, 3) if seen_count else None

        score = 50
        if stype == "official":
            score += 20
        elif stype == "aggregator":
            score += 5
        if status == "HEALTHY":
            score += 25
        elif status == "DEGRADED":
            score += 5
        elif status in ("BLOCKED", "FAILED"):
            score -= 35
        elif status == "STALE":
            score -= 20
        if yield_rate is not None:
            score += round((yield_rate - 0.5) * 20)
        score = max(0, min(100, score))

        if status in ("BLOCKED", "FAILED") and stype == "official":
            tier_label = "CRITICAL_DEGRADED"
        elif status == "HEALTHY" and (yield_rate is None or yield_rate >= 0.4):
            tier_label = "HIGH_VALUE" if score >= 80 else "RELIABLE"
        elif yield_rate is not None and seen_count >= 5 and yield_rate < 0.15:
            tier_label = "NOISY"
        elif status in ("BLOCKED", "FAILED", "STALE"):
            tier_label = "UNHEALTHY"
        else:
            tier_label = "UNVERIFIED"

        scored.append({
            "source_id": sid,
            "source_name": sname,
            "source_type": stype,
            "access_status": status,
            "seen_items": seen_count,
            "kept_items": kept_count,
            "yield_rate": yield_rate,
            "value_score": score,
            "classification": tier_label,
            "fallback_source": str(row.get("fallback_source") or ""),
        })
    return sorted(scored, key=lambda r: (-r["value_score"], r["source_id"]))


def detect_coverage_gaps_and_proposals(
    *,
    health_report: dict[str, Any],
    econ_report: dict[str, Any],
    fallback_telemetry: dict[str, Any] | None = None,
    discovery_publishers: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Identify blind spots, critical degraded sources, and vetted candidate source proposals."""
    coverage_matrix = source_intelligence.build_coverage_matrix()
    high_risk_topics = [
        row["topic_id"] for row in coverage_matrix if row.get("coverage_risk") in ("HIGH", "MEDIUM")
    ]
    blocked_official = [
        {
            "source_id": r["source_id"],
            "source_name": r["source_name"],
            "status": r["access_status"],
            "fallback_source": r.get("fallback_source", ""),
        }
        for r in (health_report.get("rows") or [])
        if r.get("source_type") == "official" and r.get("access_status") in ("BLOCKED", "FAILED", "STALE")
    ]

    candidate_sources: list[dict[str, Any]] = []
    for domain, rec in (discovery_publishers or {}).items():
        if not isinstance(rec, dict):
            continue
        articles = int(rec.get("articles") or rec.get("approved_count") or 0)
        status = str(rec.get("status") or "")
        if status == "active" or articles >= 2:
            candidate_sources.append({
                "domain": str(domain),
                "articles": articles,
                "status": status or "candidate",
                "action": "review_for_sources_py",
            })
    candidate_sources.sort(key=lambda c: (-c["articles"], c["domain"]))

    recommended_tasks: list[dict[str, str]] = []
    if blocked_official:
        recommended_tasks.append({
            "priority": "P1",
            "task": f"Verify RSS/API/Telegram fallback for {len(blocked_official)} degraded official sources",
        })
    for alert in econ_report.get("alerts") or []:
        recommended_tasks.append({"priority": "P1", "task": f"Economic coverage gap: {alert}"})
    fb = fallback_telemetry or {}
    if int(fb.get("attempted_total") or 0) > 0 and int(fb.get("succeeded_total") or 0) == 0:
        recommended_tasks.append({
            "priority": "P1",
            "task": "Fallback chains attempted but 0 succeeded; audit primary/fallback endpoints",
        })
    if candidate_sources:
        recommended_tasks.append({
            "priority": "P2",
            "task": f"Review {len(candidate_sources)} validated discovery publishers for promotion",
        })

    return {
        "coverage_matrix": coverage_matrix,
        "risk_topics": high_risk_topics,
        "blocked_official_sources": blocked_official,
        "candidate_source_proposals": candidate_sources[:15],
        "recommended_tasks": recommended_tasks,
    }


def run_autonomous_self_audit(
    *,
    health_report: dict[str, Any],
    econ_report: dict[str, Any],
    ai_health: dict[str, Any],
    ai_queue: dict[str, Any],
    fallback_telemetry: dict[str, Any] | None = None,
    decisions_path: str | Path | None = None,
    discovery_publishers: dict[str, Any] | None = None,
    shadow_replay: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Generate a bounded self-audit report with safe rollback flag (`NEWSBOT_AUTONOMOUS_AUDIT`)."""
    enabled = os.environ.get("NEWSBOT_AUTONOMOUS_AUDIT", "1").strip() != "0"
    ts_now = float(now if now is not None else time.time())
    if not enabled:
        return {"enabled": False, "generated_at": ts_now, "status": "disabled_by_flag"}

    decisions_summary = (
        economic_audit.summarize_decisions_jsonl(decisions_path)
        if decisions_path
        else None
    )
    source_scores = score_sources_by_value(health_report, decisions_summary)
    gaps = detect_coverage_gaps_and_proposals(
        health_report=health_report,
        econ_report=econ_report,
        fallback_telemetry=fallback_telemetry,
        discovery_publishers=discovery_publishers,
    )

    critical_count = sum(1 for s in source_scores if s["classification"] == "CRITICAL_DEGRADED")
    noisy_count = sum(1 for s in source_scores if s["classification"] == "NOISY")
    high_val_count = sum(1 for s in source_scores if s["classification"] in ("HIGH_VALUE", "RELIABLE"))

    digest_lines = [
        f"Tự đánh giá hệ thống: {high_val_count} nguồn ổn định/giá trị cao, {critical_count} nguồn chính thức suy giảm, {noisy_count} nguồn nhiễu.",
        f"AI Resilience: {ai_health.get('ready_count', 0)}/{ai_health.get('configured_count', 0)} provider sẵn sàng; hàng đợi ai_review={ai_queue.get('total', 0)} (hết hạn={ai_queue.get('expired_count', 0)}).",
        f"Economic Intelligence: {econ_report.get('tracked_buckets', 0)} chuỗi chỉ số, {len(econ_report.get('alerts') or [])} cảnh báo.",
    ]
    if gaps["recommended_tasks"]:
        digest_lines.append("Đề xuất ưu tiên: " + "; ".join(t["task"] for t in gaps["recommended_tasks"][:3]) + ".")

    return {
        "enabled": True,
        "generated_at": ts_now,
        "source_scoring_summary": {
            "total": len(source_scores),
            "high_value_or_reliable": high_val_count,
            "critical_degraded": critical_count,
            "noisy": noisy_count,
        },
        "top_sources": source_scores[:10],
        "noisy_sources": [s for s in source_scores if s["classification"] == "NOISY"][:10],
        "gaps_and_proposals": gaps,
        "fallback_telemetry": fallback_telemetry or {},
        "ai_resilience": {"providers": ai_health, "queue": ai_queue},
        "economic_intelligence": econ_report,
        "shadow_replay": shadow_replay,
        "digest_lines": digest_lines,
    }

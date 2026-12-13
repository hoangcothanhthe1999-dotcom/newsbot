"""Stage 2 Event Intelligence: shadow read/query, lifecycle timeline synthesis, and replay verification.

Strictly read-only / shadow-mode: never alters production filtering decisions directly.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import economic_audit
import economic_intelligence

_LIFECYCLE_STAGES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("completed", ("disburse", "disburses", "disbursed", "disbursement", "completed", "concluded", "ended", "giải ngân", "hoàn thành")),
    ("disrupted", ("collapsed", "violated", "suspended", "halted", "cancelled", "canceled", "vi phạm", "đình chỉ")),
    ("agreement_signed", ("signed", "signs", "ratified", "agreement signed", "ký kết", "ចុះហត្ថលេខា")),
    ("details_added", ("implementing agency", "project location", "province", "provinces", "approved", "approves", "phê duyệt", "អនុម័ត")),
    ("initial_detection", ("announces", "announced", "proposes", "proposed", "planned", "pledges", "công bố", "đề xuất")),
)

_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "for", "of", "in", "on", "to", "with", "at", "by", "from",
    "new", "cambodia", "cambodian", "campuchia", "khmer", "report", "says", "news",
})


def classify_event_lifecycle_stage(item: dict[str, Any] | str) -> str:
    """Classify an item into its event lifecycle stage without merging distinct developments."""
    if isinstance(item, dict):
        text = f"{item.get('title', '')} {item.get('desc', '')}".lower()
    else:
        text = str(item or "").lower()
    for stage, markers in _LIFECYCLE_STAGES:
        if any(m in text for m in markers):
            return stage
    return "initial_detection"


def extract_event_thread_key(item: dict[str, Any]) -> str:
    """Derive a coarse macro-event thread key (institution/actors + core subject) for timeline grouping."""
    title = str(item.get("title") or "").lower()
    desc = str(item.get("desc") or "").lower()
    text = f"{title} {desc}"
    obs = economic_intelligence.extract_economic_observation(item)
    inst = obs["agency"] if (obs and obs["agency"] != "OTHER") else ""
    if not inst:
        for code, markers in (
            ("ADB", ("adb", "asian development bank")),
            ("WB", ("world bank",)),
            ("IMF", ("imf", "international monetary fund")),
            ("AIIB", ("aiib",)),
            ("GDCE", ("gdce", "customs.gov.kh")),
            ("CDC", ("cdc.gov.kh", "council for the development of cambodia")),
            ("MEF", ("mef.gov.kh", "ministry of economy and finance")),
            ("NBC", ("nbc.gov.kh", "national bank of cambodia")),
        ):
            if any(re.search(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", text) for m in markers):
                inst = code
                break
    if inst and inst != "OTHER":
        period_info = obs if obs else economic_intelligence.parse_period_info(item)
        period_type = period_info["period_type"]
        data_period = period_info["data_period"] or "ongoing"
        sector = next(
            (s for s in ("water", "road", "energy", "power", "health", "education", "agriculture", "trade", "debt", "budget", "gdp", "fdi")
             if re.search(rf"(?<![a-z0-9]){s}(?![a-z0-9])", text)),
            (obs["indicator"] if obs else "general"),
        )
        return f"econ:{inst}:{sector}:{period_type}:{data_period}"

    actors = []
    for actor in ("cambodia", "thailand", "china", "vietnam", "asean", "un"):
        if re.search(rf"(?<![a-z0-9]){re.escape(actor)}(?![a-z0-9])", title):
            actors.append(actor)
    tokens = [
        tok for tok in re.findall(r"[a-z0-9]{3,}", title)
        if tok not in _STOPWORDS and tok not in {"2024", "2025", "2026", "2027"}
    ]
    # Include milestone/stage-neutral topic tokens (exclude stage verbs so developments stay in the same thread)
    stage_words = {w for _, markers in _LIFECYCLE_STAGES for m in markers for w in m.split()}
    topic_tokens = [t for t in tokens if t not in stage_words and t not in actors][:4]
    actor_part = "+".join(sorted(set(actors))[:3]) or "general"
    topic_part = "_".join(topic_tokens) or "story"
    return f"thread:{actor_part}:{topic_part}"


def synthesize_event_timelines(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Group candidate items into event threads while preserving each distinct development stage."""
    threads: dict[str, dict[str, Any]] = {}
    decisions: list[dict[str, Any]] = []
    ordered = sorted(items, key=lambda it: float(it.get("ts") or it.get("observed_at") or 0))
    for it in ordered:
        thread_key = extract_event_thread_key(it)
        stage = classify_event_lifecycle_stage(it)
        thread = threads.setdefault(thread_key, {
            "thread_key": thread_key,
            "stages_seen": [],
            "developments": [],
            "rewrites_collapsed": 0,
        })
        last_dev = thread["developments"][-1] if thread["developments"] else None
        is_new_dev = (
            last_dev is None
            or stage != last_dev["stage"]
            or economic_audit.has_material_update_delta(it, last_dev["title"])
            or economic_audit.has_substantive_stage_transition(it, last_dev["title"])
        )
        if is_new_dev:
            entry = {
                "item_id": str(it.get("id") or ""),
                "title": str(it.get("title") or "")[:200],
                "stage": stage,
                "source": str(it.get("source") or ""),
                "ts": it.get("ts"),
            }
            thread["developments"].append(entry)
            if stage not in thread["stages_seen"]:
                thread["stages_seen"].append(stage)
            decisions.append({"item_id": entry["item_id"], "thread_key": thread_key, "action": "keep_development", "stage": stage})
        else:
            thread["rewrites_collapsed"] += 1
            decisions.append({"item_id": str(it.get("id") or ""), "thread_key": thread_key, "action": "collapse_rewrite", "stage": stage})
    return {
        "total_items": len(ordered),
        "thread_count": len(threads),
        "developments_kept": sum(len(t["developments"]) for t in threads.values()),
        "rewrites_collapsed": sum(t["rewrites_collapsed"] for t in threads.values()),
        "threads": threads,
        "decisions": decisions,
    }


def read_shadow_articles(db_path: str | Path, *, limit: int = 500) -> list[dict[str, Any]]:
    """Read-only query of ingested articles from ``NEWSBOT_EVENT_STORE_SHADOW_DB``."""
    p = Path(db_path)
    if not p.exists():
        return []
    conn = sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True, timeout=1.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT article_id, canonical_url, title, source_domain, published_at, fetched_at "
            "FROM article ORDER BY fetched_at ASC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [
            {
                "id": str(r["article_id"]),
                "title": str(r["title"] or ""),
                "link": str(r["canonical_url"] or ""),
                "domain": str(r["source_domain"] or ""),
                "source": str(r["source_domain"] or ""),
                "published_raw": r["published_at"],
                "ts": 0.0,
            }
            for r in rows
        ]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def replay_against_production_dedupe(
    items: list[dict[str, Any]],
    same_event_fn: Callable[[str, str], bool],
) -> dict[str, Any]:
    """Compare shadow Event Intelligence timelines against production `same_event_rule`."""
    synthesis = synthesize_event_timelines(items)
    seen_titles: list[str] = []
    prod_kept = 0
    prod_dropped = 0
    disagreements: list[dict[str, Any]] = []

    decision_by_id = {d["item_id"]: d for d in synthesis["decisions"]}
    for it in sorted(items, key=lambda x: float(x.get("ts") or 0)):
        title = str(it.get("title") or "")
        matched_prev = next((prev for prev in seen_titles if same_event_fn(title, prev)), None)
        prod_would_drop = bool(
            matched_prev
            and not (
                economic_audit.classify_economic_category(it) != "none"
                and economic_audit.has_material_update_delta(it, matched_prev)
            )
            and not economic_audit.has_substantive_stage_transition(it, matched_prev)
        )
        if prod_would_drop:
            prod_dropped += 1
        else:
            prod_kept += 1
            seen_titles.append(title)
        ev_dec = decision_by_id.get(str(it.get("id") or ""), {})
        ev_action = ev_dec.get("action", "keep_development")
        if (prod_would_drop and ev_action == "keep_development") or (not prod_would_drop and ev_action == "collapse_rewrite"):
            disagreements.append({
                "item_id": str(it.get("id") or ""),
                "title": title[:160],
                "prod_action": "drop" if prod_would_drop else "keep",
                "event_store_action": ev_action,
                "stage": ev_dec.get("stage", ""),
                "thread_key": ev_dec.get("thread_key", ""),
            })

    return {
        "total_items": synthesis["total_items"],
        "thread_count": synthesis["thread_count"],
        "event_store_kept": synthesis["developments_kept"],
        "event_store_collapsed": synthesis["rewrites_collapsed"],
        "production_kept": prod_kept,
        "production_dropped": prod_dropped,
        "disagreement_count": len(disagreements),
        "disagreements": disagreements[:50],
        "threads": synthesis["threads"],
    }

"""GĐ 6 Strategic Intelligence Engine: claims, cross-source verification,
cross-event analysis, actor position tracking, and contradiction detection.
"""
from __future__ import annotations

import itertools
import re
import time
from typing import Any

import entity_graph
from intelligence_db import IntelligenceDB, item_vn_date, stable_id

_STANCE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("denies", ("denies", "denied", "rejects", "rejected", "refutes", "bác bỏ", "phủ nhận", "បដិសេធ", "ปฏิเสธ", "否认")),
    ("warns", ("warns", "warned", "cautions", "condemns", "protests", "cảnh báo", "lên án", "ព្រមាន", "警告")),
    ("commits", ("commits", "pledges", "agrees", "approved", "signed", "ratified", "cam kết", "đạt thỏa thuận", "ký kết", "ចុះហត្ថលេខា", "签署", "达成协议")),
    ("proposes", ("proposes", "urges", "calls for", "calls on", "đề xuất", "kêu gọi", "ស្នើ")),
)


def detect_stance(text: str) -> str:
    low = str(text or "").lower()
    for stance, markers in _STANCE_RULES:
        # chữ Latin khớp nguyên từ: "disagrees" không phải "agrees"
        if any(re.search(rf"(?<![a-z]){re.escape(m)}(?![a-z])", low) if m.isascii() else m in low for m in markers):
            return stance
    return "asserts"


def extract_and_store_claim(
    db: IntelligenceDB,
    item: dict[str, Any],
    *,
    article_id: str,
    evidence_id: str,
    event_id: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Extract a structured claim anchored to an article and evidence record."""
    ts = float(now if now is not None else item.get("published_at") or item.get("ts") or time.time())
    title = str(item.get("title") or "").strip()
    desc = str(item.get("desc") or "").strip()
    text = f"{title} {desc}".strip()

    ent_res = entity_graph.extract_entities_and_relations(
        db, item, article_id=article_id, evidence_id=evidence_id, now=ts
    )
    entities = ent_res["entities"]
    subj = entities[0] if entities else None
    subj_id = subj["entity_id"] if subj else None
    subj_name = subj["canonical_name"] if subj else str(item.get("source") or item.get("domain") or "Unknown")

    stance = detect_stance(text)
    # Derive normalized predicate topic
    low = text.lower()
    if any(w in low for w in ("border", "ceasefire", "troop", "ព្រំដែន", "ชายแดน", "边境", "biên giới")):
        predicate = "border_security_position"
    elif any(w in low for w in ("loan", "grant", "disburs", "adb", "world bank", "gdp", "tariff", "trade", "export")):
        predicate = "economic_policy_or_finance"
    elif any(w in low for w in ("scam", "traffick", "aml", "sanction", "ឆបោក", "电信诈骗")):
        predicate = "transnational_enforcement"
    else:
        predicate = "official_or_strategic_statement"

    attribution = str(item.get("source") or item.get("domain") or subj_name)
    claim_id = stable_id("clm", article_id, subj_name, predicate, stance)
    valid_from = item_vn_date(item)   # YYYY-MM-DD theo giờ VN từ epoch, không cắt chuỗi published_raw

    with db._lock:
        cur = db.conn.execute(
            """
            INSERT OR IGNORE INTO claim(
                claim_id, event_id, article_id, evidence_id, subject_entity_id,
                subject_name, predicate, object_value, attribution, stance,
                verification_status, reported_at, valid_from
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unverified', ?, ?)
            """,
            (
                claim_id, event_id, article_id, evidence_id, subj_id,
                subj_name, predicate, title[:300], attribution, stance,
                ts, valid_from,
            ),
        )
        if cur.rowcount == 1:   # chỉ index FTS khi claim thực sự được thêm (tránh dòng FTS trùng khi nạp lại)
            db.conn.execute(
                "INSERT INTO claim_fts(claim_id, subject_name, predicate, object_value, attribution) VALUES (?, ?, ?, ?, ?)",
                (claim_id, subj_name, predicate, title[:300], attribution),
            )
        db.conn.commit()
    return {
        "claim_id": claim_id,
        "subject_entity_id": subj_id,
        "subject_name": subj_name,
        "predicate": predicate,
        "stance": stance,
        "article_id": article_id,
    }


def verify_claims_cross_source(db: IntelligenceDB, *, event_id: str | None = None) -> list[dict[str, Any]]:
    """Verify claims by counting distinct independence_groups (ignoring syndicated duplicates)."""
    where = "WHERE c.event_id = ?" if event_id else ""
    params = (event_id,) if event_id else ()
    with db._lock:
        rows = db.conn.execute(
            f"""
            SELECT c.*, e.independence_group, a.canonical_url, a.domain, s.source_type
            FROM claim c
            JOIN evidence e ON e.evidence_id = c.evidence_id
            JOIN article a ON a.article_id = c.article_id
            JOIN source s ON s.source_id = a.source_id
            {where}
            ORDER BY c.reported_at ASC
            """,
            params,
        ).fetchall()

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rows:
        d = dict(r)
        key = (str(d.get("event_id") or d["claim_id"]), str(d["predicate"]))
        grouped.setdefault(key, []).append(d)

    assessments: list[dict[str, Any]] = []
    for (ev_key, pred), items in grouped.items():
        stances = {it["stance"] for it in items}
        indep_groups = sorted({str(it["independence_group"]) for it in items})
        has_denial = "denies" in stances
        has_affirm = bool(stances - {"denies"})
        if has_denial and has_affirm:
            status = "disputed"
        elif len(indep_groups) >= 2:
            status = "multi_source_verified"
        elif len(items) >= 2 and len(indep_groups) == 1:
            status = "syndicated_only"
        else:
            status = "single_source"

        with db._lock:
            for it in items:
                db.conn.execute(
                    "UPDATE claim SET verification_status = ? WHERE claim_id = ?",
                    (status, it["claim_id"]),
                )
            db.conn.commit()
        assessments.append({
            "event_or_claim_key": ev_key,
            "predicate": pred,
            "verification_status": status,
            "independent_source_groups": indep_groups,
            "independent_count": len(indep_groups),
            "claim_count": len(items),
            "stances": sorted(stances),
            "evidence_article_ids": [it["article_id"] for it in items],
        })
    return assessments


def analyze_cross_event_axis(
    db: IntelligenceDB,
    axis_terms: list[str],
    *,
    days: int = 30,
    now: float | None = None,
) -> dict[str, Any]:
    """Correlate events, actors, and claims across a strategic axis (e.g. border + Thailand + China + ASEAN)."""
    ts_now = float(now if now is not None else time.time())
    cutoff = ts_now - days * 86400.0
    terms = [t.lower().strip() for t in axis_terms if t and t.strip()]
    with db._lock:
        events = db.conn.execute(
            "SELECT * FROM event WHERE last_updated_at >= ? ORDER BY last_updated_at DESC",
            (cutoff,),
        ).fetchall()
        matched_events: list[dict[str, Any]] = []
        for ev in events:
            hay = f"{ev['canonical_title']} {ev['topic']} {ev['primary_actors_json']} {ev['locations_json']}".lower()
            if not terms or any(t in hay for t in terms):
                updates = db.conn.execute(
                    """
                    SELECT t.*, a.canonical_url, a.domain, s.source_name, s.independence_group
                    FROM timeline t
                    JOIN article a ON a.article_id = t.article_id
                    JOIN source s ON s.source_id = a.source_id
                    WHERE t.event_id = ? ORDER BY t.reported_at ASC
                    """,
                    (ev["event_id"],),
                ).fetchall()
                matched_events.append({
                    **dict(ev),
                    "updates": [dict(u) for u in updates],
                })
    return {
        "axis_terms": terms,
        "window_days": days,
        "event_count": len(matched_events),
        "events": matched_events,
    }


def track_actor_positions(db: IntelligenceDB, actor_name_or_alias: str) -> dict[str, Any]:
    """Chronological position history of an actor (state, ministry, or leader)."""
    eid = entity_graph.resolve_entity_id(db, actor_name_or_alias)
    with db._lock:
        if eid:
            rows = db.conn.execute(
                """
                SELECT c.*, a.title AS article_title, a.canonical_url, s.source_name
                FROM claim c
                JOIN article a ON a.article_id = c.article_id
                JOIN source s ON s.source_id = a.source_id
                WHERE c.subject_entity_id = ?
                ORDER BY c.reported_at ASC
                """,
                (eid,),
            ).fetchall()
        else:
            rows = db.conn.execute(
                """
                SELECT c.*, a.title AS article_title, a.canonical_url, s.source_name
                FROM claim c
                JOIN article a ON a.article_id = c.article_id
                JOIN source s ON s.source_id = a.source_id
                WHERE lower(c.subject_name) LIKE ?
                ORDER BY c.reported_at ASC
                """,
                (f"%{actor_name_or_alias.lower()}%",),
            ).fetchall()
    positions = [dict(r) for r in rows]
    shifts: list[dict[str, Any]] = []
    by_pred: dict[str, list[dict[str, Any]]] = {}
    for p in positions:
        by_pred.setdefault(p["predicate"], []).append(p)
    for pred, plist in by_pred.items():
        for prev, curr in itertools.pairwise(plist):
            if prev["stance"] != curr["stance"]:
                shifts.append({
                    "predicate": pred,
                    "from_stance": prev["stance"],
                    "to_stance": curr["stance"],
                    "from_article_id": prev["article_id"],
                    "to_article_id": curr["article_id"],
                    "from_title": prev["article_title"],
                    "to_title": curr["article_title"],
                })
    return {
        "actor": actor_name_or_alias,
        "entity_id": eid,
        "position_count": len(positions),
        "positions": positions,
        "position_shifts": shifts,
    }


def detect_contradictions(
    db: IntelligenceDB, *, since: float | None = None, now: float | None = None,
) -> list[dict[str, Any]]:
    """Detect opposing claims on the same event/predicate AND actor stance reversals."""
    contradictions: list[dict[str, Any]] = []
    with db._lock:
        rows = db.conn.execute(
            """
            SELECT c.*, a.title AS article_title, a.canonical_url
            FROM claim c JOIN article a ON a.article_id = c.article_id
            WHERE (? IS NULL OR c.reported_at >= ?)
            ORDER BY c.reported_at ASC
            """,
            (since, since),
        ).fetchall()
    items = [
        dict(r) for r in rows
        if (since is None or float(r["reported_at"] or 0) >= since) and (now is None or float(r["reported_at"] or 0) <= now)
    ]

    # 1. Cross-claim opposing stances on same event + predicate
    by_ev_pred: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for it in items:
        if it.get("event_id"):
            by_ev_pred.setdefault((str(it["event_id"]), str(it["predicate"])), []).append(it)
    for (ev_id, pred), clms in by_ev_pred.items():
        denials = [c for c in clms if c["stance"] == "denies"]
        affirms = [c for c in clms if c["stance"] != "denies"]
        if denials and affirms:
            contradictions.append({
                "type": "cross_claim_conflict",
                "event_id": ev_id,
                "predicate": pred,
                "claim_a": {"claim_id": affirms[0]["claim_id"], "stance": affirms[0]["stance"], "article_id": affirms[0]["article_id"], "title": affirms[0]["article_title"], "url": affirms[0]["canonical_url"]},
                "claim_b": {"claim_id": denials[0]["claim_id"], "stance": denials[0]["stance"], "article_id": denials[0]["article_id"], "title": denials[0]["article_title"], "url": denials[0]["canonical_url"]},
            })

    # 2. Same actor stance reversal on same predicate (e.g. commits -> denies or proposes -> rejects)
    by_actor_pred: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for it in items:
        # Stance reversal only makes sense within the same event; unrelated claims
        # by one actor share broad predicates such as "commits" and "denies".
        event_scope = str(it.get("event_id") or "")
        if not event_scope:
            # Legacy claims without an event id only pair when their normalized
            # article title is identical; broad actor/predicate matches are unsafe.
            event_scope = "title:" + " ".join(str(it.get("article_title") or "").casefold().split())
        key = (event_scope, str(it.get("subject_entity_id") or it["subject_name"]), str(it["predicate"]))
        by_actor_pred.setdefault(key, []).append(it)
    for (event_id, actor_key, pred), clms in by_actor_pred.items():
        for a, b in itertools.pairwise(clms):
            if (a["stance"] in ("commits", "asserts") and b["stance"] == "denies") or (a["stance"] == "denies" and b["stance"] in ("commits", "asserts")):
                contradictions.append({
                    "type": "actor_stance_reversal",
                    "event_id": event_id,
                    "actor": actor_key,
                    "predicate": pred,
                    "claim_a": {"claim_id": a["claim_id"], "stance": a["stance"], "article_id": a["article_id"], "title": a["article_title"], "url": a["canonical_url"]},
                    "claim_b": {"claim_id": b["claim_id"], "stance": b["stance"], "article_id": b["article_id"], "title": b["article_title"], "url": b["canonical_url"]},
                })
    unique: dict[frozenset[str], dict[str, Any]] = {}
    for c in contradictions:   # một cặp claim có thể khớp cả hai luật ở trên
        unique.setdefault(frozenset((str(c["claim_a"]["claim_id"]), str(c["claim_b"]["claim_id"]))), c)
    return list(unique.values())

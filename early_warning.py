"""GĐ 9 Cambodia Early Warning System: anomaly, cadence, drift, and convergence detectors.

Produces 4-tier explainable alerts ('Theo dõi', 'Chú ý', 'Quan trọng', 'Khẩn cấp')
backed by stored evidence IDs, plus false-alarm / missed-alert benchmarking.
"""
from __future__ import annotations

import json
import time
from typing import Any

import strategic_intelligence
from intelligence_db import IntelligenceDB, stable_id

WARNING_LEVELS = ("Theo dõi", "Chú ý", "Quan trọng", "Khẩn cấp")


def _level_from_score(score: int, *, has_escalation_or_conflict: bool = False) -> str:
    if score >= 7 or (score >= 5 and has_escalation_or_conflict):
        return "Khẩn cấp"
    if score >= 5:
        return "Quan trọng"
    if score >= 3:
        return "Chú ý"
    return "Theo dõi"


def evaluate_early_warnings(
    db: IntelligenceDB,
    *,
    now: float | None = None,
    persist: bool = True,
) -> list[dict[str, Any]]:
    """Run all 4 early-warning detectors against IntelligenceDB and emit explainable alerts."""
    ts_now = float(now if now is not None else time.time())
    w24 = ts_now - 24 * 3600.0
    w48 = ts_now - 48 * 3600.0
    w72 = ts_now - 72 * 3600.0
    w14d = ts_now - 14 * 86400.0

    alerts: list[dict[str, Any]] = []
    day_key = int((ts_now + 7 * 3600) // 86400)   # ngày theo giờ Campuchia (UTC+7)
    with db._lock:
        recent_articles = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT a.*, s.source_type, s.independence_group, s.source_name
                FROM article a JOIN source s ON s.source_id = a.source_id
                WHERE COALESCE(a.published_at, a.discovered_at) >= ?
                """,
                (w14d,),
            ).fetchall()
        ]
        recent_events = [
            dict(r)
            for r in db.conn.execute(
                "SELECT * FROM event WHERE last_updated_at >= ? ORDER BY last_updated_at DESC",
                (w72,),
            ).fetchall()
        ]
        econ_rows = [
            dict(r)
            for r in db.conn.execute(
                "SELECT * FROM econ_observation WHERE observed_at >= ? ORDER BY observed_at ASC",
                (w14d,),
            ).fetchall()
        ]

    # Detector 1: Frequency spike on border/security vs 14d daily baseline
    border_24h = [
        a for a in recent_articles
        if (a.get("published_at") or a["discovered_at"]) >= w24
        and any(k in f"{a['title']} {a['desc_text']}".lower() for k in ("border", "ព្រំដែន", "ชายแดน", "边境", "biên giới", "ceasefire"))
    ]
    border_14d = [
        a for a in recent_articles
        if any(k in f"{a['title']} {a['desc_text']}".lower() for k in ("border", "ព្រំដែន", "ชายแดน", "边境", "biên giới", "ceasefire"))
    ]
    baseline_daily = max(0.5, (len(border_14d) - len(border_24h)) / 13.0)
    spike_ratio = len(border_24h) / baseline_daily if border_24h else 0.0

    # Detector 2: Coordinated official cadence (distinct official independence groups in 48h)
    # Official cadence counts only security/border reporting. Routine official
    # economic releases must not amplify a border alert.
    official_48h = [
        a for a in recent_articles
        if (a.get("published_at") or a["discovered_at"]) >= w48 and a.get("source_type") == "official"
        and any(k in f"{a['title']} {a['desc_text']}".lower()
                for k in ("border", "ceasefire", "ព្រំដែន", "ชายแดน", "边境", "biên giới"))
    ]
    official_groups = sorted({str(a["independence_group"]) for a in official_48h})

    # Detector 3: Contradictions / Actor stance shifts / Economic drift
    contradictions = strategic_intelligence.detect_contradictions(db, since=w14d, now=ts_now)
    # 21/12 (T10): sự kiện "disputed" đã tính ở mục mâu thuẫn thì không cộng điểm lần nữa.
    contradicted = {c.get("event_id") for c in contradictions}
    escalated_events = [e for e in recent_events if e.get("status") == "escalated"
                        or (e.get("status") == "disputed" and e.get("event_id") not in contradicted)]

    econ_shifts = []
    by_econ: dict[tuple[str, str, str, str], list[tuple[float, dict[str, Any]]]] = {}
    for er in econ_rows:
        # macro_general và monetary_policy gộp nhiều đại lượng khác nhau (lãi suất, dự trữ bắt buộc, lạm phát...)
        if er["indicator"] in ("macro_general", "monetary_policy"):
            continue
        try:
            metrics = json.loads(er["metrics_json"] or "{}")
            if "pct_value" not in metrics:
                continue
            pct_val = float(metrics["pct_value"])
        except (ValueError, TypeError):
            continue
        by_econ.setdefault((er["agency"], er["indicator"], er["period_type"], er["data_period"]), []).append((pct_val, er))
    for (agency, ind, _ptype, _period), rows in by_econ.items():
        if len(rows) >= 2:
            v1, _r1 = rows[-2]
            v2, r2 = rows[-1]
            if abs(v2 - v1) >= 0.5:
                econ_shifts.append((agency, ind, v1, v2, r2.get("article_id")))

    # Detector 4: Cross-event convergence (linked events or multiple concurrent border events)
    signals: list[str] = []
    evidence_ids: list[str] = []
    score = 0

    if len(border_24h) >= 3 and spike_ratio >= 2.5:
        score += 2
        signals.append(f"Tần suất tin biên giới tăng đột biến: {len(border_24h)} bài/24h ({spike_ratio:.1f}x nền)")
        evidence_ids.extend(a["article_id"] for a in border_24h[:5])
    elif len(border_24h) >= 2:
        score += 1
        signals.append(f"Ghi nhận {len(border_24h)} tin biên giới trong 24h")
        evidence_ids.extend(a["article_id"] for a in border_24h[:3])

    if len(official_groups) >= 2:
        score += 2
        signals.append(f"{len(official_groups)} cơ quan chính thức phát thông tin liên tiếp trong 48h ({', '.join(official_groups[:4])})")
        evidence_ids.extend(a["article_id"] for a in official_48h[:4])

    def _event_article_ids(events: list[dict[str, Any]], limit: int = 4) -> list[str]:
        eids = [str(e["event_id"]) for e in events if e.get("event_id")][:limit]
        if not eids:
            return []
        placeholders = ",".join("?" for _ in eids)
        with db._lock:
            rows = db.conn.execute(
                f"SELECT DISTINCT article_id FROM timeline WHERE event_id IN ({placeholders}) ORDER BY reported_at DESC LIMIT ?",
                (*eids, limit),
            ).fetchall()
        return [str(r["article_id"]) for r in rows if r["article_id"]]

    if escalated_events:
        score += 2
        signals.append(f"{len(escalated_events)} sự kiện đang ở trạng thái leo thang/tranh chấp")
        evidence_ids.extend(_event_article_ids(escalated_events, limit=4))
    if contradictions:
        score += 2
        signals.append(f"Phát hiện {len(contradictions)} điểm mâu thuẫn tuyên bố")
        for c in contradictions[:2]:
            evidence_ids.extend([c["claim_a"]["article_id"], c["claim_b"]["article_id"]])
    border_events = [e for e in recent_events if e.get("topic") == "defense_border"]
    if len(border_events) >= 3:
        score += 1
        signals.append(f"Hội tụ {len(border_events)} sự kiện an ninh/biên giới gần đây")
        evidence_ids.extend(_event_article_ids(border_events, limit=4))

    if signals:
        unique_ev = list(dict.fromkeys(e for e in evidence_ids if e))
        level = _level_from_score(score, has_escalation_or_conflict=bool(escalated_events or contradictions))
        conf = round(min(0.95, 0.40 + 0.10 * len(signals) + 0.05 * len(unique_ev)), 2)
        alert = {
            "alert_id": stable_id("ew", "border_security" if border_24h else "strategic", day_key),
            "level": level,
            "title": "Cảnh báo biến động an ninh – đối ngoại khu vực" if border_24h or escalated_events else "Cảnh báo biến động tổng hợp",
            "topic": "border_security" if border_24h else "strategic",
            "signals": signals,
            "evidence_ids": unique_ev,
            "confidence": conf,
            "rationale": "; ".join(signals),
            "created_at": ts_now,
        }
        alerts.append(alert)

    if econ_shifts:
        ev_econ = [str(aid) for *_, aid in econ_shifts if aid]
        sig_econ = [f"{ag} {ind}: điều chỉnh từ {v1}% sang {v2}%" for ag, ind, v1, v2, _ in econ_shifts]
        econ_level = "Quan trọng" if len(econ_shifts) >= 2 else "Chú ý"
        alerts.append({
            "alert_id": stable_id("ew_econ", "economic", day_key),
            "level": econ_level,
            "title": "Biến động dự báo / chỉ số kinh tế Campuchia",
            "topic": "economic",
            "signals": sig_econ,
            "evidence_ids": ev_econ,
            "confidence": 0.85,
            "rationale": "; ".join(sig_econ),
            "created_at": ts_now,
        })

    if persist and alerts:
        with db._lock:
            for al in alerts:
                db.conn.execute(
                    """
                    INSERT INTO early_warning_alert(
                        alert_id, level, title, topic, signals_json, evidence_ids_json,
                        confidence, rationale, created_at, resolved_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                    ON CONFLICT(alert_id) DO UPDATE SET
                        level = excluded.level, title = excluded.title, signals_json = excluded.signals_json,
                        evidence_ids_json = excluded.evidence_ids_json, confidence = excluded.confidence,
                        rationale = excluded.rationale
                    """,
                    (
                        al["alert_id"], al["level"], al["title"], al["topic"],
                        json.dumps(al["signals"], ensure_ascii=False),
                        json.dumps(al["evidence_ids"], ensure_ascii=False),
                        al["confidence"], al["rationale"], al["created_at"],
                    ),
                )
            db.conn.commit()
    return alerts


def evaluate_warning_benchmark(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Measure false_alarm_rate and missed_alert_rate across labeled scenario timelines."""
    tp = fp = fn = tn = 0
    for idx, case in enumerate(cases):
        db = IntelligenceDB(":memory:")
        try:
            now = float(case.get("now") or 1_700_000_000.0)
            for item in case.get("items") or []:
                res = db.ingest_article(
                    item,
                    source_type=str(item.get("source_type") or ("official" if item.get("official") else "press")),
                    independence_group=str(item.get("independence_group") or ""),
                    now=float(item.get("ts") or now),
                )
                import event_intelligence
                import strategic_intelligence as si
                eng = event_intelligence.EventIntelligenceEngine(db)
                ev_res = eng.process_item(item, source_type=str(item.get("source_type") or "press"), now=float(item.get("ts") or now))
                si.extract_and_store_claim(db, item, article_id=res["article_id"], evidence_id=res["evidence_id"], event_id=ev_res["event_id"], now=float(item.get("ts") or now))
            alerts = evaluate_early_warnings(db, now=now, persist=False)
            min_expected = case.get("expected_alert")
            triggered_high = any(a["level"] in ("Chú ý", "Quan trọng", "Khẩn cấp") for a in alerts)
            if min_expected:
                if triggered_high:
                    tp += 1
                else:
                    fn += 1
            else:
                if triggered_high:
                    fp += 1
                else:
                    tn += 1
        finally:
            db.close()
    neg = fp + tn
    pos = tp + fn
    return {
        "cases": len(cases),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "false_alarm_rate": round(fp / neg, 3) if neg else 0.0,
        "missed_alert_rate": round(fn / pos, 3) if pos else 0.0,
    }

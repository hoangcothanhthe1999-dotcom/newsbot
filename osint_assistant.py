"""GĐ 10 Autonomous OSINT Intelligence Assistant & Unified Pipeline.

Combines all 10 stages (Persistent DB, Event Intelligence, Entity Graph,
Strategic Intelligence, Economic Platform, Early Warning) with grounded
hybrid retrieval and citation-enforced Q&A synthesis.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Self

import early_warning
import economic_intelligence
import entity_graph
import event_intelligence
import semantic_filter
import source_intelligence
import strategic_intelligence
from intelligence_db import IntelligenceDB


class OSINTPipeline:
    """End-to-end intelligence ingestion & analysis pipeline over IntelligenceDB."""

    def __init__(self, db_path: str | Path) -> None:
        self.db = IntelligenceDB(db_path)
        self.events = event_intelligence.EventIntelligenceEngine(self.db)
        self.econ = economic_intelligence.EconomicIntelligencePlatform(self.db)
        entity_graph.ensure_seed_entities(self.db)

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def ingest_item(self, item: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
        ts = float(now if now is not None else item.get("ts") or time.time())
        dom = str(item.get("domain") or "").lower().removeprefix("www.")
        stype = "official" if item.get("official") else str(item.get("source_type") or "press")
        igrp = str(item.get("independence_group") or source_intelligence.infer_independence_group(dom, str(item.get("source_id") or "")))

        sem = semantic_filter.evaluate_semantic_profile(item)
        ev_res = self.events.process_item(item, source_type=stype, independence_group=igrp, now=ts)
        art_id = ev_res["article_id"]
        with self.db._lock:
            evd_row = self.db.conn.execute(
                "SELECT evidence_id FROM evidence WHERE article_id = ? LIMIT 1", (art_id,)
            ).fetchone()
        evd_id = str(evd_row["evidence_id"]) if evd_row else ""

        claim_res = strategic_intelligence.extract_and_store_claim(
            self.db, item, article_id=art_id, evidence_id=evd_id, event_id=ev_res["event_id"], now=ts
        )
        ver_res = strategic_intelligence.verify_claims_cross_source(self.db, event_id=ev_res["event_id"])
        econ_res = self.econ.record_observation(item, article_id=art_id, now=ts)
        return {
            "article_id": art_id,
            "semantic": sem,
            "event": ev_res,
            "claim": claim_res,
            "verification": ver_res,
            "economic": econ_res,
        }

    def run_early_warnings(self, *, now: float | None = None) -> list[dict[str, Any]]:
        return early_warning.evaluate_early_warnings(self.db, now=now, persist=True)


def _format_citation(row: dict[str, Any]) -> str:
    src = row.get("source_name") or row.get("domain") or row.get("source_id") or "Nguồn"
    url = row.get("canonical_url") or row.get("source_url") or ""
    aid = row.get("article_id") or ""
    return f"[{aid} | {src}] {url}".strip()


_CROSS_LINGUAL_EXPANSIONS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("biên giới", "border", "ព្រំដែន", "ชายแดน", "边境"), ("border", "ceasefire", "gbc", "rbc", "preah", "vihear", "biên", "ព្រំដែន")),
    (("thái lan", "thái", "thailand", "thai", "ថៃ", "ไทย", "泰国"), ("thailand", "thai", "mfa.go.th", "thái")),
    (("campuchia", "cambodia", "កម្ពុជា", "กัมพูชา", "柬埔寨"), ("cambodia", "cambodian", "phnom", "penh", "khmer")),
    (("khoản vay", "vay", "viện trợ", "dự án", "loan", "grant"), ("loan", "grant", "credit", "disburse", "disbursed", "project", "approved", "adb", "world")),
    (("kinh tế", "thương mại", "xuất nhập khẩu", "gdp", "economic", "trade"), ("economic", "economy", "gdp", "trade", "export", "import", "inflation", "gdce", "mef", "nbc")),
    (("mâu thuẫn", "tranh chấp", "contradiction", "conflict"), ("denies", "denied", "disputed", "confirms", "clash")),
)


def _expand_cross_lingual_query(query: str) -> str:
    low = str(query or "").lower()
    extra: list[str] = []
    for triggers, expansions in _CROSS_LINGUAL_EXPANSIONS:
        if any(t in low for t in triggers):
            extra.extend(expansions)
    base_tokens = [t for t in str(query or "").replace('"', " ").split() if len(t) >= 2]
    merged = list(dict.fromkeys([*base_tokens[:12], *extra]))
    return " ".join(merged[:36])


class OSINTAssistant:
    """Grounded OSINT Q&A Assistant with zero-hallucination citation enforcement."""

    def __init__(self, db: IntelligenceDB) -> None:
        self.db = db
        self.econ = economic_intelligence.EconomicIntelligencePlatform(db)

    def retrieve_context(self, query: str, *, days: int = 30, now: float | None = None) -> dict[str, Any]:
        ts_now = float(now if now is not None else time.time())
        cutoff = ts_now - days * 86400.0
        q_low = str(query or "").lower()

        articles = self.db.search_articles_fts(_expand_cross_lingual_query(query), limit=15, since=cutoff)
        # Fallback keyword/window scan for short/multi-word OSINT queries
        if not articles:
            with self.db._lock:
                rows = self.db.conn.execute(
                    """
                    SELECT a.*, s.source_name, s.independence_group
                    FROM article a JOIN source s ON s.source_id = a.source_id
                    WHERE COALESCE(a.published_at, a.discovered_at) >= ?
                    ORDER BY COALESCE(a.published_at, a.discovered_at) DESC LIMIT 40
                    """,
                    (cutoff,),
                ).fetchall()
            q_words = [w for w in q_low.split() if len(w) >= 3]
            articles = [
                dict(r) for r in rows
                if not q_words or any(w in f"{r['title']} {r['desc_text']}".lower() for w in q_words)
            ][:15]
        else:
            # Enrich FTS articles with source_name
            with self.db._lock:
                enriched = []
                for a in articles:
                    srow = self.db.conn.execute("SELECT source_name FROM source WHERE source_id = ?", (a["source_id"],)).fetchone()
                    enriched.append({**a, "source_name": srow["source_name"] if srow else a["domain"]})
                articles = enriched

        # Entity profile lookup if query mentions any known entity
        entity_profiles: list[dict[str, Any]] = []
        with self.db._lock:
            aliases = self.db.conn.execute("SELECT alias, alias_normalized, entity_id FROM entity_alias").fetchall()
        seen_eids: set[str] = set()
        for al in aliases:
            if len(al["alias_normalized"]) >= 3 and re.search(rf"(?<!\w){re.escape(al['alias_normalized'])}(?!\w)", q_low) and al["entity_id"] not in seen_eids:
                seen_eids.add(al["entity_id"])
                prof = entity_graph.query_entity_profile(self.db, al["alias"])
                if prof:
                    entity_profiles.append(prof)

        # Strategic axis & contradictions
        q_terms = [t for t in _expand_cross_lingual_query(query).lower().split() if len(t) >= 3]
        axis_terms = [w for w in ("border", "biên giới", "thailand", "thái", "adb", "economic", "kinh tế", "cambodia", "campuchia") if w in q_low]
        if not axis_terms and q_terms:
            axis_terms = q_terms[:8]
        cross_events = strategic_intelligence.analyze_cross_event_axis(self.db, axis_terms, days=days, now=ts_now)

        def _on_topic(*parts: Any) -> bool:
            blob = " ".join(str(x or "") for x in parts).lower()
            return not q_terms or any(t in blob for t in q_terms)

        contradictions = [
            c for c in strategic_intelligence.detect_contradictions(self.db, since=cutoff, now=ts_now)
            if _on_topic(c.get("predicate"), c.get("actor"), c["claim_a"].get("title"), c["claim_b"].get("title"))
        ]

        # Economic observations (filtered to query topic when query has meaningful terms)
        with self.db._lock:
            econ_rows = [
                dict(r)
                for r in self.db.conn.execute(
                    """
                    SELECT eo.*, a.canonical_url, a.title AS article_title
                    FROM econ_observation eo
                    LEFT JOIN article a ON a.article_id = eo.article_id
                    WHERE eo.observed_at >= ?
                    ORDER BY eo.observed_at DESC LIMIT 60
                    """,
                    (cutoff,),
                ).fetchall()
                if _on_topic(r["agency"], r["indicator"], r["article_title"], r["project_ref"], r["data_period"])
            ][:20]
            warnings = [
                dict(r)
                for r in self.db.conn.execute(
                    "SELECT * FROM early_warning_alert WHERE created_at >= ? ORDER BY created_at DESC LIMIT 10",
                    (cutoff,),
                ).fetchall()
                if _on_topic(r["title"], r["topic"], r["rationale"])
            ]

        return {
            "query": query,
            "window_days": days,
            "articles": articles,
            "entity_profiles": entity_profiles,
            "events": cross_events["events"],
            "contradictions": contradictions,
            "economic_observations": econ_rows,
            "early_warnings": warnings,
        }

    def answer_query(
        self,
        query: str,
        *,
        days: int = 30,
        now: float | None = None,
        llm_fn: Any = None,
    ) -> dict[str, Any]:
        ctx = self.retrieve_context(query, days=days, now=now)
        citations: list[str] = []
        seen_art: set[str] = set()
        for art in ctx["articles"]:
            aid = str(art.get("article_id") or "")
            if aid and aid not in seen_art:
                seen_art.add(aid)
                citations.append(_format_citation(art))

        sections: list[str] = [f"Báo cáo OSINT (cửa sổ {days} ngày) cho truy vấn: «{query}»"]

        if ctx["early_warnings"]:
            ew_lines = [f"- [{w['level']}] {w['title']}: {w['rationale']}" for w in ctx["early_warnings"][:3]]
            sections.append("Cảnh báo sớm:\n" + "\n".join(ew_lines))

        if ctx["events"]:
            ev_lines = []
            for ev in ctx["events"][:5]:
                upd_n = len(ev.get("updates") or [])
                ev_lines.append(f"- {ev['canonical_title']} (trạng thái={ev['status']}, diễn biến={upd_n})")
            sections.append("Sự kiện & diễn biến liên quan:\n" + "\n".join(ev_lines))

        if ctx["contradictions"]:
            c_lines = [
                f"- Mâu thuẫn ({c['type']}): «{c['claim_a']['title']}» [{c['claim_a']['article_id']}] vs «{c['claim_b']['title']}» [{c['claim_b']['article_id']}]"
                for c in ctx["contradictions"][:4]
            ]
            sections.append("Điểm mâu thuẫn ghi nhận:\n" + "\n".join(c_lines))

        if ctx["economic_observations"]:
            ec_lines = []
            for eo in ctx["economic_observations"][:5]:
                metrics = json.loads(eo["metrics_json"] or "{}")
                ec_lines.append(
                    f"- {eo['agency']} | {eo['indicator']} ({eo['period_type']} {eo['data_period']}): "
                    f"milestone={eo['milestone'] or 'n/a'}, metrics={metrics} [{eo.get('article_id') or ''}]"
                )
            sections.append("Dữ liệu kinh tế – dự án:\n" + "\n".join(ec_lines))

        if ctx["entity_profiles"]:
            ent_lines = []
            for prof in ctx["entity_profiles"][:3]:
                e = prof["entity"]
                ent_lines.append(
                    f"- {e['canonical_name']} ({e['entity_type']}): "
                    f"{len(prof['outgoing_relations']) + len(prof['incoming_relations'])} quan hệ có bằng chứng, "
                    f"{len(prof['recorded_claims'])} tuyên bố"
                )
            sections.append("Hồ sơ chủ thể liên quan:\n" + "\n".join(ent_lines))

        if not (ctx["articles"] or ctx["events"] or ctx["economic_observations"]):
            sections.append("Chưa có dữ liệu lưu trữ khớp truy vấn trong kho IntelligenceDB.")

        if citations:
            sections.append("Nguồn gốc truy xuất:\n" + "\n".join(f"{i}. {c}" for i, c in enumerate(citations[:10], 1)))

        answer_text = "\n\n".join(sections)
        if llm_fn is not None and citations:
            prompt = (
                "Chỉ tổng hợp trả lời tiếng Việt ngắn gọn DỰA TRÊN DỮ LIỆU SAU, giữ nguyên mã trích dẫn [art_...], "
                "tuyệt đối không thêm thông tin ngoài ngữ cảnh:\n\n" + answer_text
            )
            try:
                synthesized = str(llm_fn(prompt) or "").strip()
                if synthesized and any(aid in synthesized for aid in seen_art):
                    answer_text = synthesized + "\n\nNguồn gốc truy xuất:\n" + "\n".join(f"{i}. {c}" for i, c in enumerate(citations[:10], 1))
            except Exception:
                pass

        return {
            "answer": answer_text,
            "citations": citations,
            "evidence_count": len(citations),
            "context_counts": {
                "articles": len(ctx["articles"]),
                "events": len(ctx["events"]),
                "contradictions": len(ctx["contradictions"]),
                "economic": len(ctx["economic_observations"]),
                "warnings": len(ctx["early_warnings"]),
            },
        }

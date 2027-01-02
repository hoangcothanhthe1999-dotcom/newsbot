"""Cross-Side Narrative Diff (Cambodia vs Thailand vs International) over IntelligenceDB."""
from __future__ import annotations

import re
import time
from typing import Any

from intelligence_db import IntelligenceDB

_CAMBODIA_MARKERS = (
    ".gov.kh",
    ".com.kh",
    "akp",
    "freshnews",
    "khmertimes",
    "phnompenhpost",
    "postkhmer",
    "kampucheathmey",
    "kiripost",
    "cambodianess",
    "ministryofinformation",
    "dap-news",
    "kohsantepheap",
)

_THAILAND_MARKERS = (
    ".go.th",
    ".co.th",
    ".or.th",
    ".mi.th",
    "nationthailand",
    "bangkokpost",
    "thaipbs",
    "khaosod",
    "matichon",
    "thairath",
    "mgronline",
    "komchadluek",
)

_MAX_MATCHED = 120


def classify_narrative_side(article: dict[str, Any]) -> str:
    """Classify an article into 'cambodia', 'thailand', or 'international'."""
    blob = " ".join(
        str(article.get(k) or "")
        for k in ("domain", "canonical_url", "source_id", "source_name")
    ).lower()
    if any(m in blob for m in _CAMBODIA_MARKERS):
        return "cambodia"
    if any(m in blob for m in _THAILAND_MARKERS):
        return "thailand"
    return "international"


def build_cross_side_diff(
    db: IntelligenceDB,
    *,
    query: str = "",
    days: int = 14,
    now: float | None = None,
) -> dict[str, Any]:
    """Group recent articles matching query by narrative side for quick comparison."""
    ts_now = float(now if now is not None else time.time())
    cutoff = ts_now - days * 86400.0
    q = (query or "").strip()
    q_terms = [t.lower() for t in q.split() if len(t) >= 2]
    matched: list[dict[str, Any]] = []

    with db._lock:
        cur = db.conn.execute(
            """
            SELECT a.article_id, a.title, a.desc_text, a.canonical_url, a.domain,
                   a.source_id, COALESCE(s.source_name, a.domain) AS source_name,
                   COALESCE(a.published_at, a.discovered_at) AS effective_ts
            FROM article a
            LEFT JOIN source s ON s.source_id = a.source_id
            WHERE COALESCE(a.published_at, a.discovered_at) >= ?
            ORDER BY effective_ts DESC
            """,
            (cutoff,),
        )
        try:
            # Filter first, cap after: a SQL LIMIT before the keyword filter hid older matches
            # inside the window. Python lower() keeps Unicode case-folding that SQLite LIKE lacks.
            def _term_hit(term: str, blob: str) -> bool:
                if term.isascii():
                    return bool(re.search(rf"(?<![a-z0-9]){re.escape(term)}(?:s|es)?(?![a-z0-9])", blob))
                return term in blob

            for r in cur:
                text_blob = f"{r['title'] or ''} {r['desc_text'] or ''}".lower()
                if q_terms and not any(_term_hit(t, text_blob) for t in q_terms):
                    continue
                matched.append(dict(r))
                if len(matched) >= _MAX_MATCHED:
                    break
        finally:
            cur.close()

    sides: dict[str, list[dict[str, Any]]] = {
        "cambodia": [],
        "thailand": [],
        "international": [],
    }
    for row in matched:
        side = classify_narrative_side(row)
        if len(sides[side]) < 4:
            sides[side].append(row)

    active_sides = [s for s, items in sides.items() if items]
    return {
        "query": q,
        "days": days,
        "total_matched": len(matched),
        "active_sides": active_sides,
        "has_cross_side": len(active_sides) >= 2,
        "sides": sides,
    }


def format_narrative_diff(diff: dict[str, Any]) -> str:
    """Format cross-side narrative comparison into a Telegram-safe summary."""
    query_label = diff.get("query") or "toàn bộ chủ đề"
    if not diff.get("total_matched"):
        return f"Chưa có bài viết nào khớp «{query_label}» trong {diff.get('days', 14)} ngày qua."

    labels = {
        "cambodia": "Phía Campuchia",
        "thailand": "Phía Thái Lan",
        "international": "Nguồn quốc tế / đa phương",
    }
    lines = [f"Đối chiếu góc nhìn ({diff.get('days', 14)} ngày) — «{query_label}»:"]
    for side_key in ("cambodia", "thailand", "international"):
        items = diff["sides"].get(side_key) or []
        if not items:
            continue
        lines.append(f"\n[{labels[side_key]}]")
        for art in items[:3]:
            lines.append(
                f"• {art['source_name']}: {str(art['title'])[:140]}\n  {art['canonical_url']}"
            )
    if not diff.get("has_cross_side"):
        lines.append("\n(Lưu ý: Hiện mới ghi nhận đưa tin từ 1 phía.)")
    return "\n".join(lines)

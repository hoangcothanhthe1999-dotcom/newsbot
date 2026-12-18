"""GĐ 5 Cambodia Persistent Intelligence Database (SQLite WAL + FTS5).

Implements the 9 core long-term intelligence tables (article, source, event,
entity, claim, evidence, timeline, assessment, relation) plus economic series
and early-warning storage, with strict provenance and non-destructive history.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Self

SCHEMA_VERSION = 9

_DDL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source (
    source_id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    domain TEXT NOT NULL,
    source_type TEXT NOT NULL,
    independence_group TEXT NOT NULL,
    trust_score INTEGER NOT NULL DEFAULT 50,
    country TEXT NOT NULL DEFAULT 'INTL',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS article (
    article_id TEXT PRIMARY KEY,
    canonical_url TEXT NOT NULL,
    title TEXT NOT NULL,
    desc_text TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL REFERENCES source(source_id),
    domain TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'unknown',
    published_at REAL,
    discovered_at REAL NOT NULL,
    content_hash TEXT NOT NULL,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    raw_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_article_url ON article(canonical_url);
CREATE INDEX IF NOT EXISTS idx_article_pub ON article(published_at);
CREATE INDEX IF NOT EXISTS idx_article_disc ON article(discovered_at);

CREATE TABLE IF NOT EXISTS event (
    event_id TEXT PRIMARY KEY,
    thread_key TEXT NOT NULL UNIQUE,
    canonical_title TEXT NOT NULL,
    topic TEXT NOT NULL DEFAULT 'general',
    status TEXT NOT NULL DEFAULT 'active',
    first_seen_at REAL NOT NULL,
    last_updated_at REAL NOT NULL,
    primary_actors_json TEXT NOT NULL DEFAULT '[]',
    locations_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_event_updated ON event(last_updated_at);

CREATE TABLE IF NOT EXISTS event_relation (
    link_id TEXT PRIMARY KEY,
    src_event_id TEXT NOT NULL REFERENCES event(event_id),
    relation_type TEXT NOT NULL,
    dst_event_id TEXT NOT NULL REFERENCES event(event_id),
    evidence_article_id TEXT NOT NULL REFERENCES article(article_id),
    created_at REAL NOT NULL,
    UNIQUE(src_event_id, relation_type, dst_event_id)
);

CREATE TABLE IF NOT EXISTS entity (
    entity_id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_alias (
    alias_id TEXT PRIMARY KEY,
    entity_id TEXT NOT NULL REFERENCES entity(entity_id),
    alias TEXT NOT NULL,
    alias_normalized TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en',
    valid_from TEXT,
    valid_to TEXT,
    UNIQUE(entity_id, alias_normalized)
);
CREATE INDEX IF NOT EXISTS idx_alias_norm ON entity_alias(alias_normalized);

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT PRIMARY KEY,
    article_id TEXT NOT NULL REFERENCES article(article_id),
    source_id TEXT NOT NULL REFERENCES source(source_id),
    independence_group TEXT NOT NULL,
    excerpt TEXT NOT NULL DEFAULT '',
    captured_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS claim (
    claim_id TEXT PRIMARY KEY,
    event_id TEXT REFERENCES event(event_id),
    article_id TEXT NOT NULL REFERENCES article(article_id),
    evidence_id TEXT NOT NULL REFERENCES evidence(evidence_id),
    subject_entity_id TEXT REFERENCES entity(entity_id),
    subject_name TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_value TEXT NOT NULL,
    attribution TEXT NOT NULL,
    stance TEXT NOT NULL DEFAULT 'asserts',
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    reported_at REAL NOT NULL,
    valid_from TEXT
);
CREATE INDEX IF NOT EXISTS idx_claim_event ON claim(event_id);
CREATE INDEX IF NOT EXISTS idx_claim_subj ON claim(subject_entity_id);

CREATE TABLE IF NOT EXISTS timeline (
    update_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES event(event_id),
    article_id TEXT NOT NULL REFERENCES article(article_id),
    evidence_id TEXT NOT NULL REFERENCES evidence(evidence_id),
    development_class TEXT NOT NULL,
    lifecycle_stage TEXT NOT NULL,
    summary TEXT NOT NULL,
    effective_time REAL,
    reported_at REAL NOT NULL,
    supersedes_update_id TEXT REFERENCES timeline(update_id),
    is_correction INTEGER NOT NULL DEFAULT 0,
    conflict_with_update_id TEXT REFERENCES timeline(update_id),
    version_num INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_timeline_event ON timeline(event_id, reported_at);

CREATE TABLE IF NOT EXISTS assessment (
    assessment_id TEXT PRIMARY KEY,
    event_id TEXT REFERENCES event(event_id),
    scope TEXT NOT NULL,
    summary TEXT NOT NULL,
    confidence REAL NOT NULL,
    evidence_ids_json TEXT NOT NULL,
    method_version TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS relation (
    relation_id TEXT PRIMARY KEY,
    src_entity_id TEXT NOT NULL REFERENCES entity(entity_id),
    predicate TEXT NOT NULL,
    dst_entity_id TEXT NOT NULL REFERENCES entity(entity_id),
    evidence_id TEXT NOT NULL REFERENCES evidence(evidence_id),
    article_id TEXT NOT NULL REFERENCES article(article_id),
    valid_from TEXT,
    valid_to TEXT,
    confidence REAL NOT NULL DEFAULT 1.0,
    created_at REAL NOT NULL,
    CHECK(length(trim(evidence_id)) > 0 AND length(trim(article_id)) > 0)
);
CREATE INDEX IF NOT EXISTS idx_rel_src ON relation(src_entity_id);
CREATE INDEX IF NOT EXISTS idx_rel_dst ON relation(dst_entity_id);

CREATE TABLE IF NOT EXISTS econ_observation (
    obs_id TEXT PRIMARY KEY,
    agency TEXT NOT NULL,
    indicator TEXT NOT NULL,
    period_type TEXT NOT NULL,
    data_period TEXT NOT NULL DEFAULT '',
    project_ref TEXT NOT NULL DEFAULT '',
    milestone TEXT NOT NULL DEFAULT '',
    metrics_json TEXT NOT NULL,
    article_id TEXT REFERENCES article(article_id),
    observed_at REAL NOT NULL,
    is_preliminary INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_econ_series ON econ_observation(agency, indicator, period_type, observed_at);

CREATE TABLE IF NOT EXISTS early_warning_alert (
    alert_id TEXT PRIMARY KEY,
    level TEXT NOT NULL CHECK(level IN ('Theo dõi','Chú ý','Quan trọng','Khẩn cấp')),
    title TEXT NOT NULL,
    topic TEXT NOT NULL,
    signals_json TEXT NOT NULL,
    evidence_ids_json TEXT NOT NULL,
    confidence REAL NOT NULL,
    rationale TEXT NOT NULL,
    created_at REAL NOT NULL,
    resolved_at REAL
);

CREATE VIRTUAL TABLE IF NOT EXISTS article_fts USING fts5(
    article_id UNINDEXED,
    title,
    desc_text,
    domain
);

CREATE VIRTUAL TABLE IF NOT EXISTS event_fts USING fts5(
    event_id UNINDEXED,
    canonical_title,
    topic
);

CREATE VIRTUAL TABLE IF NOT EXISTS claim_fts USING fts5(
    claim_id UNINDEXED,
    subject_name,
    predicate,
    object_value,
    attribution
);

-- Non-destructive guarantees: prevent deleting historical corrections or assessments.
CREATE TRIGGER IF NOT EXISTS timeline_no_delete BEFORE DELETE ON timeline
BEGIN SELECT RAISE(ABORT, 'timeline history is append-only; use supersedes_update_id'); END;

CREATE TRIGGER IF NOT EXISTS assessment_no_delete BEFORE DELETE ON assessment
BEGIN SELECT RAISE(ABORT, 'assessment history is append-only'); END;
"""


def stable_id(prefix: str, *parts: Any) -> str:
    raw = "|".join(str(p or "") for p in parts)
    return f"{prefix}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]}"


class IntelligenceDB:
    """Thread-safe SQLite WAL + FTS5 persistent store for Cambodia OSINT Intelligence."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=5.0)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            # Fail closed on a database created by a newer schema. In particular,
            # never relabel it as the current version before reviewing migrations.
            tables = {str(row[0]) for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
            if "schema_meta" in tables:
                row = self.conn.execute(
                    "SELECT value FROM schema_meta WHERE key='schema_version'"
                ).fetchone()
                if row is None:
                    raise RuntimeError("IntelligenceDB schema version is missing; refusing unsafe initialization")
                try:
                    existing_version = int(row[0])
                except (TypeError, ValueError) as exc:
                    raise RuntimeError("IntelligenceDB schema version is invalid; refusing unsafe initialization") from exc
                if existing_version != SCHEMA_VERSION:
                    raise RuntimeError(
                        f"Unsupported IntelligenceDB schema version {existing_version}; expected {SCHEMA_VERSION}"
                    )
            self.conn.executescript(_DDL)
            self.conn.execute("INSERT OR IGNORE INTO schema_meta(key, value) VALUES ('schema_version', ?)",
                              (str(SCHEMA_VERSION),))
            self.conn.commit()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def upsert_source(
        self,
        *,
        source_id: str,
        source_name: str,
        domain: str,
        source_type: str = "press",
        independence_group: str = "",
        trust_score: int = 60,
        country: str = "INTL",
        now: float | None = None,
    ) -> str:
        ts = float(now if now is not None else time.time())
        grp = independence_group or f"dom:{domain or source_id}"
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO source(source_id, source_name, domain, source_type, independence_group, trust_score, country, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    source_name=excluded.source_name,
                    domain=excluded.domain,
                    source_type=excluded.source_type,
                    independence_group=excluded.independence_group,
                    trust_score=excluded.trust_score,
                    country=excluded.country,
                    updated_at=excluded.updated_at
                """,
                (source_id, source_name, domain, source_type, grp, int(trust_score), country, ts),
            )
            self.conn.commit()
        return source_id

    def ingest_article(
        self,
        item: dict[str, Any],
        *,
        source_type: str = "press",
        independence_group: str = "",
        trust_score: int = 65,
        country: str = "INTL",
        now: float | None = None,
    ) -> dict[str, str]:
        """Persist an article, its source, and a primary Evidence record atomically."""
        ts_now = float(now if now is not None else time.time())
        url = str(item.get("real_link") or item.get("link") or "").strip()
        title = str(item.get("title") or "").strip()
        desc = str(item.get("desc") or "").strip()
        domain = str(item.get("domain") or "").lower().removeprefix("www.")
        src_name = str(item.get("source") or domain or "unknown").strip()
        src_id = str(item.get("source_id") or (f"src:{domain}" if domain else stable_id("src", src_name)))
        lang = str(item.get("lang") or "unknown")
        pub_at = item.get("published_at")
        if pub_at is None and item.get("time_basis") in ("published", "exact"):
            pub_at = item.get("ts")
        disc_at = float(item.get("discovered_at") or item.get("ts") or ts_now)
        art_id = str(item.get("id") or stable_id("art", url or title))
        chash = hashlib.sha256(f"{title}\n{desc}".encode()).hexdigest()
        grp = independence_group or (f"dom:{domain}" if domain else src_id)
        if (not source_type or source_type == "press") and item.get("official"):
            source_type = "official"

        with self._lock:
            self.conn.execute(
                """
                INSERT INTO source(source_id, source_name, domain, source_type, independence_group, trust_score, country, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO NOTHING
                """,
                (src_id, src_name, domain, source_type, grp, int(trust_score), country, ts_now),
            )
            cur = self.conn.execute("SELECT 1 FROM article WHERE article_id = ?", (art_id,)).fetchone()
            if cur is None:
                prov = {"url": url, "source": src_name, "published_raw": item.get("published_raw")}
                self.conn.execute(
                    """
                    INSERT INTO article(article_id, canonical_url, title, desc_text, source_id, domain, language,
                                        published_at, discovered_at, content_hash, provenance_json, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        art_id, url, title, desc, src_id, domain, lang,
                        float(pub_at) if isinstance(pub_at, (int, float)) else None,
                        disc_at, chash,
                        json.dumps(prov, ensure_ascii=False),
                        json.dumps(item, ensure_ascii=False, default=str),
                    ),
                )
                self.conn.execute(
                    "INSERT INTO article_fts(article_id, title, desc_text, domain) VALUES (?, ?, ?, ?)",
                    (art_id, title, desc, domain),
                )
            ev_id = stable_id("evd", art_id, src_id)
            self.conn.execute(
                """
                INSERT OR IGNORE INTO evidence(evidence_id, article_id, source_id, independence_group, excerpt, captured_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ev_id, art_id, src_id, grp, f"{title}. {desc}"[:500], ts_now),
            )
            self.conn.commit()
        return {"article_id": art_id, "source_id": src_id, "evidence_id": ev_id}

    def search_articles_fts(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """Full-text search across stored articles using SQLite FTS5."""
        tokens = [t for t in str(query or "").replace('"', " ").split() if len(t) >= 2]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:20])
        with self._lock:
            try:
                rows = self.conn.execute(
                    """
                    SELECT a.* FROM article_fts f
                    JOIN article a ON a.article_id = f.article_id
                    WHERE article_fts MATCH ?
                    ORDER BY COALESCE(a.published_at, a.discovered_at) DESC
                    LIMIT ?
                    """,
                    (fts_query, int(limit)),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [dict(r) for r in rows]

    def sync_from_event_store_v8(self, shadow_db_path: str | Path, *, limit: int = 1000) -> int:
        """Import articles read-only from PR #219 EventStore v8 SQLite DB."""
        p = Path(shadow_db_path)
        if not p.exists():
            return 0
        src = sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True, timeout=2.0)
        src.row_factory = sqlite3.Row
        imported = 0
        try:
            rows = src.execute(
                "SELECT article_id, canonical_url, original_url, title_original, source_id, source_name, "
                "source_family, language, published_at, first_seen_at FROM article ORDER BY ingested_at ASC LIMIT ?",
                (int(limit),),
            ).fetchall()
            for r in rows:
                url = str(r["canonical_url"] or r["original_url"] or "")
                dom = url.split("/")[2].lower().removeprefix("www.") if "://" in url else ""
                self.ingest_article(
                    {
                        "id": str(r["article_id"]),
                        "title": str(r["title_original"] or ""),
                        "link": url,
                        "domain": dom,
                        "source": str(r["source_name"] or dom or "unknown"),
                        "source_id": str(r["source_id"] or f"src:{dom}"),
                        "lang": str(r["language"] or "unknown"),
                    },
                    independence_group=str(r["source_family"] or ""),
                )
                imported += 1
        except sqlite3.Error:
            return imported
        finally:
            src.close()
        return imported

    def verify_provenance_integrity(self) -> list[str]:
        """Audit that every claim, relation, timeline, and assessment traces back to real articles/evidence."""
        issues: list[str] = []
        with self._lock:
            fk = self.conn.execute("PRAGMA foreign_key_check").fetchall()
            if fk:
                issues.append(f"foreign_key_violations={len(fk)}")
            bad_rel = self.conn.execute(
                "SELECT COUNT(*) FROM relation WHERE trim(evidence_id) = '' OR trim(article_id) = ''"
            ).fetchone()[0]
            if bad_rel:
                issues.append(f"relations_missing_evidence={bad_rel}")
            for tbl in ("claim", "timeline"):
                missing = self.conn.execute(
                    f"SELECT COUNT(*) FROM {tbl} t WHERE NOT EXISTS (SELECT 1 FROM article a WHERE a.article_id = t.article_id)"
                ).fetchone()[0]
                if missing:
                    issues.append(f"{tbl}_orphan_articles={missing}")
        return issues

    def stats(self) -> dict[str, int]:
        tables = (
            "source", "article", "event", "entity", "entity_alias",
            "claim", "evidence", "timeline", "assessment", "relation",
            "econ_observation", "early_warning_alert",
        )
        with self._lock:
            return {t: int(self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in tables}

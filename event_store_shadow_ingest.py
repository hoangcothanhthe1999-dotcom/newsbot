"""Opt-in shadow ingest of fetched items into the EventStore (PR219 integration, default OFF).

Enabled only when ``NEWSBOT_EVENT_STORE_SHADOW_DB`` names a SQLite file. Unset or empty: nothing is
imported, opened or written. Shadow means write-only observation: the bot never reads from the store, so
its decisions, dedupe state and Telegram output cannot depend on it. Every failure is contained here and
reported to the caller as ``None``; the caller must never let it break a run.

Scope: article rows plus two identity keys (canonical URL, content hash) per item, written atomically with
``A1Ledger.ingest_article``. No decisions, events or assessments. The database is created and provisioned on
first use (one system bootstrap actor, one ingest actor limited to ``CAP_LEDGER_APPEND``).
"""
from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

ENV_DB = "NEWSBOT_EVENT_STORE_SHADOW_DB"
BOOTSTRAP_ACTOR = "newsbot:bootstrap"
INGEST_ACTOR = "newsbot:shadow-ingest"
URL_NORMALIZATION = "shadow-url-v1"
CONTENT_NORMALIZATION = "shadow-content-v1"

_lock = threading.Lock()
_open: dict[str, tuple[Any, Any]] = {}


@dataclass
class ShadowStats:
    ingested: int = 0
    duplicate: int = 0
    skipped: int = 0


def enabled() -> str | None:
    path = os.environ.get(ENV_DB, "").strip()
    return path or None


def canonical_url(link: str, tracking_keys: Iterable[str]) -> str:
    """Lower-case scheme/host, drop fragment, tracking params and trailing slash; sort the remaining query."""
    drop = {k.lower() for k in tracking_keys}
    parts = urlparse(link)
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in drop)
    path = parts.path.rstrip("/") or "/"
    return urlunparse((parts.scheme.lower(), (parts.hostname or "").lower(), path, "", urlencode(query), ""))


def build_rows(
    item: dict[str, Any], *, normalize: Callable[[str], str], tracking_keys: Iterable[str], now: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    canonical = canonical_url(item["link"], tracking_keys)
    article_id = "ART-" + hashlib.sha1(canonical.encode()).hexdigest()[:16]
    article = {
        "article_id": article_id, "canonical_url": canonical, "original_url": item["link"],
        "title_original": item["title"], "title_normalized": normalize(item["title"]),
        "source_name": item.get("source"), "language": item.get("lang") or "und", "ingested_at": now,
    }
    content_hash = hashlib.sha256(normalize(item["title"] + "\n" + (item.get("desc") or "")).encode()).hexdigest()
    identities = [
        {"identity_id": "IDN-U-" + article_id, "identity_type": "canonical_url_version", "identity_value": canonical,
         "normalization_version": URL_NORMALIZATION, "observed_at": now},
        {"identity_id": "IDN-C-" + article_id, "identity_type": "content_hash", "identity_value": content_hash,
         "normalization_version": CONTENT_NORMALIZATION, "observed_at": now},
    ]
    return article, identities


def _context(actor_id: str) -> Any:
    from event_store_write import TrustedActorContext

    return TrustedActorContext(actor_id, "newsbot-shadow-service", "service:" + actor_id)


def _provision(path: str, now: str) -> None:
    import event_store_ledger as ledger
    from event_store import EventStore

    boot = EventStore(path, actor_context=_context(BOOTSTRAP_ACTOR))
    try:
        if boot.connection.execute("SELECT count(*) FROM actor").fetchone()[0] == 0:
            boot.bootstrap(actor_type="system", display_label="Newsbot shadow bootstrap", created_at=now)
        if boot.connection.execute("SELECT 1 FROM actor WHERE actor_id=?", (INGEST_ACTOR,)).fetchone() is None:
            boot.register_actor(
                actor_id=INGEST_ACTOR, actor_type="system", display_label="Newsbot shadow ingest", created_at=now,
                created_by_actor_id=BOOTSTRAP_ACTOR, capabilities=(ledger.CAP_LEDGER_APPEND,),
            )
    finally:
        boot.close()


def _session(path: str, now: str) -> tuple[Any, Any]:
    cached = _open.get(path)
    if cached is not None:
        return cached
    from event_store import EventStore
    from event_store_a1 import A1Ledger

    _provision(path, now)
    store = EventStore(path, actor_context=_context(INGEST_ACTOR))
    session = (store, A1Ledger(store, actor_id=INGEST_ACTOR))
    _open[path] = session
    return session


def close_all() -> None:
    with _lock:
        for store, _ in _open.values():
            try:
                store.close()
            except Exception:
                pass
        _open.clear()


def shadow_ingest(
    items: Iterable[dict[str, Any]], *, normalize: Callable[[str], str], tracking_keys: Iterable[str],
) -> ShadowStats | None:
    """Write items to the shadow store. None when disabled or on any failure; never raises."""
    path = enabled()
    if path is None:
        return None
    stats = ShadowStats()
    try:
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        keys = tuple(tracking_keys)
        with _lock:
            store, a1 = _session(path, now)
            for item in items:
                try:
                    article, identities = build_rows(item, normalize=normalize, tracking_keys=keys, now=now)
                except (KeyError, TypeError, ValueError):
                    stats.skipped += 1
                    continue
                known = store.connection.execute(
                    "SELECT 1 FROM article_identity WHERE identity_type='canonical_url_version' "
                    "AND identity_value=? AND normalization_version=?", (article["canonical_url"], URL_NORMALIZATION),
                ).fetchone()
                if known is not None:
                    stats.duplicate += 1
                    continue
                a1.ingest_article(article=article, identities=identities)
                stats.ingested += 1
        return stats
    except Exception:
        return None

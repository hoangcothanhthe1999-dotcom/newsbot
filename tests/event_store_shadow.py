"""Offline shadow-ingest harness for PR219 phase 5 (isolated integration check).

Bot-shaped items go through the bot's own deterministic filter (``bot.pre_decide``) and are then written to a
schema-v8 EventStore through the public API only. Nothing here opens a production database, a network socket,
Telegram or an AI provider. Links of golden rows are synthetic (``https://<domain>/golden/<id>``); titles are the
real labelled titles from ``golden/``.

Run as a worker (used by the SIGKILL test)::

    python tests/event_store_shadow.py DB_PATH N_SYNTHETIC

It prints one line per processed item (flushed) so a parent process can kill it at an exact point.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

ROOT = Path(__file__).resolve().parent.parent
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

URL_NORMALIZATION = "shadow-url-v1"
CONTENT_NORMALIZATION = "shadow-content-v1"
INGESTED_AT = "2026-12-07T00:00:00Z"
OBSERVED_AT = "2026-12-07T00:00:01Z"
SHADOW_TABLES = ("article", "article_identity")


@dataclass
class Stats:
    ingested: int = 0
    duplicate: int = 0
    dropped_upstream: int = 0
    repaired: int = 0
    ids: list[str] = field(default_factory=list)


def golden_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name in ("golden_set.jsonl", "golden_holdout.jsonl"):
        with open(ROOT / "golden" / name, encoding="utf-8") as handle:
            rows.extend(json.loads(line) for line in handle if line.strip())
    return rows


def golden_items(bot: Any) -> list[dict[str, Any]]:
    return [
        {"id": hashlib.sha1(f"https://{r['domain']}/golden/{r['id']}".encode()).hexdigest()[:16], "title": r["title"],
         "desc": r.get("desc", ""), "source": r["domain"], "domain": r["domain"],
         "link": f"https://{r['domain']}/golden/{r['id']}", "official": bool(r.get("official", False)),
         "lang": bot.detect_lang(r["title"]), "_label": r["label"]}
        for r in golden_rows()
    ]


def synthetic_items(bot: Any, count: int) -> list[dict[str, Any]]:
    domains = ("khmertimeskh.com", "bangkokpost.com", "phnompenhpost.com", "nationthailand.com")
    items = []
    for i in range(count):
        link = f"https://{domains[i % len(domains)]}/synthetic/{i:06d}"
        title = f"Cambodia Thailand border committee meeting round {i}"
        items.append({"id": hashlib.sha1(link.encode()).hexdigest()[:16], "title": title, "desc": f"synthetic item {i}",
                      "source": domains[i % 4], "domain": domains[i % 4], "link": link, "official": False,
                      "lang": bot.detect_lang(title)})
    return items


def canonical_url(bot: Any, link: str) -> str:
    """Lower-case scheme/host, drop fragment, tracking params and a trailing slash; sort the remaining query."""
    parts = urlparse(link)
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if k.lower() not in bot._TRACKING_QUERY_KEYS)
    path = parts.path.rstrip("/") or "/"
    return urlunparse((parts.scheme.lower(), (parts.hostname or "").lower(), path, "", urlencode(query), ""))


def build(bot: Any, item: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    canonical = canonical_url(bot, item["link"])
    article_id = "ART-" + hashlib.sha1(canonical.encode()).hexdigest()[:16]
    article = {
        "article_id": article_id, "canonical_url": canonical, "original_url": item["link"],
        "title_original": item["title"], "title_normalized": bot.norm(item["title"]),
        "source_name": item.get("source"), "language": item.get("lang") or "und", "ingested_at": INGESTED_AT,
    }
    content_hash = hashlib.sha256(bot.norm(item["title"] + "\n" + item.get("desc", "")).encode()).hexdigest()
    identities = [
        {"identity_id": "IDN-U-" + article_id, "identity_type": "canonical_url_version", "identity_value": canonical,
         "normalization_version": URL_NORMALIZATION, "observed_at": OBSERVED_AT},
        {"identity_id": "IDN-C-" + article_id, "identity_type": "content_hash", "identity_value": content_hash,
         "normalization_version": CONTENT_NORMALIZATION, "observed_at": OBSERVED_AT},
    ]
    return article, identities


def orphan_articles(connection: Any) -> list[str]:
    """Articles with no identity key (only possible for data written by the legacy two-batch path)."""
    return [str(r[0]) for r in connection.execute(
        "SELECT article_id FROM article a WHERE NOT EXISTS (SELECT 1 FROM article_identity i WHERE i.article_id=a.article_id)"
        " ORDER BY article_id")]


def ingest(store: Any, a1: Any, bot: Any, items: list[dict[str, Any]], *, progress: Any = None) -> Stats:
    stats = Stats()
    for item in items:
        if bot.pre_decide(bot.CAMBO_TAG, item) is False:
            stats.dropped_upstream += 1
        else:
            article, identities = build(bot, item)
            known = store.connection.execute(
                "SELECT article_id FROM article_identity WHERE identity_type='canonical_url_version' "
                "AND identity_value=? AND normalization_version=?", (article["canonical_url"], URL_NORMALIZATION)).fetchone()
            if known is not None:
                stats.duplicate += 1
            else:
                present = store.connection.execute(
                    "SELECT 1 FROM article WHERE article_id=?", (article["article_id"],)).fetchone()
                if present is None:
                    a1.ingest_article(article=article, identities=identities)  # ONE batch: no orphan window
                    stats.ingested += 1
                else:
                    # Legacy orphan only (article written by the old two-batch path): add its identities.
                    stats.repaired += 1
                    for identity in identities:
                        a1.record_article_identity(article_id=article["article_id"], **identity)
                stats.ids.append(article["article_id"])
        if progress is not None:
            progress()
    return stats


def fingerprint(path: str | Path) -> str:
    """Deterministic hash of the shadow tables (content + ledger_seq), independent of wall-clock and batch ids."""
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        digest = hashlib.sha256()
        for table in SHADOW_TABLES:
            for row in connection.execute(f"SELECT * FROM {table} ORDER BY 1, 2"):
                digest.update(repr(row).encode())
        digest.update(str(connection.execute("SELECT last_ledger_seq FROM ledger_clock").fetchone()[0]).encode())
        return digest.hexdigest()
    finally:
        connection.close()


def load_bot() -> Any:
    """Import bot.py with a fake token and a throw-away decisions file (same isolation as tests/test_trace_item.py)."""
    os.environ["TELEGRAM_BOT_TOKEN"] = "123456:FAKE-TOKEN_abcDEF"
    os.environ["DECISIONS_FILE"] = str(Path(tempfile.mkdtemp()) / "d.jsonl")
    os.environ.pop("GITHUB_ACTIONS", None)
    import bot
    return bot


def _worker(db_path: str, synthetic: int) -> None:
    from event_store_test_support import TEST_HUMAN, open_store

    from event_store_a1 import A1Ledger

    bot = load_bot()
    store = open_store(db_path)
    a1 = A1Ledger(store, actor_id=TEST_HUMAN)
    items = golden_items(bot) + synthetic_items(bot, synthetic)
    counter = {"n": 0}

    def tick() -> None:
        counter["n"] += 1
        print(counter["n"], flush=True)

    ingest(store, a1, bot, items, progress=tick)
    print("DONE", flush=True)


if __name__ == "__main__":
    _worker(sys.argv[1], int(sys.argv[2]))

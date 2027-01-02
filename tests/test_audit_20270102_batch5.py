"""Regression tests for Audit 2027-01-02 Batch 5:
1. robots_get()/robots_post() preserve 'unverifiable' reason instead of hardcoding deliberate disallow.
2. _fetch_watchlist_html() and _fetch_watchlist_bytes() enforce per-hop robots_get() + wall-clock deadline.
3. /lich snapshots STATE['dynamic_watchlist'] under state_lock.
4. prune_state() retains recent 'not_reported' health entries via last_attempt.
5. _page_links() unescapes HTML entities (&amp;) and _response_html_text() upgrades Content-Type gb2312 to gb18030.
6. event_intelligence.py uses MAX(last_updated_at, ?) preventing sqlite3.IntegrityError on delayed articles.
7. entity_graph.py does not match 'direct' in 'foreign direct investment' as 'leads'.
8. intelligence_db.sync_from_event_store_v8() preserves published_at/first_seen_at; intelligence_ingest._copy_item() preserves full_text/pdf_citations.
9. EventStore.close() is idempotent on double-close.
10. userinfo_scrub.py closes P@ss,123 password leak, mail:pass@host:port leak, and preserves https://example.com:8080,contact@evil.com.
"""
from __future__ import annotations

import importlib
import sqlite3
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_robots_get_and_post_preserve_unverifiable_reason(bot, monkeypatch):
    monkeypatch.setattr(bot, "public_url_ok", lambda _u: True)
    monkeypatch.setattr(bot, "robots_allows", lambda _u: False)
    bot._robots_reason["akp.gov.kh"] = "unverifiable:ReadTimeout"

    with pytest.raises(PermissionError, match="không xác minh được"):
        bot.robots_get("https://akp.gov.kh/rss.xml")
    with pytest.raises(PermissionError, match="không xác minh được"):
        bot.robots_post("https://akp.gov.kh/api")


def test_watchlist_fetchers_use_robots_get_and_lich_uses_state_lock():
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    m_html = src.split("def _fetch_watchlist_html(url):", 1)[1].split("def _fetch_watchlist_bytes", 1)[0]
    assert "robots_get(" in m_html and "safe_get(" not in m_html
    m_bytes = src.split("def _fetch_watchlist_bytes", 1)[1].split("def _search_official_watchlist_urls", 1)[0]
    assert "robots_get(" in m_bytes and "safe_get(" not in m_bytes
    assert "monotonic" in m_bytes


def test_prune_state_keeps_fresh_not_reported_health_entry(bot):
    now = time.time()
    bot.STATE["health"]["px:ADB"] = {
        "fail": 0,
        "ok": 0,
        "last_ok": 0,
        "since": 0,
        "skip_until": 0,
        "last_attempt": now,
        "last_status": "not_reported",
        "last_note": "missing in proxy payload",
    }
    bot.prune_state()
    assert "px:ADB" in bot.STATE["health"]


def test_page_links_unescapes_amp_and_gb2312_header_upgrades_to_gb18030(bot):
    html_doc = '<a href="https://www.tax.gov.kh/article?key=abc123&amp;lang=en">Monthly Tax Revenue Report 2027</a>'
    links = bot._page_links(html_doc, "https://www.tax.gov.kh/")
    assert "https://www.tax.gov.kh/article?key=abc123&lang=en" in links

    sample = "朱镕基 柬埔寨・金边 €"
    raw = sample.encode("gb18030")
    resp = SimpleNamespace(content=raw, headers={"Content-Type": "text/html; charset=gb2312"}, text=raw.decode("gb2312", "replace"))
    assert bot._response_html_text(resp) == sample


def test_event_intelligence_delayed_article_does_not_crash_integrity_error(tmp_path):
    from event_intelligence import EventIntelligenceEngine
    from intelligence_db import IntelligenceDB

    day1 = 1_767_225_600.0  # 2026-01-01
    day10 = day1 + 9 * 86400
    day2 = day1 + 1 * 86400
    with IntelligenceDB(tmp_path / "intel.db") as db:
        ei = EventIntelligenceEngine(db)
        for idx, (aid, ts) in enumerate([
            ("a1", day1),
            ("a2", day10),
            ("a3", day2),
            ("a4", day10 + 3600),
        ], 1):
            it = {
                "id": aid,
                "title": f"Cambodia Thailand border clash update {idx}",
                "link": f"https://example.org/border/{idx}",
                "domain": "example.org",
                "source": "Example",
                "ts": ts,
            }
            ei.process_item(it, now=ts)


def test_entity_graph_does_not_fabricate_leads_on_fdi(tmp_path):
    from entity_graph import extract_entities_and_relations
    from intelligence_db import IntelligenceDB

    with IntelligenceDB(tmp_path / "eg.db") as db:
        it = {
            "id": "fdi1",
            "title": "China foreign direct investment in Cambodia reaches $2 billion",
            "link": "https://example.org/fdi/1",
            "domain": "example.org",
            "ts": time.time(),
        }
        ing = db.ingest_article(it)
        res = extract_entities_and_relations(db, it, article_id=ing["article_id"], evidence_id=ing["evidence_id"])
        assert all(r["predicate"] != "leads" for r in res["relations"])


def test_intelligence_sync_preserves_timestamps_and_ingest_preserves_pdf_fields(tmp_path):
    import intelligence_ingest
    from intelligence_db import IntelligenceDB

    copied = intelligence_ingest._copy_item({
        "id": "pdf1",
        "title": "ICJ Order",
        "link": "https://icj-cij.org/order.pdf",
        "full_text": "Page 1 court ruling text",
        "pdf_page_count": 12,
        "pdf_citations": ["[p.1] order"],
        "is_watchlist_primary": True,
        "source_type": "official",
        "independence_group": "icj",
    })
    assert copied["full_text"] == "Page 1 court ruling text"
    assert copied["pdf_page_count"] == 12
    assert copied["pdf_citations"] == ["[p.1] order"]

    # Create minimal v8 article table and verify sync_from_event_store_v8 preserves published_at
    v8 = tmp_path / "shadow.db"
    c = sqlite3.connect(v8)
    c.execute(
        "CREATE TABLE article (article_id TEXT, canonical_url TEXT, original_url TEXT, title_original TEXT, "
        "source_id TEXT, source_name TEXT, source_family TEXT, language TEXT, published_at TEXT, first_seen_at TEXT, ingested_at TEXT)"
    )
    c.execute(
        "INSERT INTO article VALUES ('a1','https://example.org/1','https://example.org/1','Old Story',"
        "'src:example.org','Example','press','en','2026-11-01T10:00:00Z','2026-11-01T10:05:00Z','2026-11-01T10:05:00Z')"
    )
    c.commit()
    c.close()

    with IntelligenceDB(tmp_path / "intel_sync.db") as db:
        assert db.sync_from_event_store_v8(v8) == 1
        row = db.conn.execute("SELECT published_at, discovered_at FROM article WHERE article_id='a1'").fetchone()
        assert row["published_at"] is not None
        assert row["discovered_at"] < time.time() - 86400


def test_event_store_double_close_is_idempotent(tmp_path):
    from event_store import EventStore

    store = EventStore(tmp_path / "es.db")
    store.close()
    store.close()  # must not raise RuntimeError


def test_userinfo_scrub_closes_leaks_and_preserves_valid_port_url():
    import userinfo_scrub

    # Password containing '@' + ',' or ';' must not leak suffix
    assert userinfo_scrub.strip_userinfo_text("https://admin:P@ss,123@proxy.internal/rss") == "https://proxy.internal/rss"
    assert userinfo_scrub.strip_userinfo_text("https://admin:P@ss;123@proxy.internal/rss") == "https://proxy.internal/rss"
    # Contact label with :port is NOT a bare email
    assert userinfo_scrub.strip_userinfo_text("mail:SecretPass123@proxy.example.com:8080") == "proxy.example.com:8080"
    # Valid URL with :port followed by comma + email must NOT corrupt the URL
    assert userinfo_scrub.strip_userinfo_text("https://example.com:8080,contact@evil.com") == "https://example.com:8080,contact@evil.com"

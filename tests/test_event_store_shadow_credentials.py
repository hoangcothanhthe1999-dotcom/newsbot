"""PR219 GD13-A: URL userinfo must never reach the Event Store; identity (canonical_url / article_id) is unchanged.

All credentials and tokens below are fake values invented for these tests.
"""
from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import pytest

import event_store_shadow_ingest as shadow

KEYS = ("utm_source",)
NOW = "2026-01-01T00:00:00Z"
USER, PASSWORD = "gd13user", "Fake-Pa55w0rd"
SECRETS = (USER, PASSWORD)


def norm(text: str) -> str:
    return " ".join(text.lower().split())


def rows(link: str) -> tuple[dict, list[dict]]:
    return shadow.build_rows({"title": "t", "link": link}, normalize=norm, tracking_keys=KEYS, now=NOW)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(shadow.ENV_DB, raising=False)
    shadow.reset_totals()
    yield
    shadow.close_all()
    shadow.reset_totals()


# ------------------------------------------------------------------------------------ strip_userinfo
@pytest.mark.parametrize(("link", "expected"), [
    (f"https://{USER}:{PASSWORD}@example.com/article", "https://example.com/article"),
    (f"https://{USER}@example.com/article", "https://example.com/article"),
    (f"https://{USER}:@example.com/a", "https://example.com/a"),
    (f"https://:{PASSWORD}@example.com/a", "https://example.com/a"),
    (f"https://{USER}:p@ss:w%40rd@example.com/a", "https://example.com/a"),         # '@' and ':' inside the password
    (f"https://{USER}:{PASSWORD}@example.com:8443/a?id=1#frag", "https://example.com:8443/a?id=1#frag"),
    (f"http://{USER}:{PASSWORD}@[2001:db8::1]:8080/x", "http://[2001:db8::1]:8080/x"),
    (f"HTTPS://{USER}:{PASSWORD}@Example.COM/A/?b=2&a=1", "HTTPS://Example.COM/A/?b=2&a=1"),   # nothing else rewritten
    (f"//{USER}:{PASSWORD}@example.com/a", "//example.com/a"),
    (f"https://{USER}:{PASSWORD}@example.com/a?", "https://example.com/a?"),                    # empty query kept as written
    (f"https://{USER}:{PASSWORD}@example.com/a#", "https://example.com/a#"),
    (f"https://{USER}:{PASSWORD}@example.com/contact@us?mail=a@b.c", "https://example.com/contact@us?mail=a@b.c"),
])
def test_strip_userinfo_removes_only_the_credentials(link, expected):
    out = shadow.strip_userinfo(link)
    assert out == expected
    assert not any(s in out for s in SECRETS)


@pytest.mark.parametrize("link", [
    "https://example.com/a",
    "https://example.com/story/?utm_source=x&id=1#f",
    "https://example.com:8443/p?x=1",
    "https://example.com/contact@us?mail=a@b.c",     # '@' outside the authority is not userinfo
    "https://example.com/a?",
    "https://Example.COM/A B",
    "http://[2001:db8::1]:8080/x",
])
def test_links_without_userinfo_are_returned_byte_for_byte(link):
    assert shadow.strip_userinfo(link) == link


def test_strip_userinfo_when_urlsplit_drops_control_characters():
    out = shadow.strip_userinfo(f"https://{USER}:{PASSWORD}@exa\tmple.com/a")
    assert out == "https://example.com/a" and not any(s in out for s in SECRETS)


# --------------------------------------------------------------------------- build_rows: identity unchanged
def test_userinfo_does_not_change_canonical_url_or_article_id():
    plain, plain_ids = rows("https://example.com/story/?utm_source=x&id=1#f")
    assert (plain["article_id"], plain["canonical_url"]) == ("ART-ef7cab10ffe02ceb", "https://example.com/story?id=1")
    cred, cred_ids = rows(f"https://{USER}:{PASSWORD}@example.com/story/?utm_source=x&id=1#f")
    assert (cred["article_id"], cred["canonical_url"]) == (plain["article_id"], plain["canonical_url"])
    assert cred_ids == plain_ids
    assert cred["original_url"] == "https://example.com/story/?utm_source=x&id=1#f" == plain["original_url"]


def test_every_stored_field_of_a_credentialed_link_is_clean():
    article, identities = rows(f"https://{USER}:{PASSWORD}@example.com:8443/a?id=1")
    blob = repr(article) + repr(identities)
    assert not any(s in blob for s in SECRETS)


def test_normal_urls_keep_their_previous_rows():
    # values captured by running build_rows on the GD12 base commit 2343cc3 (before this change)
    a, _ = rows("https://example.com/a")
    assert (a["article_id"], a["canonical_url"], a["original_url"]) == (
        "ART-c4ed1c218d14a0f1", "https://example.com/a", "https://example.com/a")
    b, _ = rows("https://example.com/story/?utm_source=x&id=1#f")
    assert (b["article_id"], b["canonical_url"], b["original_url"]) == (
        "ART-ef7cab10ffe02ceb", "https://example.com/story?id=1", "https://example.com/story/?utm_source=x&id=1#f")


def test_still_rejects_what_it_rejected_before():
    for link in ("", "/relative", f"https://{USER}:{PASSWORD}@/nohost"):
        with pytest.raises(ValueError):
            rows(link)
    with pytest.raises(TypeError):
        rows(None)  # type: ignore[arg-type]


# ----------------------------------------------------- token in query string: current behaviour, NOT changed
def test_query_string_tokens_are_not_altered_by_gd13a_pending_boss_decision():
    # GD13-A deliberately leaves canonicalization alone. These pins document today's behaviour so any later
    # change is a visible, reviewed decision (URL_NORMALIZATION / article_id), not a side effect.
    a, ids = rows("https://example.com/news?token=FAKE-TOKEN-123&id=7")
    assert a["article_id"] == "ART-746a81fb85c4b4b4"
    assert a["canonical_url"] == "https://example.com/news?id=7&token=FAKE-TOKEN-123"
    assert a["original_url"] == "https://example.com/news?token=FAKE-TOKEN-123&id=7"
    assert ids[0]["identity_value"] == a["canonical_url"]
    b, _ = rows("https://example.com:8443/p?access_token=FAKE-ACCESS-456")
    assert (b["article_id"], b["canonical_url"]) == ("ART-08b4703d00dee568",
                                                    "https://example.com:8443/p?access_token=FAKE-ACCESS-456")


# --------------------------------------------------------------- real ingest into a temporary DB, full scan
def _all_text(db: Path) -> list[str]:
    con = sqlite3.connect(db)
    try:
        out: list[str] = []
        for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]
            for rec in con.execute(f'SELECT * FROM "{table}"'):
                out.extend(f"{table}.{c}={v!r}" for c, v in zip(cols, rec, strict=True))
        return out
    finally:
        con.close()


def test_ingest_never_writes_userinfo_anywhere_in_the_database(tmp_path, monkeypatch, caplog):
    db = tmp_path / "s.db"
    monkeypatch.setenv(shadow.ENV_DB, str(db))
    items = [
        {"title": "A", "link": f"https://{USER}:{PASSWORD}@example.com/article?id=1", "source": "S", "lang": "en"},
        {"title": "B", "link": f"https://{USER}@example.com/b", "source": "S", "lang": "en"},
        {"title": "C", "link": "https://example.com/plain", "source": "S", "lang": "en"},
        {"title": "D", "link": f"https://{USER}:{PASSWORD}@example.com:99999/bad-port", "source": "S"},   # skipped
        {"title": "E", "link": f"https://{USER}:{PASSWORD}@example.com/article?id=1", "source": "S"},      # duplicate of A
    ]
    with caplog.at_level(logging.DEBUG):
        stats = shadow.shadow_ingest(items, normalize=norm, tracking_keys=KEYS)
    assert stats is not None and (stats.ingested, stats.duplicate, stats.skipped) == (3, 1, 1)
    shadow.close_all()
    con = sqlite3.connect(db)
    try:
        stored = {r[0] for r in con.execute("SELECT original_url FROM article")}
    finally:
        con.close()
    assert stored == {"https://example.com/article?id=1", "https://example.com/b", "https://example.com/plain"}
    text = "\n".join(_all_text(db))
    raw = b"".join(p.read_bytes() for p in tmp_path.iterdir() if p.name.startswith("s.db"))
    for secret in SECRETS:
        assert secret not in text, secret
        assert secret.encode() not in raw, secret            # also the main file and any -wal/-journal file
    assert not any(s in caplog.text for s in SECRETS)
    assert not any(s in repr(shadow.totals()) for s in SECRETS)


# ----------------------------------------------------------------- logs / exceptions / error messages
@pytest.mark.parametrize("link", [
    f"https://{USER}:{PASSWORD}@example.com:99999/a",         # port out of range
    f"https://{USER}:{PASSWORD}@example.com:badport/a",       # non-numeric port
    f"https://{USER}:{PASSWORD}@[::1/a",                      # invalid IPv6 literal
    f"https://{USER}:{PASSWORD}@/a",                          # no host
])
def test_failures_do_not_echo_credentials_in_exception_log_or_totals(link, tmp_path, monkeypatch, caplog):
    try:
        rows(link)
    except Exception as exc:
        assert not any(s in str(exc) or s in repr(exc) for s in SECRETS)
    else:
        pytest.fail("expected build_rows to reject this link")
    monkeypatch.setenv(shadow.ENV_DB, str(tmp_path / "s.db"))
    with caplog.at_level(logging.DEBUG):
        stats = shadow.shadow_ingest([{"title": "x", "link": link}], normalize=norm, tracking_keys=KEYS)
    assert stats is not None and stats.skipped == 1 and stats.ingested == 0
    assert not any(s in caplog.text for s in SECRETS)
    assert not any(s in repr(shadow.totals()) for s in SECRETS)

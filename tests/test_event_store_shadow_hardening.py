"""PR219 GD11: shadow adapter hardening (F1 observability + dead connections, F3 lock timeout, F5 identity cases)."""
from __future__ import annotations

import logging
import sqlite3
import threading
import time

import pytest

import event_store_shadow_ingest as shadow
from event_store import EventStore

ITEMS = [
    {"title": "Cambodia news A", "link": "https://example.com/a", "source": "S", "lang": "en", "desc": "d"},
    {"title": "Cambodia news B", "link": "https://example.com/b", "source": "S", "lang": "en"},
    {"title": "Cambodia news C", "link": "https://example.com/c", "source": "S", "lang": "en"},
]
KEYS = ("utm_source",)


def norm(text: str) -> str:
    return " ".join(text.lower().split())


def ingest(items=ITEMS):
    return shadow.shadow_ingest(items, normalize=norm, tracking_keys=KEYS)


def articles(db) -> int:
    con = sqlite3.connect(db)
    try:
        return int(con.execute("SELECT count(*) FROM article").fetchone()[0])
    finally:
        con.close()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(shadow.ENV_DB, raising=False)
    shadow.reset_totals()
    yield
    shadow.close_all()
    shadow.reset_totals()


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    monkeypatch.setenv(shadow.ENV_DB, str(path))
    return path


# ------------------------------------------------------------------------------------------ F1: counters
def test_counters_distinguish_success_duplicate_skip_and_failure(db, monkeypatch):
    assert ingest() is not None
    assert ingest([ITEMS[0], {"title": "no link"}]) is not None
    assert shadow.totals() == {"ingested": 3, "duplicate": 1, "skipped": 1, "failed": 0, "last_failure": None}
    monkeypatch.setenv(shadow.ENV_DB, str(db.parent / "no" / "dir" / "x.db"))
    assert ingest() is None
    tot = shadow.totals()
    assert tot["failed"] == 1 and tot["ingested"] == 3
    assert tot["last_failure"] == {"stage": "open", "error": "OperationalError/SQLITE_CANTOPEN"}


def test_disabled_counts_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert ingest() is None
    assert shadow.totals() == {"ingested": 0, "duplicate": 0, "skipped": 0, "failed": 0, "last_failure": None}
    assert list(tmp_path.iterdir()) == []


def test_per_call_stats_has_failed_field(db):
    stats = ingest()
    assert stats is not None and (stats.ingested, stats.duplicate, stats.skipped, stats.failed) == (3, 0, 0, 0)


# ------------------------------------------------------------------------------------------ F1: logging
def test_failure_log_names_stage_but_leaks_nothing(db, monkeypatch, caplog):
    secret_dir = db.parent / "very-secret-dir-xyz" / "x.db"
    monkeypatch.setenv(shadow.ENV_DB, str(secret_dir))
    with caplog.at_level(logging.INFO, logger="newsbot.event_store_shadow"):
        assert ingest([{"title": "SENSITIVE-TITLE", "link": "https://tok.example/?token=SEKRET"}]) is None
    assert "công đoạn open" in caplog.text and "OperationalError" in caplog.text
    for leak in ("very-secret-dir-xyz", "SENSITIVE-TITLE", "SEKRET", str(db.parent)):
        assert leak not in caplog.text


def test_repeated_failure_is_logged_once_per_interval(db, monkeypatch, caplog):
    clock = [1000.0]
    monkeypatch.setattr(shadow, "_clock", lambda: clock[0])
    monkeypatch.setenv(shadow.ENV_DB, str(db.parent / "no" / "x.db"))
    with caplog.at_level(logging.WARNING, logger="newsbot.event_store_shadow"):
        for _ in range(50):
            assert ingest() is None
        assert len(caplog.records) == 1
        clock[0] += shadow.LOG_INTERVAL_S + 1
        assert ingest() is None
    assert len(caplog.records) == 2 and "lặp lại 49 lần" in caplog.records[1].getMessage()
    assert shadow.totals()["failed"] == 51                       # counting is never suppressed, only logging


def test_distinct_stages_are_logged_separately(db, caplog, monkeypatch):
    with caplog.at_level(logging.WARNING, logger="newsbot.event_store_shadow"):
        assert ingest([{"title": "x"}]) is not None            # build/skip
        monkeypatch.setenv(shadow.ENV_DB, str(db.parent / "no" / "x.db"))
        assert ingest() is None                                  # open failure
    stages = [r.getMessage() for r in caplog.records]
    assert any("công đoạn build" in m for m in stages) and any("công đoạn open" in m for m in stages)


def test_logging_failure_cannot_change_the_result(db, monkeypatch):
    def bad(*_a, **_k):
        raise OSError("log sink gone")

    monkeypatch.setattr(shadow.log, "warning", bad)
    monkeypatch.setattr(shadow.log, "info", bad)
    monkeypatch.setenv(shadow.ENV_DB, str(db.parent / "no" / "x.db"))
    assert ingest() is None and shadow.totals()["failed"] == 1
    monkeypatch.setenv(shadow.ENV_DB, str(db))
    stats = ingest()
    assert stats is not None and stats.ingested == 3


def test_recovery_is_announced_once(db, monkeypatch, caplog):
    bad = db.parent / "no" / "x.db"
    monkeypatch.setenv(shadow.ENV_DB, str(bad))
    assert ingest() is None
    monkeypatch.setenv(shadow.ENV_DB, str(db))
    with caplog.at_level(logging.INFO, logger="newsbot.event_store_shadow"):
        assert ingest() is not None and ingest() is not None
    assert [r.getMessage() for r in caplog.records].count("event_store_shadow: đã ghi lại được sau lỗi trước đó") == 1


# ------------------------------------------------------------------------------------------ F1: dead connections
def test_closed_cached_connection_is_dropped_and_rebuilt(db):
    assert ingest(ITEMS[:2]) is not None
    store, _ = shadow._open[str(db)]
    store.close()                                           # simulate a connection closed behind the adapter's back
    stats = ingest(ITEMS)                                   # proactive probe: rebuilds without a failed call
    assert stats is not None and (stats.ingested, stats.duplicate) == (1, 2)
    assert shadow.totals()["failed"] == 0 and articles(db) == 3
    assert shadow._open[str(db)][0] is not store


def test_connection_that_dies_mid_call_is_evicted_then_recovers(db, monkeypatch):
    assert ingest(ITEMS[:1]) is not None
    store, a1 = shadow._open[str(db)]

    def kill_then_fail(**_kw):
        store.close()
        raise sqlite3.ProgrammingError("Cannot operate on a closed database.")

    monkeypatch.setattr(a1, "ingest_article", kill_then_fail)
    assert ingest(ITEMS[1:]) is None                        # this call fails and is counted ...
    assert shadow.totals()["failed"] == 1 and str(db) not in shadow._open     # ... the dead session is gone ...
    stats = ingest(ITEMS)                                   # ... and the next call simply works
    assert stats is not None and (stats.ingested, stats.duplicate) == (2, 1)
    assert articles(db) == 3


def test_connection_from_another_thread_is_rebuilt(db):
    assert ingest(ITEMS[:1]) is not None
    out: dict[str, shadow.ShadowStats | None] = {}

    def other() -> None:
        out["stats"] = ingest(ITEMS)

    t = threading.Thread(target=other)
    t.start()
    t.join()
    stats = out["stats"]
    assert stats is not None and (stats.ingested, stats.duplicate) == (2, 1)    # F6 from GD10 is now self-healing
    assert shadow.totals()["failed"] == 0


# ------------------------------------------------------------------------------------------ F3: lock timeout
def test_busy_timeout_reaches_the_write_connection_and_default_is_unchanged(db, monkeypatch):
    # the PRAGMA is not readable through the store (authorizer), so spy on what the write coordinator is given
    import event_store

    seen: list[int] = []
    real = event_store.SQLiteWriteCoordinator.from_connection

    def spy(connection, **kw):
        seen.append(kw["busy_timeout_ms"])
        return real(connection, **kw)

    monkeypatch.setattr(event_store.SQLiteWriteCoordinator, "from_connection", spy)
    monkeypatch.setattr(shadow, "BUSY_TIMEOUT_MS", 321)
    assert ingest() is not None
    EventStore(db.parent / "default.db").close()
    assert seen[-1] == 3000 and set(seen[:-1]) == {321}      # shadow stores use 321; a plain EventStore keeps 3000


@pytest.mark.parametrize("bad", [-1, 60001, 1.5, "3", True, None])
def test_eventstore_rejects_bad_busy_timeout(tmp_path, bad):
    with pytest.raises(ValueError):
        EventStore(tmp_path / "x.db", busy_timeout_ms=bad)
    assert not (tmp_path / "x.db").exists()


LOCKED_DB_MAX_WAIT_SEC = 2.5  # vẫn thấp hơn ngưỡng 3 s cũ nhưng tránh dao động khi chạy song song


def test_locked_db_wait_is_bounded_and_nothing_is_lost_or_duplicated(db, monkeypatch):
    monkeypatch.setattr(shadow, "BUSY_TIMEOUT_MS", 200)
    assert ingest(ITEMS[:1]) is not None
    locker = sqlite3.connect(db, isolation_level=None)
    locker.execute("BEGIN EXCLUSIVE")
    try:
        t0 = time.monotonic()
        assert ingest(ITEMS) is None
        waited = time.monotonic() - t0
    finally:
        locker.execute("ROLLBACK")
        locker.close()
    assert 0.15 < waited < LOCKED_DB_MAX_WAIT_SEC, waited  # ~busy timeout, thấp hơn ngưỡng 3 s cũ
    assert articles(db) == 1                                 # nothing half written
    stats = ingest(ITEMS)                                    # unlocked: same cached process state recovers
    assert stats is not None and (stats.ingested, stats.duplicate) == (2, 1)
    assert articles(db) == 3
    con = sqlite3.connect(db)
    assert con.execute("SELECT count(*) FROM article_identity").fetchone()[0] == 6
    assert con.execute("SELECT count(DISTINCT identity_value) FROM article_identity").fetchone()[0] == 6
    con.close()
    assert shadow.totals()["failed"] == 1


def test_first_open_on_locked_db_is_also_bounded(db, monkeypatch):
    monkeypatch.setattr(shadow, "BUSY_TIMEOUT_MS", 200)
    assert ingest(ITEMS[:1]) is not None
    shadow.close_all()                                       # cold start against an already provisioned, locked DB
    locker = sqlite3.connect(db, isolation_level=None)
    locker.execute("BEGIN EXCLUSIVE")
    try:
        t0 = time.monotonic()
        assert ingest(ITEMS) is None
        assert time.monotonic() - t0 < LOCKED_DB_MAX_WAIT_SEC
    finally:
        locker.execute("ROLLBACK")
        locker.close()
    assert ingest(ITEMS) is not None and articles(db) == 3


# ------------------------------------------------------------------------------------------ F5: identity cases
def canon(link: str) -> str:
    return shadow.canonical_url(link, KEYS)


def test_f5_distinct_ports_are_distinct_articles_default_ports_are_not():
    assert canon("https://example.com:8080/a") != canon("https://example.com:9090/a")
    assert canon("https://example.com:443/a") == canon("https://example.com/a")
    assert canon("http://example.com:80/a") == canon("http://example.com/a")
    assert canon("https://example.com:80/a") != canon("https://example.com/a")        # 80 is not default for https
    assert canon("https://user:pw@example.com/a") == canon("https://example.com/a")   # credentials never stored
    assert "pw" not in canon("https://user:pw@example.com:8443/a")
    assert canon("http://[2001:db8::1]:8080/x") == "http://[2001:db8::1]:8080/x"


def test_f5_urls_without_a_port_keep_their_previous_canonical_form():
    # identity stability: every URL form that the GD10 rule handled is unchanged (ids and dedupe keys stay valid)
    assert canon("https://Example.com/a/?utm_source=x&id=1#frag") == "https://example.com/a?id=1"
    assert canon("https://example.com") == "https://example.com/"
    assert canon("http://example.com/a/b/") == "http://example.com/a/b"


@pytest.mark.parametrize("link", ["", "   ", "/relative/path", "not a url", "https://", None, 42, ["https://x.com"]])
def test_f5_unusable_links_are_skipped_not_merged(db, link):
    stats = ingest([{"title": "t1", "link": link}, {"title": "t2", "link": link}, ITEMS[0]])
    assert stats is not None and (stats.skipped, stats.ingested) == (2, 1)
    assert articles(db) == 1                                 # before GD11 the two bad ones collapsed into one bogus row
    assert shadow.totals()["skipped"] == 2


def test_f5_bad_port_and_bad_title_are_skipped(db):
    stats = ingest([{"title": "t", "link": "https://example.com:notaport/a"}, {"title": None, "link": "https://e.com/x"}])
    assert stats is not None and (stats.skipped, stats.ingested) == (2, 0)


def test_f5_google_news_redirect_and_publisher_url_remain_two_records(db):
    # documented, intentionally NOT merged: proving two URLs are the same story needs the decoded target
    redirect = {"title": "Same story", "link": "https://news.google.com/rss/articles/CBMiAAA?oc=5", "desc": "x"}
    original = {"title": "Same story", "link": "https://publisher.example/2026/12/07/story", "desc": "x"}
    stats = ingest([redirect, original])
    assert stats is not None and stats.ingested == 2 and articles(db) == 2


def test_f5_different_articles_never_merge_by_title(db):
    a = {"title": "Border update", "link": "https://a.example/1", "desc": "first"}
    b = {"title": "Border update", "link": "https://b.example/2", "desc": "second"}
    stats = ingest([a, b])
    assert stats is not None and stats.ingested == 2 and articles(db) == 2


# ------------------------------------------------------------------------------ GD13-H: F3 summary, F2 fd release
def test_completed_call_logs_one_info_summary_with_counts_only(db, caplog):
    with caplog.at_level(logging.INFO, logger="newsbot.event_store_shadow"):
        ingest(ITEMS)
        ingest(ITEMS)
    lines = [r.getMessage() for r in caplog.records if "phiên xong" in r.getMessage()]
    assert lines == ["event_store_shadow: phiên xong ingested=3 duplicate=0 skipped=0",
                     "event_store_shadow: phiên xong ingested=0 duplicate=3 skipped=0"]
    assert all(str(db) not in r.getMessage() and "example.com" not in r.getMessage() for r in caplog.records)


def test_empty_call_and_failed_call_log_no_summary(db, caplog, monkeypatch):
    with caplog.at_level(logging.INFO, logger="newsbot.event_store_shadow"):
        ingest([])
        monkeypatch.setattr(shadow, "_session", lambda *_a: (_ for _ in ()).throw(sqlite3.OperationalError("x")))
        assert ingest(ITEMS) is None
    assert not [r for r in caplog.records if "phiên xong" in r.getMessage()]


def test_summary_failure_cannot_change_the_result(db, monkeypatch):
    class Boom(logging.Logger):
        def info(self, *a, **k):
            raise RuntimeError("log down")

    monkeypatch.setattr(shadow, "log", Boom("x"))
    stats = ingest(ITEMS)
    assert stats is not None and stats.ingested == 3


def test_evict_closes_the_connection_so_the_fd_is_released(db):
    assert ingest(ITEMS[:1]) is not None
    store, _a1 = shadow._open[str(db)]
    with shadow._lock:
        shadow._evict(str(db))
    with pytest.raises((sqlite3.ProgrammingError, RuntimeError)):   # closed store / closed coordinator
        store.connection.execute("SELECT 1")
    assert str(db) not in shadow._open

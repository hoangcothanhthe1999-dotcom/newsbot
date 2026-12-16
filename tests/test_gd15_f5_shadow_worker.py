"""PR219 GD15 / GD11 finding F5: a hung shadow write must never stall the bot.

Before GD15 the hook wrote inline in the bot's ``run_cycle`` thread, so a filesystem that stops answering (NFS,
full or failing disk) blocked fetching, filtering and Telegram delivery for as long as the write hung. GD15 moves
the write to one dedicated daemon thread fed by a bounded queue: the hook only copies and enqueues.

Evidence tier: REAL ``run_cycle`` / ``shadow_observe`` / adapter / SQLite on SYNTHETIC items; the "hang" is a write
that blocks on an Event (a real disk hang cannot be produced portably). Network, AI, Telegram are stubbed.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from typing import Any

import pytest
from test_event_store_shadow_run_cycle import Run, make_item, shadow

HANG_LIMIT_S = 30.0          # a test must never hang forever even if the fix regresses


def rows(db: Any) -> int:
    con = sqlite3.connect(db)
    try:
        return int(con.execute("SELECT count(*) FROM article").fetchone()[0])
    finally:
        con.close()


@pytest.fixture(autouse=True)
def _clean_worker():
    shadow().reset_totals()
    yield
    shadow().flush(HANG_LIMIT_S)
    shadow().close_all()
    shadow().reset_totals()


@pytest.fixture
def hung_writes(monkeypatch):
    """Every A1 write blocks until ``release`` is set (simulated hung filesystem)."""
    from event_store_a1 import A1Ledger

    release = threading.Event()
    entered = threading.Event()
    real = A1Ledger.ingest_article

    def blocking(self: Any, *a: Any, **k: Any) -> Any:
        entered.set()
        release.wait(HANG_LIMIT_S)
        return real(self, *a, **k)

    monkeypatch.setattr(A1Ledger, "ingest_article", blocking)
    yield release, entered
    release.set()


def test_hung_write_does_not_stall_the_cycle_and_output_is_unchanged(tmp_path, monkeypatch, hung_writes):
    release, entered = hung_writes
    base = Run(tmp_path / "off", monkeypatch, db=None)
    base.cycle()
    db = tmp_path / "s.db"
    run = Run(tmp_path / "on", monkeypatch, db=str(db))
    started = time.monotonic()
    run.bot.run_cycle()                                     # no flush: this is what the bot itself waits for
    elapsed = time.monotonic() - started
    assert entered.wait(5), "the write did start (the hang is real, not skipped)"
    # Ghi bị treo cho tới release.set() bên dưới: nếu run_cycle chờ nó thì không bao giờ xong; 15 s chỉ là biên rộng
    # cho máy CI chậm.
    assert elapsed < 15, f"run_cycle waited on the hung shadow write ({elapsed:.1f}s)"
    assert run.outcome() == base.outcome() and run.sends
    assert shadow().worker_stats()["busy"] is True
    release.set()
    assert shadow().flush(HANG_LIMIT_S)
    assert rows(db) == 4 and shadow().totals()["ingested"] == 4      # nothing lost once the disk answers again


def test_queue_is_bounded_and_overflow_is_dropped_and_counted(tmp_path, monkeypatch, hung_writes, caplog):
    release, entered = hung_writes
    monkeypatch.setenv(shadow().ENV_DB, str(tmp_path / "s.db"))
    mod = shadow()
    now = time.time()
    assert mod.submit([make_item(0, now)], normalize=str.casefold, tracking_keys=())
    assert entered.wait(5)                                   # the worker is now stuck on batch 1
    with caplog.at_level("WARNING"):
        started = time.monotonic()
        accepted = [mod.submit([make_item(1, now)], normalize=str.casefold, tracking_keys=())
                    for _ in range(mod.MAX_PENDING_BATCHES + 10)]
        elapsed = time.monotonic() - started
    assert elapsed < 8, "submit must never block, even with a full queue"   # biên rộng cho CI chậm
    assert accepted.count(True) == mod.MAX_PENDING_BATCHES and accepted.count(False) == 10
    stats = mod.worker_stats()
    assert stats["dropped_batches"] == 10 and stats["dropped_items"] == 10 and stats["pending"] == mod.MAX_PENDING_BATCHES + 1
    assert mod.totals()["last_failure"] == {"stage": "queue", "error": "Full"}
    warnings = [r.getMessage() for r in caplog.records if "queue" in r.getMessage()]
    assert len(warnings) == 1, "a full queue is logged once per interval, not once per batch"
    assert str(tmp_path) not in caplog.text
    release.set()
    assert mod.flush(HANG_LIMIT_S)
    assert rows(tmp_path / "s.db") == 2                       # item 0 + item 1 (the 64 copies of item 1 dedupe)


def test_stalled_worker_is_reported(tmp_path, monkeypatch, hung_writes, caplog):
    release, entered = hung_writes
    monkeypatch.setenv(shadow().ENV_DB, str(tmp_path / "s.db"))
    mod = shadow()
    clock = [1000.0]
    monkeypatch.setattr(mod, "_clock", lambda: clock[0])
    assert mod.submit([make_item(0, time.time())], normalize=str.casefold, tracking_keys=())
    assert entered.wait(5)
    clock[0] += mod.STALL_WARN_S + 1
    with caplog.at_level("WARNING"):
        mod.submit([make_item(1, time.time())], normalize=str.casefold, tracking_keys=())
    assert any("worker" in r.getMessage() and "Stalled" in r.getMessage() for r in caplog.records)
    release.set()


def test_shutdown_returns_within_timeout_when_the_worker_is_hung(tmp_path, monkeypatch, hung_writes):
    release, entered = hung_writes
    monkeypatch.setenv(shadow().ENV_DB, str(tmp_path / "s.db"))
    mod = shadow()
    assert mod.submit([make_item(0, time.time())], normalize=str.casefold, tracking_keys=())
    assert entered.wait(5)
    started = time.monotonic()
    assert mod.shutdown(0.5) is False
    assert time.monotonic() - started < 6        # chặn ở ~0.5 s; biên rộng cho CI chậm, worker treo vô hạn
    release.set()
    assert mod.shutdown(HANG_LIMIT_S) is True


def test_bot_shutdown_helper_is_bounded_and_inert_when_off(tmp_path, monkeypatch, hung_writes):
    import sys

    release, entered = hung_writes
    run = Run(tmp_path / "on", monkeypatch, db=str(tmp_path / "s.db"))
    run.bot.shadow_observe([(make_item(0, run.now), set())])
    assert entered.wait(5)
    started = time.monotonic()
    run.bot.shadow_shutdown(0.5)                             # what main() runs at exit: must not wait for the disk
    assert time.monotonic() - started < 6                    # ~0.5 s; biên rộng cho CI chậm, worker treo vô hạn
    release.set()
    # flag off and adapter never loaded: the helper does not import it
    with monkeypatch.context() as m:
        m.delitem(sys.modules, "event_store_shadow_ingest", raising=False)
        run.bot.shadow_shutdown(0.5)
        assert "event_store_shadow_ingest" not in sys.modules


def test_submit_snapshots_items_so_later_mutation_cannot_leak_in(tmp_path, monkeypatch, hung_writes):
    release, entered = hung_writes
    db = tmp_path / "s.db"
    monkeypatch.setenv(shadow().ENV_DB, str(db))
    mod = shadow()
    item = make_item(0, time.time())
    assert mod.submit([item], normalize=str.casefold, tracking_keys=())
    assert entered.wait(5)
    item["title"] = "MUTATED AFTER SUBMIT"
    item["link"] = "https://user:secret@evil.example/x"
    release.set()
    assert mod.flush(HANG_LIMIT_S)
    con = sqlite3.connect(db)
    try:
        title, url = con.execute("SELECT title_original, original_url FROM article").fetchone()
    finally:
        con.close()
    assert title != "MUTATED AFTER SUBMIT" and "evil" not in url


def test_bad_items_and_disabled_flag_never_raise_or_start_a_thread(tmp_path, monkeypatch):
    mod = shadow()
    monkeypatch.delenv(mod.ENV_DB, raising=False)
    before = {t.name for t in threading.enumerate()}
    assert mod.submit([make_item(0, time.time())], normalize=str.casefold, tracking_keys=()) is False
    assert {t.name for t in threading.enumerate()} == before
    monkeypatch.setenv(mod.ENV_DB, str(tmp_path / "s.db"))
    assert mod.submit(["not-a-dict", None, 42, {"title": 1}], normalize=str.casefold, tracking_keys=()) is True
    assert mod.flush(HANG_LIMIT_S)
    assert mod.totals()["skipped"] == 4 and mod.totals()["failed"] == 0
    assert mod.submit([], normalize=str.casefold, tracking_keys=()) is True       # empty: nothing queued
    assert mod.worker_stats()["pending"] == 0


def test_worker_survives_an_unexpected_exception_and_keeps_serving(tmp_path, monkeypatch):
    mod = shadow()
    monkeypatch.setenv(mod.ENV_DB, str(tmp_path / "s.db"))
    calls = []
    real = mod._process

    def flaky(job: Any) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("unexpected")
        real(job)

    monkeypatch.setattr(mod, "_process", flaky)
    now = time.time()
    assert mod.submit([make_item(0, now)], normalize=str.casefold, tracking_keys=())
    assert mod.submit([make_item(1, now)], normalize=str.casefold, tracking_keys=())
    assert mod.flush(HANG_LIMIT_S)
    assert rows(tmp_path / "s.db") == 1 and mod.worker_stats()["pending"] == 0

"""PR219 GD16 (phase 5): three consecutive simulated Actions runs through the REAL pipeline.

Each run = restore snapshot (real CLI, subprocess) -> real ``run_cycle`` with the shadow hook ON -> writer-thread flush
-> snapshot (real CLI) -> fresh runner (empty temp dir). Evidence tier: real bot cycle, real SQLite, real CLI;
SYNTHETIC items; network/AI/Telegram stubbed. No production data or workflow touched.
"""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from test_event_store_shadow_run_cycle import Run, shadow

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "shadow_db_snapshot.py"


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-I", str(CLI), *args], capture_output=True, text=True, timeout=120, check=False)


def count(db: Path) -> int:
    con = sqlite3.connect(db)
    try:
        return int(con.execute("SELECT count(*) FROM article").fetchone()[0])
    finally:
        con.close()


@pytest.fixture(autouse=True)
def _clean():
    shadow().reset_totals()
    yield
    shadow().close_all()
    shadow().reset_totals()


def one_run(tmp: Path, mp: pytest.MonkeyPatch, store: Path, ids: list[int]) -> tuple[Run, Path]:
    """One ephemeral runner: restore from ``store`` if present, run the bot, flush, snapshot back into ``store``."""
    shadow().close_all()
    db = tmp / "shadow.db"
    snap = store / "shadow.db.gz"
    tmp.mkdir(parents=True, exist_ok=True)                    # a real runner's RUNNER_TEMP exists already
    if snap.exists():
        done = cli("restore", "--snapshot", str(snap), "--db", str(db))
        assert done.returncode == 0, done.stderr
    run = Run(tmp, mp, db=str(db), items={"1": ids})
    run.cycle()                                   # includes the writer-thread flush
    shadow().close_all()
    store.mkdir(exist_ok=True)
    done = cli("snapshot", "--db", str(db), "--out", str(snap))      # writes the .gz and its .manifest.json
    assert done.returncode == 0, done.stderr
    return run, db


def test_three_runs_accumulate_history_without_duplicates(tmp_path, monkeypatch):
    store = tmp_path / "ops"
    _, db1 = one_run(tmp_path / "run1", monkeypatch, store, [0, 1, 2])
    assert count(db1) == 3
    _, db2 = one_run(tmp_path / "run2", monkeypatch, store, [2, 3, 4])      # 2 overlaps: seen again
    assert count(db2) == 5
    assert shadow().totals()["failed"] == 0
    r3, db3 = one_run(tmp_path / "run3", monkeypatch, store, [0, 4, 5])      # 0 and 4 overlap, 5 new
    assert count(db3) == 6
    con = sqlite3.connect(db3)
    try:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("SELECT count(*) FROM article_identity").fetchone()[0] == 12
        assert con.execute("SELECT count(DISTINCT canonical_url) FROM article").fetchone()[0] == 6
    finally:
        con.close()
    assert r3.sends is not None and shadow().totals()["failed"] == 0


def test_corrupt_snapshot_does_not_stop_the_bot_and_a_fresh_db_starts(tmp_path, monkeypatch):
    store = tmp_path / "ops"
    one_run(tmp_path / "run1", monkeypatch, store, [0, 1])
    snap = store / "shadow.db.gz"
    snap.write_bytes(snap.read_bytes()[:-20])                                 # truncated in transit
    db = tmp_path / "run2" / "shadow.db"
    (tmp_path / "run2").mkdir()
    assert cli("restore", "--snapshot", str(snap), "--db", str(db)).returncode != 0
    assert not db.exists()                                                    # target untouched
    run = Run(tmp_path / "run2", monkeypatch, db=None, items={"1": [0, 1]})   # workflow rule: no env var on failure
    run.cycle()
    assert run.sends and not list((tmp_path / "run2").glob("*.db"))

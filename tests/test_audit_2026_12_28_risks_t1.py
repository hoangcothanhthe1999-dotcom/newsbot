"""Regression tests for verified [T] risks from 2026-12-28 audit."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from scripts import backup_and_rollback, diff_safety_check


def _make_simple_db(path: Path, value: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)")
        conn.execute("INSERT OR REPLACE INTO kv (k, v) VALUES ('x', ?)", (value,))
        conn.commit()
    finally:
        conn.close()


def test_restore_backup_does_not_overwrite_state_when_db_is_locked(tmp_path):
    """If DB target is locked, restore_backup must fail before modifying state_dest."""
    bdir = tmp_path / "bak"
    src_state = tmp_path / "src_state.json"
    src_db = tmp_path / "src.db"
    src_state.write_text(json.dumps({"ver": "backup"}), encoding="utf-8")
    _make_simple_db(src_db, "backup")
    backup_and_rollback.backup_artifacts(bdir, state_file=src_state, db_file=src_db)

    dest_state = tmp_path / "dest_state.json"
    dest_db = tmp_path / "dest.db"
    dest_state.write_text(json.dumps({"ver": "live"}), encoding="utf-8")
    _make_simple_db(dest_db, "live")

    # Hold an exclusive write lock on dest_db from another connection
    lock_conn = sqlite3.connect(str(dest_db), isolation_level=None)
    lock_conn.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(RuntimeError, match="in use"):
            backup_and_rollback.restore_backup(bdir, state_dest=dest_state, db_dest=dest_db)
    finally:
        lock_conn.execute("ROLLBACK")
        lock_conn.close()

    assert json.loads(dest_state.read_text(encoding="utf-8")) == {"ver": "live"}


def test_backup_artifacts_does_not_overwrite_good_db_when_audit_fails(tmp_path, monkeypatch):
    """If SQLite audit fails for the new DB, existing good backup event_store.db must stay intact."""
    bdir = tmp_path / "bak"
    src_db_good = tmp_path / "good.db"
    src_db_bad = tmp_path / "bad.db"
    _make_simple_db(src_db_good, "good")
    _make_simple_db(src_db_bad, "bad")

    backup_and_rollback.backup_artifacts(bdir, db_file=src_db_good)
    good_bytes = (bdir / "event_store.db").read_bytes()

    monkeypatch.setattr(backup_and_rollback, "_audit_sqlite", lambda _p: ["corrupt"])
    with pytest.raises(RuntimeError, match="audit failed"):
        backup_and_rollback.backup_artifacts(bdir, db_file=src_db_bad)

    assert (bdir / "event_store.db").read_bytes() == good_bytes


def test_diff_safety_check_blocks_session_files():
    """diff_safety_check must block .session files just like is_forbidden_review_path."""
    diff = (
        "diff --git a/telegram.session b/telegram.session\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/telegram.session\n"
        "@@ -0,0 +1 @@\n"
        "+data\n"
    )
    assert "secret_file:telegram.session" in diff_safety_check.find_diff_safety_violations(diff)


def test_watchdog_fetches_more_than_20_newsbot_runs():
    """watchdog.py should request more than 20 runs so active sessions aren't missed."""
    src = (Path(__file__).resolve().parents[1] / "watchdog.py").read_text(encoding="utf-8")
    assert "newsbot.yml/runs?per_page=20" not in src
    assert "newsbot.yml/runs?per_page=100" in src

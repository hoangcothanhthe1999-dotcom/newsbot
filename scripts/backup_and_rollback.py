"""Verified backup, integrity check, and rollback for Newsbot state.json and EventStore SQLite DB."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_backup(src_db: Path, dst_db: Path) -> None:
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = dst_db.with_suffix(dst_db.suffix + ".tmp")
    if tmp_db.exists():
        tmp_db.unlink()
    src_conn = sqlite3.connect(f"file:{src_db.resolve()}?mode=ro", uri=True, timeout=5.0)
    dst_conn = sqlite3.connect(str(tmp_db))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    os.replace(tmp_db, dst_db)


def _audit_sqlite(db_path: Path) -> list[str]:
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True, timeout=5.0)
    try:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "ledger_entry" in tables:
            import event_store_audit
            return list(event_store_audit.audit(conn))
        row = conn.execute("PRAGMA integrity_check").fetchone()
        return [] if (row and row[0] == "ok") else [f"integrity_check: {row}"]
    finally:
        conn.close()


def backup_artifacts(
    backup_dir: str | Path,
    *,
    state_file: str | Path | None = None,
    db_file: str | Path | None = None,
) -> dict[str, Any]:
    """Create a verified, checksummed backup of state.json and/or EventStore DB."""
    out_dir = Path(backup_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, dict[str, Any]] = {}

    if state_file:
        sp = Path(state_file)
        if not sp.exists():
            raise FileNotFoundError(f"State file not found: {sp}")
        data = json.loads(sp.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("State JSON root must be an object")
        dst_state = out_dir / "state.json"
        tmp_state = out_dir / "state.json.tmp"
        tmp_state.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp_state, dst_state)
        artifacts["state"] = {
            "filename": "state.json",
            "sha256": _sha256_file(dst_state),
            "bytes": dst_state.stat().st_size,
        }

    if db_file:
        dp = Path(db_file)
        if not dp.exists():
            raise FileNotFoundError(f"DB file not found: {dp}")
        dst_db = out_dir / "event_store.db"
        tmp_db = dst_db.with_suffix(".db.staging.tmp")
        try:
            _sqlite_backup(dp, tmp_db)
            audit_errs = _audit_sqlite(tmp_db)
            if audit_errs:
                raise RuntimeError(f"Backup SQLite audit failed: {audit_errs[:3]}")
            os.replace(tmp_db, dst_db)
        finally:
            tmp_db.unlink(missing_ok=True)
        artifacts["db"] = {
            "filename": "event_store.db",
            "sha256": _sha256_file(dst_db),
            "bytes": dst_db.stat().st_size,
        }

    if not artifacts:
        raise ValueError("At least one of state_file or db_file must be provided")

    manifest = {
        "version": 1,
        "created_at": int(time.time()),
        "artifacts": artifacts,
    }
    manifest_path = out_dir / "backup_manifest.json"
    tmp_man = out_dir / "backup_manifest.json.tmp"
    tmp_man.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(tmp_man, manifest_path)
    return manifest


def verify_backup(backup_dir: str | Path) -> dict[str, Any]:
    """Verify checksums, JSON validity, and SQLite audit invariants of a backup directory."""
    bdir = Path(backup_dir)
    manifest_path = bdir / "backup_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.get("artifacts") or {}
    if not artifacts:
        raise ValueError("Empty backup manifest")

    for kind, meta in artifacts.items():
        fp = bdir / str(meta["filename"])
        if not fp.exists():
            raise FileNotFoundError(f"Missing backup artifact {kind}: {fp}")
        actual_sha = _sha256_file(fp)
        if actual_sha != meta["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {kind}: expected {meta['sha256']}, got {actual_sha}")
        if kind == "state":
            parsed = json.loads(fp.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("Backed-up state.json root must be an object")
        elif kind == "db":
            audit_errs = _audit_sqlite(fp)
            if audit_errs:
                raise RuntimeError(f"Backed-up DB audit failed: {audit_errs[:3]}")
    return {"ok": True, "verified_kinds": sorted(artifacts), "created_at": manifest.get("created_at")}


def _pre_rollback_path(dest: Path, fixed: Path) -> Path:
    """Giữ chỗ (O_EXCL) một tên chưa dùng cho bản pre-rollback; không bao giờ ghi đè bản của lần trước."""
    candidate = fixed
    while True:
        try:
            os.close(os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            return candidate
        except FileExistsError:
            candidate = fixed.with_name(f"{fixed.name}.{time.time_ns()}-{_sha256_file(dest)[:12]}")


def _release_sqlite_target(dest_db: Path) -> None:
    """Từ chối nếu kết nối khác còn mở DB (WAL) hoặc đang giữ khoá; checkpoint WAL cũ rồi gỡ -wal/-shm."""
    conn = sqlite3.connect(str(dest_db), timeout=0, isolation_level=None)
    try:
        conn.execute("PRAGMA locking_mode=EXCLUSIVE")
        conn.execute("BEGIN EXCLUSIVE")
        conn.execute("ROLLBACK")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.OperationalError as exc:
        raise RuntimeError(f"Target DB is in use by another connection; stop the bot first: {dest_db}") from exc
    finally:
        conn.close()


def restore_backup(
    backup_dir: str | Path,
    *,
    state_dest: str | Path | None = None,
    db_dest: str | Path | None = None,
) -> dict[str, Any]:
    """Verify backup and restore target files atomically, saving pre-rollback copies first."""
    bdir = Path(backup_dir)
    verify_backup(bdir)
    manifest = json.loads((bdir / "backup_manifest.json").read_text(encoding="utf-8"))
    artifacts = manifest["artifacts"]
    restored: dict[str, str] = {}

    # Verify DB target is unlocked BEFORE overwriting state_dest to avoid partial restore.
    db_target_released = False
    if "db" in artifacts and db_dest:
        dest_db_check = Path(db_dest)
        dest_db_check.parent.mkdir(parents=True, exist_ok=True)
        if dest_db_check.exists():
            _release_sqlite_target(dest_db_check)
            db_target_released = True

    if "state" in artifacts and state_dest:
        dest = Path(state_dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.copy2(dest, _pre_rollback_path(dest, dest.with_suffix(".json.pre-rollback.bak")))
        src = bdir / artifacts["state"]["filename"]
        tmp = dest.with_suffix(".json.restore.tmp")
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
        restored["state"] = str(dest)

    if "db" in artifacts and db_dest:
        dest_db = Path(db_dest)
        dest_db.parent.mkdir(parents=True, exist_ok=True)
        if dest_db.exists():
            if not db_target_released:
                _release_sqlite_target(dest_db)
            _sqlite_backup(dest_db, _pre_rollback_path(dest_db, dest_db.with_suffix(".db.pre-rollback.bak")))
        src_db = bdir / artifacts["db"]["filename"]
        expected_sha = artifacts["db"]["sha256"]
        tmp_db = dest_db.with_suffix(dest_db.suffix + ".restore.tmp")
        try:
            shutil.copyfile(src_db, tmp_db)
            if _sha256_file(tmp_db) != expected_sha:
                raise ValueError("SHA-256 mismatch while copying DB for restore")
            for suffix in ("-wal", "-shm"):
                Path(f"{dest_db}{suffix}").unlink(missing_ok=True)
            os.replace(tmp_db, dest_db)
        finally:
            tmp_db.unlink(missing_ok=True)
        if _sha256_file(dest_db) != expected_sha:
            raise RuntimeError(f"Restored DB SHA-256 does not match the manifest: {dest_db}")
        audit_errs = _audit_sqlite(dest_db)
        if audit_errs:
            raise RuntimeError(f"Restored DB audit failed: {audit_errs[:3]}")
        restored["db"] = str(dest_db)

    return {"ok": True, "restored": restored}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Newsbot backup & rollback manager.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bak = sub.add_parser("backup", help="Create verified backup.")
    p_bak.add_argument("--out", required=True)
    p_bak.add_argument("--state")
    p_bak.add_argument("--db")

    p_ver = sub.add_parser("verify", help="Verify backup integrity.")
    p_ver.add_argument("--dir", required=True)

    p_res = sub.add_parser("restore", help="Restore verified backup.")
    p_res.add_argument("--dir", required=True)
    p_res.add_argument("--state")
    p_res.add_argument("--db")

    args = parser.parse_args(argv)
    if args.cmd == "backup":
        res = backup_artifacts(args.out, state_file=args.state, db_file=args.db)
    elif args.cmd == "verify":
        res = verify_backup(args.dir)
    else:
        res = restore_backup(args.dir, state_dest=args.state, db_dest=args.db)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

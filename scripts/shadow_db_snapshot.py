"""Durable snapshot/restore of the Event Store shadow DB between ephemeral CI runs (PR219 GD14).

A shadow DB lives on a runner that disappears; this tool turns it into one gzip file plus a checksum manifest that a
workflow can keep in the private state repository, and restores it before the next run. It is not wired into any
workflow: wiring is a production change that needs Boss approval (see docs/archive/PR219_GD14_SHADOW_PERSISTENCE).

  snapshot --db DB --out SNAP.gz [--max-bytes N]   consistent copy (SQLite backup API), verified, then gzip + manifest
  restore  --snapshot SNAP.gz --db DB              verify manifest + content, write DB atomically; refuses to overwrite
  verify   --snapshot SNAP.gz                       manifest and content check only

Fail-closed: any mismatch exits non-zero and leaves the target untouched. Output is 0600, atomic, never logs paths
beyond the arguments given or any row content.
"""
from __future__ import annotations

import argparse
import contextlib
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

SCHEMA_VERSION = "8"
DEFAULT_MAX_BYTES = 200 * 1024 * 1024     # uncompressed DB size cap
MANIFEST_VERSION = 1


class SnapshotError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_db(path: Path) -> dict[str, int]:
    """Read-only structural check of a v8 Event Store file. Never creates or alters anything."""
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise SnapshotError("database cannot be opened read-only") from exc
    try:
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise SnapshotError("integrity_check failed")
            if con.execute("PRAGMA foreign_key_check").fetchall():
                raise SnapshotError("foreign_key_check failed")
            row = con.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
            if row is None or str(row[0]) != SCHEMA_VERSION:
                raise SnapshotError("schema version is not 8")
            return {"articles": int(con.execute("SELECT count(*) FROM article").fetchone()[0])}
        except sqlite3.Error as exc:
            raise SnapshotError("database is not a valid Event Store") from exc
    finally:
        con.close()


def _atomic_write(dest: Path, writer) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=dest.name + ".", suffix=".tmp", dir=dest.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out:
            writer(out)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, dest)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _manifest_path(snap: Path) -> Path:
    return snap.with_name(snap.name + ".manifest.json")


def snapshot(db: Path, out: Path, max_bytes: int = DEFAULT_MAX_BYTES) -> dict[str, object]:
    if not db.is_file() or db.is_symlink():
        raise SnapshotError("source database missing or not a regular file")
    with tempfile.TemporaryDirectory(prefix="shadow-snap-") as work:
        copy = Path(work) / "copy.db"
        try:
            src = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
            dst = sqlite3.connect(copy)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
        except sqlite3.OperationalError as ro_exc:
            # Hot rollback journal (-journal) or WAL sidecars cannot be rolled back in ?mode=ro.
            # Copy DB + sidecars into temp dir and recover/backup there without touching original db.
            sidecars = [s for suf in ("-journal", "-wal", "-shm") if (s := db.with_name(db.name + suf)).is_file()]
            if not sidecars:
                raise SnapshotError("backup failed") from ro_exc
            staged = Path(work) / "stage.db"
            shutil.copy2(db, staged)
            for sc in sidecars:
                suffix = sc.name[len(db.name):]
                shutil.copy2(sc, staged.with_name(staged.name + suffix))
            with contextlib.suppress(OSError):
                copy.unlink()
            src_rw = sqlite3.connect(staged, timeout=5)
            dst_rw = sqlite3.connect(copy)
            try:
                src_rw.backup(dst_rw)
            except sqlite3.Error as exc:
                raise SnapshotError("backup failed") from exc
            finally:
                dst_rw.close()
                src_rw.close()
        except sqlite3.Error as exc:
            raise SnapshotError("backup failed") from exc
        size = copy.stat().st_size
        if size > max_bytes:
            raise SnapshotError(f"database exceeds size cap ({size} > {max_bytes})")
        info = _check_db(copy)
        db_sha = _sha256(copy)

        def write_gz(stream) -> None:
            with copy.open("rb") as src_f, gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as gz:
                shutil.copyfileobj(src_f, gz)

        _atomic_write(out, write_gz)
    manifest = {"version": MANIFEST_VERSION, "schema_version": int(SCHEMA_VERSION), "db_bytes": size,
                "db_sha256": db_sha, "snapshot_sha256": _sha256(out), **info}
    _atomic_write(_manifest_path(out), lambda s: s.write(json.dumps(manifest, sort_keys=True).encode()))
    return manifest


def _load_manifest(snap: Path) -> dict[str, object]:
    try:
        m = json.loads(_manifest_path(snap).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SnapshotError("manifest missing or invalid") from exc
    if not isinstance(m, dict) or m.get("version") != MANIFEST_VERSION or m.get("schema_version") != int(SCHEMA_VERSION):
        raise SnapshotError("manifest version mismatch")
    return m


def _extract(snap: Path, work: Path, max_bytes: int) -> tuple[Path, dict[str, object]]:
    if not snap.is_file() or snap.is_symlink():
        raise SnapshotError("snapshot missing or not a regular file")
    m = _load_manifest(snap)
    if _sha256(snap) != m.get("snapshot_sha256"):
        raise SnapshotError("snapshot checksum mismatch")
    out = work / "restored.db"
    written = 0
    try:
        with gzip.open(snap, "rb") as gz, out.open("wb") as dst:
            while chunk := gz.read(1 << 20):
                written += len(chunk)
                if written > max_bytes:
                    raise SnapshotError("decompressed size exceeds cap")
                dst.write(chunk)
    except (OSError, EOFError) as exc:
        raise SnapshotError("snapshot is not valid gzip") from exc
    if _sha256(out) != m.get("db_sha256") or written != m.get("db_bytes"):
        raise SnapshotError("database checksum mismatch")
    _check_db(out)
    return out, m


def verify(snap: Path, max_bytes: int = DEFAULT_MAX_BYTES) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="shadow-verify-") as work:
        return _extract(snap, Path(work), max_bytes)[1]


def restore(snap: Path, db: Path, max_bytes: int = DEFAULT_MAX_BYTES) -> dict[str, object]:
    if db.exists() or db.is_symlink():
        raise SnapshotError("target already exists; refusing to overwrite")
    with tempfile.TemporaryDirectory(prefix="shadow-restore-") as work:
        restored, m = _extract(snap, Path(work), max_bytes)

        def write_db(stream) -> None:
            with restored.open("rb") as src:
                shutil.copyfileobj(src, stream)

        _atomic_write(db, write_db)
    return m


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Shadow DB snapshot/restore")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("snapshot")
    a.add_argument("--db", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    b = sub.add_parser("restore")
    b.add_argument("--snapshot", type=Path, required=True)
    b.add_argument("--db", type=Path, required=True)
    b.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    c = sub.add_parser("verify")
    c.add_argument("--snapshot", type=Path, required=True)
    c.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    args = p.parse_args(argv)
    try:
        if args.cmd == "snapshot":
            result = snapshot(args.db, args.out, args.max_bytes)
        elif args.cmd == "restore":
            result = restore(args.snapshot, args.db, args.max_bytes)
        else:
            result = verify(args.snapshot, args.max_bytes)
    except SnapshotError as exc:
        print(f"shadow_db_snapshot: FAILED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: result[k] for k in ("articles", "db_bytes", "db_sha256")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

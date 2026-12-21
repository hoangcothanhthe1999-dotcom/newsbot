"""Persist IntelligenceDB snapshots across GitHub Actions runs on branch ``intelligence-state`` of ``newsbot-ops``.

Mirrors ``scripts/shadow_snapshot_branch.py`` using git plumbing, two-generation rotation,
SHA-256 verification, and ``--force-with-lease`` so production ``main`` state is untouched.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from intelligence_db import IntelligenceDB

BRANCH = "intelligence-state"
REF = f"refs/heads/{BRANCH}"
LOCAL_REF = "refs/newsbot-intel/seen"
CURRENT = "intel/intelligence.db.gz"
PREV = "intel/prev/intelligence.db.gz"
MANIFEST_SUFFIX = ".manifest.json"
README_PATH = "intel/README.md"
README_TEXT = (
    "# NewsBot Cambodia OSINT Intelligence DB\n\n"
    "Managed automatically by `.github/workflows/newsbot.yml` via `scripts/intelligence_snapshot_branch.py`.\n"
    "Rollback: set `NEWSBOT_INTEL_ENABLED` to \"0\" in `newsbot.yml`.\n"
)
DEFAULT_MAX_BYTES = 180 * 1024 * 1024
DEFAULT_MAX_GZ_BYTES = 45 * 1024 * 1024
NETWORK_ATTEMPTS = 3
RETRY_DELAYS = (2.0, 5.0)  # giây chờ trước lần thử 2 và 3
SHA_RE = re.compile(r"[0-9a-f]{40}")
IDENTITY = {
    "GIT_AUTHOR_NAME": "newsbot",
    "GIT_AUTHOR_EMAIL": "newsbot@users.noreply.github.com",
    "GIT_COMMITTER_NAME": "newsbot",
    "GIT_COMMITTER_EMAIL": "newsbot@users.noreply.github.com",
}


class IntelBranchError(RuntimeError):
    pass


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _snapshot_db(db_path: Path, gz_out: Path, max_bytes: int = DEFAULT_MAX_BYTES) -> dict[str, Any]:
    if not db_path.is_file():
        raise IntelBranchError("intelligence DB does not exist")
    with tempfile.TemporaryDirectory(prefix="intel-snap-") as tmp:
        clean_db = Path(tmp) / "clean.db"
        src = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True, timeout=5.0)
        dst = sqlite3.connect(str(clean_db))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        with IntelligenceDB(clean_db) as check_db:
            issues = check_db.verify_provenance_integrity()
            if issues:
                raise IntelBranchError(f"provenance audit failed: {issues[:2]}")
            counts = check_db.stats()
        db_bytes = clean_db.stat().st_size
        if db_bytes > max_bytes:
            raise IntelBranchError(f"uncompressed DB exceeds limit ({db_bytes} > {max_bytes})")
        gz_out.parent.mkdir(parents=True, exist_ok=True)
        with clean_db.open("rb") as fin, gzip.open(gz_out, "wb", compresslevel=6) as fout:
            shutil.copyfileobj(fin, fout)
        manifest = {
            "version": 1,
            "db_sha256": _sha256_file(clean_db),
            "gz_sha256": _sha256_file(gz_out),
            "db_bytes": db_bytes,
            "gz_bytes": gz_out.stat().st_size,
            "articles": counts["article"],
            "events": counts["event"],
            "claims": counts["claim"],
            "relations": counts["relation"],
        }
        gz_out.with_name(gz_out.name + MANIFEST_SUFFIX).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return manifest


def _restore_gz(gz_path: Path, db_dest: Path, max_bytes: int = DEFAULT_MAX_BYTES) -> dict[str, Any]:
    man_path = gz_path.with_name(gz_path.name + MANIFEST_SUFFIX)
    if not gz_path.is_file() or not man_path.is_file():
        raise IntelBranchError("missing snapshot or manifest")
    manifest = json.loads(man_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise IntelBranchError("manifest is not an object")
    if _sha256_file(gz_path) != manifest.get("gz_sha256"):
        raise IntelBranchError("compressed snapshot SHA-256 mismatch")
    db_dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = db_dest.with_suffix(".db.tmp")
    try:
        total = 0
        with gzip.open(gz_path, "rb") as fin, tmp_db.open("wb") as fout:
            while chunk := fin.read(65536):
                total += len(chunk)
                if total > max_bytes:
                    raise IntelBranchError("decompressed snapshot exceeds size limit")
                fout.write(chunk)
        if _sha256_file(tmp_db) != manifest.get("db_sha256"):
            tmp_db.unlink(missing_ok=True)
            raise IntelBranchError("decompressed DB SHA-256 mismatch")
        with IntelligenceDB(tmp_db) as check_db:
            issues = check_db.verify_provenance_integrity()
            if issues:
                tmp_db.unlink(missing_ok=True)
                raise IntelBranchError(f"restored DB failed provenance audit: {issues[:2]}")
        os.replace(tmp_db, db_dest)
    finally:
        for leftover in (tmp_db, Path(f"{tmp_db}-wal"), Path(f"{tmp_db}-shm"), Path(f"{tmp_db}-journal")):
            leftover.unlink(missing_ok=True)
    return manifest


def _git(repo: Path, *args: str, env: dict[str, str] | None = None, check: bool = True,
         stdout_file: Path | None = None, input_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    full_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}
    if stdout_file is not None:
        with stdout_file.open("wb") as out:
            proc = subprocess.run(["git", "-C", str(repo), *args], stdout=out, stderr=subprocess.PIPE,
                                  env=full_env, input=input_bytes, check=False)
    else:
        proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env=full_env,
                              input=input_bytes, check=False)
    if check and proc.returncode != 0:
        raise IntelBranchError(f"git {args[0]} failed (exit {proc.returncode})")
    return proc


def _remote_head(repo: Path) -> str:
    last = 0
    for attempt in range(NETWORK_ATTEMPTS):
        if attempt:
            time.sleep(RETRY_DELAYS[attempt - 1])
        proc = _git(repo, "ls-remote", "--exit-code", "origin", REF, check=False)
        if proc.returncode == 0:
            shas = [f[0] for f in (line.split() for line in proc.stdout.decode().splitlines()) if f[1:] == [REF]]
            if len(shas) != 1 or not SHA_RE.fullmatch(shas[0]):
                raise IntelBranchError("unexpected ls-remote output")
            return shas[0]
        if proc.returncode == 2:
            return ""
        last = proc.returncode
    raise IntelBranchError(f"cannot reach state repository (exit {last})")


def _fetch(repo: Path, sha: str) -> None:
    for attempt in range(NETWORK_ATTEMPTS):
        if attempt:
            time.sleep(RETRY_DELAYS[attempt - 1])
        if _git(repo, "fetch", "--no-tags", "--depth=1", "origin", f"+{REF}:{LOCAL_REF}", check=False).returncode == 0:
            break
    else:
        raise IntelBranchError("fetch of intelligence branch failed")
    if _git(repo, "rev-parse", "--verify", f"{LOCAL_REF}^{{commit}}").stdout.decode().strip() != sha:
        raise IntelBranchError("intelligence branch moved during fetch")


def _extract(repo: Path, sha: str, path: str, work: Path) -> Path:
    slot = work / path.replace("/", "_").removesuffix(".db.gz")
    slot.mkdir(parents=True, exist_ok=True)
    out = slot / "intelligence.db.gz"
    _git(repo, "cat-file", "blob", f"{sha}:{path}", stdout_file=out)
    _git(repo, "cat-file", "blob", f"{sha}:{path}{MANIFEST_SUFFIX}", stdout_file=out.with_name(out.name + MANIFEST_SUFFIX))
    return out


def _blob(repo: Path, sha: str, path: str) -> str:
    return _git(repo, "rev-parse", "--verify", f"{sha}:{path}").stdout.decode().strip()


def restore(repo: Path, db: Path) -> dict[str, str]:
    off = {"db": "", "lease": "", "base": "", "status": "off"}
    try:
        if db.exists() or db.is_symlink():
            raise IntelBranchError("target database already exists")
        db.parent.mkdir(parents=True, exist_ok=True)
        lease = _remote_head(repo)
        if not lease:
            print("intelligence snapshot: no intelligence-state branch yet; starting fresh DB")
            return {"db": str(db), "lease": "", "base": "", "status": "fresh"}
        _fetch(repo, lease)
        with tempfile.TemporaryDirectory(prefix="intel-branch-") as work:
            for base in (CURRENT, PREV):
                try:
                    m = _restore_gz(_extract(repo, lease, base, Path(work)), db)
                except (IntelBranchError, OSError, json.JSONDecodeError, EOFError, zlib.error, sqlite3.DatabaseError, KeyError,
                        TypeError, ValueError, AttributeError) as exc:
                    print(f"::warning::intelligence snapshot: {base} not usable ({exc})")
                    continue
                print(f"intelligence snapshot: restored {m['articles']} articles / {m['events']} events from {base}")
                return {"db": str(db), "lease": lease, "base": base, "status": "restored"}
        return {**off, "lease": lease}
    except (IntelBranchError, OSError) as exc:
        print(f"::warning::intelligence snapshot: restore failed ({exc}); OSINT DB OFF for this run")
        return off


def save(
    repo: Path,
    db: Path,
    lease: str,
    base: str = "",
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_gz_bytes: int = DEFAULT_MAX_GZ_BYTES,
) -> str:
    if lease and not SHA_RE.fullmatch(lease):
        raise IntelBranchError("invalid lease")
    if base not in ("", CURRENT, PREV) or (base and not lease):
        raise IntelBranchError("invalid base")
    if not db.is_file():
        raise IntelBranchError("no intelligence database written")
    with tempfile.TemporaryDirectory(prefix="intel-save-") as work_s:
        work = Path(work_s)
        out = work / "intelligence.db.gz"
        m = _snapshot_db(db, out, max_bytes=max_bytes)
        if out.stat().st_size > max_gz_bytes:
            raise IntelBranchError(f"snapshot too large ({out.stat().st_size} > {max_gz_bytes})")
        manifest = out.with_name(out.name + MANIFEST_SUFFIX)
        readme = work / "README.md"
        readme.write_text(README_TEXT, encoding="utf-8")
        entries = {
            CURRENT: _git(repo, "hash-object", "-w", "--", str(out)).stdout.decode().strip(),
            CURRENT + MANIFEST_SUFFIX: _git(repo, "hash-object", "-w", "--", str(manifest)).stdout.decode().strip(),
            README_PATH: _git(repo, "hash-object", "-w", "--", str(readme)).stdout.decode().strip(),
        }
        if base:
            entries[PREV] = _blob(repo, lease, base)
            entries[PREV + MANIFEST_SUFFIX] = _blob(repo, lease, base + MANIFEST_SUFFIX)
        index_env = {"GIT_INDEX_FILE": str(work / "index")}
        _git(repo, "read-tree", "--empty", env=index_env)
        for path, blob in sorted(entries.items()):
            _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=index_env)
        tree = _git(repo, "write-tree", env=index_env).stdout.decode().strip()
    message = f"intelligence DB snapshot: {m['articles']} articles, {m['events']} events [skip ci]\n".encode()
    commit = _git(repo, "commit-tree", tree, env=IDENTITY, input_bytes=message).stdout.decode().strip()
    for attempt in range(1, NETWORK_ATTEMPTS + 1):
        proc = _git(repo, "push", "--porcelain", f"--force-with-lease={REF}:{lease}", "origin", f"{commit}:{REF}", check=False)
        if proc.returncode == 0:
            break
        if b"stale info" in proc.stdout + proc.stderr or b"[rejected]" in proc.stdout:
            # Phản hồi có thể mất sau khi ref đã cập nhật: lần thử sau bị báo stale dù push đã xong.
            if _remote_head(repo) == commit:
                break
            raise IntelBranchError("intelligence branch changed since restore")
        if attempt == NETWORK_ATTEMPTS:
            raise IntelBranchError(f"push failed (exit {proc.returncode})")
        time.sleep(RETRY_DELAYS[attempt - 1])
    if _remote_head(repo) != commit:
        raise IntelBranchError("push not visible on remote")
    print(f"intelligence snapshot: saved {m['articles']} articles, {m['events']} events")
    return commit


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="IntelligenceDB snapshot branch in newsbot-ops")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("restore")
    r.add_argument("--repo", type=Path, required=True)
    r.add_argument("--db", type=Path, required=True)
    r.add_argument("--github-output", type=Path)
    s = sub.add_parser("save")
    s.add_argument("--repo", type=Path, required=True)
    s.add_argument("--db", type=Path, required=True)
    s.add_argument("--lease", default="")
    s.add_argument("--base", default="")
    s.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    s.add_argument("--max-gz-bytes", type=int, default=DEFAULT_MAX_GZ_BYTES)
    args = p.parse_args(argv)
    if args.cmd == "restore":
        outputs = restore(args.repo, args.db)
        lines = "".join(f"{k}={v}\n" for k, v in outputs.items())
        if args.github_output:
            try:
                with args.github_output.open("a", encoding="utf-8") as stream:
                    stream.write(lines)
            except OSError as exc:
                print(f"::warning::intelligence snapshot: cannot write github output ({exc})")
        else:
            sys.stdout.write(lines)
        return 0
    if not args.db.is_file():
        print("intelligence snapshot: no intelligence DB written; nothing to save")
        return 0
    try:
        save(args.repo, args.db, args.lease, args.base, args.max_bytes, args.max_gz_bytes)
    except (IntelBranchError, OSError) as exc:
        print(f"::warning::intelligence snapshot: save skipped ({exc})")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

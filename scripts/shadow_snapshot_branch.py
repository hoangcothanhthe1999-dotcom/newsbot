"""Keep the Event Store shadow DB across GitHub Actions runs on a dedicated branch of the private state repo (PR219 step 3).

The bot runs on ephemeral runners. ``shadow_db_snapshot.py`` turns the shadow DB into a verified gzip snapshot; this tool
moves that snapshot in and out of ``newsbot-ops`` without touching the production state on ``main``:

  restore --repo DIR --db PATH [--github-output FILE]
      Before the bot. Reads branch ``shadow-state`` and restores ``shadow/shadow.db.gz`` to PATH; if that copy fails
      verification it falls back to ``shadow/prev/shadow.db.gz``. Writes step outputs ``db`` (PATH, or empty = shadow OFF
      for this run), ``lease`` (branch commit seen, empty if the branch does not exist yet) and ``base`` (which copy was
      restored). Always exits 0: shadow is observation only, so no outcome here may stop the bot.

  save --repo DIR --db PATH --lease SHA [--base PATH_IN_BRANCH]
      After the bot. Snapshots PATH, verifies it, and replaces the branch with ONE parentless commit holding the new
      snapshot plus the copy this run started from as ``shadow/prev`` (rotation: two generations, history depth one, so
      the private repo does not grow with every run). Pushed with ``--force-with-lease`` against the commit seen at
      restore, so a branch that changed in between is never overwritten. Exits non-zero on failure; the workflow step
      is ``continue-on-error``.

Never touches the working tree, index, HEAD or ``main`` of DIR: objects are written with git plumbing and a temporary
index. Never prints row content, tokens or remote URLs.
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shadow_db_snapshot as snap

BRANCH = "shadow-state"
REF = f"refs/heads/{BRANCH}"
LOCAL_REF = "refs/newsbot-shadow/seen"
CURRENT = "shadow/shadow.db.gz"
PREV = "shadow/prev/shadow.db.gz"
MANIFEST_SUFFIX = ".manifest.json"
README_PATH = "shadow/README.md"
README_TEXT = (
    "# NewsBot shadow DB (PR219)\n\n"
    "Written by the NewsBot workflow (`scripts/shadow_snapshot_branch.py`). Each run replaces this branch with one commit:\n"
    "`shadow.db.gz` is the newest snapshot, `prev/` the one that run started from. Do not edit by hand.\n"
    "Rollback: set `NEWSBOT_SHADOW_ENABLED` to \"0\" in `newsbot.yml`; this branch can then be deleted.\n"
)
DEFAULT_MAX_GZ_BYTES = 45 * 1024 * 1024      # GitHub warns at 50 MB and rejects files over 100 MB
NETWORK_ATTEMPTS = 3
RETRY_DELAYS = (2.0, 5.0)  # giây chờ trước lần thử 2 và 3
SHA_RE = re.compile(r"[0-9a-f]{40}")
IDENTITY = {"GIT_AUTHOR_NAME": "newsbot", "GIT_AUTHOR_EMAIL": "newsbot@users.noreply.github.com",
            "GIT_COMMITTER_NAME": "newsbot", "GIT_COMMITTER_EMAIL": "newsbot@users.noreply.github.com"}


class BranchError(RuntimeError):
    pass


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
        raise BranchError(f"git {args[0]} failed (exit {proc.returncode})")
    return proc


def _remote_head(repo: Path) -> str:
    """Commit of the remote branch, '' if it does not exist. Raises on any other failure (network, auth)."""
    last = 0
    for attempt in range(NETWORK_ATTEMPTS):
        if attempt:
            time.sleep(RETRY_DELAYS[attempt - 1])
        proc = _git(repo, "ls-remote", "--exit-code", "origin", REF, check=False)
        if proc.returncode == 0:
            shas = [f[0] for f in (line.split() for line in proc.stdout.decode().splitlines()) if f[1:] == [REF]]
            if len(shas) != 1 or not SHA_RE.fullmatch(shas[0]):
                raise BranchError("unexpected ls-remote output")
            return shas[0]
        if proc.returncode == 2:          # reachable remote, no such ref
            return ""
        last = proc.returncode
    raise BranchError(f"cannot reach state repository (exit {last})")


def _fetch(repo: Path, sha: str) -> None:
    for attempt in range(NETWORK_ATTEMPTS):
        if attempt:
            time.sleep(RETRY_DELAYS[attempt - 1])
        if _git(repo, "fetch", "--no-tags", "--depth=1", "origin", f"+{REF}:{LOCAL_REF}", check=False).returncode == 0:
            break
    else:
        raise BranchError("fetch of shadow branch failed")
    if _git(repo, "rev-parse", "--verify", f"{LOCAL_REF}^{{commit}}").stdout.decode().strip() != sha:
        raise BranchError("shadow branch moved during fetch")


def _extract(repo: Path, sha: str, path: str, work: Path) -> Path:
    slot = work / path.replace("/", "_").removesuffix(".db.gz")
    slot.mkdir()
    out = slot / "shadow.db.gz"
    _git(repo, "cat-file", "blob", f"{sha}:{path}", stdout_file=out)
    _git(repo, "cat-file", "blob", f"{sha}:{path}{MANIFEST_SUFFIX}",
         stdout_file=out.with_name(out.name + MANIFEST_SUFFIX))
    return out


def _warn(msg: str) -> None:
    print(f"::warning::shadow snapshot: {msg}")


def _write_outputs(path: Path | None, values: dict[str, str]) -> None:
    lines = "".join(f"{k}={v}\n" for k, v in values.items())
    if path is None:
        sys.stdout.write(lines)
        return
    with path.open("a", encoding="utf-8") as stream:
        stream.write(lines)


def restore(repo: Path, db: Path) -> dict[str, str]:
    """Returns step outputs. Never raises: every failure turns shadow OFF for this run (``db`` empty)."""
    off = {"db": "", "lease": "", "base": "", "status": "off"}
    try:
        if db.exists() or db.is_symlink():
            raise BranchError("target database already exists")
        db.parent.mkdir(parents=True, exist_ok=True)
        lease = _remote_head(repo)
        if not lease:
            print("shadow snapshot: no shadow-state branch yet; this run starts a new shadow DB")
            return {"db": str(db), "lease": "", "base": "", "status": "fresh"}
        _fetch(repo, lease)
        with tempfile.TemporaryDirectory(prefix="shadow-branch-") as work:
            for base in (CURRENT, PREV):
                try:
                    m = snap.restore(_extract(repo, lease, base, Path(work)), db)
                except (BranchError, snap.SnapshotError, EOFError, zlib.error, sqlite3.DatabaseError, KeyError) as exc:
                    _warn(f"{base} not usable ({type(exc).__name__ if isinstance(exc, KeyError) else exc})")
                    continue
                if base != CURRENT:
                    _warn("restored the previous generation")
                print(f"shadow snapshot: restored {m['articles']} articles from {base}")
                return {"db": str(db), "lease": lease, "base": base, "status": "restored"}
        _warn("no usable snapshot on the shadow branch; shadow is OFF for this run (branch left untouched)")
        return {**off, "lease": lease}
    except (BranchError, OSError) as exc:
        _warn(f"restore failed ({exc}); shadow is OFF for this run")
        return off


def _blob(repo: Path, sha: str, path: str) -> str:
    return _git(repo, "rev-parse", "--verify", f"{sha}:{path}").stdout.decode().strip()


def save(repo: Path, db: Path, lease: str, base: str = "", max_bytes: int = snap.DEFAULT_MAX_BYTES,
         max_gz_bytes: int = DEFAULT_MAX_GZ_BYTES) -> str:
    """Pushes a new snapshot commit and returns its sha. Raises BranchError/SnapshotError; the branch is then unchanged."""
    if lease and not SHA_RE.fullmatch(lease):
        raise BranchError("invalid lease")
    if base not in ("", CURRENT, PREV) or (base and not lease):
        raise BranchError("invalid base")
    if not db.is_file():
        raise BranchError("no shadow database was written in this run")
    with tempfile.TemporaryDirectory(prefix="shadow-save-") as work_s:
        work = Path(work_s)
        out = work / "shadow.db.gz"
        m = snap.snapshot(db, out, max_bytes)
        snap.verify(out, max_bytes)
        if out.stat().st_size > max_gz_bytes:
            raise BranchError(f"snapshot too large for the state repository ({out.stat().st_size} > {max_gz_bytes})")
        manifest = out.with_name(out.name + MANIFEST_SUFFIX)
        readme = work / "README.md"
        readme.write_text(README_TEXT, encoding="utf-8")
        entries = {CURRENT: _git(repo, "hash-object", "-w", "--", str(out)).stdout.decode().strip(),
                   CURRENT + MANIFEST_SUFFIX: _git(repo, "hash-object", "-w", "--", str(manifest)).stdout.decode().strip(),
                   README_PATH: _git(repo, "hash-object", "-w", "--", str(readme)).stdout.decode().strip()}
        if base:
            entries[PREV] = _blob(repo, lease, base)
            entries[PREV + MANIFEST_SUFFIX] = _blob(repo, lease, base + MANIFEST_SUFFIX)
        index_env = {"GIT_INDEX_FILE": str(work / "index")}
        _git(repo, "read-tree", "--empty", env=index_env)
        for path, blob in sorted(entries.items()):
            _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=index_env)
        tree = _git(repo, "write-tree", env=index_env).stdout.decode().strip()
    message = f"shadow DB snapshot: {m['articles']} articles [skip ci]\n".encode()
    commit = _git(repo, "commit-tree", tree, env=IDENTITY, input_bytes=message).stdout.decode().strip()
    for attempt in range(1, NETWORK_ATTEMPTS + 1):
        proc = _git(repo, "push", "--porcelain", f"--force-with-lease={REF}:{lease}", "origin", f"{commit}:{REF}",
                    check=False)
        if proc.returncode == 0:
            break
        if b"stale info" in proc.stdout + proc.stderr or b"[rejected]" in proc.stdout:
            # Phản hồi có thể mất sau khi ref đã cập nhật: lần thử sau bị báo stale dù push đã xong.
            if _remote_head(repo) == commit:
                break
            raise BranchError("shadow branch changed since restore; not overwriting it")
        if attempt == NETWORK_ATTEMPTS:
            raise BranchError(f"push failed (exit {proc.returncode})")
        time.sleep(RETRY_DELAYS[attempt - 1])
    if _remote_head(repo) != commit:
        raise BranchError("push not visible on the remote")
    print(f"shadow snapshot: saved {m['articles']} articles ({m['db_bytes']} bytes uncompressed)")
    return commit


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Shadow DB snapshot branch in the private state repository")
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
    s.add_argument("--max-bytes", type=int, default=snap.DEFAULT_MAX_BYTES)
    s.add_argument("--max-gz-bytes", type=int, default=DEFAULT_MAX_GZ_BYTES)
    args = p.parse_args(argv)
    if args.cmd == "restore":
        outputs = restore(args.repo, args.db)
        try:
            _write_outputs(args.github_output, outputs)
        except OSError as exc:
            _warn(f"cannot write step outputs ({type(exc).__name__}); shadow is OFF for this run")
        return 0
    if not args.db.is_file():
        print("shadow snapshot: no shadow database was written in this run; nothing to save")
        return 0
    try:
        save(args.repo, args.db, args.lease, args.base, args.max_bytes, args.max_gz_bytes)
    except (BranchError, snap.SnapshotError, OSError) as exc:
        _warn(f"save skipped ({exc}); the previous snapshot is kept")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

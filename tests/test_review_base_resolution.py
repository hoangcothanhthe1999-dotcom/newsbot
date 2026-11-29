from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts.resolve_review_base import resolve_base_sha


def _git(path: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def test_resolver_fetches_new_remote_base_after_payload_sha_becomes_stale(tmp_path):
    remote = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    checkout = tmp_path / "checkout"

    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    subprocess.run(["git", "init", str(seed)], check=True, capture_output=True)
    _git(seed, "config", "user.name", "Review Base Test")
    _git(seed, "config", "user.email", "review-base-test@example.invalid")
    (seed / "policy.txt").write_text("base revision one\n", encoding="utf-8")
    _git(seed, "add", "policy.txt")
    _git(seed, "commit", "-m", "base revision one")
    _git(seed, "branch", "-M", "main")
    _git(seed, "remote", "add", "origin", str(remote))
    _git(seed, "push", "-u", "origin", "main")

    subprocess.run(
        ["git", "clone", "--branch", "main", str(remote), str(checkout)],
        check=True,
        capture_output=True,
    )
    initial_sha = resolve_base_sha("origin", "main", cwd=checkout)
    stale_payload_sha = initial_sha

    (seed / "policy.txt").write_text("base revision two\n", encoding="utf-8")
    _git(seed, "add", "policy.txt")
    _git(seed, "commit", "-m", "base revision two")
    _git(seed, "push", "origin", "main")

    latest_sha = resolve_base_sha("origin", "main", cwd=checkout)
    assert latest_sha != stale_payload_sha
    assert latest_sha == _git(seed, "rev-parse", "HEAD")
    assert len(latest_sha) == 40


def test_resolver_fails_closed_when_target_branch_is_missing(tmp_path):
    remote = tmp_path / "remote.git"
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    subprocess.run(["git", "init", str(checkout)], check=True, capture_output=True)
    _git(checkout, "remote", "add", "origin", str(remote))
    with pytest.raises(RuntimeError, match="could not resolve target branch"):
        resolve_base_sha("origin", "missing", cwd=checkout)

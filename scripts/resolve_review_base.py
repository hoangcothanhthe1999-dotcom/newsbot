"""Resolve and pin the live target-branch tip for trusted PR review."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path


def resolve_base_sha(remote: str, branch: str, cwd: str | Path | None = None) -> str:
    if not remote or not branch:
        raise ValueError("remote and branch are required")
    try:
        subprocess.run(
            ["git", "check-ref-format", "--branch", branch],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "remote", "get-url", remote],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )
        target_ref = f"refs/remotes/{remote}/newsbot-review-base"
        source_ref = f"refs/heads/{branch}:{target_ref}"
        subprocess.run(
            ["git", "fetch", "--no-tags", remote, source_ref],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )
        result = subprocess.run(
            ["git", "rev-parse", target_ref],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            f"could not resolve target branch {branch!r} from remote {remote!r}"
        ) from exc

    sha = result.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError("resolved target branch did not produce a full commit SHA")
    return sha


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--branch", required=True)
    parser.add_argument("--github-output", required=True)
    args = parser.parse_args()
    try:
        sha = resolve_base_sha(args.remote, args.branch)
        with Path(args.github_output).open("a", encoding="utf-8") as stream:
            stream.write(f"sha={sha}\n")
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Review base resolution failed: {exc}", file=sys.stderr)
        return 2
    print(f"Pinned review base {args.branch} at {sha}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

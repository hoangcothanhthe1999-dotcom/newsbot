"""Build a reviewer-safe PR diff without exposing public runtime-state snapshots."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import PurePosixPath

MAX_DIFF_BYTES = 400_000
STATE_NAMES = {"state.json", "state.json.tmp"}


class UnsafeDiffError(ValueError):
    """Raised when a sensitive state path is changed in an unsupported way."""


def _run_git(*args: str) -> bytes:
    result = subprocess.run(
        ["git", *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result.stdout


def parse_name_status(raw: bytes) -> list[tuple[str, tuple[str, ...]]]:
    """Parse git diff --name-status -z output without newline ambiguity."""
    fields = raw.decode("utf-8", errors="surrogateescape").split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    changes: list[tuple[str, tuple[str, ...]]] = []
    index = 0
    while index < len(fields):
        status = fields[index]
        index += 1
        if not status:
            raise UnsafeDiffError("empty git status field")
        count = 2 if status[0] in {"R", "C"} else 1
        paths = tuple(fields[index : index + count])
        if len(paths) != count or any(not path for path in paths):
            raise UnsafeDiffError("malformed git name-status output")
        index += count
        changes.append((status, paths))
    return changes


def validate_state_changes(changes: list[tuple[str, tuple[str, ...]]]) -> bool:
    """Allow only deletion of the root state.json; reject edits, copies, and renames."""
    state_changes: list[tuple[str, tuple[str, ...]]] = []
    for status, paths in changes:
        if any(PurePosixPath(path).name.lower() in STATE_NAMES for path in paths):
            state_changes.append((status, paths))
    if not state_changes:
        return False
    if state_changes != [("D", ("state.json",))]:
        raise UnsafeDiffError(
            "runtime-state paths may only be deleted at the repository root; "
            "edits, additions, copies, and renames are blocked"
        )
    return True


def build_review_diff(base: str, head: str, max_bytes: int = MAX_DIFF_BYTES) -> str:
    if len(base) != 40 or len(head) != 40:
        raise UnsafeDiffError("base and head must be full commit SHAs")
    changes = parse_name_status(
        _run_git(
            "diff",
            "--name-status",
            "-z",
            "--find-renames",
            "--find-copies",
            "--find-copies-harder",
            f"{base}...{head}",
        )
    )
    state_deleted = validate_state_changes(changes)
    diff = _run_git(
        "diff",
        "--no-ext-diff",
        "--unified=3",
        f"{base}...{head}",
        "--",
        ".",
        ":(exclude)state.json",
        ":(exclude)**/state.json",
        ":(exclude)state.json.tmp",
        ":(exclude)**/state.json.tmp",
    )
    if len(diff) > max_bytes:
        raise UnsafeDiffError(
            f"review diff is {len(diff)} bytes; limit is {max_bytes}; refusing partial review"
        )
    text = diff.decode("utf-8", errors="replace")
    if state_deleted:
        text += (
            "\n[SENSITIVE FILE METADATA ONLY] The repository-root runtime state file "
            "was deleted; its contents and patch were deliberately excluded from review.\n"
        )
    return text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        text = build_review_diff(args.base, args.head)
    except (OSError, subprocess.CalledProcessError, UnsafeDiffError) as exc:
        print(f"review diff preparation failed closed: {exc}", file=sys.stderr)
        return 2
    with open(args.output, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    print(f"Reviewer-safe diff prepared ({len(text.encode('utf-8'))} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

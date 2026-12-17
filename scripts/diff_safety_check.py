"""Zero-token deterministic PR diff safety check (state files, holdout set, secrets)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import build_review_diff, openrouter_review


def find_diff_safety_violations(diff: str) -> list[str]:
    """Return a list of deterministic safety violations in a unified diff."""
    violations: list[str] = []
    # Bộ trích dùng chung: đọc cả diff --git, đường dẫn bọc ngoặc (tên không ASCII) và tệp nhị phân.
    try:
        raw_paths = build_review_diff.diff_changed_paths(diff)
    except build_review_diff.UnsafeDiffError:
        violations.append("malformed_diff_header")
        raw_paths = []
    for raw_path in raw_paths:
        if not raw_path or raw_path == "/dev/null":
            continue
        path = PurePosixPath(raw_path)
        parts = {p.lower() for p in path.parts}
        name = path.name.lower()
        if path.is_absolute() or ".." in path.parts:
            violations.append(f"unsafe_path:{raw_path}")
        elif "golden_holdout" in parts or "holdout" in parts or "secrets" in parts or name.startswith(("golden_holdout", "holdout_")):
            violations.append(f"protected_path:{raw_path}")
        elif name in {"secrets.json", "credentials.json"} or name.startswith(".env") or name.endswith((".secret", ".secrets")):
            violations.append(f"secret_file:{raw_path}")
        elif build_review_diff.is_forbidden_review_path(raw_path):
            violations.append(f"protected_path:{raw_path}")
    if openrouter_review.contains_secret(diff):
        violations.append("secret_pattern_detected")
    return sorted(set(violations))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run zero-token PR diff safety gate.")
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args(argv)
    try:
        diff = build_review_diff.build_review_diff(args.base, args.head, max_bytes=2_000_000)
    except build_review_diff.UnsafeDiffError as exc:
        print(f"Diff safety check failed: {exc}", file=sys.stderr)
        return 1
    violations = find_diff_safety_violations(diff)
    if violations:
        print(f"Diff safety check failed: {', '.join(violations)}", file=sys.stderr)
        return 1
    print("Diff safety check passed (0 AI tokens).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

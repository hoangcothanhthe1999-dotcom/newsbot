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
    for line in diff.splitlines():
        raw_path = None
        if line.startswith(("+++ b/", "--- a/")):
            raw_path = line[6:].strip().strip('"')
        elif line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            fields = line.split(" ", 2)
            raw_path = fields[2].strip().strip('"') if len(fields) >= 3 else ""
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

"""Build a reviewer-safe PR diff without exposing public runtime-state snapshots."""
from __future__ import annotations

import argparse
import re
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
        capture_output=True,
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


_C_ESCAPES = {
    "a": 0x07, "b": 0x08, "t": 0x09, "n": 0x0A, "v": 0x0B, "f": 0x0C, "r": 0x0D,
    '"': 0x22, "\\": 0x5C,
}


def _unquote_c_path(text: str, start: int = 0) -> tuple[str, int]:
    """Giải mã đường dẫn git bọc ngoặc kép kiểu C (vd "b/golden/holdout_m\\341\\273\\233i.jsonl").

    Trả về (đường dẫn, vị trí ngay sau dấu ngoặc đóng). Sai cú pháp ⇒ UnsafeDiffError.
    """
    if not text.startswith('"', start):
        raise UnsafeDiffError("quoted diff path expected")
    raw = bytearray()
    index = start + 1
    while index < len(text):
        char = text[index]
        if char == '"':
            return raw.decode("utf-8", errors="replace"), index + 1
        if char == "\\":
            index += 1
            if index >= len(text):
                break
            escape = text[index]
            if escape in "01234567":
                end = index
                while end < len(text) and end < index + 3 and text[end] in "01234567":
                    end += 1
                value = int(text[index:end], 8)
                if value > 0xFF:
                    raise UnsafeDiffError("invalid octal escape in diff path")
                raw.append(value)
                index = end
                continue
            if escape not in _C_ESCAPES:
                raise UnsafeDiffError("unknown escape in diff path")
            raw.append(_C_ESCAPES[escape])
            index += 1
            continue
        raw.extend(char.encode("utf-8", errors="replace"))
        index += 1
    raise UnsafeDiffError("unterminated quoted diff path")


def _whole_path_token(text: str) -> str:
    """Một token đường dẫn chiếm hết phần còn lại: có ngoặc thì phải đóng đúng ở cuối."""
    if text.startswith('"'):
        value, end = _unquote_c_path(text)
        if text[end:]:
            raise UnsafeDiffError("trailing data after quoted diff path")
        return value
    return text


def _path_pairs(text: str, separator: str) -> list[tuple[str, str]]:
    """Mọi cách tách hợp lệ 'A<sep>B' (A, B có thể bọc ngoặc). Đường dẫn chưa bọc có thể chứa
    dấu cách nên trả về TẤT CẢ cách hiểu; bên gọi kiểm mọi cách (thà chặn nhầm còn hơn lọt)."""
    if text.startswith('"'):
        left, end = _unquote_c_path(text)
        rest = text[end:]
        if not rest.startswith(separator):
            raise UnsafeDiffError("malformed diff path header")
        return [(left, _whole_path_token(rest[len(separator):]))]
    pairs: list[tuple[str, str]] = []
    position = text.find(separator)
    while position >= 0:
        try:
            pairs.append((text[:position], _whole_path_token(text[position + len(separator):])))
        except UnsafeDiffError:
            pass
        position = text.find(separator, position + 1)
    return pairs


def _strip_side_prefix(path: str, prefixes: tuple[str, ...]) -> str | None:
    if path == "/dev/null" and "/dev/null" in prefixes:
        return ""
    for prefix in prefixes:
        if prefix != "/dev/null" and path.startswith(prefix):
            return path[len(prefix):]
    return None


def diff_changed_paths(diff: str) -> list[str]:
    """Bộ trích đường dẫn DÙNG CHUNG cho mọi cổng soát (diff_safety_check, OpenRouter, Cloudflare, Groq).

    Đọc header `diff --git`, `---`/`+++`, `rename/copy from/to` và `Binary files A and B differ`,
    kể cả đường dẫn bọc ngoặc kiểu C (git bọc tên không phải ASCII bằng mã bát phân). Tệp nhị phân
    và tệp rỗng không có dòng ---/+++ nên header `diff --git` là bắt buộc phải đọc.
    Header thật mà không phân tích được ⇒ UnsafeDiffError (bên gọi phải chặn).
    Dòng ---/+++ có thể chỉ là nội dung ("-- x" bị xoá) nên dòng không khớp mẫu thì bỏ qua.
    """
    paths: list[str] = []
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            pairs = [
                (left[2:], right[2:])
                for left, right in _path_pairs(line[len("diff --git "):], " ")
                if left.startswith("a/") and right.startswith("b/")
            ]
            if not pairs:
                raise UnsafeDiffError("malformed diff --git header")
            for left, right in pairs:
                paths.extend((left, right))
        elif line.startswith(("--- ", "+++ ")):
            rest = line[4:]
            try:
                if rest.startswith('"'):
                    value, end = _unquote_c_path(rest)
                    if rest[end:] not in {"", "\t"}:
                        continue
                else:
                    value = rest.removesuffix("\t")
            except UnsafeDiffError:
                continue
            stripped = _strip_side_prefix(value, ("a/", "b/", "/dev/null"))
            if stripped:
                paths.append(stripped)
        elif line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            rest = line.split(" ", 2)[2]
            value = _whole_path_token(rest)
            if not value:
                raise UnsafeDiffError("empty rename/copy path")
            paths.append(value)
        elif line.startswith("Binary files "):
            body = line[len("Binary files "):]
            if not body.endswith(" differ"):
                raise UnsafeDiffError("malformed binary diff line")
            found = False
            for left, right in _path_pairs(body[: -len(" differ")], " and "):
                old = _strip_side_prefix(left, ("a/", "/dev/null"))
                new = _strip_side_prefix(right, ("b/", "/dev/null"))
                if old is None or new is None:
                    continue
                found = True
                paths.extend(path for path in (old, new) if path)
            if not found:
                raise UnsafeDiffError("malformed binary diff line")
    return paths


def is_forbidden_review_path(raw_path: str) -> bool:
    """Danh sách đường dẫn cấm dùng chung cho Groq và OpenRouter/Cloudflare. Cổng CI diff_safety_check chỉ chặn holdout, không chặn cả golden/."""
    path = PurePosixPath(raw_path)
    parts = {part.lower() for part in path.parts}
    name = path.name.lower()
    if path.is_absolute() or ".." in path.parts:
        return True
    if parts.intersection({"golden", "golden_holdout", "holdout", "secrets"}):
        return True
    if name.startswith(("golden_", "holdout_")) or name in {
        "golden.jsonl",
        "holdout.jsonl",
        "state.json",
        "secrets.json",
        "credentials.json",
    }:
        return True
    return name.startswith(".env") or name.endswith((".secret", ".secrets", ".session"))


def build_review_diff(base: str, head: str, max_bytes: int = MAX_DIFF_BYTES) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", base) or not re.fullmatch(r"[0-9a-f]{40}", head):
        raise UnsafeDiffError("base and head must be full commit SHAs")
    changes = parse_name_status(
        _run_git(
            "diff",
            "--name-status",
            "-z",
            "--find-renames",
            "--find-copies",
            "--find-copies-harder",
            "--end-of-options",
            f"{base}...{head}",
        )
    )
    state_deleted = validate_state_changes(changes)
    diff = _run_git(
        "diff",
        "--no-ext-diff",
        "--text",      # tệp nhị phân / đánh dấu -diff vẫn phải được quét bí mật
        "--unified=3",
        "--end-of-options",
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
            "\n[SENSITIVE FILE METADATA ONLY] The runtime state file state.json was deleted; "
            "its contents and patch were deliberately excluded from review.\n"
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

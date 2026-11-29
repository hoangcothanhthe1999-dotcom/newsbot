"""Fail-closed Groq reviewer tests."""
from __future__ import annotations

import json
import urllib.error
from email.message import Message
from pathlib import Path

from scripts import groq_review


def valid_summary(sha: str) -> str:
    return "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Đã kiểm tra toàn bộ thay đổi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã đối chiếu.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )


def prepare_context(tmp_path: Path, monkeypatch):
    sha = "a" * 40
    trusted = tmp_path / ".review-tools"
    trusted.mkdir()
    (trusted / "GEMINI.md").write_text("Review policy", encoding="utf-8")
    review_dir = tmp_path / ".gemini-review"
    review_dir.mkdir()
    (review_dir / "pr_info.txt").write_text(
        f"PR: #141\nSHA: {sha}\n", encoding="utf-8"
    )
    (review_dir / "pr.diff").write_text(
        "diff --git a/reviewed.py b/reviewed.py\n"
        "--- a/reviewed.py\n+++ b/reviewed.py\n"
        "@@ -1 +1 @@\n-print('old')\n+print('safe')\n",
        encoding="utf-8",
    )
    (tmp_path / "reviewed.py").write_text("print('safe')\n", encoding="utf-8")
    output = tmp_path / "github-output.txt"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GROQ_API_KEY", "test-only-gsk-dummy")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    return sha, output


def test_groq_summary_requires_exact_sha_all_sections_and_order():
    sha = "a" * 40
    summary = valid_summary(sha)
    assert groq_review.review_summary_error(summary, sha) is None
    assert groq_review.review_summary_error(summary, "b" * 40) == "missing_or_mismatched_sha"
    assert groq_review.review_summary_error("KET_LUAN: PASS", sha) is not None
    lines = summary.splitlines()
    reversed_sections = "\n".join((lines[0], *reversed(lines[1:-1]), lines[-1]))
    assert (
        groq_review.review_summary_error(reversed_sections, sha)
        == "required_sections_out_of_order"
    )
    assert (
        groq_review.review_summary_error(summary.replace("\nKET_LUAN:", "\nExtra line\nKET_LUAN:"), sha)
        == "unexpected_summary_lines"
    )


def test_groq_rejects_secrets_forbidden_paths_and_truncated_diff():
    assert groq_review.contains_secret("gsk_" + "A" * 30)
    assert groq_review.contains_secret("123456:" + "A" * 25)
    assert groq_review.has_forbidden_paths("+++ b/golden/golden_holdout.jsonl")
    assert groq_review.has_forbidden_paths("rename to .env.production")
    assert groq_review.has_forbidden_paths(
        "diff --git a/golden/golden_holdout.jsonl b/golden/golden_holdout.jsonl\\n"
        "Binary files a/golden/golden_holdout.jsonl and b/golden/golden_holdout.jsonl differ"
    )
    assert groq_review.has_forbidden_paths(
        'diff --git "a/.env secrets" "b/.env secrets"\\n'
        'Binary files "a/.env secrets" and "b/.env secrets" differ'
    )
    assert not groq_review.has_forbidden_paths("+++ b/scripts/groq_review.py")
    assert groq_review.is_truncated_diff(
        "diff content\n" + groq_review.DIFF_TRUNCATION_MARKER
    )
    assert not groq_review.is_truncated_diff(
        groq_review.DIFF_TRUNCATION_MARKER + "\nordinary trailing line"
    )


def test_groq_reviewer_sends_complete_sanitized_context_and_checks_model(
    tmp_path, monkeypatch
):
    sha, output = prepare_context(tmp_path, monkeypatch)
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                {
                    "model": groq_review.DEFAULT_MODEL,
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": valid_summary(sha)},
                        }
                    ],
                }
            ).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode())
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(groq_review.urllib.request, "urlopen", fake_urlopen)
    assert groq_review.main() == 0
    result = output.read_text(encoding="utf-8")
    assert "KET_LUAN: PASS" in result
    assert "test-only-gsk-dummy" not in result
    assert captured["url"] == groq_review.API_URL
    assert captured["payload"]["model"] == "openai/gpt-oss-120b"
    assert captured["payload"]["reasoning_effort"] == "low"
    assert captured["payload"]["max_completion_tokens"] == groq_review.MAX_COMPLETION_TOKENS
    assert groq_review.MAX_TOTAL_BYTES == 22_000
    assert groq_review.MAX_CONTEXT_BYTES == 4_000
    assert captured["timeout"] == 120


def test_groq_fails_closed_on_http_429_without_leaking_key(tmp_path, monkeypatch):
    _, output = prepare_context(tmp_path, monkeypatch)

    def rate_limited(request, timeout):
        raise urllib.error.HTTPError(
            groq_review.API_URL, 429, "Too Many Requests", Message(), None
        )

    monkeypatch.setattr(groq_review.urllib.request, "urlopen", rate_limited)
    assert groq_review.main() == 1
    result = output.read_text(encoding="utf-8")
    assert "HTTP_429" in result
    assert "test-only-gsk-dummy" not in result


def test_groq_context_collection_rejects_symlink_escape(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("private data", encoding="utf-8")
    (repo / "link.py").symlink_to(outside)
    diff = (
        "diff --git a/link.py b/link.py\n"
        "--- a/link.py\n+++ b/link.py\n@@ -1 +1 @@\n"
        "-old\n+new\n"
    )
    assert groq_review.collect_changed_context(repo, diff) is None




def test_groq_context_collection_rejects_binary_diff(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    diff = (
        "diff --git a/image.bin b/image.bin\n"
        "Binary files a/image.bin and b/image.bin differ\n"
    )
    assert groq_review.collect_changed_context(repo, diff) is None


def test_groq_fails_closed_on_non_object_api_response(tmp_path, monkeypatch):
    _, output = prepare_context(tmp_path, monkeypatch)

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"[]"

    monkeypatch.setattr(
        groq_review.urllib.request, "urlopen", lambda request, timeout: FakeResponse()
    )
    assert groq_review.main() == 1
    assert "INVALID_API_RESPONSE_SHAPE" in output.read_text(encoding="utf-8")


def test_groq_classifies_model_permission_403_without_leaking_response():
    body = json.dumps(
        {
            "error": {
                "message": "The model is blocked at the project level",
                "type": "permissions_error",
                "code": "model_permission_blocked_project",
            }
        }
    ).encode()
    code = groq_review.classify_http_error(403, body, "Forbidden")
    assert code == (
        "http_403_permission_permissions_error_model_permission_blocked_project"
    )
    assert "blocked at the project level" not in code


def test_groq_context_collection_uses_small_hunk_window(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "reviewed.py"
    source.write_text("\\n".join(f"line {n}" for n in range(1, 31)) + "\\n", encoding="utf-8")
    diff = (
        "diff --git a/reviewed.py b/reviewed.py\\n"
        "--- a/reviewed.py\\n+++ b/reviewed.py\\n@@ -15 +15 @@\\n"
        "-old\\n+new\\n"
    )
    context = groq_review.collect_changed_context(repo, diff)
    assert context is not None
    assert "13: line 13" in context and "18: line 18" in context
    assert "12: line 12" not in context and "19: line 19" not in context

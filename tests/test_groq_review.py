"""Fail-closed Groq reviewer tests."""
from __future__ import annotations

import json
import re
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
    (tmp_path / "GEMINI.md").write_text("Review policy", encoding="utf-8")
    (tmp_path / "bot.py").write_text(
        "def pre_decide(tag, it):\n    return None\n", encoding="utf-8"
    )
    pr_head = tmp_path / ".pr-head"
    pr_head.mkdir()
    (pr_head / "bot.py").write_text(
        "def pre_decide(tag, it):\n    if tag != CAMBO_TAG:\n        return None\n    return False\n",
        encoding="utf-8",
    )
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
    output = tmp_path / "github-output.txt"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GROQ_API_KEY", "test-only-gsk-dummy")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    return sha, output


def test_compact_pr_info_preserves_sha_and_bounds_description():
    sha = "a" * 40
    marker = "M\u00d4 T\u1ea2:\n"
    info = f"PR: #136\nSHA: {sha}\nTITLE: Example\n\n{marker}" + ("x" * 900)
    compact = groq_review.compact_pr_info(info)
    assert compact.startswith(f"PR: #136\nSHA: {sha}\nTITLE: Example\n\n{marker}")
    assert "x" * 300 in compact
    assert "x" * 301 not in compact
    assert "PR description truncated" in compact


def test_extract_function_source_without_docstring_does_not_duplicate_header():
    source = "def pre_decide(tag, it):\n    return None\n"
    extracted = groq_review._extract_function_source(source, "pre_decide")
    assert extracted is not None
    assert extracted.count("def pre_decide") == 1
    assert "return None" in extracted


def test_pre_decide_context_includes_labeled_base_and_pr_versions_within_budget():
    base = "def pre_decide(tag, it):\n    return None\n"
    pr = "def pre_decide(tag, it):\n    if tag != CAMBO_TAG:\n        return None\n    return False\n"
    context = groq_review.build_pre_decide_context(base, pr, max_bytes=500)
    assert context is not None
    assert "BASE MAIN" in context
    assert "PR HEAD" in context
    assert "return None" in context
    assert "return False" in context
    context_size = len(context.encode("utf-8"))
    assert context_size <= 500
    assert groq_review.build_pre_decide_context(base, pr, max_bytes=context_size) == context
    assert groq_review.build_pre_decide_context(base, pr, max_bytes=context_size - 1) is None
    assert groq_review.build_pre_decide_context(base, pr, max_bytes=10) is None


def test_pre_decide_context_fails_closed_when_source_is_missing_or_invalid():
    valid = "def pre_decide(tag, it):\n    return None\n"
    assert groq_review.build_pre_decide_context(valid, "not valid python !!!", 1000) is None
    assert groq_review.build_pre_decide_context("not valid python !!!", valid, 1000) is None
    assert groq_review.build_pre_decide_context(valid, valid, 0) is None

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


def test_split_review_diff_preserves_every_hunk_and_respects_chunk_limit():
    diff = (
        "diff --git a/a.py b/a.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/a.py\n+++ b/a.py\n"
        "@@ -1,2 +1,2 @@\n old\n-old_a\n+new_a\n"
        "@@ -20,2 +20,2 @@\n old\n-old_b\n+new_b\n"
        "diff --git a/b.py b/b.py\n"
        "index 3333333..4444444 100644\n"
        "--- a/b.py\n+++ b/b.py\n"
        "@@ -3 +3 @@\n-old_c\n+new_c\n"
    )
    chunks = groq_review.split_review_diff(diff, max_bytes=180)
    assert chunks is not None
    assert len(chunks) >= 2
    assert all(len(chunk.encode("utf-8")) <= 180 for chunk in chunks)
    joined = "\n".join(chunks)
    for changed in ("+new_a", "+new_b", "+new_c"):
        assert changed in joined


def test_split_review_diff_splits_one_large_hunk_without_losing_lines():
    body = [f"+added line {index:04d} " + ("x" * 70) + "\n" for index in range(240)]
    diff = (
        "diff --git a/large.py b/large.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/large.py\n+++ b/large.py\n"
        "@@ -0,0 +1,240 @@\n"
        + "".join(body)
    )

    chunks = groq_review.split_review_diff(diff, max_bytes=900)

    assert chunks is not None
    assert len(chunks) > 1
    assert all(len(chunk.encode("utf-8")) <= 900 for chunk in chunks)
    combined = "".join(chunks)
    for line in body:
        assert combined.count(line) == 1

    for chunk in chunks:
        hunk_header = next(line for line in chunk.splitlines() if line.startswith("@@"))
        match = re.match(r"^@@ -(\d+),(\d+) \+(\d+),(\d+) @@", hunk_header)
        assert match is not None
        old_count, new_count = int(match.group(2)), int(match.group(4))
        hunk_body = chunk.split(hunk_header + "\n", 1)[1].splitlines()
        actual_old = sum(1 for line in hunk_body if line.startswith((" ", "-")))
        actual_new = sum(1 for line in hunk_body if line.startswith((" ", "+")))
        assert old_count == actual_old == 0
        assert new_count == actual_new


def test_split_review_diff_recalculates_ranges_for_mixed_context_additions_and_deletions():
    body = []
    for index in range(120):
        body.append(f" context line {index:04d} " + ("c" * 35) + "\n")
        body.append(f"-old line {index:04d} " + ("o" * 35) + "\n")
        body.append(f"+new line {index:04d} " + ("n" * 35) + "\n")
    diff = (
        "diff --git a/mixed.py b/mixed.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/mixed.py\n+++ b/mixed.py\n"
        "@@ -10,240 +20,240 @@ def mixed():\n"
        + "".join(body)
    )

    chunks = groq_review.split_review_diff(diff, max_bytes=1_200)

    assert chunks is not None
    assert len(chunks) > 1
    assert all(len(chunk.encode("utf-8")) <= 1_200 for chunk in chunks)
    combined = "".join(chunks)
    for line in body:
        assert combined.count(line) == 1

    expected_old_start = 10
    expected_new_start = 20
    for chunk in chunks:
        hunk_header = next(line for line in chunk.splitlines() if line.startswith("@@"))
        match = re.match(r"^@@ -(\d+),(\d+) \+(\d+),(\d+) @@", hunk_header)
        assert match is not None
        old_start, old_count = int(match.group(1)), int(match.group(2))
        new_start, new_count = int(match.group(3)), int(match.group(4))
        assert old_start == expected_old_start
        assert new_start == expected_new_start
        hunk_body = chunk.split(hunk_header + "\n", 1)[1].splitlines()
        actual_old = sum(1 for line in hunk_body if line.startswith((" ", "-")))
        actual_new = sum(1 for line in hunk_body if line.startswith((" ", "+")))
        assert old_count == actual_old
        assert new_count == actual_new
        expected_old_start += old_count
        expected_new_start += new_count


def test_split_review_diff_handles_realistic_long_source_line_within_review_budget():
    old_line = "-" + ("old Cambodia official-source search phrase, " * 65) + "\n"
    new_line = "+" + ("new Cambodia official-source search phrase, " * 70) + "\n"
    diff = (
        "diff --git a/sources.py b/sources.py\n"
        "--- a/sources.py\n+++ b/sources.py\n"
        "@@ -1 +1 @@\n"
        + old_line
        + new_line
    )

    chunks = groq_review.split_review_diff(
        diff, max_bytes=groq_review.MAX_DIFF_CHUNK_BYTES
    )

    assert chunks is not None
    assert len(chunks) == 1
    assert old_line.strip() in chunks[0]
    assert new_line.strip() in chunks[0]


def test_default_chunk_budget_handles_large_realistic_review_hunk():
    changed_line = "+" + ("x" * 8_000) + "\n"
    diff = (
        "diff --git a/large.py b/large.py\n"
        "--- a/large.py b/large.py\n"
        "@@ -0,0 +1 @@\n"
        + changed_line
    )

    chunks = groq_review.split_review_diff(diff)

    assert chunks is not None
    assert len(chunks) == 1
    assert len(chunks[0].encode("utf-8")) <= groq_review.MAX_DIFF_CHUNK_BYTES
    assert changed_line in chunks[0]


def test_split_review_diff_fails_closed_on_binary_or_oversized_hunk():
    binary = "diff --git a/a.bin b/a.bin\nBinary files a/a.bin and b/a.bin differ\n"
    assert groq_review.split_review_diff(binary) is None
    oversized = (
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n"
        "@@ -1 +1 @@\n+" + ("x" * 100) + "\n"
    )
    assert groq_review.split_review_diff(oversized, max_bytes=50) is None


def test_combine_review_summaries_blocks_pass_when_any_chunk_is_inconclusive():
    sha = "a" * 40
    combined = groq_review.combine_review_summaries(
        [valid_summary(sha), valid_summary(sha).replace("KET_LUAN: PASS", "KET_LUAN: INCONCLUSIVE")],
        sha,
    )
    assert combined.splitlines()[-1] == "KET_LUAN: INCONCLUSIVE"
    assert groq_review.review_summary_error(combined, sha) is None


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
        captured["user_agent"] = request.get_header("User-agent")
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
    assert groq_review.MAX_TOTAL_BYTES == 14_000
    assert groq_review.MAX_DIFF_CHUNK_BYTES == 9_000
    assert captured["timeout"] == 120
    assert captured["user_agent"] == "Mozilla/5.0 (compatible; NewsBot-Groq-Reviewer/1.0)"


def test_groq_adds_pre_decide_source_context_to_regression_test_chunk(tmp_path, monkeypatch):
    sha, _output = prepare_context(tmp_path, monkeypatch)
    diff = (
        "diff --git a/tests/test_production_false_positive_guards.py b/tests/test_production_false_positive_guards.py\n"
        "--- /dev/null\n+++ b/tests/test_production_false_positive_guards.py\n"
        "@@ -0,0 +1,2 @@\n+def test_pre_decide():\n+    assert bot.pre_decide(tag, story) is False\n"
    )
    (tmp_path / ".gemini-review" / "pr.diff").write_text(diff, encoding="utf-8")
    captured = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "model": groq_review.DEFAULT_MODEL,
                "choices": [{
                    "finish_reason": "stop",
                    "message": {"content": valid_summary(sha)},
                }],
            }).encode()

    def fake_urlopen(request, timeout):
        payload = json.loads(request.data.decode())
        captured.append(payload["messages"][1]["content"])
        return FakeResponse()

    monkeypatch.setattr(groq_review.urllib.request, "urlopen", fake_urlopen)
    assert groq_review.main() == 0
    assert len(captured) == 1
    assert "BASE MAIN: pre_decide ANTECEDENT" in captured[0]
    assert "PR HEAD: pre_decide CURRENT VERSION" in captured[0]
    assert "return False" in captured[0]
    assert len(captured[0].encode("utf-8")) + len(groq_review.build_system_prompt(sha).encode("utf-8")) <= groq_review.MAX_TOTAL_BYTES

def test_groq_reviewer_checks_every_chunk_and_waits_for_tpm_window(tmp_path, monkeypatch):
    sha, output = prepare_context(tmp_path, monkeypatch)
    requests = []
    waits = []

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
        requests.append(json.loads(request.data.decode()))
        return FakeResponse()

    monkeypatch.setattr(groq_review, "split_review_diff", lambda diff: ["chunk one", "chunk two"])
    monkeypatch.setattr(groq_review.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(groq_review.time, "sleep", lambda seconds: waits.append(seconds))

    assert groq_review.main() == 0
    assert len(requests) == 2
    assert "PHẦN DIFF 1/2" in requests[0]["messages"][1]["content"]
    assert "PHẦN DIFF 2/2" in requests[1]["messages"][1]["content"]
    assert waits == [65]
    result = output.read_text(encoding="utf-8")
    assert "Phần 1:" in result and "Phần 2:" in result
    assert "KET_LUAN: PASS\nGROQ_REVIEW_END" in result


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



def test_groq_classifies_token_rate_limit_without_leaking_response():
    body = json.dumps({
        "error": {
            "message": "Request too large for tokens per minute limit",
            "type": "tokens",
            "code": "tokens_rate_limit_exceeded",
        }
    }).encode()
    code = groq_review.classify_http_error(429, body, "Too Many Requests")
    assert code == "http_429_tokens_rate_limit_tokens_tokens_rate_limit_exceeded"
    assert "Request too large" not in code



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


def test_groq_retries_once_when_review_template_has_an_empty_section(tmp_path, monkeypatch):
    sha, output = prepare_context(tmp_path, monkeypatch)
    invalid = valid_summary(sha).replace("Lỗi thông thường: 0", "Lỗi thông thường: ")
    responses = [invalid, valid_summary(sha)]
    prompts = []
    waits = []

    class FakeResponse:
        def __init__(self, content):
            self.content = content

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "model": groq_review.DEFAULT_MODEL,
                "choices": [{
                    "finish_reason": "stop",
                    "message": {"content": self.content},
                }],
            }).encode()

    def fake_urlopen(request, timeout):
        payload = json.loads(request.data.decode())
        prompts.append(payload["messages"][1]["content"])
        return FakeResponse(responses.pop(0))

    monkeypatch.setattr(groq_review.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(groq_review.time, "sleep", lambda seconds: waits.append(seconds))
    assert groq_review.main() == 0
    assert len(prompts) == 2
    assert waits == [65]
    assert "YÊU CẦU SỬA ĐỊNH DẠNG" in prompts[1]
    assert "KET_LUAN: PASS" in output.read_text(encoding="utf-8")


def test_groq_prompt_explicitly_forbids_empty_sections():
    prompt = groq_review.build_system_prompt("a" * 40)
    assert "M\u1ed7i m\u1ee5c trong 6 m\u1ee5c b\u1eaft bu\u1ed9c ph\u1ea3i c\u00f3 n\u1ed9i dung c\u1ee5 th\u1ec3" in prompt
    assert "SHA \u0111\u00e3 so\u00e1t: " + "a" * 40 in prompt
    assert groq_review.MAX_COMPLETION_TOKENS == 768
    assert groq_review.MAX_TOTAL_BYTES == 14_000
    assert groq_review.MAX_DIFF_CHUNK_BYTES == 9_000  # Diff chunk budget is independently enforced.

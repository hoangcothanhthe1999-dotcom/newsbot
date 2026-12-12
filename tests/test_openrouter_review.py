"""Fail-closed and secret-safety tests for the OpenRouter free reviewer."""
from pathlib import Path

import pytest

from scripts.openrouter_review import (
    API_URL,
    DEFAULT_MODEL,
    DIFF_TRUNCATION_MARKER,
    MAX_CONTEXT_BYTES,
    MAX_TOTAL_BYTES,
    collect_changed_context,
    contains_secret,
    has_forbidden_paths,
    is_truncated_diff,
    review_summary_error,
    valid_review_summary,
)


def test_reviewer_context_limits_cover_pr125_review_payload():
    assert MAX_CONTEXT_BYTES >= 24_000
    assert MAX_TOTAL_BYTES >= 90_000


def test_review_summary_error_reports_missing_final_verdict_without_content():
    summary = "\n".join(
        (
            "SHA đã soát: " + "a" * 40,
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
        )
    )
    assert (
        review_summary_error(summary, "a" * 40)
        == "missing_exact_final_verdict"
    )


def test_review_summary_error_accepts_complete_exact_template():
    summary = "\n".join(
        (
            "SHA đã soát: " + "b" * 40,
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )
    assert review_summary_error(summary, "b" * 40) is None


def test_review_summary_rejects_out_of_order_and_accepts_wrapped_section_bodies():
    sha = "c" * 40
    summary = "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Đã kiểm tra.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )
    lines = summary.splitlines()
    out_of_order = "\n".join((lines[0], *reversed(lines[1:-1]), lines[-1]))
    assert review_summary_error(out_of_order, sha) == "required_sections_out_of_order"
    wrapped = summary.replace(
        "Kiểm tra logic: Đã kiểm tra.",
        "Kiểm tra logic:\nĐã kiểm tra toàn bộ nhánh xử lý và dữ liệu đầu vào.",
    )
    assert review_summary_error(wrapped, sha) is None
    assert review_summary_error("Extra preamble\n" + summary, sha) == "missing_or_mismatched_sha"
    assert review_summary_error(summary + "\nExtra trailing line", sha) == "missing_exact_final_verdict"


def test_reviewer_model_is_explicitly_free():
    assert DEFAULT_MODEL == "nvidia/nemotron-3-ultra-550b-a55b:free"
    assert DEFAULT_MODEL.endswith(":free")


def test_reviewer_refuses_prs_that_modify_golden_or_state_files():
    assert has_forbidden_paths("+++ b/golden/golden_holdout.jsonl") is True
    assert has_forbidden_paths(
        "--- a/golden/golden_set.jsonl\n+++ b/data/archive.jsonl"
    ) is True
    assert has_forbidden_paths("+++ b/runtime-state/state.json") is True
    assert has_forbidden_paths("+++ b/config/.env.local") is True
    assert has_forbidden_paths("+++ b/data/golden_set.jsonl") is True
    assert has_forbidden_paths("+++ b/../.env") is True
    pure_rename = (
        "diff --git a/golden/golden_holdout.jsonl b/data/holdout.jsonl\n"
        "similarity index 100%\n"
        "rename from golden/golden_holdout.jsonl\n"
        "rename to data/holdout.jsonl"
    )
    assert has_forbidden_paths(pure_rename) is True
    assert has_forbidden_paths("+++ b/sources.py") is False


def test_secret_scanner_detects_common_provider_keys_and_private_key_markers():
    samples = (
        "sk-or-v1-" + ("A" * 32),
        "sk-ant-api03-" + ("A" * 32),
        "sk_live_" + ("A" * 24),
        "xoxb-" + ("A" * 24),
        "AIza" + ("A" * 35),
        "ya29." + ("A" * 24),
        "hf_" + ("A" * 24),
        "github_pat_" + ("A" * 40),
        "123456:" + ("A" * 25),
        "-----BEGIN " + "PRIVATE KEY-----",
    )
    assert all(contains_secret(sample) for sample in samples)
    assert contains_secret("ordinary source text without credentials") is False


def test_collect_changed_context_rejects_symlinked_changed_file(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("safe = True\n", encoding="utf-8")
    try:
        (repo / "linked.py").symlink_to(outside)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Creating symlinks requires Windows Developer Mode or elevated privileges")
        raise
    diff = (
        "diff --git a/linked.py b/linked.py\n"
        "--- a/linked.py\n"
        "+++ b/linked.py\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
    )
    assert collect_changed_context(repo, diff) is None


def test_truncation_marker_is_only_recognized_at_end_of_diff():
    # The marker text may legitimately appear in the reviewer source being reviewed.
    embedded = "code\nDIFF_TRUNCATION_MARKER = " + repr(DIFF_TRUNCATION_MARKER)
    assert is_truncated_diff(embedded) is False
    assert is_truncated_diff("complete diff\n" + DIFF_TRUNCATION_MARKER + "\n") is True


def test_review_workflow_rejects_oversized_diff_instead_of_reviewing_partial_content():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github" / "workflows" / "gemini-review.yml").read_text(encoding="utf-8")
    helper = (root / "scripts" / "build_review_diff.py").read_text(encoding="utf-8")
    assert "python scripts/build_review_diff.py" in workflow
    assert "MAX_DIFF_BYTES = 400_000" in helper
    assert "refusing partial review" in helper
    assert "head -c 400000 .gemini-review/full.diff" not in workflow


def test_review_workflow_uses_trusted_base_scripts_and_target_event():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    assert "pull_request_target:" in workflow
    assert not any(line == "  pull_request:" for line in workflow.splitlines())
    assert "OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}" in workflow
    assert "GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}" in workflow
    assert "PR_HEAD_ROOT: .pr-head" in workflow
    assert "python scripts/openrouter_review.py" in workflow
    assert "python scripts/groq_review.py" in workflow
    assert "python .review-tools/scripts/openrouter_review.py" not in workflow
    assert "python .review-tools/scripts/groq_review.py" not in workflow
    assert "path: .pr-head" in workflow
    assert "persist-credentials: false" in workflow
    assert "id: groq_route" in workflow
    assert "steps.groq_route.outputs.run == 'true'" in workflow
    assert (
        "steps.gemini.outcome == 'failure' && (steps.gemini2.outcome == 'failure' "
        "|| steps.gemini_quota.outputs.exhausted == 'true')"
    ) in workflow


def test_openrouter_review_requires_sha_sections_and_final_verdict():
    sha = "a" * 40
    summary = "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )
    assert valid_review_summary(summary, sha) is True
    assert valid_review_summary(summary, "b" * 40) is False
    assert valid_review_summary("KET_LUAN: PASS", sha) is False


def _prepare_openrouter_context(tmp_path, monkeypatch):
    import json

    sha = "a" * 40
    (tmp_path / "GEMINI.md").write_text("Review policy", encoding="utf-8")
    review_dir = tmp_path / ".gemini-review"
    review_dir.mkdir()
    (review_dir / "pr_info.txt").write_text(f"PR: #1\nSHA: {sha}\n", encoding="utf-8")
    (review_dir / "pr.diff").write_text(
        "diff --git a/reviewed.py b/reviewed.py\n--- a/reviewed.py\n+++ b/reviewed.py\n"
        "@@ -1 +1 @@\n-print('old')\n+print('safe')\n",
        encoding="utf-8",
    )
    pr_head = tmp_path / ".pr-head"
    pr_head.mkdir()
    (pr_head / "reviewed.py").write_text("print('safe')\n", encoding="utf-8")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    monkeypatch.setenv("PR_HEAD_ROOT", str(pr_head))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))
    return sha, output_path, json


def test_openrouter_main_sends_free_model_and_writes_valid_summary(tmp_path, monkeypatch):
    import json

    from scripts import openrouter_review

    sha, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    summary = "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                {
                    "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
                    "choices": [{"finish_reason": "stop", "message": {"content": summary}}],
                }
            ).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode())
        captured["timeout"] = timeout
        captured["authorization"] = request.get_header("Authorization")
        return FakeResponse()

    monkeypatch.setattr(openrouter_review.urllib.request, "urlopen", fake_urlopen)
    assert openrouter_review.main() == 0
    output = output_path.read_text(encoding="utf-8")
    assert "KET_LUAN: PASS" in output
    assert "dummy" not in output
    assert captured["url"] == API_URL
    assert captured["payload"]["model"] == DEFAULT_MODEL
    assert captured["payload"]["reasoning"] == {"effort": "none"}
    assert captured["payload"]["max_tokens"] == 2048
    assert "nvidia/nemotron-3-ultra-550b-a55b:free" in output
    assert captured["payload"]["messages"][0]["role"] == "system"
    assert captured["authorization"] == "Bearer dummy"
    assert captured["timeout"] == 120


def test_openrouter_main_rejects_unapproved_free_model_substitution(tmp_path, monkeypatch):
    import json

    from scripts import openrouter_review

    sha, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    summary = "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                {
                    "model": "malicious/free-model:free",
                    "choices": [{"message": {"content": summary}}],
                }
            ).encode()

    monkeypatch.setattr(
        openrouter_review.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(),
    )
    assert openrouter_review.main() == 1
    output = output_path.read_text(encoding="utf-8")
    assert "UNAPPROVED_MODEL" in output
    assert "KET_LUAN: PASS" not in output


def test_openrouter_main_fails_closed_on_http_429_without_leaking_key(tmp_path, monkeypatch):
    import json
    import urllib.error
    from email.message import Message
    from io import BytesIO

    from scripts import openrouter_review

    _, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    body = json.dumps(
        {"error": {"code": 429, "message": "Free model daily quota limit exceeded"}}
    ).encode("utf-8")

    def rate_limited(request, timeout):
        raise urllib.error.HTTPError(
            API_URL, 429, "Too Many Requests", Message(), BytesIO(body)
        )

    monkeypatch.setattr(openrouter_review.urllib.request, "urlopen", rate_limited)
    assert openrouter_review.main() == 1
    output = output_path.read_text(encoding="utf-8")
    assert "HTTP_429_DAILY_QUOTA" in output
    assert "dummy" not in output


def test_openrouter_main_fails_closed_on_truncated_diff_without_api_call(tmp_path, monkeypatch):
    from scripts import openrouter_review

    _, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    diff_path = tmp_path / ".gemini-review" / "pr.diff"
    diff_path.write_text("complete prefix\n" + DIFF_TRUNCATION_MARKER + "\n", encoding="utf-8")

    def unexpected_call(request, timeout):
        raise AssertionError("API must not be called for a truncated diff")

    monkeypatch.setattr(openrouter_review.urllib.request, "urlopen", unexpected_call)
    assert openrouter_review.main() == 1
    assert "DIFF_TRUNCATED_INCONCLUSIVE" in output_path.read_text(encoding="utf-8")


def test_collect_changed_context_detects_binary_patch_line_not_source_literal(tmp_path):
    from scripts.openrouter_review import collect_changed_context

    source = 'if "GIT binary patch" in diff:\n    return None\n'
    (tmp_path / "reviewed.py").write_text(source, encoding="utf-8")
    diff = (
        "diff --git a/reviewed.py b/reviewed.py\n"
        "--- a/reviewed.py\n"
        "+++ b/reviewed.py\n"
        "@@ -1,2 +1,2 @@\n"
        '-if "old" in diff:\n'
        '+if "GIT binary patch" in diff:\n'
        "     return None"
    )

    assert collect_changed_context(tmp_path, diff) is not None
    assert collect_changed_context(tmp_path, diff + "\nGIT binary patch\n") is None


def test_collect_changed_context_accepts_context_under_expanded_limit(tmp_path):
    from scripts.openrouter_review import MAX_CONTEXT_BYTES, collect_changed_context

    long_line = "x" * 9_000
    (tmp_path / "reviewed.py").write_text(long_line + "\n", encoding="utf-8")
    diff = "\n".join((
        "diff --git a/reviewed.py b/reviewed.py",
        "--- a/reviewed.py",
        "+++ b/reviewed.py",
        "@@ -1 +1 @@",
        "-old",
        "+" + long_line,
    ))

    context = collect_changed_context(tmp_path, diff)
    assert MAX_CONTEXT_BYTES == 32_000
    assert context is not None
    assert len(context.encode("utf-8")) > 8_000


def test_openrouter_main_reports_empty_content_metadata_without_reasoning_text(
    tmp_path, monkeypatch
):
    import json

    from scripts import openrouter_review

    _, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    result = {
        "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
        "choices": [
            {
                "finish_reason": "length",
                "message": {
                    "content": "",
                    "reasoning": "private reasoning must not leak",
                },
            }
        ],
        "usage": {"completion_tokens": 4096},
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(result).encode()

    monkeypatch.setattr(
        openrouter_review.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(),
    )
    assert openrouter_review.main() == 1
    output = output_path.read_text(encoding="utf-8")
    assert (
        "EMPTY_CONTENT_NEMOTRON-3-ULTRA-550B-A55B_LENGTH_T4096_R1_F0"
        in output
    )
    assert "private reasoning must not leak" not in output


def test_openrouter_main_extracts_text_blocks_from_content_list(tmp_path, monkeypatch):
    import json

    from scripts import openrouter_review

    sha, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    summary = "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )
    result = {
        "model": DEFAULT_MODEL,
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"content": [{"type": "text", "text": summary}]},
            }
        ],
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(result).encode()

    monkeypatch.setattr(
        openrouter_review.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(),
    )
    assert openrouter_review.main() == 0
    assert "KET_LUAN: PASS" in output_path.read_text(encoding="utf-8")


def test_openrouter_main_rejects_non_stop_finish_reason_even_with_valid_summary(
    tmp_path, monkeypatch
):
    import json

    from scripts import openrouter_review

    sha, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    summary = "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )
    result = {
        "model": DEFAULT_MODEL,
        "choices": [{"finish_reason": "length", "message": {"content": summary}}],
        "usage": {"completion_tokens": 8192},
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(result).encode()

    monkeypatch.setattr(
        openrouter_review.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(),
    )
    assert openrouter_review.main() == 1
    output = output_path.read_text(encoding="utf-8")
    assert "MODEL_OUTPUT_NOT_COMPLETE_LENGTH" in output
    assert "KET_LUAN: PASS" not in output


def test_openrouter_main_rejects_router_response_from_non_free_model(tmp_path, monkeypatch):
    import json

    from scripts import openrouter_review

    sha, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    summary = "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )
    result = {
        "model": "openai/gpt-4.1",
        "choices": [{"message": {"content": summary}}],
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(result).encode()

    monkeypatch.setattr(
        openrouter_review.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(),
    )
    assert openrouter_review.main() == 1
    assert "UNAPPROVED_MODEL" in output_path.read_text(encoding="utf-8")


def test_openrouter_main_fails_closed_when_model_identity_is_missing(
    tmp_path, monkeypatch
):
    import json

    from scripts import openrouter_review

    sha, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    summary = "\n".join(
        (
            f"SHA đã soát: {sha}",
            "Kiểm tra logic: Không phát hiện lỗi.",
            "Lỗi nghiêm trọng: 0",
            "Lỗi thông thường: 0",
            "Test đối kháng đề xuất: Không có.",
            "Test hồi quy đủ sức: Đã xem xét.",
            "Phạm vi thay đổi: Đúng.",
            "KET_LUAN: PASS",
        )
    )
    result = {"choices": [{"message": {"content": summary}}]}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(result).encode()

    monkeypatch.setattr(
        openrouter_review.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(),
    )
    assert openrouter_review.main() == 1
    assert "UNAPPROVED_MODEL" in output_path.read_text(encoding="utf-8")


def test_openrouter_retries_once_when_summary_has_duplicate_or_missing_sections(tmp_path, monkeypatch):
    import json

    from scripts import openrouter_review

    sha, output_path, _ = _prepare_openrouter_context(tmp_path, monkeypatch)
    valid = "\n".join((
        f"SHA đã soát: {sha}",
        "Kiểm tra logic: Đã kiểm tra.",
        "Lỗi nghiêm trọng: Không phát hiện.",
        "Lỗi thông thường: Không phát hiện.",
        "Test đối kháng đề xuất: Kiểm tra đầu vào.",
        "Test hồi quy đủ sức: Đã xác định.",
        "Phạm vi thay đổi: Đúng phạm vi.",
        "KET_LUAN: PASS",
    ))
    malformed = valid.replace("Lỗi nghiêm trọng:", "Lỗi thông thường:")
    responses = [malformed, valid]
    requests = []

    class FakeResponse:
        def __init__(self, summary):
            self.summary = summary

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "model": DEFAULT_MODEL,
                "choices": [{
                    "finish_reason": "stop",
                    "message": {"content": self.summary},
                }],
            }).encode()

    def fake_urlopen(request, timeout):
        requests.append(json.loads(request.data.decode()))
        return FakeResponse(responses.pop(0))

    monkeypatch.setattr(openrouter_review.urllib.request, "urlopen", fake_urlopen)
    assert openrouter_review.main() == 0
    assert len(requests) == 2
    assert "FORMAT REPAIR" in requests[1]["messages"][0]["content"]
    output = output_path.read_text(encoding="utf-8")
    assert "KET_LUAN: PASS" in output

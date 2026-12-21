"""Tests for fail-closed Gemini review verdict selection."""
import json
import textwrap
from pathlib import Path

from scripts.gemini_review_gate import (
    fallback_routing_is_valid,
    main,
    openrouter_routing_is_valid,
    openrouter_should_run,
    parse_verdict,
    review_summary_error,
    select_summary,
    should_run_openrouter_fallback,
    write_cloudflare_route,
    write_groq_route,
    write_openrouter_route,
)

REPO_ROOT = Path(__file__).resolve().parents[1]   # không phụ thuộc CWD khi chạy pytest


def _valid_summary(sha="a" * 40, verdict="PASS"):
    return "\n".join((
        f"SHA đã soát: {sha}",
        "Kiểm tra logic: Đã kiểm tra.",
        "Lỗi nghiêm trọng: 0",
        "Lỗi thông thường: 0",
        "Test đối kháng đề xuất: Không có.",
        "Test hồi quy đủ sức: Đã xem xét.",
        "Phạm vi thay đổi: Đúng.",
        f"KET_LUAN: {verdict}",
    ))



def test_two_failed_gemini_steps_cannot_pass_from_stale_summary():
    summary = select_summary(
        "failure",
        "KET_LUAN: PASS",
        "failure",
        "KET_LUAN: PASS",
    )
    assert summary == ""
    assert parse_verdict(summary) == "INCONCLUSIVE"


def test_first_successful_step_is_the_only_accepted_summary():
    summary = select_summary(
        "success",
        "Review complete\nKET_LUAN: PASS",
        "skipped",
        "",
    )
    assert parse_verdict(summary) == "PASS"


def test_successful_retry_is_used_after_first_step_fails():
    summary = select_summary(
        "failure",
        "KET_LUAN: PASS",
        "success",
        "Review complete\nKET_LUAN: FAIL",
    )
    assert parse_verdict(summary) == "FAIL"


def test_successful_step_without_valid_final_marker_is_inconclusive():
    summary = select_summary("success", "No verdict was returned", "skipped", "")
    assert parse_verdict(summary) == "INCONCLUSIVE"


def test_review_workflow_covers_its_own_config_and_policy_changes():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    assert "'GEMINI.md'" in workflow
    assert "'.github/workflows/**'" in workflow
    assert "'**/*.yml'" in workflow
    assert "'**/*.yaml'" in workflow


def test_review_artifact_is_unique_per_run_attempt():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    artifact_name = "gemini-result-${{ github.run_id }}-${{ github.run_attempt }}"
    assert workflow.count(artifact_name) == 2


def test_verdict_marker_must_be_the_final_nonempty_line():
    assert parse_verdict("KET_LUAN: PASS\nAdditional text") == "INCONCLUSIVE"



def test_review_summary_rejects_empty_wrapped_section_body():
    sha = "f" * 40
    summary = _valid_summary(sha).replace(
        "Test \u0111\u1ed1i kh\u00e1ng \u0111\u1ec1 xu\u1ea5t: Kh\u00f4ng c\u00f3.",
        "Test \u0111\u1ed1i kh\u00e1ng \u0111\u1ec1 xu\u1ea5t:\nC\u1ea3nh b\u00e1o:",
    )
    assert review_summary_error(summary, sha) == "empty_required_section"


def test_review_summary_accepts_wrapped_warning_line_inside_section():
    sha = "d" * 40
    summary = _valid_summary(sha).replace(
        "L?i th?ng th??ng: 0\nTest ??i kh?ng ?? xu?t: Kh?ng c?.",
        "L?i th?ng th??ng: 0\nC?nh b?o: 0\nTest ??i kh?ng ?? xu?t:\nKh?ng c?.",
    )
    assert review_summary_error(summary, sha) is None
    assert review_summary_error(summary + "\nAdditional text", sha) == "missing_exact_final_verdict"



def test_openrouter_fallback_is_used_only_after_both_gemini_steps_fail():
    summary = select_summary(
        "failure",
        "KET_LUAN: PASS",
        "failure",
        "KET_LUAN: PASS",
        "success",
        "SHA đã soát: " + ("a" * 40) + "\nReview complete\nKET_LUAN: PASS",
    )
    assert parse_verdict(summary) == "PASS"


def test_successful_gemini_review_takes_precedence_over_openrouter_fallback():
    summary = select_summary(
        "success",
        "Review complete\nKET_LUAN: INCONCLUSIVE",
        "skipped",
        "",
        "success",
        "Review complete\nKET_LUAN: PASS",
    )
    assert parse_verdict(summary) == "INCONCLUSIVE"


def test_failed_openrouter_step_cannot_pass_from_stale_summary():
    summary = select_summary(
        "failure", "KET_LUAN: PASS", "failure", "KET_LUAN: PASS", "failure", "KET_LUAN: PASS"
    )
    assert summary == ""
    assert parse_verdict(summary) == "INCONCLUSIVE"


def test_review_workflow_skips_gemini_retry_when_daily_quota_is_exhausted():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    assert "GEMINI_ERROR: ${{ steps.gemini.outputs.error }}" in workflow
    assert "TerminalQuotaError|daily quota|quota exceeded|HTTP 429" in workflow
    assert "steps.gemini_quota.outputs.exhausted != 'true'" in workflow
    assert (
        "GEMINI_ERRORS: ${{ steps.gemini2.outputs.error || steps.gemini.outputs.error }}"
        in workflow
    )
    assert "GEMINI_QUOTA_EXHAUSTED: ${{ steps.gemini_quota.outputs.exhausted }}" in workflow
    assert "python scripts/gemini_review_gate.py --check-groq" in workflow
    assert "if: steps.gemini_route.outputs.run == 'true'" in workflow


def test_openrouter_fallback_routing_truth_table():
    cases = (
        ("success", "skipped", False, "skipped", True),
        ("failure", "skipped", True, "success", True),
        ("failure", "failure", False, "success", True),
        ("failure", "success", False, "skipped", True),
        ("failure", "skipped", True, "skipped", False),
        ("failure", "failure", False, "skipped", False),
        ("success", "skipped", False, "success", False),
    )
    for first, second, quota, fallback, expected in cases:
        assert fallback_routing_is_valid(first, second, quota, fallback) is expected
    assert should_run_openrouter_fallback("failure", "skipped", True)
    assert should_run_openrouter_fallback("failure", "failure", False)
    assert not should_run_openrouter_fallback("failure", "success", False)


def test_gate_rejects_stale_gemini_pass_when_quota_fallback_was_skipped(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI1_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI1_SUMMARY", "KET_LUAN: PASS")
    monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "true")
    monkeypatch.setenv("FALLBACK_OUTCOME", "skipped")
    monkeypatch.setenv("FALLBACK_SUMMARY", "")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    assert "verdict=INCONCLUSIVE" in output_path.read_text(encoding="utf-8")
    result = (tmp_path / ".gemini-review" / "result.md").read_text(encoding="utf-8")
    assert "fallback_routing_mismatch" in result


def test_gate_accepts_fallback_after_quota_skips_gemini_retry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPECTED_SHA", "a" * 40)
    monkeypatch.setenv("GEMINI1_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI1_SUMMARY", "")
    monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "true")
    monkeypatch.setenv("FALLBACK_OUTCOME", "success")
    monkeypatch.setenv("FALLBACK_SUMMARY", _valid_summary())
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    assert "verdict=PASS" in output_path.read_text(encoding="utf-8")


def test_gate_accepts_openrouter_summary_with_wrapped_warning_after_groq_failure(
    tmp_path, monkeypatch
):
    sha = "e" * 40
    summary = _valid_summary(sha).replace(
        "L?i th?ng th??ng: 0\nTest ??i kh?ng ?? xu?t: Kh?ng c?.",
        "L?i th?ng th??ng: 0\nC?nh b?o: 0\nTest ??i kh?ng ?? xu?t:\n1. Ki?m tra tr??ng h?p l?i m?ng.",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPECTED_SHA", sha)
    monkeypatch.setenv("GEMINI1_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI1_SUMMARY", "")
    monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "true")
    monkeypatch.setenv("FALLBACK_OUTCOME", "failure")
    monkeypatch.setenv("FALLBACK_SUMMARY", "")
    monkeypatch.setenv("OPENROUTER_OUTCOME", "success")
    monkeypatch.setenv("OPENROUTER_SUMMARY", summary)
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    assert "verdict=PASS" in output_path.read_text(encoding="utf-8")


def test_gate_rejects_unexpected_fallback_after_gemini_success(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI1_OUTCOME", "success")
    monkeypatch.setenv("GEMINI1_SUMMARY", "Review complete\nKET_LUAN: PASS")
    monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
    monkeypatch.setenv("FALLBACK_OUTCOME", "success")
    monkeypatch.setenv("FALLBACK_SUMMARY", "Review complete\nKET_LUAN: PASS")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    assert "verdict=INCONCLUSIVE" in output_path.read_text(encoding="utf-8")

def test_openrouter_fallback_decision_matrix():
    cases = (
        ("success", "skipped", False, False),
        ("failure", "success", False, False),
        ("failure", "failure", False, True),
        ("failure", "skipped", True, True),
        ("failure", "skipped", False, False),
    )
    for first, second, quota_exhausted, expected in cases:
        assert (
            should_run_openrouter_fallback(first, second, quota_exhausted)
            is expected
        )


def test_fallback_routing_outcome_must_match_decision_matrix():
    cases = (
        ("success", "skipped", False, "skipped", True),
        ("failure", "success", False, "skipped", True),
        ("failure", "failure", False, "failure", True),
        ("failure", "skipped", True, "failure", True),
        ("failure", "skipped", True, "skipped", False),
        ("failure", "failure", False, "skipped", False),
        ("success", "skipped", False, "success", False),
    )
    for first, second, quota_exhausted, fallback, expected in cases:
        assert (
            fallback_routing_is_valid(first, second, quota_exhausted, fallback)
            is expected
        )


def test_gate_main_rejects_unexpected_fallback_after_gemini_success(tmp_path, monkeypatch):
    sha = "a" * 40
    valid_summary = "\n".join(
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
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI1_OUTCOME", "success")
    monkeypatch.setenv("GEMINI1_SUMMARY", valid_summary)
    monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
    monkeypatch.setenv("FALLBACK_OUTCOME", "success")
    monkeypatch.setenv("FALLBACK_SUMMARY", valid_summary)
    monkeypatch.setenv("GEMINI_ERRORS", "")
    monkeypatch.setenv("FALLBACK_ERRORS", "")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    result = (tmp_path / ".gemini-review" / "result.md").read_text(encoding="utf-8")
    assert "INCONCLUSIVE" in result
    assert "KET_LUAN: PASS" not in result

def test_review_uses_trusted_base_checkout_and_fetches_pr_head_as_data():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    assert "pull_request_target:" in workflow
    assert "ref: ${{ github.event.pull_request.base.ref }}" in workflow
    assert 'run: echo "sha=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"' in workflow
    assert 'fetch --no-tags origin "$PR_SHA"' in workflow
    assert 'http.extraheader="AUTHORIZATION: basic $AUTH"' in workflow
    assert "path: .pr-head" in workflow
    assert "find .pr-head -type l -delete" in workflow
    assert "rm -rf .pr-head/.gemini .pr-head/GEMINI.md" in workflow
    assert workflow.index("rm -rf .pr-head/.gemini .pr-head/GEMINI.md") < workflow.index("- name: Gemini kiểm định")
    assert "persist-credentials: false" in workflow
    assert "persist-credentials: true" not in workflow
    assert 'GH_TOKEN: ${{ github.token }}' in workflow
    assert 'python scripts/build_review_diff.py --base "$BASE_SHA" --head "$SHA" --output .gemini-review/pr.diff' in workflow
    assert "github.event.pull_request.base.sha" not in workflow


def test_summary_gate_requires_exact_sha_and_all_ordered_sections():
    sha = "b" * 40
    summary = _valid_summary(sha)
    assert review_summary_error(summary, sha) is None
    assert review_summary_error(summary, "c" * 40) == "missing_or_mismatched_sha"
    assert review_summary_error(summary.replace("Test đối kháng đề xuất: Không có.\n", ""), sha) == "missing_or_duplicate_required_section"
    assert review_summary_error(summary.replace("Phạm vi thay đổi: Đúng.\n", ""), sha) == "missing_or_duplicate_required_section"


def test_summary_gate_rejects_extra_lines_and_wrong_section_order():
    sha = "d" * 40
    summary = _valid_summary(sha)
    assert review_summary_error(summary + "\nLời kết", sha) == "missing_exact_final_verdict"
    lines = summary.splitlines()
    lines[2], lines[3] = lines[3], lines[2]
    assert review_summary_error("\n".join(lines), sha) == "required_sections_out_of_order"


def test_main_rejects_successful_reviewer_with_wrong_sha(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("EXPECTED_SHA", "e" * 40)
    monkeypatch.setenv("GEMINI1_OUTCOME", "success")
    monkeypatch.setenv("GEMINI1_SUMMARY", _valid_summary("f" * 40))
    monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
    # Gemini sai SHA không phải kết luận dứt khoát ⇒ Groq rồi OpenRouter phải chạy (ở đây đều lỗi).
    monkeypatch.setenv("FALLBACK_OUTCOME", "failure")
    monkeypatch.setenv("OPENROUTER_OUTCOME", "failure")
    monkeypatch.setenv("CLOUDFLARE_OUTCOME", "failure")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    assert "verdict=INCONCLUSIVE" in output_path.read_text(encoding="utf-8")
    result = (tmp_path / ".gemini-review" / "result.md").read_text(encoding="utf-8")
    assert "missing_or_mismatched_sha" in result
    assert "KET_LUAN: PASS" not in result



def test_openrouter_runs_after_groq_failure_or_non_definitive_summary():
    sha = "a" * 40
    cases = (
        ("failure", "", True),
        ("success", _valid_summary(sha, "PASS"), False),
        ("success", _valid_summary(sha, "FAIL"), False),
        ("success", _valid_summary(sha, "INCONCLUSIVE"), True),
        ("success", "", True),
        ("success", "KET_LUAN: PASS", True),
        ("success", _valid_summary("b" * 40, "PASS"), True),
    )
    for outcome, summary, expected in cases:
        assert openrouter_should_run(
            "failure", "failure", False, outcome, summary, sha
        ) is expected
    assert not openrouter_should_run("success", "skipped", False, "skipped")


def test_workflow_route_helper_uses_full_summary_and_exact_sha(tmp_path, monkeypatch):
    sha = "a" * 40
    cases = (
        (_valid_summary(sha, "PASS"), sha, "false"),
        (_valid_summary(sha, "FAIL"), sha, "false"),
        (_valid_summary(sha, "INCONCLUSIVE"), sha, "true"),
        ("", sha, "true"),
        ("KET_LUAN: PASS", sha, "true"),
        (_valid_summary("b" * 40, "PASS"), sha, "true"),
        (_valid_summary(sha, "PASS"), "", "true"),
    )
    for index, (summary, expected_sha, expected) in enumerate(cases):
        output_path = tmp_path / f"route-{index}.txt"
        monkeypatch.setenv("GROQ_SUMMARY", summary)
        monkeypatch.setenv("EXPECTED_SHA", expected_sha)
        monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))
        write_openrouter_route()
        assert output_path.read_text(encoding="utf-8") == f"run={expected}\n"


def test_openrouter_routing_must_match_validated_groq_summary():
    sha = "a" * 40
    cases = (
        ("failure", "success", "", True),
        ("success", "skipped", _valid_summary(sha, "PASS"), True),
        ("success", "success", _valid_summary(sha, "PASS"), False),
        ("success", "success", _valid_summary(sha, "INCONCLUSIVE"), True),
        ("success", "skipped", _valid_summary(sha, "INCONCLUSIVE"), False),
        ("skipped", "skipped", "", True),
    )
    for groq, openrouter, summary, expected in cases:
        assert openrouter_routing_is_valid(
            "failure", "failure", False, groq, openrouter, summary, sha
        ) is expected


def test_gate_accepts_openrouter_after_groq_inconclusive(tmp_path, monkeypatch):
    sha = "a" * 40
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPECTED_SHA", sha)
    monkeypatch.setenv("GEMINI1_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI1_SUMMARY", "")
    monkeypatch.setenv("GEMINI2_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
    monkeypatch.setenv("FALLBACK_OUTCOME", "success")
    monkeypatch.setenv("FALLBACK_SUMMARY", _valid_summary(sha, "INCONCLUSIVE"))
    monkeypatch.setenv("OPENROUTER_OUTCOME", "success")
    monkeypatch.setenv("OPENROUTER_SUMMARY", _valid_summary(sha))
    monkeypatch.setenv("GEMINI_ERRORS", "")
    monkeypatch.setenv("FALLBACK_ERRORS", "")
    monkeypatch.setenv("OPENROUTER_ERRORS", "")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    assert "verdict=PASS" in output_path.read_text(encoding="utf-8")


def test_gate_rejects_openrouter_when_groq_has_definitive_fail(tmp_path, monkeypatch):
    sha = "a" * 40
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPECTED_SHA", sha)
    monkeypatch.setenv("GEMINI1_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI1_SUMMARY", "")
    monkeypatch.setenv("GEMINI2_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
    monkeypatch.setenv("FALLBACK_OUTCOME", "success")
    monkeypatch.setenv("FALLBACK_SUMMARY", _valid_summary(sha, "FAIL"))
    monkeypatch.setenv("OPENROUTER_OUTCOME", "success")
    monkeypatch.setenv("OPENROUTER_SUMMARY", _valid_summary(sha))
    monkeypatch.setenv("GEMINI_ERRORS", "")
    monkeypatch.setenv("FALLBACK_ERRORS", "")
    monkeypatch.setenv("OPENROUTER_ERRORS", "")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    assert "verdict=INCONCLUSIVE" in output_path.read_text(encoding="utf-8")

def test_openrouter_fail_or_inconclusive_never_becomes_pass(tmp_path, monkeypatch):
    sha = "a" * 40
    for verdict in ("FAIL", "INCONCLUSIVE"):
        case_dir = tmp_path / verdict
        case_dir.mkdir()
        monkeypatch.chdir(case_dir)
        monkeypatch.setenv("EXPECTED_SHA", sha)
        monkeypatch.setenv("GEMINI1_OUTCOME", "failure")
        monkeypatch.setenv("GEMINI1_SUMMARY", "")
        monkeypatch.setenv("GEMINI2_OUTCOME", "failure")
        monkeypatch.setenv("GEMINI2_SUMMARY", "")
        monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
        monkeypatch.setenv("FALLBACK_OUTCOME", "success")
        monkeypatch.setenv("FALLBACK_SUMMARY", _valid_summary(sha, "INCONCLUSIVE"))
        monkeypatch.setenv("OPENROUTER_OUTCOME", "success")
        monkeypatch.setenv("OPENROUTER_SUMMARY", _valid_summary(sha, verdict))
        monkeypatch.setenv("GEMINI_ERRORS", "")
        monkeypatch.setenv("FALLBACK_ERRORS", "")
        monkeypatch.setenv("OPENROUTER_ERRORS", "")
        output_path = case_dir / "github-output.txt"
        monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))
        main()
        result = output_path.read_text(encoding="utf-8")
        assert f"verdict={verdict}" in result
        assert "verdict=PASS" not in result


def test_groq_success_missing_verdict_routes_to_openrouter_pass(tmp_path, monkeypatch):
    sha = "a" * 40
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPECTED_SHA", sha)
    monkeypatch.setenv("GEMINI1_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI1_SUMMARY", "")
    monkeypatch.setenv("GEMINI2_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
    monkeypatch.setenv("FALLBACK_OUTCOME", "success")
    monkeypatch.setenv("FALLBACK_SUMMARY", _valid_summary(sha).rsplit("KET_LUAN:", 1)[0])
    monkeypatch.setenv("OPENROUTER_OUTCOME", "success")
    monkeypatch.setenv("OPENROUTER_SUMMARY", _valid_summary(sha, "PASS"))
    monkeypatch.setenv("GEMINI_ERRORS", "")
    monkeypatch.setenv("FALLBACK_ERRORS", "")
    monkeypatch.setenv("OPENROUTER_ERRORS", "")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))
    main()
    assert "verdict=PASS" in output_path.read_text(encoding="utf-8")


def test_workflow_runs_verdict_gate_from_trusted_base_checkout():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    assert "pull_request_target:" in workflow
    assert "python scripts/gemini_review_gate.py" in workflow
    assert "python .review-tools/scripts/gemini_review_gate.py" not in workflow


def test_workflow_runs_groq_from_trusted_base_before_openrouter():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    groq_pos = workflow.index("- name: Groq kiểm định dự phòng")
    openrouter_pos = workflow.index("- name: OpenRouter free kiểm định dự phòng")
    assert groq_pos < openrouter_pos
    assert "python scripts/groq_review.py" in workflow
    groq_block = workflow[groq_pos:openrouter_pos]
    assert "timeout-minutes: 13" in groq_block
    assert "PR_HEAD_ROOT: .pr-head" not in groq_block
    assert ".groq-bootstrap" not in workflow
    assert "python .review-tools/scripts/groq_review.py" not in workflow
    assert "id: groq_route" in workflow
    assert "python scripts/gemini_review_gate.py --check-openrouter" in workflow
    assert "steps.groq_route.outputs.run == 'true'" in workflow

def test_external_actions_are_pinned_to_verified_commit_shas():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    assert "actions/checkout@9c091bb21b7c1c1d1991bb908d89e4e9dddfe3e0" in workflow
    assert "google-github-actions/run-gemini-cli@9dbec29a20fab3f35017a40ad0eb798a257d4d51" in workflow
    assert workflow.count("gemini_cli_version: '0.71.1'") == 2
    assert "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in workflow
    assert "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333" in workflow



def test_gemini_cli_settings_use_nested_read_only_allowlist():
    workflow = (REPO_ROOT / ".github" / "workflows" / "gemini-review.yml").read_text(encoding="utf-8")
    marker = "settings: |-"
    settings_blocks = []
    search_from = 0
    while True:
        try:
            start = workflow.index(marker, search_from) + len(marker)
        except ValueError:
            break
        start = workflow.index("\n", start) + 1
        end = workflow.index("\n          prompt:", start)
        settings_blocks.append(json.loads(textwrap.dedent(workflow[start:end])))
        search_from = end

    assert len(settings_blocks) == 2
    for settings in settings_blocks:
        assert settings["tools"]["core"] == [
            "read_file",
            "read_many_files",
            "glob",
            "grep_search",
            "list_directory",
        ]
        assert settings["mcpServers"] == {}
        assert "coreTools" not in settings
        assert not {
            "ShellTool", "WriteFileTool", "EditTool", "WebFetchTool",
            "WebSearchTool", "MemoryTool", "McpTool",
        }.intersection(settings["tools"]["core"])


def test_pull_request_target_is_scoped_to_main():
    workflow = (REPO_ROOT / ".github" / "workflows" / "gemini-review.yml").read_text(encoding="utf-8")
    trigger = workflow.split("pull_request_target:", 1)[1].split("permissions:", 1)[0]
    assert "branches: [main]" in trigger
    for path in ("pyproject.toml", "uv.lock", "requirements*.txt", "Dockerfile"):
        assert path in trigger


# --- Groq chạy cả khi Gemini trả INCONCLUSIVE hợp lệ (01/12/2026) ---

def test_groq_runs_when_gemini_succeeds_with_inconclusive_or_malformed():
    sha = "b" * 40
    inconclusive = _valid_summary(sha, "INCONCLUSIVE")
    assert should_run_openrouter_fallback("success", "skipped", False, inconclusive, "", sha)
    assert should_run_openrouter_fallback("success", "skipped", False, "rác", "", sha)
    assert should_run_openrouter_fallback(
        "success", "skipped", False, _valid_summary("c" * 40, "PASS"), "", sha
    )
    assert not should_run_openrouter_fallback(
        "success", "skipped", False, _valid_summary(sha, "PASS"), "", sha
    )
    assert not should_run_openrouter_fallback(
        "success", "skipped", False, _valid_summary(sha, "FAIL"), "", sha
    )
    assert should_run_openrouter_fallback("failure", "success", False, "", inconclusive, sha)
    assert not should_run_openrouter_fallback(
        "failure", "success", False, "", _valid_summary(sha, "PASS"), sha
    )


def _gate_env(
    monkeypatch, tmp_path, sha, gemini, groq_outcome, groq,
    or_outcome="skipped", openrouter="", cf_outcome="skipped", cloudflare="",
    cf_enabled="true",
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPECTED_SHA", sha)
    monkeypatch.setenv("GEMINI1_OUTCOME", "success")
    monkeypatch.setenv("GEMINI1_SUMMARY", gemini)
    monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "false")
    monkeypatch.setenv("FALLBACK_OUTCOME", groq_outcome)
    monkeypatch.setenv("FALLBACK_SUMMARY", groq)
    monkeypatch.setenv("OPENROUTER_OUTCOME", or_outcome)
    monkeypatch.setenv("OPENROUTER_SUMMARY", openrouter)
    monkeypatch.setenv("CLOUDFLARE_OUTCOME", cf_outcome)
    monkeypatch.setenv("CLOUDFLARE_SUMMARY", cloudflare)
    monkeypatch.setenv("CF_REVIEW_ENABLED", cf_enabled)
    out = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    return out


def test_gate_accepts_groq_pass_after_gemini_inconclusive(tmp_path, monkeypatch):
    sha = "d" * 40
    out = _gate_env(
        monkeypatch, tmp_path, sha,
        _valid_summary(sha, "INCONCLUSIVE"), "success", _valid_summary(sha, "PASS"),
    )
    main()
    assert "verdict=PASS" in out.read_text(encoding="utf-8")


def test_gate_keeps_gemini_fail_and_rejects_unexpected_groq(tmp_path, monkeypatch):
    sha = "e" * 40
    out = _gate_env(
        monkeypatch, tmp_path, sha,
        _valid_summary(sha, "FAIL"), "success", _valid_summary(sha, "PASS"),
    )
    main()
    assert "verdict=INCONCLUSIVE" in out.read_text(encoding="utf-8")


def test_gate_requires_groq_after_gemini_inconclusive(tmp_path, monkeypatch):
    sha = "f" * 40
    out = _gate_env(
        monkeypatch, tmp_path, sha, _valid_summary(sha, "INCONCLUSIVE"), "skipped", "",
    )
    main()
    assert "verdict=INCONCLUSIVE" in out.read_text(encoding="utf-8")


def test_gate_all_inconclusive_stays_inconclusive(tmp_path, monkeypatch):
    sha = "1" * 40
    out = _gate_env(
        monkeypatch, tmp_path, sha,
        _valid_summary(sha, "INCONCLUSIVE"), "success", _valid_summary(sha, "INCONCLUSIVE"),
        "success", _valid_summary(sha, "INCONCLUSIVE"),
        "success", _valid_summary(sha, "INCONCLUSIVE"),
    )
    main()
    assert "verdict=INCONCLUSIVE" in out.read_text(encoding="utf-8")


def test_gate_openrouter_pass_after_gemini_and_groq_inconclusive(tmp_path, monkeypatch):
    sha = "2" * 40
    out = _gate_env(
        monkeypatch, tmp_path, sha,
        _valid_summary(sha, "INCONCLUSIVE"), "success", _valid_summary(sha, "INCONCLUSIVE"),
        "success", _valid_summary(sha, "PASS"),
    )
    main()
    assert "verdict=PASS" in out.read_text(encoding="utf-8")


def test_groq_route_helper_writes_run_flag(tmp_path, monkeypatch):
    sha = "3" * 40
    for gemini, expected in (
        (_valid_summary(sha, "INCONCLUSIVE"), "true"),
        (_valid_summary(sha, "PASS"), "false"),
    ):
        out = _gate_env(monkeypatch, tmp_path, sha, gemini, "skipped", "")
        out.write_text("", encoding="utf-8")
        write_groq_route()
        assert out.read_text(encoding="utf-8").strip() == f"run={expected}"


# --- Lớp thứ tư Cloudflare Workers AI (01/12/2026) ---

def test_gate_openrouter_pass_skips_cloudflare_even_when_enabled(tmp_path, monkeypatch):
    sha = "b" * 40
    inc = _valid_summary(sha, "INCONCLUSIVE")
    passed = _valid_summary(sha, "PASS")
    out = _gate_env(
        monkeypatch, tmp_path, sha, inc, "success", inc,
        "success", passed, cf_outcome="skipped", cf_enabled="true",
    )
    main()
    assert "verdict=PASS" in out.read_text(encoding="utf-8")
    error_text = (tmp_path / ".gemini-review" / "err.txt").read_text(encoding="utf-8")
    assert "fallback_routing_mismatch" not in error_text


def test_gate_cloudflare_pass_after_all_three_inconclusive(tmp_path, monkeypatch):
    sha = "4" * 40
    inc = _valid_summary(sha, "INCONCLUSIVE")
    out = _gate_env(
        monkeypatch, tmp_path, sha, inc, "success", inc, "success", inc,
        "success", _valid_summary(sha, "PASS"),
    )
    main()
    assert "verdict=PASS" in out.read_text(encoding="utf-8")


def test_gate_cloudflare_pass_after_openrouter_failure(tmp_path, monkeypatch):
    sha = "5" * 40
    inc = _valid_summary(sha, "INCONCLUSIVE")
    out = _gate_env(
        monkeypatch, tmp_path, sha, inc, "failure", "", "failure", "",
        "success", _valid_summary(sha, "PASS"),
    )
    main()
    assert "verdict=PASS" in out.read_text(encoding="utf-8")


def test_gate_rejects_cloudflare_when_openrouter_was_definitive(tmp_path, monkeypatch):
    sha = "6" * 40
    inc = _valid_summary(sha, "INCONCLUSIVE")
    out = _gate_env(
        monkeypatch, tmp_path, sha, inc, "success", inc,
        "success", _valid_summary(sha, "FAIL"),
        "success", _valid_summary(sha, "PASS"),
    )
    main()
    assert "verdict=INCONCLUSIVE" in out.read_text(encoding="utf-8")


def test_gate_requires_cloudflare_after_openrouter_inconclusive(tmp_path, monkeypatch):
    sha = "7" * 40
    inc = _valid_summary(sha, "INCONCLUSIVE")
    out = _gate_env(monkeypatch, tmp_path, sha, inc, "success", inc, "success", inc)
    main()
    assert "verdict=INCONCLUSIVE" in out.read_text(encoding="utf-8")


def test_gate_cloudflare_disabled_stays_inconclusive_without_routing_error(tmp_path, monkeypatch):
    sha = "a" * 40
    inc = _valid_summary(sha, "INCONCLUSIVE")
    out = _gate_env(
        monkeypatch, tmp_path, sha, inc, "success", inc,
        "success", inc, cf_enabled="false",
    )
    main()
    assert "verdict=INCONCLUSIVE" in out.read_text(encoding="utf-8")
    error_text = (tmp_path / ".gemini-review" / "err.txt").read_text(encoding="utf-8")
    assert "fallback_routing_mismatch" not in error_text


def test_gate_cloudflare_wrong_sha_never_passes(tmp_path, monkeypatch):
    sha = "8" * 40
    inc = _valid_summary(sha, "INCONCLUSIVE")
    out = _gate_env(
        monkeypatch, tmp_path, sha, inc, "success", inc, "success", inc,
        "success", _valid_summary("9" * 40, "PASS"),
    )
    main()
    assert "verdict=INCONCLUSIVE" in out.read_text(encoding="utf-8")


def test_cloudflare_route_helper(tmp_path, monkeypatch):
    sha = "0" * 40
    out = tmp_path / "o.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("EXPECTED_SHA", sha)
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    for outcome, summary, expected in (
        ("failure", "", "true"),
        ("success", _valid_summary(sha, "INCONCLUSIVE"), "true"),
        ("success", _valid_summary(sha, "PASS"), "false"),
    ):
        out.write_text("", encoding="utf-8")
        monkeypatch.setenv("OPENROUTER_OUTCOME", outcome)
        monkeypatch.setenv("OPENROUTER_SUMMARY", summary)
        write_cloudflare_route()
        assert out.read_text(encoding="utf-8").strip() == f"run={expected}"

    monkeypatch.setenv("CF_REVIEW_ENABLED", "false")
    out.write_text("", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_OUTCOME", "failure")
    write_cloudflare_route()
    assert out.read_text(encoding="utf-8").strip() == "run=false"


def test_workflow_runs_cloudflare_after_openrouter_from_trusted_base():
    workflow = (
        Path(__file__).resolve().parents[1] / ".github" / "workflows" / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    or_pos = workflow.index("- name: OpenRouter free kiểm định dự phòng")
    cf_pos = workflow.index("- name: Cloudflare Workers AI kiểm định dự phòng")
    assert or_pos < cf_pos < workflow.index("- name: Rút kết luận")
    assert "python scripts/gemini_review_gate.py --check-cloudflare" in workflow
    assert "if: steps.openrouter_route.outputs.run == 'true' && vars.CF_REVIEW_ENABLED == 'true'" in workflow
    assert "CF_REVIEW_ENABLED: ${{ vars.CF_REVIEW_ENABLED }}" in workflow
    assert "python scripts/cloudflare_review.py" in workflow
    assert "CLOUDFLARE_OUTCOME: ${{ steps.cloudflare.outcome }}" in workflow


def test_gate_names_all_providers_unavailable_instead_of_bare_empty_summary(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPECTED_SHA", "a" * 40)
    monkeypatch.setenv("GEMINI1_OUTCOME", "failure")
    monkeypatch.setenv("GEMINI1_SUMMARY", "")
    monkeypatch.setenv("GEMINI2_OUTCOME", "skipped")
    monkeypatch.setenv("GEMINI2_SUMMARY", "")
    monkeypatch.setenv("GEMINI_QUOTA_EXHAUSTED", "true")
    monkeypatch.setenv("FALLBACK_OUTCOME", "failure")
    monkeypatch.setenv("FALLBACK_SUMMARY", "")
    monkeypatch.setenv("OPENROUTER_OUTCOME", "failure")
    monkeypatch.setenv("OPENROUTER_SUMMARY", "")
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("CLOUDFLARE_OUTCOME", "failure")
    monkeypatch.setenv("CLOUDFLARE_SUMMARY", "")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    main()

    assert "verdict=INCONCLUSIVE" in output_path.read_text(encoding="utf-8")
    result = (tmp_path / ".gemini-review" / "result.md").read_text(encoding="utf-8")
    assert "all_review_providers_unavailable_or_empty" in result
    assert "cloudflare=failure" in result and "openrouter=failure" in result

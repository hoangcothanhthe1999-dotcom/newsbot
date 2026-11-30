# Fail-closed verdict selection for the AI PR review workflow.
import os

VALID_VERDICTS = {
    "KET_LUAN: PASS",
    "KET_LUAN: FAIL",
    "KET_LUAN: INCONCLUSIVE",
}
REQUIRED_SECTIONS = (
    "Kiểm tra logic",
    "Lỗi nghiêm trọng",
    "Lỗi thông thường",
    "Test đối kháng đề xuất",
    "Test hồi quy đủ sức",
    "Phạm vi thay đổi",
)


def review_summary_error(summary: str, expected_sha: str) -> str | None:
    """Require the exact reviewed SHA and the complete, ordered reviewer template."""
    if len(expected_sha) != 40 or any(char not in "0123456789abcdef" for char in expected_sha):
        return "missing_or_invalid_expected_sha"

    lines = [line.strip() for line in summary.splitlines() if line.strip()]
    if not lines:
        return "empty_summary"
    if lines[0] != f"SHA đã soát: {expected_sha}":
        return "missing_or_mismatched_sha"
    if lines[-1] not in VALID_VERDICTS:
        return "missing_exact_final_verdict"

    section_positions = []
    for section in REQUIRED_SECTIONS:
        prefix = section + ":"
        matches = [i for i, line in enumerate(lines) if line.startswith(prefix)]
        if len(matches) != 1:
            return "missing_or_duplicate_required_section"
        position = matches[0]
        if not lines[position][len(prefix):].strip():
            return "empty_required_section"
        section_positions.append(position)

    if section_positions != sorted(section_positions):
        return "required_sections_out_of_order"
    if section_positions[0] != 1:
        return "unexpected_content_before_sections"

    # Match the OpenRouter validator: wrapped section bodies are allowed, but
    # the SHA, six ordered headings, and final verdict remain mandatory.
    for index, position in enumerate(section_positions):
        prefix = REQUIRED_SECTIONS[index] + ":"
        inline_content = lines[position][len(prefix):].strip()
        next_position = (
            section_positions[index + 1]
            if index + 1 < len(section_positions)
            else len(lines) - 1
        )
        continuation = any(line.strip() for line in lines[position + 1:next_position])
        if not inline_content and not continuation:
            return "empty_required_section"
    return None


def select_summary(
    first_outcome: str,
    first_summary: str,
    second_outcome: str,
    second_summary: str,
    third_outcome: str = "",
    third_summary: str = "",
    fourth_outcome: str = "",
    fourth_summary: str = "",
) -> str:
    """Only accept output from a reviewer step that completed successfully."""
    if first_outcome == "success":
        return first_summary
    if second_outcome == "success":
        return second_summary
    if third_outcome == "success":
        return third_summary
    if fourth_outcome == "success":
        return fourth_summary
    return ""


def should_run_openrouter_fallback(
    first_outcome: str, second_outcome: str, quota_exhausted: bool
) -> bool:
    return first_outcome == "failure" and (
        second_outcome == "failure" or quota_exhausted
    )


def openrouter_should_run(
    first_outcome: str,
    second_outcome: str,
    quota_exhausted: bool,
    groq_outcome: str,
) -> bool:
    return should_run_openrouter_fallback(
        first_outcome, second_outcome, quota_exhausted
    ) and groq_outcome == "failure"


def openrouter_routing_is_valid(
    first_outcome: str,
    second_outcome: str,
    quota_exhausted: bool,
    groq_outcome: str,
    openrouter_outcome: str,
) -> bool:
    expected = openrouter_should_run(
        first_outcome, second_outcome, quota_exhausted, groq_outcome
    )
    actual = openrouter_outcome not in {"", "skipped"}
    return expected == actual


def fallback_routing_is_valid(
    first_outcome: str,
    second_outcome: str,
    quota_exhausted: bool,
    fallback_outcome: str,
) -> bool:
    expected = should_run_openrouter_fallback(
        first_outcome, second_outcome, quota_exhausted
    )
    actual = fallback_outcome not in {"", "skipped"}
    return expected == actual


def parse_verdict(summary: str) -> str:
    lines = [line.strip() for line in summary.splitlines() if line.strip()]
    if not lines or lines[-1] not in VALID_VERDICTS:
        return "INCONCLUSIVE"
    return lines[-1].split(": ", 1)[1]


def main() -> None:
    first_outcome = os.environ.get("GEMINI1_OUTCOME", "")
    second_outcome = os.environ.get("GEMINI2_OUTCOME", "")
    third_outcome = os.environ.get("FALLBACK_OUTCOME", "")
    fourth_outcome = os.environ.get("OPENROUTER_OUTCOME", "")
    quota_exhausted = (
        os.environ.get("GEMINI_QUOTA_EXHAUSTED", "").lower() == "true"
    )
    expected_sha = os.environ.get("EXPECTED_SHA", "").strip().lower()
    groq_routing_valid = fallback_routing_is_valid(
        first_outcome, second_outcome, quota_exhausted, third_outcome
    )
    openrouter_routing_valid = openrouter_routing_is_valid(
        first_outcome, second_outcome, quota_exhausted, third_outcome, fourth_outcome
    )
    routing_valid = groq_routing_valid and openrouter_routing_valid
    summary = (
        select_summary(
            first_outcome,
            os.environ.get("GEMINI1_SUMMARY", ""),
            second_outcome,
            os.environ.get("GEMINI2_SUMMARY", ""),
            third_outcome,
            os.environ.get("FALLBACK_SUMMARY", ""),
            fourth_outcome,
            os.environ.get("OPENROUTER_SUMMARY", ""),
        )
        if routing_valid
        else ""
    )

    validation_error = (
        review_summary_error(summary, expected_sha)
        if routing_valid
        else "fallback_routing_mismatch"
    )
    verdict = (
        parse_verdict(summary)
        if validation_error is None
        else "INCONCLUSIVE"
    )

    result_dir = ".gemini-review"
    os.makedirs(result_dir, exist_ok=True)
    result_path = os.path.join(result_dir, "result.md")
    if validation_error:
        result_content = (
            "Kết quả review không hợp lệ: "
            f"{validation_error}. Coi là INCONCLUSIVE: không merge.\n"
        )
    else:
        result_content = summary
    with open(result_path, "w", encoding="utf-8") as result_file:
        result_file.write(result_content)

    errors = os.environ.get("GEMINI_ERRORS", "")
    groq_errors = os.environ.get("FALLBACK_ERRORS", "")
    openrouter_errors = os.environ.get("OPENROUTER_ERRORS", "")
    with open(os.path.join(result_dir, "err.txt"), "w", encoding="utf-8") as error_file:
        error_file.write(
            f"bước Gemini: {first_outcome}/{second_outcome}; Groq: {third_outcome}; OpenRouter: {fourth_outcome}\n"
            f"Groq routing valid={groq_routing_valid}; OpenRouter routing valid={openrouter_routing_valid}; quota_exhausted={quota_exhausted}\n"
            f"summary validation={validation_error or 'valid'}; expected_sha={expected_sha or 'missing'}\n"
            f"Gemini errors: {errors[:1200]}\nGroq errors: {groq_errors[:800]}\nOpenRouter errors: {openrouter_errors[:800]}"
        )

    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        raise RuntimeError("GITHUB_OUTPUT is not set")
    with open(output_path, "a", encoding="utf-8") as output:
        output.write(f"verdict={verdict}\n")
    print(f"Kết luận: {verdict}")


if __name__ == "__main__":
    main()

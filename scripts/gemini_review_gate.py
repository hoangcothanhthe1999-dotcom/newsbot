"""Fail-closed verdict selection for the AI PR review workflow."""
import os


def select_summary(
    first_outcome: str,
    first_summary: str,
    second_outcome: str,
    second_summary: str,
    third_outcome: str = "",
    third_summary: str = "",
) -> str:
    """Only accept output from a reviewer step that completed successfully."""
    if first_outcome == "success":
        return first_summary
    if second_outcome == "success":
        return second_summary
    if third_outcome == "success":
        return third_summary
    return ""


def should_run_openrouter_fallback(
    first_outcome: str, second_outcome: str, quota_exhausted: bool
) -> bool:
    return first_outcome == "failure" and (
        second_outcome == "failure" or quota_exhausted
    )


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
    if not lines or lines[-1] not in {
        "KET_LUAN: PASS",
        "KET_LUAN: FAIL",
        "KET_LUAN: INCONCLUSIVE",
    }:
        return "INCONCLUSIVE"
    return lines[-1].split(": ", 1)[1]


def main() -> None:
    first_outcome = os.environ.get("GEMINI1_OUTCOME", "")
    second_outcome = os.environ.get("GEMINI2_OUTCOME", "")
    third_outcome = os.environ.get("FALLBACK_OUTCOME", "")
    quota_exhausted = (
        os.environ.get("GEMINI_QUOTA_EXHAUSTED", "").lower() == "true"
    )
    routing_valid = fallback_routing_is_valid(
        first_outcome, second_outcome, quota_exhausted, third_outcome
    )
    summary = (
        select_summary(
            first_outcome,
            os.environ.get("GEMINI1_SUMMARY", ""),
            second_outcome,
            os.environ.get("GEMINI2_SUMMARY", ""),
            third_outcome,
            os.environ.get("FALLBACK_SUMMARY", ""),
        )
        if routing_valid
        else ""
    )
    verdict = parse_verdict(summary)

    result_dir = ".gemini-review"
    os.makedirs(result_dir, exist_ok=True)
    result_path = os.path.join(result_dir, "result.md")
    if not routing_valid:
        result_content = (
            "Điều kiện chạy OpenRouter fallback không khớp trạng thái Gemini. "
            "Coi là INCONCLUSIVE: không merge.\n"
        )
    elif summary.strip():
        result_content = summary
    else:
        result_content = (
            "Gemini/OpenRouter free không trả kết quả hợp lệ từ bước review nào. "
            "Coi là INCONCLUSIVE: không merge.\n"
        )
    with open(result_path, "w", encoding="utf-8") as result_file:
        result_file.write(result_content)

    errors = os.environ.get("GEMINI_ERRORS", "")
    fallback_errors = os.environ.get("FALLBACK_ERRORS", "")
    with open(os.path.join(result_dir, "err.txt"), "w", encoding="utf-8") as error_file:
        error_file.write(
            f"bước Gemini: {first_outcome}/{second_outcome}; OpenRouter free: {third_outcome}\n"
            f"fallback routing valid={routing_valid}; quota_exhausted={quota_exhausted}\n"
            f"Gemini errors: {errors[:1200]}\nOpenRouter errors: {fallback_errors[:800]}"
        )

    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        raise RuntimeError("GITHUB_OUTPUT is not set")
    with open(output_path, "a", encoding="utf-8") as output:
        output.write(f"verdict={verdict}\n")
    print(f"Kết luận: {verdict}")


if __name__ == "__main__":
    main()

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
    summary = select_summary(
        first_outcome,
        os.environ.get("GEMINI1_SUMMARY", ""),
        second_outcome,
        os.environ.get("GEMINI2_SUMMARY", ""),
        third_outcome,
        os.environ.get("FALLBACK_SUMMARY", ""),
    )
    verdict = parse_verdict(summary)

    result_dir = ".gemini-review"
    os.makedirs(result_dir, exist_ok=True)
    result_path = os.path.join(result_dir, "result.md")
    if summary.strip():
        with open(result_path, "w", encoding="utf-8") as result_file:
            result_file.write(summary)
    else:
        with open(result_path, "w", encoding="utf-8") as result_file:
            result_file.write(
                "Gemini/OpenRouter free không trả kết quả hợp lệ từ bước review nào. "
                "Coi là INCONCLUSIVE: không merge.\n"
            )

    errors = os.environ.get("GEMINI_ERRORS", "")
    fallback_errors = os.environ.get("FALLBACK_ERRORS", "")
    with open(os.path.join(result_dir, "err.txt"), "w", encoding="utf-8") as error_file:
        error_file.write(
            f"bước Gemini: {first_outcome}/{second_outcome}; OpenRouter free: {third_outcome}\n"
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

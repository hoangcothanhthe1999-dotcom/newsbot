# Fail-closed verdict selection for the AI PR review workflow.
import os
import re
import sys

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
        continuation = any(
            line.strip() and not line.strip().endswith(":")
            for line in lines[position + 1:next_position]
        )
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
    expected_sha: str = "",
    fifth_outcome: str = "",
    fifth_summary: str = "",
) -> str:
    """Select only a successful reviewer summary bound to the exact PR SHA."""
    candidates = (
        (first_outcome, first_summary),
        (second_outcome, second_summary),
        (third_outcome, third_summary),
        (fourth_outcome, fourth_summary),
        (fifth_outcome, fifth_summary),
    )
    if not expected_sha:
        for outcome, summary in candidates:
            if outcome == "success":
                return summary
        return ""

    gemini_valid = [
        summary
        for outcome, summary in candidates[:2]
        if outcome == "success" and review_summary_error(summary, expected_sha) is None
    ]
    for summary in gemini_valid:
        if parse_verdict(summary) != "INCONCLUSIVE":
            return summary

    groq_outcome, groq_summary = candidates[2]
    groq_valid = (
        groq_outcome == "success"
        and review_summary_error(groq_summary, expected_sha) is None
    )
    if groq_valid and parse_verdict(groq_summary) != "INCONCLUSIVE":
        return groq_summary

    openrouter_outcome, openrouter_summary = candidates[3]
    openrouter_valid = (
        openrouter_outcome == "success"
        and review_summary_error(openrouter_summary, expected_sha) is None
    )
    if openrouter_valid and parse_verdict(openrouter_summary) != "INCONCLUSIVE":
        return openrouter_summary

    cloudflare_outcome, cloudflare_summary = candidates[4]
    if (
        cloudflare_outcome == "success"
        and review_summary_error(cloudflare_summary, expected_sha) is None
    ):
        return cloudflare_summary

    if openrouter_valid:
        return openrouter_summary
    if groq_valid:
        return groq_summary
    if gemini_valid:
        return gemini_valid[0]

    # Preserve a successful but malformed summary for a precise validation error;
    # failed/skipped steps are never allowed to contribute stale output.
    for outcome, summary in candidates:
        if outcome == "success":
            return summary
    return ""


def gemini_is_definitive(summary: str | None, expected_sha: str) -> bool:
    """A Gemini summary ends the chain only when it is valid and PASS/FAIL."""
    if summary is None:
        # Legacy callers without summaries: a successful step counts as definitive.
        return True
    return (
        review_summary_error(summary, expected_sha) is None
        and parse_verdict(summary) != "INCONCLUSIVE"
    )


def should_run_openrouter_fallback(
    first_outcome: str,
    second_outcome: str,
    quota_exhausted: bool,
    first_summary: str | None = None,
    second_summary: str | None = None,
    expected_sha: str = "",
    prefer_free: bool = False,
) -> bool:
    """Groq runs when Gemini has no definitive verdict (or when CI_REVIEW_PREFER_FREE skips Gemini)."""
    if prefer_free and first_outcome == "skipped" and second_outcome == "skipped":
        return True
    if first_outcome == "success":
        return not gemini_is_definitive(first_summary, expected_sha)
    if first_outcome != "failure":
        return False
    if second_outcome == "failure" or quota_exhausted:
        return True
    if second_outcome == "success":
        return not gemini_is_definitive(second_summary, expected_sha)
    return False


def openrouter_should_run(
    first_outcome: str,
    second_outcome: str,
    quota_exhausted: bool,
    groq_outcome: str,
    groq_summary: str = "",
    expected_sha: str = "",
    first_summary: str | None = None,
    second_summary: str | None = None,
    prefer_free: bool = False,
) -> bool:
    if not should_run_openrouter_fallback(
        first_outcome, second_outcome, quota_exhausted,
        first_summary, second_summary, expected_sha,
        prefer_free=prefer_free,
    ):
        return False
    if groq_outcome == "failure":
        return True
    if groq_outcome != "success":
        return False
    return (
        review_summary_error(groq_summary, expected_sha) is not None
        or parse_verdict(groq_summary) == "INCONCLUSIVE"
    )


def openrouter_routing_is_valid(
    first_outcome: str,
    second_outcome: str,
    quota_exhausted: bool,
    groq_outcome: str,
    openrouter_outcome: str,
    groq_summary: str = "",
    expected_sha: str = "",
    first_summary: str | None = None,
    second_summary: str | None = None,
    prefer_free: bool = False,
) -> bool:
    expected = openrouter_should_run(
        first_outcome,
        second_outcome,
        quota_exhausted,
        groq_outcome,
        groq_summary,
        expected_sha,
        first_summary,
        second_summary,
        prefer_free=prefer_free,
    )
    actual = openrouter_outcome not in {"", "skipped"}
    return expected == actual


def cloudflare_should_run(
    enabled: bool,
    openrouter_expected: bool,
    openrouter_outcome: str,
    openrouter_summary: str = "",
    expected_sha: str = "",
) -> bool:
    """Run the fourth reviewer only after explicit opt-in and an inconclusive OpenRouter result."""
    if not enabled or not openrouter_expected:
        return False
    if openrouter_outcome == "failure":
        return True
    if openrouter_outcome != "success":
        return False
    return (
        review_summary_error(openrouter_summary, expected_sha) is not None
        or parse_verdict(openrouter_summary) == "INCONCLUSIVE"
    )



def fallback_routing_is_valid(
    first_outcome: str,
    second_outcome: str,
    quota_exhausted: bool,
    fallback_outcome: str,
    first_summary: str | None = None,
    second_summary: str | None = None,
    expected_sha: str = "",
    prefer_free: bool = False,
) -> bool:
    expected = should_run_openrouter_fallback(
        first_outcome, second_outcome, quota_exhausted,
        first_summary, second_summary, expected_sha,
        prefer_free=prefer_free,
    )
    actual = fallback_outcome not in {"", "skipped"}
    return expected == actual


def parse_verdict(summary: str) -> str:
    lines = [line.strip() for line in summary.splitlines() if line.strip()]
    if not lines or lines[-1] not in VALID_VERDICTS:
        return "INCONCLUSIVE"
    return lines[-1].split(": ", 1)[1]


def gemini_error_code(raw: str) -> str:
    """Rút lỗi thô của Gemini CLI về mã ngắn cố định (không chép nguyên văn vào artifact).

    Lỗi thô có thể lẫn đoạn prompt, đường dẫn hoặc khóa; err.txt được tải lên làm artifact và
    dán vào bình luận PR, nên chỉ ghi mã phân loại + mã HTTP như các provider khác.
    """
    text = (raw or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    status = re.search(r"(?<!\d)(4\d\d|5\d\d)(?!\d)", text)
    if "terminalquotaerror" in lowered or "quota" in lowered or "429" in text:
        kind = "QUOTA_OR_RATE_LIMIT"
    elif any(term in lowered for term in ("api key", "api_key", "unauthenticated", "permission", "401", "403")):
        kind = "AUTH"
    elif any(term in lowered for term in ("overloaded", "unavailable", "503")):
        kind = "UNAVAILABLE"
    elif any(term in lowered for term in ("timeout", "timed out", "deadline")):
        kind = "TIMEOUT"
    else:
        kind = "ERROR"
    return f"GEMINI_{kind}" + (f"_HTTP_{status.group(1)}" if status else "")


def safe_error_code(raw: str, limit: int) -> str:
    """Mã lỗi của Groq/OpenRouter/Cloudflare vốn đã là mã ngắn; vẫn lọc ký tự và cắt độ dài."""
    return re.sub(r"[^A-Za-z0-9_:;,. -]", "_", raw or "")[:limit]


def main() -> None:
    first_outcome = os.environ.get("GEMINI1_OUTCOME", "")
    second_outcome = os.environ.get("GEMINI2_OUTCOME", "")
    third_outcome = os.environ.get("FALLBACK_OUTCOME", "")
    fourth_outcome = os.environ.get("OPENROUTER_OUTCOME", "")
    fifth_outcome = os.environ.get("CLOUDFLARE_OUTCOME", "")
    openrouter_summary = os.environ.get("OPENROUTER_SUMMARY", "")
    quota_exhausted = (
        os.environ.get("GEMINI_QUOTA_EXHAUSTED", "").lower() == "true"
    )
    prefer_free = (
        os.environ.get("CI_REVIEW_PREFER_FREE", "").strip().lower() == "true"
    )
    expected_sha = os.environ.get("EXPECTED_SHA", "").strip().lower()
    first_summary = os.environ.get("GEMINI1_SUMMARY", "")
    second_summary = os.environ.get("GEMINI2_SUMMARY", "")
    groq_routing_valid = fallback_routing_is_valid(
        first_outcome, second_outcome, quota_exhausted, third_outcome,
        first_summary, second_summary, expected_sha,
        prefer_free=prefer_free,
    )
    groq_summary = os.environ.get("FALLBACK_SUMMARY", "")
    openrouter_routing_valid = openrouter_routing_is_valid(
        first_outcome,
        second_outcome,
        quota_exhausted,
        third_outcome,
        fourth_outcome,
        groq_summary,
        expected_sha,
        first_summary,
        second_summary,
        prefer_free=prefer_free,
    )
    openrouter_expected = openrouter_should_run(
        first_outcome,
        second_outcome,
        quota_exhausted,
        third_outcome,
        groq_summary,
        expected_sha,
        first_summary,
        second_summary,
        prefer_free=prefer_free,
    )
    cloudflare_expected = cloudflare_should_run(
        os.environ.get("CF_REVIEW_ENABLED", "").strip().lower() == "true",
        openrouter_expected, fourth_outcome, openrouter_summary, expected_sha,
    )
    cloudflare_routing_valid = cloudflare_expected == (
        fifth_outcome not in {"", "skipped"}
    )
    routing_valid = (
        groq_routing_valid and openrouter_routing_valid and cloudflare_routing_valid
    )
    summary = (
        select_summary(
            first_outcome,
            os.environ.get("GEMINI1_SUMMARY", ""),
            second_outcome,
            os.environ.get("GEMINI2_SUMMARY", ""),
            third_outcome,
            os.environ.get("FALLBACK_SUMMARY", ""),
            fourth_outcome,
            openrouter_summary,
            expected_sha,
            fifth_outcome,
            os.environ.get("CLOUDFLARE_SUMMARY", ""),
        )
        if routing_valid
        else ""
    )

    validation_error = (
        review_summary_error(summary, expected_sha)
        if routing_valid
        else "fallback_routing_mismatch"
    )
    if validation_error is None:
        # Bản soát được đăng công khai trên PR: chặn nếu chứa chuỗi giống bí mật (như Groq/OpenRouter/Cloudflare).
        try:
            from openrouter_review import contains_secret
            if contains_secret(summary):
                validation_error = "summary_contains_secret"
        except ImportError:
            validation_error = "secret_scan_unavailable"
    if validation_error == "empty_summary":
        # Không tầng nào trả được bản soát: nói rõ để không nhầm với "AI trả về rỗng".
        validation_error = (
            "all_review_providers_unavailable_or_empty "
            f"(gemini1={first_outcome}, gemini2={second_outcome}, groq={third_outcome}, "
            f"openrouter={fourth_outcome}, cloudflare={fifth_outcome})"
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

    errors = gemini_error_code(os.environ.get("GEMINI_ERRORS", ""))
    groq_errors = safe_error_code(os.environ.get("FALLBACK_ERRORS", ""), 800)
    openrouter_errors = safe_error_code(os.environ.get("OPENROUTER_ERRORS", ""), 800)
    cloudflare_errors = safe_error_code(os.environ.get("CLOUDFLARE_ERRORS", ""), 800)
    with open(os.path.join(result_dir, "err.txt"), "w", encoding="utf-8") as error_file:
        error_file.write(
            f"bước Gemini: {first_outcome}/{second_outcome}; Groq: {third_outcome}; OpenRouter: {fourth_outcome}; Cloudflare: {fifth_outcome}\n"
            f"Groq routing valid={groq_routing_valid}; OpenRouter routing valid={openrouter_routing_valid}; Cloudflare routing valid={cloudflare_routing_valid}; quota_exhausted={quota_exhausted}\n"
            f"summary validation={validation_error or 'valid'}; expected_sha={expected_sha or 'missing'}\n"
            f"Gemini errors: {errors}\nGroq errors: {groq_errors}\nOpenRouter errors: {openrouter_errors}\nCloudflare errors: {cloudflare_errors}"
        )

    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        raise RuntimeError("GITHUB_OUTPUT is not set")
    with open(output_path, "a", encoding="utf-8") as output:
        output.write(f"verdict={verdict}\n")
    print(f"Kết luận: {verdict}")


def write_openrouter_route() -> None:
    """Expose a fail-closed routing decision for the workflow before OpenRouter."""
    summary = os.environ.get("GROQ_SUMMARY", "")
    expected_sha = os.environ.get("EXPECTED_SHA", "").strip().lower()
    run_fallback = (
        review_summary_error(summary, expected_sha) is not None
        or parse_verdict(summary) == "INCONCLUSIVE"
    )
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        raise RuntimeError("GITHUB_OUTPUT is not set")
    with open(output_path, "a", encoding="utf-8") as output:
        output.write(f"run={'true' if run_fallback else 'false'}\n")


def write_groq_route() -> None:
    """Expose whether Groq must run: Gemini gave no valid PASS/FAIL on the exact SHA."""
    run_fallback = should_run_openrouter_fallback(
        os.environ.get("GEMINI1_OUTCOME", ""),
        os.environ.get("GEMINI2_OUTCOME", ""),
        os.environ.get("GEMINI_QUOTA_EXHAUSTED", "").lower() == "true",
        os.environ.get("GEMINI1_SUMMARY", ""),
        os.environ.get("GEMINI2_SUMMARY", ""),
        os.environ.get("EXPECTED_SHA", "").strip().lower(),
        prefer_free=os.environ.get("CI_REVIEW_PREFER_FREE", "").strip().lower() == "true",
    )
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        raise RuntimeError("GITHUB_OUTPUT is not set")
    with open(output_path, "a", encoding="utf-8") as output:
        output.write(f"run={'true' if run_fallback else 'false'}\n")


def write_cloudflare_route() -> None:
    """Workflow: chạy Cloudflare khi OpenRouter không ra PASS/FAIL hợp lệ đúng SHA."""
    run_fallback = cloudflare_should_run(
        os.environ.get("CF_REVIEW_ENABLED", "").strip().lower() == "true",
        True,
        os.environ.get("OPENROUTER_OUTCOME", ""),
        os.environ.get("OPENROUTER_SUMMARY", ""),
        os.environ.get("EXPECTED_SHA", "").strip().lower(),
    )
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        raise RuntimeError("GITHUB_OUTPUT is not set")
    with open(output_path, "a", encoding="utf-8") as output:
        output.write(f"run={'true' if run_fallback else 'false'}\n")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--check-openrouter":
        write_openrouter_route()
    elif len(sys.argv) == 2 and sys.argv[1] == "--check-groq":
        write_groq_route()
    elif len(sys.argv) == 2 and sys.argv[1] == "--check-cloudflare":
        write_cloudflare_route()
    else:
        main()

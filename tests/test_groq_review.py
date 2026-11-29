"""Fail-closed and secret-safety tests for the Groq reviewer fallback."""
from pathlib import Path

from scripts.groq_review import (
    changed_paths,
    contains_secret,
    has_forbidden_paths,
    valid_review_summary,
)


def test_changed_paths_excludes_golden_and_runtime_state():
    diff = "+++ b/bot.py\n+++ b/golden/golden_set.jsonl\n+++ b/runtime-state/state.json\n+++ b/tests/test_groq_review.py"
    assert changed_paths(diff) == ["bot.py", "tests/test_groq_review.py"]


def test_reviewer_refuses_prs_that_modify_golden_or_state_files():
    assert has_forbidden_paths("+++ b/golden/golden_holdout.jsonl") is True
    assert has_forbidden_paths("+++ b/runtime-state/state.json") is True
    assert has_forbidden_paths("+++ b/sources.py") is False


def test_secret_scanner_detects_telegram_token_and_private_key_marker():
    telegram_token = "123456:" + ("A" * 25)
    private_key_marker = "-----BEGIN " + "PRIVATE KEY-----"
    assert contains_secret(telegram_token) is True
    assert contains_secret(private_key_marker) is True
    assert contains_secret("ordinary source text without credentials") is False


def test_workflow_uses_base_policy_and_only_runs_groq_after_gemini_failures():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "gemini-review.yml"
    ).read_text(encoding="utf-8")
    assert "ref: ${{ github.event.pull_request.base.sha }}" in workflow
    assert "path: .review-tools" in workflow
    assert "GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}" in workflow
    assert "steps.gemini.outcome == 'failure' && steps.gemini2.outcome == 'failure'" in workflow
    assert "openai/gpt-oss-120b" in workflow



def test_groq_review_requires_sha_sections_and_final_verdict():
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



def _prepare_groq_context(tmp_path, monkeypatch):
    import json

    sha = "a" * 40
    (tmp_path / ".review-tools").mkdir()
    (tmp_path / ".review-tools" / "GEMINI.md").write_text("Review policy", encoding="utf-8")
    review_dir = tmp_path / ".gemini-review"
    review_dir.mkdir()
    (review_dir / "pr_info.txt").write_text(f"PR: #1\nSHA: {sha}\n", encoding="utf-8")
    (review_dir / "pr.diff").write_text(
        "diff --git a/reviewed.py b/reviewed.py\n--- a/reviewed.py\n+++ b/reviewed.py\n@@ -1 +1 @@\n-print('old')\n+print('safe')\n",
        encoding="utf-8",
    )
    (tmp_path / "reviewed.py").write_text("print('safe')\n", encoding="utf-8")
    output_path = tmp_path / "github-output.txt"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GROQ_API_KEY", "test-only-dummy-key")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))
    return sha, output_path, json


def test_groq_main_sends_sanitized_context_and_writes_valid_summary(tmp_path, monkeypatch):
    import json

    from scripts import groq_review

    sha, output_path, _ = _prepare_groq_context(tmp_path, monkeypatch)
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
            return json.dumps({"choices": [{"message": {"content": summary}}]}).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode())
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(groq_review.urllib.request, "urlopen", fake_urlopen)
    assert groq_review.main() == 0
    output = output_path.read_text(encoding="utf-8")
    assert "KET_LUAN: PASS" in output
    assert "test-only-dummy-key" not in output
    assert captured["url"] == groq_review.API_URL
    assert captured["payload"]["model"] == groq_review.DEFAULT_MODEL
    assert captured["payload"]["reasoning_effort"] == "low"
    assert captured["payload"]["max_completion_tokens"] == 700
    assert captured["payload"]["messages"][0]["role"] == "system"
    assert captured["timeout"] == 120


def test_groq_main_fails_closed_on_http_429_without_leaking_key(tmp_path, monkeypatch):
    import urllib.error
    from email.message import Message

    from scripts import groq_review

    _, output_path, _ = _prepare_groq_context(tmp_path, monkeypatch)

    def rate_limited(request, timeout):
        raise urllib.error.HTTPError(groq_review.API_URL, 429, "Too Many Requests", Message(), None)

    monkeypatch.setattr(groq_review.urllib.request, "urlopen", rate_limited)
    assert groq_review.main() == 1
    output = output_path.read_text(encoding="utf-8")
    assert "HTTP_429" in output
    assert "test-only-dummy-key" not in output



def test_context_collector_includes_only_local_hunk_excerpt(tmp_path):
    from scripts.groq_review import collect_changed_context

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "reviewed.py").write_text("line one\nline two changed\nline three\n", encoding="utf-8")
    diff = (
        "diff --git a/reviewed.py b/reviewed.py\n"
        "--- a/reviewed.py\n+++ b/reviewed.py\n@@ -1,2 +1,2 @@\n"
        " line one\n-line two\n+line two changed\n"
    )
    context = collect_changed_context(repo, diff)
    assert context is not None
    assert "CONTEXT: reviewed.py" in context
    assert "line two changed" in context
    assert len(context.encode("utf-8")) < 1500

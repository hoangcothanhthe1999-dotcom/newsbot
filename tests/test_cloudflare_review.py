"""Tests for the fail-closed Cloudflare Workers AI reviewer."""
from pathlib import Path

from scripts import cloudflare_review as cf


def test_missing_credentials_fail_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.delenv("CF_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CF_API_TOKEN", raising=False)
    out = tmp_path / "o.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert cf.main() == 1
    assert "MISSING_CLOUDFLARE_CREDENTIALS" in out.read_text(encoding="utf-8")


def test_non_workers_ai_model_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("CF_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("CF_API_TOKEN", "x")
    monkeypatch.setenv("CF_REVIEW_MODEL", "openai/gpt-5")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "o.txt"))
    assert cf.main() == 1


def test_cloudflare_review_is_disabled_without_explicit_opt_in(monkeypatch, tmp_path):
    monkeypatch.delenv("CF_REVIEW_ENABLED", raising=False)
    monkeypatch.setenv("CF_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("CF_API_TOKEN", "x")
    out = tmp_path / "o.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert cf.main() == 1
    assert "CLOUDFLARE_REVIEW_DISABLED" in out.read_text(encoding="utf-8")


def test_unapproved_workers_model_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("CF_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("CF_API_TOKEN", "x")
    monkeypatch.setenv("CF_REVIEW_MODEL", "@cf/zai-org/glm-5.2")
    out = tmp_path / "o.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert cf.main() == 1
    assert "UNAPPROVED_MODEL" in out.read_text(encoding="utf-8")


def test_extract_summary_shapes():
    ok = {"choices": [{"message": {"content": "abc"}, "finish_reason": "stop"}]}
    assert cf.extract_summary(ok) == ("abc", "stop")
    assert cf.extract_summary({"result": {}}) == ("", "missing")
    assert cf.extract_summary(None) == ("", "invalid")



def test_cloudflare_error_code_detects_daily_free_quota():
    body = b'{"success":false,"errors":[{"code":3036,"message":"daily free allocation used"}]}'
    assert cf.cloudflare_error_code(body) == "3036"


def test_cloudflare_error_code_detects_paid_model_requirement():
    body = b'{"success":false,"errors":[{"code":5035,"message":"Workers Paid required"}]}'
    assert cf.cloudflare_error_code(body) == "5035"


def test_cloudflare_error_code_handles_invalid_body():
    assert cf.cloudflare_error_code(b"not-json") == ""


def test_extract_summary_null_content_reports_finish_reason():
    null_content = {"choices": [{"message": {"content": None, "reasoning_content": "..."}, "finish_reason": "length"}]}
    assert cf.extract_summary(null_content) == ("", "null_content_length")


def test_workflow_khong_lay_model_tu_bien_repo():
    """24/12: biến repo CF_REVIEW_MODEL trỏ tới model ngoài danh sách cho phép làm tầng Cloudflare luôn UNAPPROVED_MODEL."""
    workflow = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "gemini-review.yml"
    assert "CF_REVIEW_MODEL" not in workflow.read_text(encoding="utf-8")
    assert cf.DEFAULT_MODEL in cf.ALLOWED_MODELS

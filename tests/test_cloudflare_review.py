"""Tests for the fail-closed Cloudflare Workers AI reviewer."""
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


import io
import urllib.error

import pytest


@pytest.mark.parametrize("value", [None, True, False, 3036.0, "3036", {"x": 1}, [3036]])
def test_cloudflare_error_code_fails_closed_for_non_integer(value):
    body = f'{{"errors":[{{"code":{_json_lit(value)}}}]}}'.encode()
    assert cf.cloudflare_error_code(body) == ""


def _json_lit(value):
    import json
    return json.dumps(value)


def test_cloudflare_error_code_missing_field_and_bad_shapes():
    assert cf.cloudflare_error_code(b'{"errors":[{"message":"x"}]}') == ""
    assert cf.cloudflare_error_code(b'{"errors":[]}') == ""
    assert cf.cloudflare_error_code(b'["errors"]') == ""
    assert cf.cloudflare_error_code(b"\xff\xfe") == ""
    assert cf.cloudflare_error_code(None) == ""


def test_read_bounded_boundaries():
    assert cf.read_bounded(io.BytesIO(b"a" * 8), 8) == b"a" * 8
    assert cf.read_bounded(io.BytesIO(b"a" * 9), 8) is None


def _write_review_context(root):
    (root / ".gemini-review").mkdir()
    (root / "GEMINI.md").write_text("policy", encoding="utf-8")
    sha = "a" * 40
    (root / ".gemini-review" / "pr_info.txt").write_text(f"SHA: {sha}\n", encoding="utf-8")
    (root / ".gemini-review" / "pr.diff").write_text("", encoding="utf-8")


def _run_with_http_error(monkeypatch, tmp_path, body, code=429):
    _write_review_context(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("CF_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("CF_API_TOKEN", "tok-secret-value")
    out = tmp_path / "o.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError(
            "https://example", code, "err", {}, io.BytesIO(body)
        )

    monkeypatch.setattr(cf.urllib.request, "urlopen", fake_urlopen)
    rc = cf.main()
    return rc, len(calls), out.read_text(encoding="utf-8")


def _body_with_code(code=3036, pad=0):
    base = b'{"errors":[{"code":%d,"message":"' % code
    tail = b'"}]}'
    return base + b"x" * pad + tail


def test_error_body_exactly_at_limit_is_parsed(monkeypatch, tmp_path):
    body = _body_with_code(3036, pad=cf.MAX_ERROR_BODY_BYTES - len(_body_with_code(3036)))
    assert len(body) == cf.MAX_ERROR_BODY_BYTES
    rc, n, out = _run_with_http_error(monkeypatch, tmp_path, body)
    assert rc == 1 and n == 1
    assert "DAILY_FREE_NEURONS_QUOTA_EXHAUSTED" in out


def test_error_body_over_limit_is_not_parsed_and_no_retry(monkeypatch, tmp_path):
    body = _body_with_code(3036, pad=cf.MAX_ERROR_BODY_BYTES + 1 - len(_body_with_code(3036)))
    assert len(body) == cf.MAX_ERROR_BODY_BYTES + 1
    _rc, _n, out = _run_with_http_error(monkeypatch, tmp_path, body, code=429)
    assert _rc == 1 and _n == 1
    assert "WORKERS_AI_RATE_LIMITED" in out
    assert "DAILY_FREE" not in out
    assert "summary<<" not in out


def test_error_output_does_not_leak_body_or_token(monkeypatch, tmp_path, capsys):
    body = b'{"errors":[{"code":3040,"message":"SECRET-BODY-TEXT"}]}'
    _, _, out = _run_with_http_error(monkeypatch, tmp_path, body, code=503)
    captured = capsys.readouterr().out
    assert "SECRET-BODY-TEXT" not in captured and "SECRET-BODY-TEXT" not in out
    assert "tok-secret-value" not in captured and "tok-secret-value" not in out
    assert "WORKERS_AI_CAPACITY_UNAVAILABLE" in out


def test_success_response_over_limit_fails_closed(monkeypatch, tmp_path):
    _write_review_context(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("CF_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("CF_API_TOKEN", "x")
    out = tmp_path / "o.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))

    class Big(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cf.urllib.request, "urlopen", lambda *a, **k: Big(b"x" * (cf.MAX_RESPONSE_BYTES + 1)))
    assert cf.main() == 1
    text = out.read_text(encoding="utf-8")
    assert "RESPONSE_TOO_LARGE" in text and "summary<<" not in text

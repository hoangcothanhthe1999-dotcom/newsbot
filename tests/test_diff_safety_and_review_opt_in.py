"""Tests for zero-token PR diff safety gate and opt-in AI review policy."""
from __future__ import annotations

from pathlib import Path

from scripts import diff_safety_check

ROOT = Path(__file__).resolve().parents[1]


def test_ai_review_workflow_is_opt_in_to_preserve_runtime_quota():
    wf = (ROOT / ".github" / "workflows" / "gemini-review.yml").read_text(encoding="utf-8")
    assert "vars.AI_REVIEW_AUTO == 'true'" in wf
    assert "can-soat" in wf


def test_ci_workflow_runs_zero_token_diff_safety_on_pull_requests():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/diff_safety_check.py" in ci
    assert "github.event_name == 'pull_request'" in ci


def test_diff_safety_check_catches_holdout_env_and_secrets_and_allows_normal_diff():
    clean_diff = (
        "diff --git a/bot.py b/bot.py\n"
        "--- a/bot.py\n"
        "+++ b/bot.py\n"
        "@@ -1 +1 @@\n"
        "-x = 1\n"
        "+x = 2\n"
    )
    assert diff_safety_check.find_diff_safety_violations(clean_diff) == []

    holdout_diff = "+++ b/golden/golden_holdout.jsonl\n+{\"id\": \"x\"}\n"
    assert any("protected_path" in v for v in diff_safety_check.find_diff_safety_violations(holdout_diff))

    env_diff = "+++ b/.env.local\n+FOO=bar\n"
    assert any("secret_file" in v for v in diff_safety_check.find_diff_safety_violations(env_diff))

    fake_key = "AIza" + ("0" * 35)
    token_diff = f"+++ b/bot.py\n+TOKEN = '{fake_key}'\n"
    assert "secret_pattern_detected" in diff_safety_check.find_diff_safety_violations(token_diff)

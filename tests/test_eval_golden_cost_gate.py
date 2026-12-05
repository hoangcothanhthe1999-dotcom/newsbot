"""EvalGolden must not silently spend Cloudflare Workers AI Neurons."""
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "eval-golden.yml"


def test_cloudflare_credentials_are_opt_in_for_eval_golden():
    content = WORKFLOW.read_text(encoding="utf-8")
    assert "vars.CF_EVAL_ENABLED == 'true' && secrets.CF_ACCOUNT_ID || ''" in content
    assert "vars.CF_EVAL_ENABLED == 'true' && secrets.CF_API_TOKEN || ''" in content


def test_eval_golden_does_not_receive_cloudflare_credentials_unconditionally():
    content = WORKFLOW.read_text(encoding="utf-8")
    assert "CF_ACCOUNT_ID: ${{ secrets.CF_ACCOUNT_ID }}" not in content
    assert "CF_API_TOKEN: ${{ secrets.CF_API_TOKEN }}" not in content

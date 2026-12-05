"""B2: avoid unnecessary AI review runs for draft pull requests."""
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "gemini-review.yml"


def _content() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _review_if(content: str) -> str:
    job = content.split("\n  review:\n", 1)[1].split("\n    concurrency:", 1)[0]
    return " ".join(job.split())


def test_draft_commits_are_not_reviewed_without_can_soat_label():
    cond = _review_if(_content())
    assert "!github.event.pull_request.draft" in cond
    assert "contains(github.event.pull_request.labels.*.name, 'can-soat')" in cond
    assert "github.event.pull_request.head.repo.full_name == github.repository" in cond


def test_ready_for_review_and_can_soat_label_trigger_review():
    content = _content()
    types_line = next(line for line in content.splitlines() if line.strip().startswith("types:"))
    assert "ready_for_review" in types_line
    assert "labeled" in types_line
    cond = _review_if(content)
    assert "github.event.action != 'labeled' || github.event.label.name == 'can-soat'" in cond


def test_ignored_events_do_not_enter_review_concurrency_group():
    content = _content()
    review = content.split("\n  review:\n", 1)[1].split("\n  comment:\n", 1)[0]
    assert "if: >-" in review
    assert "github.event.action != 'labeled' || github.event.label.name == 'can-soat'" in review
    assert "concurrency:" in review
    assert "group: ai-review-${{ github.event.pull_request.number }}" in review


def test_permissions_unchanged():
    content = _content()
    assert content.count("permissions:") == 3
    assert "actions: write" not in content
    assert "contents: write" not in content


def test_can_soat_label_event_triggers_even_if_pr_label_snapshot_lags():
    cond = _review_if(_content())
    direct_event_label = "github.event.action == 'labeled' && github.event.label.name == 'can-soat'"
    assert direct_event_label in cond
    assert "|| contains(github.event.pull_request.labels.*.name, 'can-soat')" in cond


def test_concurrency_is_job_scoped_and_uses_only_supported_contexts():
    content = _content()
    assert "\nconcurrency:\n" not in content
    assert content.count("group: ai-review-${{ github.event.pull_request.number }}") == 1
    assert "toJSON(github.event.pull_request.labels)" not in content


def test_cancelled_review_does_not_publish_stale_comment():
    content = _content()
    comment = content.split("\n  comment:\n", 1)[1]
    assert "needs.review.result == 'success' || needs.review.result == 'failure'" in comment
    assert "needs.review.result != 'skipped'" not in comment
    assert "concurrency:" not in comment.split("\n    runs-on:", 1)[0]
    assert "CURRENT_SHA" in comment
    assert "pulls/${PR}" in comment
    assert "needs.review.outputs.sha || github.event.pull_request.head.sha" in comment

"""B2: soát AI không chạy trên mỗi commit nháp; chỉ khi rời nháp hoặc gắn nhãn can-soat."""
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "gemini-review.yml"


def _content() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _review_if(content: str) -> str:
    job = content.split("\n  review:\n", 1)[1].split("\n    runs-on:", 1)[0]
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


def test_ignored_events_do_not_cancel_running_review():
    group = next(line for line in _content().splitlines() if line.strip().startswith("group: ai-review-"))
    assert "github.event.label.name != 'can-soat'" in group
    assert "github.event.pull_request.draft" in group
    assert "github.run_id" in group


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

    group = next(line for line in _content().splitlines() if line.strip().startswith("group: ai-review-"))
    assert direct_event_label in group
    assert "!(contains(toJSON(github.event.pull_request.labels), 'can-soat')" in group


def test_concurrency_group_uses_json_label_snapshot_not_object_filter():
    group = next(line for line in _content().splitlines() if line.strip().startswith("group: ai-review-"))
    assert "contains(toJSON(github.event.pull_request.labels), 'can-soat')" in group
    assert "labels.*.name" not in group

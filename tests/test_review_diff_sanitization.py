from __future__ import annotations

import pytest

from scripts import build_review_diff as review_diff


def test_parse_name_status_handles_deletion_rename_and_copy():
    raw = b"D\0state.json\0R100\0state.json\0archive/state.json\0C100\0state.json\0copy.json\0"
    assert review_diff.parse_name_status(raw) == [
        ("D", ("state.json",)),
        ("R100", ("state.json", "archive/state.json")),
        ("C100", ("state.json", "copy.json")),
    ]


def test_only_root_state_deletion_is_allowed():
    assert review_diff.validate_state_changes([("D", ("state.json",))]) is True


@pytest.mark.parametrize(
    "change",
    [
        ("M", ("state.json",)),
        ("A", ("state.json",)),
        ("R100", ("state.json", "archive/state.json")),
        ("C100", ("state.json", "copy.json")),
        ("D", ("archive/state.json",)),
        ("D", ("state.json.tmp",)),
    ],
)
def test_state_edits_additions_copies_renames_and_nested_paths_fail_closed(change):
    with pytest.raises(review_diff.UnsafeDiffError):
        review_diff.validate_state_changes([change])


def test_no_state_change_is_allowed():
    assert review_diff.validate_state_changes([("M", ("bot.py",))]) is False


def test_review_diff_excludes_state_patch_and_adds_only_deletion_metadata(monkeypatch):
    outputs = iter(
        [
            b"D\0state.json\0M\0bot.py\0",
            (
                b"diff --git a/bot.py b/bot.py\n"
                b"--- a/bot.py\n+++ b/bot.py\n@@ -1 +1 @@\n-old\n+new\n"
            ),
        ]
    )
    monkeypatch.setattr(review_diff, "_run_git", lambda *args: next(outputs))
    result = review_diff.build_review_diff("a" * 40, "b" * 40)
    assert "bot.py" in result
    assert "runtime state file was deleted" in result
    assert "state.json" in result
    assert "private-state-secret-value" not in result
    assert "--- a/state.json" not in result


def test_review_diff_rejects_truncation_instead_of_returning_partial_patch(monkeypatch):
    outputs = iter([b"M\0bot.py\0", b"x" * 20])
    monkeypatch.setattr(review_diff, "_run_git", lambda *args: next(outputs))
    with pytest.raises(review_diff.UnsafeDiffError, match="refusing partial review"):
        review_diff.build_review_diff("a" * 40, "b" * 40, max_bytes=10)

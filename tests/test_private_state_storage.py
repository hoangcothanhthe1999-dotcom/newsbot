"""Regression checks for private runtime-state storage and one-time cutover."""
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from conftest import scrub_secret_env

from scripts.validate_private_state import StateValidationError, validate_state

ROOT = Path(__file__).resolve().parents[1]


def _valid_state():
    return {
        "offset": 123,
        "owner": 456,
        "chats": {},
        "items": {},
        "meta": {},
        "channels": [],
    }


def test_newsbot_workflow_reads_and_writes_state_only_in_private_repository():
    workflow = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    assert "repository: hoangcothanhthe1999-dotcom/newsbot-ops" in workflow
    assert "secrets.NEWSBOT_STATE_TOKEN" in workflow
    assert "STATE_FILE: ${{ github.workspace }}/.newsbot-state/runtime-state/state.json" in workflow
    assert "git -C .newsbot-state add -- runtime-state/state.json" in workflow
    assert "contents: read" in workflow
    assert "contents: write" not in workflow
    assert "git add state.json" not in workflow


def test_public_repository_does_not_track_runtime_state():
    assert not (ROOT / "state.json").exists()
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "state.json" in gitignore
    assert "state.json.tmp" in gitignore


def test_private_state_access_check_is_read_only_and_uses_scoped_secret():
    workflow = (
        ROOT / ".github" / "workflows" / "private-state-access-check.yml"
    ).read_text(encoding="utf-8")
    assert "secrets.NEWSBOT_STATE_TOKEN" in workflow
    assert "persist-credentials: false" in workflow
    assert "Private state access and structural validation: PASS." in workflow
    assert re.search(r"(?m)^  pull_request\s*:", workflow) is None
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "ref: main" in workflow
    assert "git push" not in workflow
    assert "--delete" not in workflow
    assert "persist-credentials: true" not in workflow


def test_state_save_requires_private_checkout_and_completed_cutover_marker():
    workflow = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    assert "id: private_state_checkout" in workflow
    assert "steps.private_state_checkout.outcome == 'success'" in workflow
    assert "steps.migration_marker_check.outcome == 'success'" in workflow


def test_bot_fails_closed_until_one_time_cutover_marker_exists():
    workflow = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    assert "migration-v1.json" in workflow
    assert "id: migration_marker_check" in workflow
    assert "backup_branch" in workflow
    assert "Chưa hoàn tất đồng bộ state từ public main sang private" in workflow
    assert workflow.index("id: migration_marker_check") < workflow.index("name: Chạy bot")


def test_one_time_migration_uses_exact_pre_cutover_commit_and_private_backup():
    workflow = (
        ROOT / ".github" / "workflows" / "state-migration.yml"
    ).read_text(encoding="utf-8")
    # Audit 16/12: migration một lần đã xong ⇒ chỉ chạy tay từ main, SHA nguồn nhập qua input.
    assert re.search(r"(?m)^  push\s*:", workflow) is None
    assert "workflow_dispatch:" in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "ref: ${{ inputs.source_sha }}" in workflow
    assert "persist-credentials: true" not in workflow
    assert "PUBLIC_CURRENT_SHA" in workflow
    assert "git cat-file -e \"$PUBLIC_CURRENT_SHA:state.json\"" in workflow
    assert "backup/pre-cutover-" in workflow
    assert "runtime-state/migration-v1.json" in workflow
    assert "git -C .newsbot-state push origin HEAD:main" in workflow
    assert "group: newsbot-state-cutover" in workflow
    assert "python bot.py" not in workflow
    assert "TELEGRAM_BOT_TOKEN" not in workflow


def test_private_state_workflows_fail_clearly_when_secret_is_missing():
    production = (ROOT / ".github" / "workflows" / "newsbot.yml").read_text(encoding="utf-8")
    migration = (ROOT / ".github" / "workflows" / "state-migration.yml").read_text(
        encoding="utf-8"
    )
    access_check = (
        ROOT / ".github" / "workflows" / "private-state-access-check.yml"
    ).read_text(encoding="utf-8")
    assert "Thiếu Actions secret NEWSBOT_STATE_TOKEN" in production
    assert "secrets.NEWSBOT_STATE_TOKEN" in migration
    assert "Configure Actions secret NEWSBOT_STATE_TOKEN" in access_check


def test_private_state_validator_accepts_a_valid_state(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps(_valid_state()), encoding="utf-8")
    assert validate_state(path) == _valid_state()


def test_private_state_validator_rejects_missing_file(tmp_path):
    with pytest.raises(StateValidationError, match="missing or unreadable"):
        validate_state(tmp_path / "missing.json")


def test_private_state_validator_rejects_malformed_json(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(StateValidationError, match="not valid JSON"):
        validate_state(path)


@pytest.mark.parametrize(
    "value",
    [
        [],
        None,
        {"offset": True, "owner": 1, "chats": {}, "items": {}, "meta": {}, "channels": []},
        {"offset": 1, "owner": False, "chats": {}, "items": {}, "meta": {}, "channels": []},
        {"offset": float("nan"), "owner": 1, "chats": {}, "items": {}, "meta": {}, "channels": []},
        {"offset": 1, "owner": 1, "chats": [], "items": {}, "meta": {}, "channels": []},
    ],
)
def test_private_state_validator_rejects_invalid_root_and_field_types(tmp_path, value):
    path = tmp_path / "state.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(StateValidationError):
        validate_state(path)


def test_private_state_validator_rejects_missing_required_fields(tmp_path):
    path = tmp_path / "state.json"
    state = _valid_state()
    del state["items"]
    path.write_text(json.dumps(state), encoding="utf-8")
    with pytest.raises(StateValidationError, match="items"):
        validate_state(path)



def _watchdog_owner_export_script():
    workflow = (ROOT / ".github" / "workflows" / "watchdog.yml").read_text(encoding="utf-8")
    match = re.search(
        r"(?ms)^[ \t]*python - <<'PY'\n(.*?)^[ \t]*PY[ \t]*$",
        workflow,
    )
    assert match is not None
    return textwrap.dedent(match.group(1))


def _run_watchdog_owner_export(tmp_path, owner):
    state = _valid_state()
    state["owner"] = owner
    state_path = tmp_path / ".newsbot-state" / "runtime-state" / "state.json"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    output = tmp_path / "github-output.txt"
    env = scrub_secret_env()  # không chuyển khoá/token thật cho tiến trình con
    env["GITHUB_OUTPUT"] = str(output)
    result = subprocess.run(
        [sys.executable, "-c", _watchdog_owner_export_script()],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    return result, output


def test_watchdog_owner_export_accepts_positive_integer(tmp_path):
    result, output = _run_watchdog_owner_export(tmp_path, 123456789)
    assert result.returncode == 0, result.stderr
    assert output.read_text(encoding="utf-8") == "owner_id=123456789\n"


@pytest.mark.parametrize("owner", [True, False, -123456, "-123456", "abc", 0, "0", "0123"])
def test_watchdog_owner_export_rejects_non_positive_or_invalid_ids(tmp_path, owner):
    result, output = _run_watchdog_owner_export(tmp_path, owner)
    assert result.returncode != 0
    assert "Private state owner is missing or invalid." in result.stderr
    assert not output.exists() or output.read_text(encoding="utf-8") == ""


def test_watchdog_reads_only_positive_owner_id_from_environment(monkeypatch):
    import watchdog

    monkeypatch.setenv("TELEGRAM_OWNER_ID", "123456789")
    assert watchdog.owner_id_from_env() == "123456789"
    for invalid in ("", "-123", "0", "0123", "abc", "１２３"):
        monkeypatch.setenv("TELEGRAM_OWNER_ID", invalid)
        assert watchdog.owner_id_from_env() is None

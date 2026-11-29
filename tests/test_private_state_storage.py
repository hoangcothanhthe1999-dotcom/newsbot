"""Regression checks for private runtime-state storage and one-time cutover."""
import json
from pathlib import Path

import pytest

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
    assert "branches: [main]" in workflow
    assert 'paths:\n      - "state.json"' in workflow
    assert "ref: ${{ github.event.before }}" in workflow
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


def test_watchdog_loads_owner_from_private_state_and_never_reads_public_state():
    workflow = (ROOT / ".github" / "workflows" / "watchdog.yml").read_text(encoding="utf-8")
    watchdog = (ROOT / "watchdog.py").read_text(encoding="utf-8")
    assert "secrets.NEWSBOT_STATE_TOKEN" in workflow
    assert "repository: hoangcothanhthe1999-dotcom/newsbot-ops" in workflow
    assert "runtime-state/state.json" in workflow
    assert "scripts/validate_private_state.py" in workflow
    assert 're.fullmatch(r"-?[0-9]+", str(owner))' in workflow
    assert "TELEGRAM_OWNER_ID: ${{ steps.owner.outputs.owner_id }}" in workflow
    assert workflow.index("id: owner") < workflow.index("run: python3 watchdog.py")
    assert 'os.environ.get("TELEGRAM_OWNER_ID", "").strip()' in watchdog
    assert 'open("state.json"' not in watchdog

"""Tests for PR #5: mid-session 30-minute state.json sync in newsbot.yml."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "newsbot.yml"


def test_newsbot_workflow_has_mid_session_30m_state_sync():
    """Bước Chạy bot phải có vòng lặp nền 30 phút copy + fetch + rebase + push state.json và chỉ cảnh báo khi lỗi."""
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert "sleep 1800" in wf
    assert "scripts/validate_private_state.py" in wf
    assert "git -C \"$SYNC_REPO\" fetch origin main" in wf
    assert "git -C \"$SYNC_REPO\" rebase origin/main" in wf
    assert "git -C \"$SYNC_REPO\" push origin HEAD:main" in wf
    assert "::warning::" in wf
    assert 'kill "$SYNC_PID"' in wf
    assert "git -C .newsbot-state reset --soft origin/main" in wf


def test_newsbot_workflow_preserves_end_of_session_state_save():
    """Bước lưu trạng thái cuối phiên vẫn được giữ nguyên."""
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert "- name: Lưu trạng thái vào kho riêng tư" in wf
    assert "if: always() && steps.private_state_checkout.outcome == 'success' && steps.migration_marker_check.outcome == 'success'" in wf
    assert "for i in 1 2 3 4 5 6 7; do" in wf

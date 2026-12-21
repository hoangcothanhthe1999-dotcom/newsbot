"""Guard GitHub Actions against deprecated Node.js 20 major versions."""
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def test_workflows_do_not_use_deprecated_node20_action_majors():
    deprecated = (
        "actions/checkout@v4",
        "actions/setup-python@v5",
        "actions/upload-artifact@v4",
        "actions/download-artifact@v4",
    )
    for workflow in WORKFLOWS.glob("*.yml"):
        content = workflow.read_text(encoding="utf-8")
        for action in deprecated:
            assert action not in content, f"{workflow} still uses {action}"


def test_workflows_use_node24_compatible_action_majors_or_verified_pins():
    expected = {
        "actions/checkout": ("actions/checkout@v7", "actions/checkout@9c091bb21b7c1c1d1991bb908d89e4e9dddfe3e0"),
        "actions/setup-python": ("actions/setup-python@v7", "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"),
        "actions/upload-artifact": ("actions/upload-artifact@v7", "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"),
        "actions/download-artifact": ("actions/download-artifact@v7", "actions/download-artifact@37930b1c2abaa49bbe596cd826c3c89aef350131"),
    }
    # Kiểm TỪNG dòng "uses:" (trước đây chỉ cần một dòng bất kỳ trong mọi workflow khớp).
    for workflow in WORKFLOWS.glob("*.yml"):
        for line in workflow.read_text(encoding="utf-8").splitlines():
            stripped = line.strip().removeprefix("- ")
            if not stripped.startswith("uses:"):
                continue
            ref = stripped[len("uses:"):].split("#", 1)[0].strip()
            action = ref.split("@", 1)[0]
            if action in expected:
                assert ref in expected[action], f"{workflow.name}: {ref}"



def test_openrouter_runs_when_groq_fails_or_returns_no_final_verdict():
    content = (WORKFLOWS / "gemini-review.yml").read_text(encoding="utf-8")
    assert "id: groq_route" in content
    assert "python scripts/gemini_review_gate.py --check-openrouter" in content
    assert "steps.groq_route.outputs.run == 'true'" in content


def test_newsbot_runs_long_sessions_with_five_minute_restart_watchdog():
    content = (WORKFLOWS / "newsbot.yml").read_text(encoding="utf-8")
    # Audit 16/12: bỏ khung nghỉ 09:15–12:55 UTC; phiên 330 phút để còn thời gian lưu state trước mốc 6 giờ.
    assert 'cron: "*/5 0-8,13-23 * * *"' in content
    assert 'cron: "0,5,10 9 * * *"' in content
    assert "timeout-minutes: 360" in content
    assert "github.event_name == 'schedule' && '330' || '55'" in content
    assert 'CHECK_INTERVAL: "60"' in content
    assert 'MAX_AGE_HOURS: "24"' in content
    assert 'GDELT_MAX_AGE_HOURS: "24"' in content
    assert 'retention-days: 3' in content
    assert "cancel-in-progress: false" in content

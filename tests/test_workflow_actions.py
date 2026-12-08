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
        "actions/setup-python": ("actions/setup-python@v7",),
        "actions/upload-artifact": ("actions/upload-artifact@v7", "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"),
        "actions/download-artifact": ("actions/download-artifact@v7", "actions/download-artifact@37930b1c2abaa49bbe596cd826c3c89aef350131"),
    }
    content = "\n".join(p.read_text(encoding="utf-8") for p in WORKFLOWS.glob("*.yml"))
    for action, accepted_pins in expected.items():
        if action in content:
            assert any(pin in content for pin in accepted_pins), action



def test_openrouter_runs_when_groq_fails_or_returns_no_final_verdict():
    content = (WORKFLOWS / "gemini-review.yml").read_text(encoding="utf-8")
    assert "id: groq_route" in content
    assert "python scripts/gemini_review_gate.py --check-openrouter" in content
    assert "steps.groq_route.outputs.run == 'true'" in content


def test_newsbot_runs_long_sessions_with_five_minute_restart_watchdog():
    content = (WORKFLOWS / "newsbot.yml").read_text(encoding="utf-8")
    assert 'cron: "*/5 22,23,0-9 * * *"' in content
    assert "timeout-minutes: 360" in content
    assert "BASE_MINUTES: ${{ github.event_name == 'schedule' && '350' || '55' }}" in content
    assert "RUN_MINUTES: ${{ steps.run_window.outputs.minutes }}" in content
    assert 'CHECK_INTERVAL: "60"' in content
    assert 'MAX_AGE_HOURS: "6"' in content
    assert "cancel-in-progress: false" in content


def test_newsbot_runs_only_in_daytime_window():
    """Boss 08/12: không chạy bot ban đêm. Cron giao trễ vẫn bị chặn bởi bước kiểm tra khung giờ."""
    content = (WORKFLOWS / "newsbot.yml").read_text(encoding="utf-8")
    assert "id: run_window" in content
    assert "10#$NOW_VN >= 550 && 10#$NOW_VN < 1615" in content
    bot_step = content[content.index("      - name: Chạy bot"):]
    assert bot_step.split("\n")[1].strip() == "if: steps.run_window.outputs.ok == 'true'"
    assert 'END_TIME_VN: "16:15"' in content
    assert content.index("id: run_window") < content.index("id: shadow_restore") < content.index("name: Chạy bot")
    assert "steps.run_window.outputs.ok == 'true'" in content[content.index("id: shadow_restore"):content.index("name: Chạy bot")]

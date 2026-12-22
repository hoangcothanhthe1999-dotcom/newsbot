from pathlib import Path

WF = (Path(__file__).resolve().parents[1] / ".github/workflows/newsbot.yml").read_text(encoding="utf-8")


def test_luot_bot_tu_noi_co_chot():
    tail = WF[WF.index("- name: Tự nối lượt kế tiếp"):]
    assert "gh workflow run newsbot.yml" in tail and "-f minutes=330" in tail
    assert "!cancelled()" in tail and "vars.NEWSBOT_CHAIN != '0'" in tail and "refs/heads/main" in tail
    assert "-lt 1200" in tail
    assert WF.count("actions: write") == 1 and 'echo "JOB_START=' in WF and "inputs.minutes" in WF

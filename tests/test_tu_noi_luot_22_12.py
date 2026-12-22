from pathlib import Path

WF = (Path(__file__).resolve().parents[1] / ".github/workflows/newsbot.yml").read_text(encoding="utf-8")


def test_chuoi_la_job_rieng_chay_ca_khi_bot_loi():
    run_job, chain = WF.split("\n  chain:\n")
    assert "actions: write" not in run_job and chain.count("actions: write") == 1
    assert "needs: run" in chain and "!cancelled() && vars.NEWSBOT_CHAIN != '0'" in chain
    assert "refs/heads/main" in chain and "-f minutes=330" in chain
    assert "-lt 1200" in chain and "sleep 300" in chain      # lỗi sớm vẫn nối, chỉ chờ 5 phút
    assert "started: ${{ steps.start.outputs.ts }}" in run_job and "inputs.minutes" in run_job

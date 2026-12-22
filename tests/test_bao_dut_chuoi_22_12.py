from pathlib import Path

import daily_alert
from scripts import chain_alert

WF = (Path(__file__).resolve().parents[1] / ".github/workflows/newsbot.yml").read_text(encoding="utf-8")


def test_workflow_bao_khi_khong_noi_duoc():
    step = WF[WF.index("- name: Báo khi đứt chuỗi"):]
    assert "env.CHAINED != '1'" in step and "!cancelled()" in step and "scripts/chain_alert.py" in step
    assert 'echo "CHAINED=1"' in WF


def test_gui_canh_bao_cho_chu_bot(monkeypatch):
    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "123")
    monkeypatch.setattr(daily_alert, "send_telegram", lambda *a: sent.append(a))
    assert chain_alert.main() == 0
    assert sent[0][1] == "123" and "đứt" in sent[0][2]


def test_thieu_token_thi_bao_loi(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert chain_alert.main() == 1

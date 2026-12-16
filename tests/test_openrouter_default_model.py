import importlib
import sys


def test_model_mac_dinh_khong_phai_slug_da_chet(monkeypatch, tmp_path):
    # Bỏ OPENROUTER_MODEL rồi nạp lại bot để đọc đúng giá trị MẶC ĐỊNH (không đậu suông khi biến môi trường có đặt).
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delitem(sys.modules, "bot", raising=False)   # monkeypatch trả module bot cũ lại sau test
    fresh = importlib.import_module("bot")
    assert fresh.OPENROUTER_MODEL.endswith(":free")
    assert "llama-3.3-70b-instruct" not in fresh.OPENROUTER_MODEL

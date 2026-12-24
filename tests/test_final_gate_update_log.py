"""Regression tests: CỬA CUỐI log records rel (all rows) and sanitized ev/of/kind/fact (24/12)."""
import importlib
import json
import logging
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def test_final_gate_log_includes_rel_ref_kind_and_sanitized_fact_for_update(bot, monkeypatch, caplog):
    now = 1_798_090_000.0
    old_item = {
        "id": "old11111",
        "title": "NBC notice",
        "title_vi": "Ngân hàng Quốc gia Campuchia thông báo điều chỉnh KHQR",
        "summary": "Điều chỉnh tạm thời dịch vụ thanh toán di động.",
        "to": {"123": now - 3600},
    }
    new_item = {
        "id": "new22222",
        "title": "NBC limit",
        "title_vi": "Ngân hàng Quốc gia Campuchia giới hạn KHQR 500 USD trong 2 tuần",
        "summary": "Giới hạn giao dịch KHQR tối đa 500 USD mỗi giao dịch trong 2 tuần.",
        "ts": now,
    }
    monkeypatch.setitem(bot.STATE, "items", {"old11111": old_item})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    monkeypatch.setattr(bot, "_gate_ai", lambda _prompt: json.dumps([
        {
            "i": 1,
            "viec": "NBC giới hạn KHQR 500 USD",
            "rel": "yes",
            "why": "Biện pháp mới của NBC",
            "ev": "update",
            "of": "C1",
            "fact": "giới hạn KHQR\ntối đa | 500 USD",
            "kind": "số|liệu",
        }
    ]))
    with caplog.at_level(logging.INFO, logger="newsbot"):
        res = bot._final_gate_verdicts("123", [(new_item, set())], now)
    assert res["new22222"] == ("keep", "update")
    gate_lines = [r.message for r in caplog.records if "CỬA CUỐI |" in r.message]
    assert len(gate_lines) == 1
    assert gate_lines[0].startswith(
        "CỬA CUỐI | keep | update | Ngân hàng Quốc gia Campuchia giới hạn KHQR 500 USD trong 2 tuần | Biện pháp mới của NBC"
    )
    assert "| rel=yes ev=update of=old11111 kind=số liệu fact=giới hạn KHQR tối đa 500 USD" in gate_lines[0]


def test_final_gate_log_includes_rel_no_for_ev_new(bot, monkeypatch, caplog):
    now = 1_798_090_000.0
    new_item = {
        "id": "trash333",
        "title": "Thai influencer arrested",
        "title_vi": "Người có ảnh hưởng Thái Lan bị bắt vì quỹ từ thiện",
        "summary": "Vụ án hình sự nội bộ tại Thái Lan.",
        "ts": now,
    }
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    monkeypatch.setattr(bot, "_gate_ai", lambda _prompt: json.dumps([
        {
            "i": 1,
            "viec": "Cảnh sát Thái bắt influencer",
            "rel": "no",
            "why": "Vụ án hình sự nội bộ Thái Lan",
            "ev": "new",
        }
    ]))
    with caplog.at_level(logging.INFO, logger="newsbot"):
        res = bot._final_gate_verdicts("123", [(new_item, set())], now)
    assert res["trash333"] == ("drop", "not_relevant")
    gate_lines = [r.message for r in caplog.records if "CỬA CUỐI |" in r.message]
    assert len(gate_lines) == 1
    assert gate_lines[0].startswith(
        "CỬA CUỐI | drop | not_relevant | Người có ảnh hưởng Thái Lan bị bắt vì quỹ từ thiện | Vụ án hình sự nội bộ Thái Lan"
    )
    assert gate_lines[0].endswith("| rel=no")

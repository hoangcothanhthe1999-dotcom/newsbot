"""Regression tests for PR #543: rel=no uses title-only border guard; rel=unsure & expired keep title+desc."""
import importlib
import json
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


W13_ITEM = {
    "id": "47a88dfade592201",
    "title": "កាន់ ចមផាឡាំង ត្រូវបានសមត្ថកិច្ចចាប់ខ្លួន ពាក់ព័ន្ធស៊ីលុយជំនួយ",
    "title_vi": "Khan Champhalang bị các quan chức bắt giữ liên quan đến trợ cấp lương",
    "desc": (
        "(ថៃ)៖ លោក កាន់ ចមផាឡាំង អ្នកមានប្រជាប្រិយភាពលើបណ្តាញសង្គម "
        "ជាពិសេសពេលមានជម្លោះព្រំដែនកម្ពុជា-ថៃនោះ ត្រូវបានសមត្ថកិច្ចចាប់ខ្លួន"
    ),
    "summary": "",
    "source": "Fresh News (Khmer)",
    "domain": "t.me",
    "ts": 1_798_090_000.0,
}


def test_w13_with_rel_no_is_dropped_by_bot_and_eval(bot, monkeypatch):
    now = 1_798_090_000.0
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    ai_reply = json.dumps([
        {"i": 1, "viec": "Thái Lan bắt influencer", "rel": "no", "why": "Vụ án hình sự nội bộ Thái Lan", "ev": "new"}
    ])
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: ai_reply)
    res = bot._final_gate_verdicts("123", [(dict(W13_ITEM), set())], now)
    assert res[W13_ITEM["id"]] == ("drop", "not_relevant")

    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        eval_final_gate = importlib.import_module("eval_final_gate")
        eval_res = eval_final_gate.judge([{**W13_ITEM, "refs": [], "label": "rác"}], lambda _p: ai_reply)
        assert eval_res[0][1:3] == ("drop", "not_relevant")
    finally:
        sys.path.remove(os.path.join(ROOT, "scripts"))


def test_w13_with_rel_unsure_is_still_kept(bot, monkeypatch):
    now = 1_798_090_000.0
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    ai_reply = json.dumps([
        {"i": 1, "viec": "Thái Lan bắt influencer", "rel": "unsure", "why": "Không chắc có liên quan biên giới", "ev": "new"}
    ])
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: ai_reply)
    res = bot._final_gate_verdicts("123", [(dict(W13_ITEM), set())], now)
    assert res[W13_ITEM["id"]] == ("keep", "ok")


def test_border_in_desc_only_survives_gate_unavailable_expired(bot, monkeypatch):
    now = 1_798_090_000.0
    border_desc_item = {
        "id": "borderdesc1",
        "title": "Cambodia rejects Thailand landmine accusation near Preah Vihear",
        "title_vi": "Campuchia bác bỏ cáo buộc của Thái Lan về mìn gần đền Preah Vihear",
        "desc": "Vụ việc liên quan khu vực biên giới Campuchia - Thái Lan.",
        "summary": "",
        "ts": now,
    }
    monkeypatch.setenv("FINAL_GATE", "1")
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: None)
    monkeypatch.setattr(bot, "fallback_strict_ok", lambda _it: False)
    monkeypatch.setattr(bot, "news_target", lambda _cid: None)
    cs = {"dedupe_hold": {border_desc_item["id"]: now - bot.DEDUPE_HOLD_MAX_SEC - 60}}
    kept = bot._pre_send_screen("123", cs, [(border_desc_item, set())], now)
    assert [it["id"] for it, _tags in kept] == [border_desc_item["id"]]


def test_border_in_title_with_rel_no_is_still_kept(bot, monkeypatch):
    now = 1_798_090_000.0
    border_title_item = {
        "id": "bordertitle1",
        "title": "Cambodia-Thailand border talks resume",
        "title_vi": "Đàm phán biên giới Campuchia - Thái Lan nối lại",
        "desc": "",
        "summary": "",
        "ts": now,
    }
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    ai_reply = json.dumps([
        {"i": 1, "viec": "Đàm phán biên giới", "rel": "no", "why": "AI chấm nhầm", "ev": "new"}
    ])
    monkeypatch.setattr(bot, "_gate_ai", lambda _p: ai_reply)
    res = bot._final_gate_verdicts("123", [(border_title_item, set())], now)
    assert res[border_title_item["id"]] == ("keep", "ok")

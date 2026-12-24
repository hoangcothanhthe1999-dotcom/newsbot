"""Regression tests for _gate_protected ignoring incidental border words in desc (W13, 24/12)."""
import importlib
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


def test_gate_protected_does_not_rescue_non_border_item_from_background_desc(bot):
    item = {
        "title": "កាន់ ចមផាឡាំង ត្រូវបានសមត្ថកិច្ចចាប់ខ្លួន ពាក់ព័ន្ធស៊ីលុយជំនួយ",
        "title_vi": "Khan Champhalang bị các quan chức bắt giữ liên quan đến trợ cấp lương",
        "desc": (
            "(ថៃ)៖ លោក កាន់ ចមផាឡាំង អ្នកមានប្រជាប្រិយភាពលើបណ្តាញសង្គម "
            "ជាពិសេសពេលមានជម្លោះព្រំដែនកម្ពុជា-ថៃនោះ ត្រូវបានសមត្ថកិច្ចចាប់ខ្លួន"
        ),
    }
    assert bot._gate_protected(item) is False


@pytest.mark.parametrize("title,title_vi", [
    ("Cambodia-Thailand border talks resume", ""),
    ("Tuyên bố cập nhật tình hình biên giới Campuchia - Thái Lan", ""),
    ("", "Thủ tướng Thái Lan thị sát khu vực biên giới giáp Campuchia"),
])
def test_gate_protected_still_protects_real_border_titles(bot, title, title_vi):
    assert bot._gate_protected({"title": title, "title_vi": title_vi, "desc": ""}) is True

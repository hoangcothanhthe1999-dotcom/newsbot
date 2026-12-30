"""Khóa thuật ngữ tên Bộ Nội vụ và Bộ Quốc phòng Campuchia trong GLOSSARY (tránh dịch nhầm giữa hai bộ)."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    sys.modules.pop("sources", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    yield mod
    sys.path.remove(ROOT)


def test_glossary_includes_ministry_of_interior_and_defense(bot_mod):
    moi_title = (
        "[English Below] ក្រសួងមហាផ្ទៃ នៃរាជរដ្ឋាភិបាលកម្ពុជា ចេញសេចក្តីប្រកាសព័ត៌មាន "
        "ស្ដីពីការបន្តកាន់កាប់ដែនដីកម្ពុជាដោយខុសច្បាប់"
    )
    hint_moi = bot_mod.glossary_for(moi_title)
    assert "ក្រសួងមហាផ្ទៃ" in hint_moi
    assert "Bộ Nội vụ" in hint_moi
    assert "KHÔNG phải Bộ Quốc phòng" in hint_moi

    mod_title = "ក្រសួងការពារជាតិ ចេញសេចក្តីប្រកាសព័ត៌មាន"
    hint_mod = bot_mod.glossary_for(mod_title)
    assert "ក្រសួងការពារជាតិ" in hint_mod
    assert "Bộ Quốc phòng" in hint_mod


def test_glossary_does_not_pollute_unrelated_title(bot_mod):
    hint = bot_mod.glossary_for("Cambodia exports rise in 2026")
    assert "ក្រសួងមហាផ្ទៃ" not in hint
    assert "ក្រសួងការពារជាតិ" not in hint

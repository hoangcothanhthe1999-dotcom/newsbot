"""Khóa thuật ngữ tên bộ trưởng, hội nghị Pháp ngữ, Quốc vụ khanh và người phát ngôn Campuchia trong GLOSSARY (31/12)."""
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


def test_glossary_includes_khmer_minister_and_francophonie_titles(bot_mod):
    t_jf1 = "លោក ហ្សង់ ហ្វ្រង់ស័រតាន់៖ សេចក្តីសម្រេចជាឯកច្ឆន្ទ នៃកិច្ចប្រជុំកំពូលហ្វ្រង់កូហ្វូនី គឺជាជ័យជម្នះការទូតដ៏ធំរបស់កម្ពុជា"
    hint_jf1 = bot_mod.glossary_for(t_jf1)
    assert "Jean-François Tan" in hint_jf1
    assert "KHÔNG phải Heng Samrin" in hint_jf1
    assert "Francophonie" in hint_jf1

    t_jf2 = "លោក តាន់ ហ្សង់ហ្វ្រង់ស័រ៖ យុទ្ធសាស្ត្រលើបញ្ហាព្រំដែនជាមួយថៃ"
    hint_jf2 = bot_mod.glossary_for(t_jf2)
    assert "Jean-François Tan" in hint_jf2

    t_sos = "ឯកឧត្តម ចាន់ យុត្ថា រដ្ឋលេខាធិការ"
    hint_sos = bot_mod.glossary_for(t_sos)
    assert "Quốc vụ khanh" in hint_sos
    assert "KHÔNG phải Quốc khánh" in hint_sos

    t_usos = "ឯកឧត្តម ទេព អស្នារិទ្ធ អនុរដ្ឋលេខាធិការ"
    hint_usos = bot_mod.glossary_for(t_usos)
    assert "Phó Quốc vụ khanh" in hint_usos

    t_spokes = "លោក ប៉ែន បូណា៖ ការអត់ធ្មត់ដើម្បីរក្សាសន្តិភាព"
    hint_spokes = bot_mod.glossary_for(t_spokes)
    assert "Pen Bona" in hint_spokes


def test_glossary_does_not_pollute_unrelated_title(bot_mod):
    hint = bot_mod.glossary_for("Cambodia exports rise in 2026")
    assert "Jean-François Tan" not in hint
    assert "Francophonie" not in hint
    assert "Quốc vụ khanh" not in hint
    assert "Pen Bona" not in hint

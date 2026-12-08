"""Regression tests for Boss-approved Cambodia news filter calibration round 2."""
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


def _prompt(bot, monkeypatch, title, desc=""):
    seen = []
    monkeypatch.setattr(bot, "GEMINI_KEY", "x")
    monkeypatch.setattr(bot, "gemini", lambda p, *a, **k: seen.append(p) or "[]")
    monkeypatch.setattr(bot, "ai_json", lambda raw: [])
    bot._relevance_cache.clear()
    item = {"id": "calibration-test", "title": title, "desc": desc}
    bot.ai_relevant([(item, "chủ đề Campuchia")])
    assert seen
    return seen[0]


def test_prompt_distinguishes_senior_leader_from_minister_attendance(bot, monkeypatch):
    p = _prompt(bot, monkeypatch, "Hun Manet speaks at an official ceremony")
    assert "tên/chức vụ hoặc việc trực tiếp dự sự kiện KHÔNG đủ để giữ" in p
    assert "chỉ dự/chủ trì nghi lễ" in p
    assert "giữ cả phát biểu/chúc mừng tại sự kiện nghi lễ" not in p
    assert "chỉ nói lời chúc mừng/xã giao ngắn không có nội dung thực chất" in p
    assert "chỉ nói lời chúc mừng/xã giao ngắn không có nội dung thực chất" in p


def test_prompt_keeps_strategic_private_investment_and_aml_risk_reports(bot, monkeypatch):
    p = _prompt(bot, monkeypatch, "International report lists Cambodia as a high-risk jurisdiction for money laundering")
    assert "GIỮ dự án có quy mô lớn hoặc thuộc lĩnh vực chiến lược" in p
    assert "GIỮ báo cáo của tổ chức quốc tế hoặc cơ quan có thẩm quyền" in p
    assert "kể cả khi Campuchia chỉ là một mục trong danh sách nhiều nước" in p


def test_prompt_requires_scale_for_online_scam_enforcement(bot, monkeypatch):
    p = _prompt(bot, monkeypatch, "Police raid an online scam compound and arrest dozens")
    assert "cơ sở scam thực tế có quy mô đáng kể" in p
    assert "việc có phối hợp nước ngoài đơn thuần chưa đủ để giữ" in p
    assert "bắt giữ vài chục người ngay tại cơ sở là ví dụ đủ để xếp có quy mô" in p
    assert "mạng lưới xuyên quốc gia có tổ chức và quy mô lớn" in p


def test_routine_human_trafficking_rescue_is_dropped_but_systemic_case_is_not(bot):
    routine = {"title": "Police rescue 12 human trafficking victims in one isolated case", "desc": ""}
    network = {"title": "Police rescue hundreds from a transnational human trafficking network", "desc": ""}
    campaign = {"title": "National campaign against human trafficking launches", "desc": ""}
    assert bot.is_routine_trafficking_rescue(routine) is True
    assert bot.is_routine_trafficking_rescue(network) is False
    assert bot.is_routine_trafficking_rescue(campaign) is False
    assert bot.fallback_ok(routine) is False


def test_aml_report_in_multi_country_risk_list_survives_fallback(bot):
    item = {
        "title": "FATF lists Cambodia among high-risk jurisdictions for money laundering",
        "desc": "Cambodia appears in a multi-country AML risk list.",
        "domain": "reuters.com",
        "official": False,
    }
    assert bot.fallback_ok(item) is True


def test_fallback_drops_small_scam_arrest_but_keeps_significant_compound_raid(bot):
    small = {
        "title": "Cambodia police arrest 5 online scam suspects in an apartment",
        "desc": "No scam compound or larger network identified.",
        "domain": "reuters.com",
        "official": False,
    }
    large = {
        "title": "Cambodia police raid an online scam compound and arrest dozens",
        "desc": "A large-scale operation at a scam facility.",
        "domain": "reuters.com",
        "official": False,
    }
    assert bot.is_routine_scam_enforcement(small) is True
    assert bot.fallback_ok(small) is False
    assert bot.is_routine_scam_enforcement(large) is False
    assert bot.fallback_ok(large) is True

    thai_official = {
        "title": "Royal Thai Police dismantles Cambodia-linked online scam network",
        "desc": "",
        "domain": "royalthaipolice.go.th",
        "official": True,
    }
    assert bot.is_routine_scam_enforcement(thai_official) is False
    assert bot.fallback_ok(thai_official) is True

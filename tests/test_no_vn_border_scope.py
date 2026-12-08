"""Regression tests for topic relevance and source-domain agnostic ingestion."""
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


def _it(title):
    return {"title": title, "desc": "", "domain": "akp.gov.kh"}


def test_vietnam_word_no_longer_hard_pass(bot):
    assert not bot.hard_official(_it("Cambodia Vietnam hold talks on trade"))


def test_thai_border_still_hard_pass(bot):
    assert bot.hard_official(_it("Cambodia Thailand border talks resume"))


def test_ai_desc_keeps_vn_cpc_from_foreign_sources(bot):
    d = bot.TOPICS["campuchia"]["ai_desc"]
    assert "Boss chưa yêu cầu" not in d  # Boss làm rõ 24/11 13:29: chỉ loại báo TIẾNG VIỆT; tin VN–CPC từ báo Campuchia/nước ngoài (cả biên giới) được giữ
    assert "biên giới, an ninh, kinh tế" in d


def test_vietnam_topics_and_query_coverage_remain_configured():
    from sources import TOPICS
    d = TOPICS["doingoai_songphuong"]
    assert "Việt Nam" in d["name"] and any("Vietnam relations" in q for q in d["gnews_en"])
    main = TOPICS["campuchia"]["ai_desc"]
    assert "hợp tác kinh tế, thương mại, kim ngạch" in main and "chính trị – ngoại giao cấp cao" in main
    assert "KHÔNG loại mọi tin Việt Nam–Campuchia do báo Campuchia" in main
    assert any("Vietnam Cambodia trade" in q for q in TOPICS["kinhte_taichinh"]["gnews_en"])


@pytest.mark.parametrize("domain", ["vnexpress.net", "baomoi.com", "vietnamplus.vn", "www.thanhnien.vn"])
def test_vietnamese_publishers_are_not_hard_blocked(bot, domain):
    item = {"domain": domain, "vn": True, "gnews": True}
    assert bot.scope_ok(item, {"vn": True, "intl": True, "trusted": True}) is True
    assert not hasattr(bot, "vn_press")

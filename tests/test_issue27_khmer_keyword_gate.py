"""Hồi quy sổ lỗi #27 (nháp): mở cổng từ khóa cho báo Khmer trong phạm vi chat đã xác nhận."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KW = "Campuchia: chính trị – quân sự – ngoại giao – kinh tế"
KX = {
    "smart": True,
    "title": "t",
    "vi": ["campuchia + chính trị"],
    "gq": [],
    "en": ["Cambodia politics"],
    "desc": "d",
    "lang": "vi",
    "native": [],
    "v": 2,
}


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_issue27")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["kx"][KW] = dict(KX)
    yield mod
    sys.path.remove(ROOT)


def _kh_item(now, title, domain, link, lang="km", vn=False):
    return {
        "id": "kh-" + domain[:8],
        "title": title,
        "desc": "",
        "link": link,
        "source": domain,
        "domain": domain,
        "ts": now - 600,
        "gnews": False,
        "vn": vn,
        "lang": lang,
        "official": False,
    }


def test_khmer_outlet_passes_smart_keyword_only_when_chat_scope_allows_km(bot_mod):
    now = 1_000_000.0
    kt_item = _kh_item(
        now,
        "នាយករដ្ឋមន្ត្រីកម្ពុជា បញ្ជាក់ពីគម្រោងហេដ្ឋារចនាសម្ព័ន្ធថ្មី",
        "www.kampucheathmey.com",
        "https://www.kampucheathmey.com/local-news/1229195",
    )
    fn_tg = _kh_item(
        now,
        "ក្រសួងពាណិជ្ជកម្ម ប្រកាសលទ្ធផលនាំចេញអង្ករ",
        "t.me",
        "https://t.me/freshnewsasia/12345",
    )
    foreign_kh = _kh_item(
        now,
        "ព័ត៌មានអន្តរជាតិ",
        "example.com",
        "https://example.com/news/1",
    )

    assert bot_mod.cambodia_kh_outlet(kt_item) is True
    assert bot_mod.cambodia_kh_outlet(fn_tg) is True
    assert bot_mod.cambodia_kh_outlet(foreign_kh) is False

    # Mặc định chưa xác nhận phạm vi chat (allow_khmer_outlets=False): giữ nguyên hành vi cũ
    assert bot_mod.collect_keyword(KW, {"src:kt": [kt_item]}, now, langs=("km",)) == []

    # Khi phạm vi chat bật 'km' + cho phép cổng báo Khmer (allow_khmer_outlets=True): qua cổng để AI lọc
    got = bot_mod.collect_keyword(
        KW,
        {"src:kt": [kt_item, fn_tg, foreign_kh]},
        now,
        langs=("km", "en"),
        allow_khmer_outlets=True,
    )
    assert [i["domain"] for i in got] == ["www.kampucheathmey.com", "t.me"]


def test_khmer_outlet_never_bypasses_for_plain_keyword(bot_mod):
    now = 1_000_000.0
    kw = "Bitcoin"
    bot_mod.STATE["kx"][kw] = {"smart": False, "title": "t", "vi": [], "gq": [], "en": [], "desc": "d", "lang": "vi", "native": [], "v": 2}
    kt_item = _kh_item(
        now,
        "សម្តេចធិបតី ថ្លែងការណ៍",
        "www.kampucheathmey.com",
        "https://www.kampucheathmey.com/local-news/1",
    )
    assert bot_mod.collect_keyword(kw, {"src:kt": [kt_item]}, now, langs=("km",), allow_khmer_outlets=True) == []


def test_ensure_cambodia_preset_enables_khmer_gate_only_for_owner_or_main_group(bot_mod, monkeypatch):
    monkeypatch.setattr(bot_mod, "NEWS_CHAT_ID", "-100999")
    bot_mod.STATE["owner"] = "111"
    owner_c = bot_mod.chat_state("111")
    other_c = bot_mod.chat_state("222")
    bot_mod.ensure_cambodia_preset()
    assert owner_c.get("khmer_keyword_gate") is True
    assert not other_c.get("khmer_keyword_gate")

"""Test offline: cổng từ khóa của collect_keyword không chặn tin của báo/kênh tiếng Anh chuyên về Campuchia
(Cambodianess, Khmer Times Breaking…) chỉ vì tiêu đề thiếu chữ 'Cambodia'. AI ai_relevant vẫn là người quyết định."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KW = "Campuchia: chính trị – quân sự – ngoại giao – kinh tế"
KX = {"smart": True, "title": "t", "vi": ["campuchia + chính trị", "campuchia + ngoại giao"],
      "gq": [], "en": ["Cambodia politics", "Cambodia military"], "desc": "d", "lang": "vi", "native": [], "v": 2}


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["kx"][KW] = dict(KX)
    mod.SESSION_STATS.pop("kw_gate", None)
    yield mod
    sys.path.remove(ROOT)


def item(now, title, domain, link, source="Nguồn", lang=None, vn=False):
    return {"id": title[:8], "title": title, "desc": "", "link": link, "source": source, "domain": domain,
            "ts": now - 600, "gnews": False, "vn": vn, "lang": lang or bot_lang(title), "official": False}


def bot_lang(title):
    return "km" if any("ក" <= c <= "៿" for c in title) else "en"


def run(bot, rows):
    now = 1_000_000.0
    its = [item(now, *r) for r in rows]
    return [i["title"] for i in bot.collect_keyword(KW, {"tgch:x": its}, now)]


def test_cambodianess_funan_techo_title_without_cambodia_word_passes_gate(bot):
    got = run(bot, [("Work Expands on Funan Techo Canal as Questions Remain Over Management",
                     "cambodianess.com", "https://cambodianess.com/article/work-expands-on-funan-techo-canal")])
    assert got == ["Work Expands on Funan Techo Canal as Questions Remain Over Management"]


def test_khmer_times_breaking_telegram_channel_passes_gate(bot):
    got = run(bot, [("VIDEO: Funan Techo Canal construction begins at 11 sites", "t.me",
                     "https://t.me/khmertimesbreakingnews/99800"),
                    ("Nearly 20,000 Yet to Return Home as Border Conflict Anniversary Nears", "t.me",
                     "https://t.me/s/freshnewsinternational/42500")])
    assert len(got) == 2


def test_unlisted_telegram_channel_and_foreign_outlet_still_blocked(bot):
    got = run(bot, [("VIDEO: Funan Techo Canal construction begins at 11 sites", "t.me", "https://t.me/otherchannel/1"),
                    ("Bangladesh garment workers return to factories as protests ease", "straitstimes.com",
                     "https://www.straitstimes.com/asia/south-asia/x")])
    assert got == []
    assert bot.SESSION_STATS["kw_gate"]


def test_khmer_language_items_of_listed_outlets_are_not_bypassed(bot):
    """Tin tiếng Khmer vẫn đi theo đường cũ (#137 lo phạm vi chat); sửa này chỉ cho tiếng Anh."""
    got = run(bot, [("ក្រសួងកសិកម្ម ជំរុញការនេសាទ", "cambodianess.com", "https://cambodianess.com/kh/1")])
    assert got == []


def test_vietnamese_press_never_bypassed(bot):
    got = run(bot, [("Chuyen bay moi", "cambodianess.com", "https://cambodianess.com/a", "Nguồn", "en", True)])
    assert got == []


def test_keyword_match_still_works_for_other_outlets(bot):
    got = run(bot, [("Cambodia politics heat up", "straitstimes.com", "https://www.straitstimes.com/a")])
    assert got == ["Cambodia politics heat up"]


def test_plain_keyword_does_not_bypass_gate_for_listed_outlets(bot):
    """Từ khóa thường (không 'smart') của chat khác: tin báo Anh ngữ chuyên Campuchia vẫn phải khớp chữ."""
    kw = "Bitcoin"
    bot.STATE["kx"][kw] = {"smart": False, "title": "t", "vi": [], "gq": [], "en": [], "desc": "d", "lang": "en",
                           "native": [], "v": 2}
    now = 1_000_000.0
    its = [item(now, "Girl wins national chess title", "khmertimeskh.com", "https://khmertimeskh.com/x"),
           item(now, "Dengue cases rise in Phnom Penh", "t.me", "https://t.me/khmertimesbreakingnews/1")]
    assert bot.collect_keyword(kw, {"tgch:x": its}, now) == []


def test_kiripost_short_domain_is_listed(bot):
    got = run(bot, [("Funan Techo canal works advance", "kiripo.st", "https://kiripo.st/abc")])
    assert got == ["Funan Techo canal works advance"]


def test_khmer_fresh_news_world_bank_macro_headline_passes_cambodia_anchor_gate(bot):
    title = "ធនាគារពិភពលោក៖ កំណើនសេដ្ឋកិច្ចកម្ពុជា នៅក្នុងឆ្នាំ២០២៦ កើនត្រឹម៣.៥ភាគរយ"
    got = run(bot, [(title, "freshnews.com.kh",
                     "https://freshnews.com.kh/business/450445-2026-12-09-16-22-37-436",
                     "Fresh News", "km")])
    assert got == [title]


def test_chat_pipeline_skips_missing_cambodia_topic_without_crashing(bot, monkeypatch):
    monkeypatch.delitem(bot.TOPICS, "campuchia")
    chat = {"topics": ["campuchia"], "keywords": [], "sources": [], "langs": [],
            "scope": {"intl": True, "vn": True}}
    urls = bot.chat_urls(chat)
    assert isinstance(urls, list)
    assert bot.chat_subs(chat, {}, 1_000_000.0) == []

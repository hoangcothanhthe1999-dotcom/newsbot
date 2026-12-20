"""Regression tests (FAIL -> FIX -> PASS) for 2026-12-15 EOD audit fixes."""
from __future__ import annotations

import importlib
import json
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def test_ai_dedupe_rejects_disjoint_adb_and_gdi_false_duplicates(bot, monkeypatch):
    """Run 49493408399 dropped ADB clean water against NR48 and GDI 38 Indonesians scam against Sok Soken."""
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "GEMINI_KEY", "fake-gem")
    monkeypatch.setattr(bot, "note_dropped", lambda *a, **kw: None)
    traced = []
    monkeypatch.setattr(
        bot,
        "trace",
        lambda stage, status, reason, it, **kw: traced.append((stage, status, reason, it["id"], kw)),
    )

    nr48_summary = {
        "id": "fn1",
        "title": "អត្ថបទសំខាន់ៗរបស់ សម្តេចមហាបវរធិបតី ហ៊ុន ម៉ាណែត ឱកាសសម្ពោធផ្លូវជាតិលេខ៤៨",
        "source": "Fresh News (Khmer)",
        "domain": "t.me",
        "link": "https://t.me/freshnewsasia/313120",
    }
    adb_water = {
        "id": "adb1",
        "title": "Cambodia and ADB double down on clean water infrastructure",
        "desc": "MISTI and ADB expand piped clean water ahead of LDC graduation.",
        "source": "Khmer Times Breaking News",
        "domain": "khmertimeskh.com",
        "link": "https://t.me/khmertimesbreakingnews/100583",
        "official": False,
    }
    gdi_scam = {
        "id": "gdi1",
        "title": "ជនជាតិឥណ្ឌូនេស៊ី ៣៨នាក់ ពាក់ព័ន្ធនឹងការឆបោកតាមប្រព័ន្ធបច្ចេកវិទ្យា (Online Scams)",
        "desc": "GDI deports 38 Indonesian nationals linked to online scams.",
        "source": "Tổng cục Xuất nhập cảnh Campuchia (GDI)",
        "domain": "immigration.gov.kh",
        "link": "https://t.me/GDIOfficial/31600",
        "official": True,
    }
    sent_titles = [
        "ឯកឧត្តម ឆាយ ឫទ្ធិសែន អញ្ជើញចូលរួមក្នុងពិធីសម្ពោធដាក់ឱ្យប្រើប្រាស់ផ្លូវជាតិលេខ៤៨ ប្រវែង ១៤៨,០៣៨គីឡូម៉ែត្រ",
        "ឯកឧត្ដម សុខ សូកេន អនុញ្ញាតឱ្យ ឯកអគ្គរដ្ឋទូតវិសាមញ្ញ និងពេញសមត្ថភាព នៃសាធារណរដ្ឋប្រជាធិបតេយ្យប្រជាមានិតឡាវ ចូលជួបសម្ដែងការគួរសម",
    ]

    # Adjacent-row collapse onto A1 + cross-topic mismatch onto A2
    ai_reply = json.dumps([
        {"i": 1, "dup": True, "of": "A1"},
        {"i": 2, "dup": True, "of": "A1"},
        {"i": 3, "dup": True, "of": "A2"},
    ])
    monkeypatch.setattr(bot, "gemini", lambda _prompt: ai_reply)

    kept, dropped = bot.ai_dedupe([(nr48_summary, {"t"}), (adb_water, {"t"}), (gdi_scam, {"t"})], sent_titles)
    kept_ids = [it["id"] for it, _ in kept]
    dropped_ids = [it["id"] for it in dropped]

    assert "adb1" in kept_ids
    assert "gdi1" in kept_ids
    assert "adb1" not in dropped_ids
    assert "gdi1" not in dropped_ids
    assert "fn1" in dropped_ids


def test_ai_dedupe_rejects_standalone_fallback_cross_topic_hallucination(bot, monkeypatch):
    """Even a single non-repeated false match from fallback AI must not drop disjoint priority ADB news."""
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "note_dropped", lambda *a, **kw: None)
    monkeypatch.setattr(bot, "trace", lambda *a, **kw: None)

    adb_water = {
        "id": "adb-solo",
        "title": "Cambodia and ADB double down on clean water infrastructure",
        "desc": "MISTI and ADB cooperate on clean water supply.",
        "source": "Khmer Times Breaking News",
        "domain": "khmertimeskh.com",
        "link": "https://t.me/khmertimesbreakingnews/100583",
    }
    sent_titles = ["ឯកឧត្តម ឆាយ ឫទ្ធិសែន សម្ពោធផ្លូវជាតិលេខ៤៨"]

    def fake_gemini(_prompt):
        bot._tls.ai_attempts = [{"provider": "cloudflare", "model": "@cf/openai/gpt-oss-20b", "ok": True}]
        return '[{"i": 1, "dup": true, "of": "A1"}]'

    monkeypatch.setattr(bot, "gemini", fake_gemini)

    kept, dropped = bot.ai_dedupe([(adb_water, {"t"})], sent_titles)
    assert [it["id"] for it, _ in kept] == ["adb-solo"]
    assert dropped == []


def test_ai_dedupe_preserves_true_cross_language_duplicates(bot, monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "note_dropped", lambda *a, **kw: None)
    monkeypatch.setattr(bot, "trace", lambda *a, **kw: None)

    zh_grant = {
        "id": "zh1",
        "title": "中国援建贡不省连接线公路明年开工",
        "desc": "",
        "source": "柬华日报",
        "domain": "jianhuadaily.com",
        "link": "https://jianhuadaily.com/1",
    }
    kh_bridge = {
        "id": "kh1",
        "title": "គម្រោងសាងសង់ស្ពានមិត្តភាពកម្ពុជា-កូរ៉េនឹងបើកការដ្ឋានឆ្នាំក្រោយ",
        "desc": "",
        "source": "Koh Santepheap",
        "domain": "kohsantepheapdaily.com.kh",
        "link": "https://kohsantepheapdaily.com.kh/1",
    }
    sent_titles = [
        "Cambodia Secures China Grant for Kampot-National Road 4 Link, Construction Set for 2027",
        "Cambodia-Korea Friendship Bridge Construction to Begin Next Year",
    ]
    ai_reply = '[{"i": 1, "dup": true, "of": "A1"}, {"i": 2, "dup": true, "of": "A2"}]'
    monkeypatch.setattr(bot, "gemini", lambda _prompt: ai_reply)

    kept, dropped = bot.ai_dedupe([(zh_grant, {"t"}), (kh_bridge, {"t"})], sent_titles)
    assert kept == []
    assert [it["id"] for it in dropped] == ["zh1", "kh1"]


def test_page_links_skips_image_assets_and_strips_malformed_attr_prefix(bot):
    html = (
        '<a href="https://senate.gov.kh/wp-content/uploads/2026/12/49-4-212x300.jpg">'
        '<img src="x.jpg" alt="Image 24: សេចក្តីប្រកាសព័ត៌មានព្រឹទ្ធសភា"></a>'
        '<a href="https://www.bangkokpost.com/business/investment">INVESTMENT">INVESTMENT</a>'
        '<a href="/news/valid-article-slug/"><img src="thumb.jpg" alt="Prime Minister announces new trade agreement with partners"></a>'
    )
    senate_links = bot._page_links(html, "https://senate.gov.kh/")
    assert not any(u.endswith(".jpg") for u in senate_links)
    assert "https://senate.gov.kh/news/valid-article-slug/" in senate_links

    bp_links = bot._page_links(html, "https://www.bangkokpost.com/")
    assert "https://www.bangkokpost.com/business/investment" not in bp_links


def test_robots_unverifiable_network_error_is_not_deliberate_block(bot, monkeypatch):
    monkeypatch.setitem(bot.STATE, "health", {})
    err_conn = "robots.txt không xác minh được (ConnectionError)"
    assert bot._is_deliberate_block(err_conn) is False

    # 20/12/2026: trang MOD Thái đã gỡ khỏi nguồn; dùng Bộ Ngoại giao Thái (vẫn là nguồn chính thức trọng yếu).
    bot.mark_fail("https://www.mfa.go.th/en/page/news", err_conn)
    h = bot.health("https://www.mfa.go.th/en/page/news")
    # Repeat fails on critical source should cap at 1h (3600s), not 6h deliberate block cap
    for _ in range(5):
        bot.mark_fail("https://www.mfa.go.th/en/page/news", err_conn)
    remaining = h["skip_until"] - time.time()
    # Cận dưới: thật sự có cooldown (skip_until=0 sẽ trượt) — 6 lần lỗi => lùi 300·2^5 s, chặn ở trần 30 phút của
    # nguồn trọng yếu lỗi tạm; cận trên giữ như cũ: không bị áp trần 6 giờ của chặn chủ đích.
    assert 1800 - 5 <= remaining <= 3605

    assert bot._is_deliberate_block("robots.txt không cho phép theo dõi") is True
    assert bot._is_deliberate_block("robots.txt không xác minh được (HTTP 403)") is True


def test_source_intelligence_has_fallbacks_for_always_zero_official_sites():
    import source_intelligence as si

    health_state = {}
    expected = {
        "src:https://immigration.gov.kh/": "tgch:GDIOfficial",
        "src:https://mptc.gov.kh/": "tgch:mptcgovkh",
        "src:https://www.mpwt.gov.kh/": "tgch:mpwtnews",
        "src:https://kh.usembassy.gov/": "gnews:site:kh.usembassy.gov",
    }
    for src_id, first_target in expected.items():
        plan = si.resolve_fallback_plan(src_id, health_state)
        assert plan, f"missing fallback plan for {src_id}"
        assert plan[0]["source_id"] == first_target

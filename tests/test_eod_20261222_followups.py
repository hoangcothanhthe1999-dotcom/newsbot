"""Regression tests for 2026-12-22 EOD audit follow-up fixes (FAIL -> FIX -> PASS):
1. Block TV rebroadcast roundup bulletins ('ផ្សាយឡើងវិញ').
2. Do not treat Thai-Myanmar/third-neighbor border keywords ('ชายแดนเมียนมา') as Cambodia border anchors.
3. Wire FALLBACK_CHAINS for the 3 always_zero_sources (ncdm.gov.kh, thailand.go.th, amlo.go.th).
"""

import bot
import filter_rules as fr
import source_intelligence as si


def test_tv_rebroadcast_bulletin_is_dropped_even_if_desc_mentions_leader():
    rebroadcast = {
        "id": "tvk-replay-1",
        "title": "ផ្សាយឡើងវិញ ៖ ព័ត៌មានជាតិ ម៉ោង ៧យប់ ថ្ងៃទី២១ ខែធ្នូ ឆ្នាំ២០២៦",
        "desc": "សម្តេចធិបតី ហ៊ុន ម៉ាណែត ទទួលជួបឧបការីរដ្ឋមន្ត្រីការបរទេសអាមេរិក",
        "source": "TVK Cambodia",
        "domain": "youtube.com",
        "link": "https://www.youtube.com/watch?v=Rd9-jtw2RLg",
    }
    assert fr.is_rebroadcast_bulletin(rebroadcast) is True
    assert fr.is_keyword_gate_priority(rebroadcast) is False
    assert fr.is_leader_live_item(rebroadcast) is False
    assert bot.pre_decide(bot.CAMBO_TAG, rebroadcast) is False
    assert bot.fallback_ok(rebroadcast) is False


def test_genuine_leader_live_broadcast_is_not_affected_by_rebroadcast_rule():
    live = {
        "id": "tvk-live-1",
        "title": "ផ្សាយផ្ទាល់ ៖ សម្តេចធិបតី ហ៊ុន ម៉ាណែត អញ្ជើញជាអធិបតីក្នុងពិធីបើកវេទិកាសេដ្ឋកិច្ច",
        "desc": "",
        "source": "TVK Cambodia",
        "domain": "youtube.com",
        "link": "https://www.youtube.com/watch?v=Live1234567",
    }
    assert fr.is_rebroadcast_bulletin(live) is False
    assert fr.is_leader_live_item(live) is True
    assert bot.pre_decide(bot.CAMBO_TAG, live) is True


def test_thai_myanmar_border_scam_news_without_cambodia_is_dropped():
    matichon_mm = {
        "id": "matichon-mm-1",
        "title": "สหรัฐ-ไทย เดินหน้าทลายแก๊งคอล ตัดสัญญาณเน็ตกว่า 40 ศูนย์ตามแนวชายแดนเมียนมา 22.12.26 | 12:32 น.",
        "desc": "",
        "source": "Matichon",
        "domain": "matichon.co.th",
        "link": "https://www.matichon.co.th/foreign/news_6022487",
    }
    assert fr.is_thai_domestic_only_news(matichon_mm) is True
    assert fr.thai_item_needs_cambodia_link(matichon_mm) is True
    assert bot.pre_decide(bot.CAMBO_TAG, matichon_mm) is False


def test_thai_myanmar_border_story_mentioning_cambodia_still_reaches_ai():
    cross_border = {
        "id": "matichon-kh-1",
        "title": "แก๊งคอลเซ็นเตอร์ย้ายฐานจากชายแดนเมียนมาเข้ากัมพูชา",
        "desc": "",
        "source": "Matichon",
        "domain": "matichon.co.th",
        "link": "https://www.matichon.co.th/foreign/news_6022999",
    }
    assert fr.is_thai_domestic_only_news(cross_border) is False
    assert fr.thai_item_needs_cambodia_link(cross_border) is False
    assert bot.pre_decide(bot.CAMBO_TAG, cross_border) is not False


def test_thai_gov_official_myanmar_border_still_reaches_ai_but_needs_cambodia_link():
    official_mm = {
        "id": "thgov-mm-1",
        "title": "Thailand border measures with Myanmar",
        "desc": "",
        "source": "Thai Government",
        "domain": "thailand.go.th",
        "link": "https://www.thailand.go.th/news/1",
    }
    assert fr.is_thai_domestic_only_news(official_mm) is False
    assert fr.thai_item_needs_cambodia_link(official_mm) is True


def test_always_zero_sources_have_configured_fallback_chains():
    ncdm_chain = [c["source_id"] for c in si.FALLBACK_CHAINS.get("src:https://ncdm.gov.kh/public/news", [])]
    assert "tgch:ncdmcambodia" in ncdm_chain

    thgov_chain = [c["source_id"] for c in si.FALLBACK_CHAINS.get("src:https://www.thailand.go.th/", [])]
    assert "rss:https://thailand.go.th/issue-rss" in thgov_chain
    assert "rss:https://thailand.go.th/useful-rss" in thgov_chain

    amlo_chain = [c["source_id"] for c in si.FALLBACK_CHAINS.get("src:https://www.amlo.go.th/index.php/th/news", [])]
    assert "gnews:site:amlo.go.th" in amlo_chain

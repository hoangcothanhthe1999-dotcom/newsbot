"""AKP: v2.akp.gov.kh trả 404 (27/11/2026) và trang chủ dựng bằng JS; dùng RSS chính thức của AKP."""
from sources import LANG_SOURCES, OFFICIAL_SITES, TOPICS

AKP_EN_RSS = "https://www.akp.gov.kh/rss.xml"
AKP_KH_RSS = "https://www.akp.gov.kh/kh/rss.xml"


def test_khmer_pack_uses_akp_khmer_rss():
    akp = [x for x in LANG_SOURCES["km"] if x["name"].startswith("AKP")]
    assert len(akp) == 1
    assert akp[0]["url"] == AKP_KH_RSS


def test_official_inventory_uses_akp_english_rss():
    akp = [x for x in OFFICIAL_SITES if x["name"].startswith("AKP")]
    assert len(akp) == 1
    assert akp[0]["url"] == AKP_EN_RSS


def test_main_cambodia_topic_feed_uses_akp_rss_not_dead_v2():
    feeds = TOPICS["campuchia"]["feeds"]
    assert "src:" + AKP_EN_RSS in feeds
    assert not any("v2.akp.gov.kh" in f for f in feeds)
    assert "src:https://www.akp.gov.kh/" not in feeds


def test_no_dead_v2_endpoint_anywhere():
    urls = [s["url"] for s in OFFICIAL_SITES] + [s["url"] for pack in LANG_SOURCES.values() for s in pack]
    assert not any("v2.akp.gov.kh" in u for u in urls)

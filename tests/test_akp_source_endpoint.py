"""AKP source inventory: use current homepage and Business News listing, not the empty legacy RSS endpoint."""
from sources import LANG_SOURCES, OFFICIAL_SITES, TOPICS

AKP_HOME = "https://akp.gov.kh/"
AKP_BUSINESS = "https://akp.gov.kh/post/category/9"
AKP_OLD_RSS = "https://www.akp.gov.kh/rss.xml"
AKP_KH_HOME = "https://akp.gov.kh/kh"


def test_khmer_pack_uses_akp_khmer_homepage():
    akp = [x for x in LANG_SOURCES["km"] if x["name"].startswith("AKP")]
    assert len(akp) == 1
    assert akp[0]["url"] == AKP_KH_HOME


def test_official_inventory_uses_akp_home_only():
    # 20/12/2026: trang Business News dựng bằng JavaScript, đọc 0 bài; tin kinh tế AKP đã có ở trang chủ và kênh TheAKP.
    akp = [x for x in OFFICIAL_SITES if x["name"].startswith("AKP")]
    assert {x["url"] for x in akp} == {AKP_HOME}


def test_main_cambodia_topic_feed_does_not_use_empty_legacy_rss():
    feeds = TOPICS["campuchia"]["feeds"]
    assert "src:" + AKP_OLD_RSS not in feeds
    assert not any("v2.akp.gov.kh" in f for f in feeds)
    official_urls = {x["url"] for x in OFFICIAL_SITES}
    assert AKP_HOME in official_urls and AKP_BUSINESS not in official_urls


def test_no_dead_v2_endpoint_anywhere():
    urls = [s["url"] for s in OFFICIAL_SITES] + [s["url"] for pack in LANG_SOURCES.values() for s in pack]
    assert not any("v2.akp.gov.kh" in u for u in urls)

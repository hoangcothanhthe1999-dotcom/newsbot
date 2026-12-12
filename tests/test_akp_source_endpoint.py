"""AKP source inventory: use current homepage and Business News listing, not the empty legacy RSS endpoint."""
from sources import LANG_SOURCES, OFFICIAL_SITES, TOPICS

AKP_HOME = "https://akp.gov.kh/"
AKP_BUSINESS = "https://akp.gov.kh/post/category/9"
AKP_OLD_RSS = "https://www.akp.gov.kh/rss.xml"
AKP_KH_RSS = "https://www.akp.gov.kh/kh/rss.xml"


def test_khmer_pack_uses_akp_khmer_rss():
    akp = [x for x in LANG_SOURCES["km"] if x["name"].startswith("AKP")]
    assert len(akp) == 1
    assert akp[0]["url"] == AKP_KH_RSS


def test_official_inventory_uses_akp_home_and_business_listing():
    akp = [x for x in OFFICIAL_SITES if x["name"].startswith("AKP")]
    assert len(akp) == 2
    assert {x["url"] for x in akp} == {AKP_HOME, AKP_BUSINESS}


def test_main_cambodia_topic_feed_does_not_use_empty_legacy_rss():
    feeds = TOPICS["campuchia"]["feeds"]
    assert "src:" + AKP_OLD_RSS not in feeds
    assert not any("v2.akp.gov.kh" in f for f in feeds)
    official_urls = {x["url"] for x in OFFICIAL_SITES}
    assert AKP_HOME in official_urls and AKP_BUSINESS in official_urls


def test_no_dead_v2_endpoint_anywhere():
    urls = [s["url"] for s in OFFICIAL_SITES] + [s["url"] for pack in LANG_SOURCES.values() for s in pack]
    assert not any("v2.akp.gov.kh" in u for u in urls)

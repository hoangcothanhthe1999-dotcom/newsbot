from sources import FOREIGN_OFFICIAL_DOMAINS, OFFICIAL_DOMAINS, OFFICIAL_SITES, TOPICS


def test_new_authoritative_sources_are_registered():
    urls = {source["url"] for source in OFFICIAL_SITES}

    assert "https://stats.customs.gov.kh/en" in urls
    assert "https://www.elysee.fr/en" in urls
    assert "https://www.francophonie.org/" in urls
    # RSS Thủ tướng Canada hết giờ chờ robots; tin liên quan đã có truy vấn Google News "Cambodia site:pm.gc.ca".
    assert "https://pm.gc.ca/en/news.rss" not in urls
    assert "Cambodia site:pm.gc.ca" in TOPICS["campuchia"]["gnews_en"]


def test_new_foreign_official_domains_have_official_provenance():
    for domain in ("elysee.fr", "francophonie.org", "pm.gc.ca"):
        assert domain in OFFICIAL_DOMAINS
        assert domain in FOREIGN_OFFICIAL_DOMAINS


def test_new_domains_are_searchable_in_cambodia_topic():
    queries = TOPICS["campuchia"]["gnews_en"]

    assert any("site:pm.gc.ca" in query for query in queries)
    assert any("site:elysee.fr" in query for query in queries)
    assert any("site:francophonie.org" in query for query in queries)

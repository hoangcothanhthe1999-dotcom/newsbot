import bot


def test_page_links_collapses_akp_mirror_urls_to_one_canonical_entry():
    html = """
    <html><body>
      <a href="https://akp.gov.kh/kh/post/detail/390560">National Assembly Standing Committee Meeting Held Today</a>
      <a href="https://www.akp.gov.kh/kh/post/detail/390560">National Assembly Standing Committee Meeting Held Today</a>
      <a href="https://vps.akp.gov.kh/kh/post/detail/390560">National Assembly Standing Committee Meeting Held Today</a>
      <a href="https://mail.akp.gov.kh/kh/post/detail/390560">National Assembly Standing Committee Meeting Held Today</a>
      <a href="https://akp.gov.kh/index.php/kh/post/detail/390560">National Assembly Standing Committee Meeting Held Today</a>
      <a href="https://mail.akp.gov.kh/post/detail/390531">Cambodia and France Discuss Defence Cooperation Prospects</a>
      <a href="https://vps.akp.gov.kh/post/detail/390531/">Cambodia and France Discuss Defence Cooperation Prospects</a>
    </body></html>
    """
    links = bot._page_links(html, "https://akp.gov.kh/kh")
    assert set(links.keys()) == {
        "https://akp.gov.kh/kh/post/detail/390560",
        "https://akp.gov.kh/post/detail/390531",
    }


def test_page_links_keeps_distinct_akp_posts_and_unrelated_domains():
    html = """
    <html><body>
      <a href="https://akp.gov.kh/kh/post/detail/390552">CMAC Clears Over 13,110 Hectares of Landmine Areas</a>
      <a href="https://www.akp.gov.kh/kh/post/detail/390554">Trinity Airways Launches Incheon Siem Reap Direct Flight</a>
      <a href="https://akp.gov.kh/post/detail/390552">English Edition Article About CMAC Landmine Clearance</a>
    </body></html>
    """
    links = bot._page_links(html, "https://akp.gov.kh/")
    assert set(links.keys()) == {
        "https://akp.gov.kh/kh/post/detail/390552",
        "https://akp.gov.kh/kh/post/detail/390554",
        "https://akp.gov.kh/post/detail/390552",
    }
    assert bot.canonical_article_url("https://www.freshnews.com.kh/localnews/123") == "https://www.freshnews.com.kh/localnews/123"
    assert bot.canonical_article_url("https://akp.gov.kh/about") == "https://akp.gov.kh/about"


def test_fetch_feed_canonicalizes_akp_mirror_links(monkeypatch):
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>AKP</title>
      <item>
        <title>Cambodia and France Discuss Defence Cooperation Prospects</title>
        <link>https://mail.akp.gov.kh/post/detail/390531</link>
        <pubDate>Thu, 24 Dec 2026 08:36:50 +0000</pubDate>
      </item>
    </channel></rss>"""

    class DummyResp:
        status_code = 200
        text = xml.decode("utf-8")
        content = xml
        url = "https://akp.gov.kh/rss.xml"

        def __init__(self):
            self.headers = {}

        def raise_for_status(self):
            return None

    monkeypatch.setattr(bot, "robots_allows", lambda _u: True)
    monkeypatch.setattr(bot, "robots_get", lambda _u, **_kw: DummyResp())
    monkeypatch.setitem(bot._feed_cache, "https://akp.gov.kh/rss.xml", {})
    items = bot._fetch_feed("https://akp.gov.kh/rss.xml")
    assert len(items) == 1
    assert items[0]["link"] == "https://akp.gov.kh/post/detail/390531"
    import hashlib
    assert items[0]["id"] == hashlib.sha1(b"https://akp.gov.kh/post/detail/390531").hexdigest()[:16]

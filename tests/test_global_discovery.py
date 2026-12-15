import importlib
import os
import sys
from urllib.parse import parse_qs, urlparse

import pytest


@pytest.fixture()
def bot_module(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "d.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, root)
    sys.modules.pop("bot", None)
    module = importlib.import_module("bot")
    yield module
    sys.path.remove(root)

from global_discovery import (
    GDELT_QUERY,
    GOOGLE_NEWS_DISCOVERY_QUERIES,
    GOOGLE_NEWS_KHMER_DISCOVERY_QUERIES,
    bing_news_url,
    normalize_gdelt_articles,
    unwrap_bing_news_link,
)


def test_discovery_queries_cover_high_impact_thai_national_politics():
    thai = " ".join(query for lang, query in GOOGLE_NEWS_DISCOVERY_QUERIES if lang == "th")
    english = " ".join(query for lang, query in GOOGLE_NEWS_DISCOVERY_QUERIES if lang == "en")
    chinese = " ".join(query for lang, query in GOOGLE_NEWS_DISCOVERY_QUERIES if lang == "zh")
    assert "อภิปรายไม่ไว้วางใจ" in thai and "ยุบสภา" in thai
    assert "no-confidence vote" in english and "cabinet reshuffle" in english
    assert "不信任投票" in chinese and "解散国会" in chinese


def test_discovery_queries_cover_multiple_publisher_languages():
    langs = {lang for lang, _query in GOOGLE_NEWS_DISCOVERY_QUERIES}
    assert {"en", "th", "zh", "ko", "ja", "fr", "ru", "id", "ms", "ar"} <= langs
    assert all(query.strip() for _lang, query in GOOGLE_NEWS_DISCOVERY_QUERIES)
    assert "កម្ពុជា" in GDELT_QUERY
    assert "柬埔寨" in GDELT_QUERY
    assert "กัมพูชา" in GDELT_QUERY


def test_khmer_discovery_has_separate_queries_for_priority_topics():
    joined = " ".join(GOOGLE_NEWS_KHMER_DISCOVERY_QUERIES)
    assert len(GOOGLE_NEWS_KHMER_DISCOVERY_QUERIES) >= 5
    assert all(any("\u1780" <= char <= "\u17ff" for char in query) for query in GOOGLE_NEWS_KHMER_DISCOVERY_QUERIES)
    for term in ("ក្រសួងការពារជាតិ", "ព្រំដែនកម្ពុជា", "ធនាគារជាតិនៃកម្ពុជា",
                 "ការឆបោកតាមអនឡាញ", "ព្រះរាជក្រឹត្យ"):
        assert term in joined


def test_gdelt_normalizes_article_metadata_and_timestamp():
    payload = {"articles": [{
        "title": "Cambodia border talks resume",
        "url": "https://example.org/news/1",
        "domain": "example.org",
        "seendate": "20261206T101500Z",
        "language": "English",
    }]}
    items = normalize_gdelt_articles(payload)
    assert len(items) == 1
    item = items[0]
    assert item["title"] == "Cambodia border talks resume"
    assert item["link"] == "https://example.org/news/1"
    assert item["domain"] == "example.org"
    assert item["ts"] > 0
    assert item["discovery"] == "gdelt"
    assert item["timestamp_type"] == "gdelt_seen"
    assert item["gnews"] is False
    assert item["lang"] == "en"


def test_gdelt_preserves_vietnamese_publisher_country_metadata():
    payload = {"articles": [{
        "title": "Cambodia trade update",
        "url": "https://publisher.com.vn/story",
        "seendate": "20261206T101500Z",
        "language": "English",
    }]}
    # Preserve classification only; this PR does not change publisher-policy decisions.
    assert normalize_gdelt_articles(payload)[0]["vn"] is True


def test_gdelt_discards_invalid_urls_and_duplicate_links():
    payload = {"articles": [
        {"title": "Bad URL", "url": "javascript:alert(1)"},
        {"title": "First", "url": "https://example.org/a", "seendate": "20261206T101500Z"},
        {"title": "Duplicate", "url": "https://example.org/a", "seendate": "20261206T101500Z"},
        {"title": "", "url": "https://example.org/b"},
    ]}
    items = normalize_gdelt_articles(payload)
    assert [item["title"] for item in items] == ["First"]


def test_gdelt_rejects_unexpected_payload_shape():
    with pytest.raises(TypeError):
        normalize_gdelt_articles({"articles": {}})


def test_gdelt_fetch_uses_bounded_recent_query_without_live_network():
    from global_discovery import fetch_gdelt_articles

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"articles": [{
                "title": "Cambodia policy update",
                "url": "https://example.org/policy",
                "seendate": "20261206T101500Z",
                "language": "English",
            }]}

    class FakeSession:
        def __init__(self):
            self.params: dict[str, object] = {}
            self.timeout: tuple[int, int] | None = None

        def get(self, url, **kwargs):
            self.params = kwargs["params"]
            self.timeout = kwargs["timeout"]
            return FakeResponse()

    session = FakeSession()
    items = fetch_gdelt_articles(session=session)
    assert len(items) == 1
    assert session.params["mode"] == "ArtList"
    assert session.params["format"] == "json"
    assert session.params["maxrecords"] == 250
    assert session.params["timespan"] == "24h"
    assert session.timeout == (5, 30)


def test_gdelt_accepts_iso_timestamp_and_discards_missing_or_malformed_dates():
    payload = {"articles": [
        {
            "title": "ISO timestamp",
            "url": "https://example.org/iso",
            "seendate": "2026-12-06T10:15:00Z",
            "language": "English",
        },
        {
            "title": "Missing timestamp",
            "url": "https://example.org/missing",
            "language": "English",
        },
        {
            "title": "Malformed timestamp",
            "url": "https://example.org/bad",
            "seendate": "not-a-date",
            "language": "English",
        },
    ]}
    items = normalize_gdelt_articles(payload)
    assert [item["title"] for item in items] == ["ISO timestamp"]
    assert items[0]["ts"] > 0


def test_global_discovery_urls_are_cambodia_only_and_url_encoded(bot_module):
    urls = bot_module.global_discovery_urls("campuchia")
    assert "gdelt:cambodia" in urls
    google_urls = [url for url in urls if "news.google.com" in url]
    assert len(google_urls) == len(GOOGLE_NEWS_DISCOVERY_QUERIES)
    decoded_queries = [parse_qs(urlparse(url).query)["q"][0] for url in google_urls]
    assert any("កម្ពុជា" in query for query in decoded_queries)
    khmer_urls = google_urls[-len(GOOGLE_NEWS_KHMER_DISCOVERY_QUERIES):]
    khmer_queries = [parse_qs(urlparse(url).query)["q"][0] for url in khmer_urls]
    assert all(any("\u1780" <= char <= "\u17ff" for char in query) for query in khmer_queries)
    # Khmer terms use the en-US locale transport because no Khmer edition is configured.
    assert all(parse_qs(urlparse(url).query)["hl"] == ["en-US"] for url in khmer_urls)
    assert bot_module.global_discovery_urls("quoc_te") == []


def test_fetch_global_discovery_caches_successful_results(bot_module, monkeypatch):
    key = "gdelt:cambodia"
    bot_module._feed_cache.pop(key, None)
    bot_module.health(key)["skip_until"] = 0
    calls = []
    expected = [{"title": "Cambodia policy update", "link": "https://example.org/a"}]
    monkeypatch.setattr(bot_module, "fetch_gdelt_articles", lambda: calls.append(1) or expected)
    monkeypatch.setattr(bot_module, "mark_ok", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot_module, "stat_src", lambda *_args, **_kwargs: None)

    assert bot_module.fetch_global_discovery(key) == expected
    assert bot_module.fetch_global_discovery(key) == expected
    assert len(calls) == 1


def test_collect_topic_includes_global_discovery_candidates(bot_module, monkeypatch):
    now = int(bot_module.time.time())
    item = {
        "title": "Cambodia cabinet policy update",
        "link": "https://new-publisher.example/news/1",
        "desc": "",
        "ts": now - 60,
        "source": "new-publisher.example",
        "domain": "new-publisher.example",
        "gnews": False,
        "vn": False,
        "lang": "en",
    }
    monkeypatch.setattr(bot_module, "topic_feeds", lambda _key, _intl=True: [])
    monkeypatch.setattr(bot_module, "topic_gnews", lambda _key, _intl=True: [])
    monkeypatch.setattr(bot_module, "global_discovery_urls", lambda _key: ["gdelt:cambodia"])

    result = bot_module.collect_topic("campuchia", {"gdelt:cambodia": [item]}, now)
    assert result == [item]


def test_collect_topic_excludes_vietnamese_publishers_from_global_discovery(bot_module, monkeypatch):
    now = int(bot_module.time.time())
    def item(domain, path):
        return {
            "title": "Cambodia policy update",
            "link": f"https://{domain}/{path}",
            "desc": "",
            "ts": now - 60,
            "source": domain,
            "domain": domain,
            "gnews": False,
            "vn": domain.endswith(".vn"),
            "lang": "en",
        }

    monkeypatch.setattr(bot_module, "topic_feeds", lambda _key: [])
    monkeypatch.setattr(bot_module, "topic_gnews", lambda _key, _intl=True: [])
    monkeypatch.setattr(bot_module, "global_discovery_urls", lambda _key: ["gdelt:cambodia"])
    fetched = {
        "gdelt:cambodia": [
            item("vnexpress.net", "world/1"),
            item("baomoi.com", "story/2"),
            item("publisher.com.vn", "story/3"),
            item("independent.example", "cambodia/4"),
        ]
    }

    result = bot_module.collect_topic("campuchia", fetched, now)
    assert [entry["domain"] for entry in result] == ["independent.example"]

def test_bing_news_url_uses_rss_and_language_market():
    url = bing_news_url('"Cambodia" OR "Hun Manet"', "th")
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    assert parsed.netloc == "www.bing.com"
    assert parsed.path == "/news/search"
    assert params["format"] == ["rss"]
    assert params["setmkt"] == ["th-TH"]
    assert params["q"] == ['"Cambodia" OR "Hun Manet"']


def test_bing_news_unwraps_publisher_url_without_following_redirect():
    raw = (
        "https://www.bing.com/news/apiclick.aspx?ref=ABC"
        "&url=https%3A%2F%2Fpublisher.example%2Fstory%3Fid%3D7"
    )
    assert unwrap_bing_news_link(raw) == "https://publisher.example/story?id=7"


def test_bing_news_rejects_non_http_or_bing_destinations():
    assert unwrap_bing_news_link(
        "https://www.bing.com/news/apiclick.aspx?url=javascript%3Aalert(1)"
    ) == ""
    assert unwrap_bing_news_link(
        "https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fwww.bing.com%2Fnews"
    ) == ""


def test_google_news_robots_block_switches_topic_and_global_search_to_bing(bot_module):
    key = (
        "https://news.google.com/rss/search?q=site%3Aacu.gov.kh"
        "&hl=en-US&gl=US&ceid=US:en"
    )
    bot_module.STATE["health"][key] = {
        "err": "robots.txt không cho phép theo dõi URL",
        "skip_until": bot_module.time.time() + 3600,
    }
    topic_urls = bot_module.topic_gnews("campuchia")
    global_urls = bot_module.global_discovery_urls("campuchia")
    assert topic_urls and all("www.bing.com/news/search" in url for url in topic_urls)
    assert all("www.bing.com/news/search" in url for url in global_urls if url != "gdelt:cambodia")
    assert "gdelt:cambodia" in global_urls
    assert not any("news.google.com" in url for url in topic_urls + global_urls)


def test_google_news_search_resumes_after_robots_cooldown(bot_module):
    key = "https://news.google.com/rss/search?q=old&hl=en-US&gl=US&ceid=US:en"
    bot_module.STATE["health"][key] = {
        "err": "robots.txt không cho phép theo dõi URL",
        "skip_until": bot_module.time.time() - 1,
    }
    assert any("news.google.com" in url for url in bot_module.global_discovery_urls("campuchia"))


def test_bing_feed_still_obeys_robots_txt(bot_module, monkeypatch):
    url = bing_news_url("Cambodia", "en")
    monkeypatch.setattr(bot_module, "public_url_ok", lambda _url: True)
    monkeypatch.setattr(bot_module, "robots_allows", lambda _url: False)
    monkeypatch.setattr(
        bot_module.HTTP, "get",
        lambda *_args, **_kwargs: pytest.fail("không được tải RSS khi robots cấm"),
    )
    bot_module._feed_cache.pop(url, None)
    bot_module.STATE["health"].pop(url, None)
    assert bot_module.fetch_feed(url) == []
    assert bot_module.health(url)["fail"] >= 1
    assert "robots" in bot_module.health(url)["err"].lower()


def test_bing_feed_unwraps_to_publisher_domain(bot_module, monkeypatch):
    url = bing_news_url("Cambodia", "en")
    body = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Bing News Search</title>
      <item>
        <title>Cambodia policy update</title>
        <link>https://www.bing.com/news/apiclick.aspx?ref=ABC&amp;url=https%3A%2F%2Fpublisher.example%2Fstory</link>
        <description>Publisher summary</description>
        <pubDate>Fri, 11 Dec 2026 12:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""

    class FakeResponse:
        def __init__(self):
            self.status_code = 200
            self.content = body
            self.headers = {}

        def raise_for_status(self):
            return None

    monkeypatch.setattr(bot_module, "robots_allows", lambda _url: True)
    monkeypatch.setattr(bot_module, "robots_get", lambda *_args, **_kwargs: FakeResponse())
    bot_module._feed_cache.pop(url, None)
    bot_module.STATE["health"].pop(url, None)
    items = bot_module.fetch_feed(url)
    assert len(items) == 1
    assert items[0]["link"] == "https://publisher.example/story"
    assert items[0]["domain"] == "publisher.example"
    assert items[0]["gnews"] is False
    assert items[0]["discovery"] == "bing_news"


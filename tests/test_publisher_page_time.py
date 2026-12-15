from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import trafilatura

import bot

VN = timezone(timedelta(hours=7))


def test_fetch_event_text_uses_original_page_metadata_not_rss(monkeypatch):
    item = {
        "id": "akp-1",
        "title": "Headline",
        "link": "https://news.google.com/rss/articles/akp-1",
        "real_link": "https://akp.gov.kh/kh/post/detail/akp-1",
        "source": "AKP",
        "published_at": datetime(2026, 12, 11, 23, 0, tzinfo=VN).timestamp(),
        "published_raw": "2026-12-11T23:00:00+07:00",
    }
    response = SimpleNamespace(status_code=200, text="<html>publisher page</html>")
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)
    monkeypatch.setattr(bot, "robots_get", lambda *_a, **_kw: response)
    monkeypatch.setattr(bot, "domain_slot", lambda _url: nullcontext())
    monkeypatch.setattr(
        trafilatura, "extract_metadata",
        lambda _html, default_url=None: SimpleNamespace(date="2026-12-12T05:59:00+07:00"),
    )
    monkeypatch.setattr(trafilatura, "extract", lambda *_a, **_kw: "Article body")

    assert bot.fetch_event_text(item) == "Article body"
    expected = datetime(2026, 12, 12, 5, 59, tzinfo=VN).timestamp()
    assert item["publisher_published_at"] == expected
    assert item["publisher_time_checked"] is True
    assert item["publisher_time_raw"] == "2026-12-12T05:59:00+07:00"


def test_unverified_rss_timestamp_is_not_used_when_page_has_no_publish_date(monkeypatch):
    item = {
        "id": "unknown-page-time",
        "title": "Headline",
        "link": "https://news.google.com/rss/articles/x",
        "real_link": "https://example.com/story",
        "source": "Example",
        "published_at": datetime(2026, 12, 12, 5, 59, tzinfo=VN).timestamp(),
    }
    response = SimpleNamespace(status_code=200, text="<html>page without date</html>")
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)
    monkeypatch.setattr(bot, "robots_get", lambda *_a, **_kw: response)
    monkeypatch.setattr(bot, "domain_slot", lambda _url: nullcontext())
    monkeypatch.setattr(
        trafilatura, "extract_metadata",
        lambda _html, default_url=None: SimpleNamespace(date=None),
    )
    monkeypatch.setattr(trafilatura, "extract", lambda *_a, **_kw: "Article body")

    assert bot.fetch_event_text(item) == "Article body"
    assert item["publisher_time_checked"] is True
    assert "publisher_published_at" not in item
    assert "publisher_published_date" not in item
    assert bot._item_pub_date(item) is None


def test_naive_page_timestamp_is_only_assumed_local_for_indochina_domains(monkeypatch):
    def run(url):
        item = {"id": url, "title": "Headline", "link": url, "real_link": url}
        response = SimpleNamespace(status_code=200, text="<html>page</html>")
        monkeypatch.setattr(bot, "robots_allows", lambda _url: True)
        monkeypatch.setattr(bot, "robots_get", lambda *_a, **_kw: response)
        monkeypatch.setattr(bot, "domain_slot", lambda _url: nullcontext())
        monkeypatch.setattr(
            trafilatura, "extract_metadata",
            lambda _html, default_url=None: SimpleNamespace(date="2026-12-12T05:59:00"),
        )
        monkeypatch.setattr(trafilatura, "extract", lambda *_a, **_kw: "Article body")
        bot.fetch_event_text(item)
        return item

    kh_item = run("https://akp.gov.kh/story")
    other_item = run("https://example.com/story")
    assert kh_item["publisher_published_at"] == datetime(2026, 12, 12, 5, 59, tzinfo=VN).timestamp()
    assert "publisher_published_at" not in other_item

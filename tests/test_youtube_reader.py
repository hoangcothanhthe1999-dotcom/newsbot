"""Kiểm thử module đọc kênh YouTube qua YouTube Data API v3 (offline, tuân thủ robots.txt)."""
from types import SimpleNamespace

import bot
import youtube_reader


def test_youtube_reader_resolves_handle_and_parses_videos():
    youtube_reader._UPLOADS_PLAYLIST_CACHE.clear()
    calls = []

    def fake_get(url, params=None, timeout=15):
        calls.append((url, params))
        if url.endswith("/channels"):
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU_TVK_123"}}}]},
            )
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "items": [
                    {
                        "snippet": {
                            "title": "សម្តេចធិបតី ហ៊ុន ម៉ាណែត ថ្លែងការណ៍សេដ្ឋកិច្ច",
                            "description": "Chi tiết phát biểu\nngày hôm nay",
                            "publishedAt": "2026-12-15T12:00:00Z",
                            "resourceId": {"videoId": "abc123XYZ"},
                        }
                    },
                    {
                        "snippet": {
                            "title": "Deleted video",
                            "resourceId": {"videoId": "del999"},
                        }
                    },
                ]
            },
        )

    ch = {"handle": "@tvkcambodia", "name": "TVK Cambodia", "official": True, "lang": "km"}
    items = youtube_reader.fetch_channel_videos(ch, "fake-yt-key", http_get=fake_get)
    assert len(items) == 1
    assert items[0]["link"] == "https://www.youtube.com/watch?v=abc123XYZ"
    assert items[0]["source"] == "TVK Cambodia"
    assert items[0]["domain"] == "youtube.com"
    assert items[0]["official"] is True
    assert items[0]["ts"] is not None
    assert len(calls) == 2

    # Lần gọi thứ 2 dùng lại playlist cache, chỉ tốn 1 request playlistItems
    items2 = youtube_reader.fetch_channel_videos(ch, "fake-yt-key", http_get=fake_get)
    assert len(items2) == 1
    assert len(calls) == 3


def test_bot_fetch_youtube_discovery_and_skips_youtube_fulltext(monkeypatch):
    monkeypatch.setattr(bot, "YOUTUBE_API_KEY", "yt-test-key")
    bot._feed_cache.pop("youtube:cambodia", None)
    bot.STATE["health"].pop("youtube:cambodia", None)
    sample = [{
        "id": "yt1",
        "title": "Cambodia infrastructure news",
        "desc": "Video summary",
        "link": "https://www.youtube.com/watch?v=vid1",
        "real_link": "https://www.youtube.com/watch?v=vid1",
        "source": "TVK Cambodia",
        "domain": "youtube.com",
        "ts": 1_700_000_000.0,
    }]
    monkeypatch.setattr(youtube_reader, "fetch_all_youtube_news", lambda *_a, **_k: sample)
    got = bot.fetch_youtube_discovery("youtube:cambodia")
    assert got == sample
    assert bot.fetch_article_text_skipped_for_youtube(sample[0]) if hasattr(bot, "fetch_article_text_skipped_for_youtube") else bot._fetch_article_text(sample[0]) == ""


def test_global_discovery_includes_youtube_only_when_key_configured(monkeypatch):
    monkeypatch.setattr(bot, "YOUTUBE_API_KEY", "")
    assert "youtube:cambodia" not in bot.global_discovery_urls("campuchia")
    monkeypatch.setattr(bot, "YOUTUBE_API_KEY", "yt-key-123")
    assert "youtube:cambodia" in bot.global_discovery_urls("campuchia")

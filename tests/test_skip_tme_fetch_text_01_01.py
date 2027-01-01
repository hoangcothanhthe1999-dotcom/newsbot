from unittest.mock import MagicMock

import bot


def test_fetch_text_skips_telegram_links_and_keeps_desc_for_summarize(monkeypatch):
    called = []
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.url = "https://t.me/khmertimesbreakingnews/101608"
    fake_resp.headers = {"Content-Type": "text/html; charset=utf-8"}
    fake_resp.content = (
        b"<html><body><p>If you have Telegram, you can view and join Khmer Times Breaking News "
        b"right away. Download Telegram to access channels and posts.</p></body></html>"
    )
    fake_resp.text = fake_resp.content.decode("utf-8")

    def fake_get(url, **kw):
        called.append(url)
        return fake_resp

    monkeypatch.setattr(bot, "FETCH_FULLTEXT", 1)
    monkeypatch.setattr(bot, "robots_allows", lambda url: True)
    monkeypatch.setattr(bot, "robots_get", fake_get)
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "_summary_cache_title", {})

    tg_item = {
        "id": "tg_w19",
        "source": "Khmer Times Breaking News",
        "title": "ACU reaches over 2,000 in anti-graft drive",
        "link": "https://t.me/khmertimesbreakingnews/101608",
        "real_link": "https://t.me/khmertimesbreakingnews/101608",
        "desc": (
            "More than 2,000 teachers and students from 14 Phnom Penh high schools joined "
            "a month-long exhibition and study visit organised by the Anti-Corruption Unit."
        ),
    }
    assert bot.fetch_text(tg_item) == ""
    assert called == []

    tg_alt = {
        "id": "tg_alt",
        "source": "AKP News",
        "title": "Fuel price notice",
        "link": "https://telegram.me/TheAKP/126164",
        "real_link": "https://telegram.me/TheAKP/126164",
        "desc": "-សាំង = ៤ ០៥០ រៀល/លីត្រ -ម៉ាស៊ូត = ៤ ២៥០ រៀល/លីត្រ",
    }
    assert bot.fetch_text(tg_alt) == ""
    assert called == []

    prompts = []
    monkeypatch.setattr(bot, "gemini", lambda p: prompts.append(p) or '[{"i":1,"summary":"ok","hot":2}]')
    monkeypatch.setattr(bot, "save_state", lambda *a, **kw: None)
    bot.summarize([tg_item])
    assert len(prompts) == 1
    assert "teachers and students" in prompts[0]
    assert "If you have Telegram" not in prompts[0]


def test_fetch_text_still_fetches_normal_news_article(monkeypatch):
    called = []
    article_body = (
        "Phnom Penh: Cambodia plans to complete the draft press law in 2027 "
        "after a survey showed threats against journalists fell from 37.7% to 29.6%."
    )
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.url = "https://postkhmer.com/national/news/959404"
    fake_resp.headers = {"Content-Type": "text/html; charset=utf-8"}
    fake_resp.content = f"<html><body><article><p>{article_body}</p></article></body></html>".encode()
    fake_resp.text = fake_resp.content.decode("utf-8")

    def fake_get(url, **kw):
        called.append(url)
        return fake_resp

    monkeypatch.setattr(bot, "FETCH_FULLTEXT", 1)
    monkeypatch.setattr(bot, "robots_allows", lambda url: True)
    monkeypatch.setattr(bot, "robots_get", fake_get)

    web_item = {
        "id": "web_w0",
        "source": "Post Khmer",
        "title": "Cambodia plans press law draft in 2027",
        "link": "https://postkhmer.com/national/news/959404",
        "real_link": "https://postkhmer.com/national/news/959404",
        "desc": "short",
    }
    text = bot.fetch_text(web_item)
    assert called == ["https://postkhmer.com/national/news/959404"]
    assert "37.7%" in text

"""Test offline cho các sửa lỗi audit bảo mật 22/11/2026 (không gọi mạng thật)."""
import datetime as dt
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_TOKEN = "123456:FAKE-TOKEN_abcDEF"
SENT = []   # các tin bot "gửi" trong test (send() được thay bằng hàm ghi lại)


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))   # test không được ghi state.json thật
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["owner"] = "111"
    mod.STATE["users"] = {}
    mod._DENIED_AT.clear()
    SENT.clear()
    monkeypatch.setattr(mod, "send", lambda cid, text, *a, **k: SENT.append((cid, text)))
    yield mod
    sys.path.remove(ROOT)


def msg(uid, text="/start", chat_type="private", cid=None):
    return {"from": {"id": uid, "first_name": "X"}, "chat": {"id": cid or uid, "type": chat_type}, "text": text}


def test_scrub_removes_token(bot):
    err = f"Max retries exceeded with url: /bot{FAKE_TOKEN}/getUpdates (Caused by ...)"
    out = bot._scrub_tg(err)
    assert FAKE_TOKEN not in out and "FAKE-TOKEN" not in out


def test_scrub_removes_unknown_token_shape(bot):
    out = bot._scrub_tg("url: /bot999999:OTHER-secret_x/sendMessage")
    assert "OTHER" not in out


def test_group_chat_ignored_even_for_owner(bot):
    bot.handle_message(msg(111, chat_type="group", cid=-100))
    assert SENT == []
    assert "-100" not in bot.STATE["chats"]


def test_stranger_gets_short_refusal_and_owner_not_messaged(bot):
    bot.handle_message(msg(222))
    assert [c for c, _ in SENT] == [222]
    assert bot.STATE["requests"] == {}


def test_stranger_refusal_rate_limited(bot):
    bot.handle_message(msg(222))
    bot.handle_message(msg(222))
    assert len(SENT) == 1


def test_owner_still_served(bot):
    bot.handle_message(msg(111, "/tat"))
    assert SENT and bot.STATE["chats"]["111"]["paused"] is True


def test_temporary_watch_topic_can_be_added_listed_and_stopped(bot, monkeypatch):
    monkeypatch.setattr(bot, "ensure_cambodia_preset", lambda *_a, **_kw: None)
    bot.handle_message(msg(111, "Theo dõi diễn tập Rồng Vàng"))
    cs = bot.chat_state("111")
    assert cs["watch_topics"] == ["diễn tập Rồng Vàng"]
    assert cs["paused"] is False

    cs["pending"]["queued"] = {
        "item": {"id": "queued"},
        "tags": ["👁 diễn tập Rồng Vàng"],
    }
    cs["init"]["w:diễn tập Rồng Vàng"] = True
    cs["translation_pending"]["queued"] = {
        "item": {"id": "queued"},
        "tags": ["👁 diễn tập Rồng Vàng", "campuchia"],
    }
    bot.handle_message(msg(111, "/dangtheodoi"))
    bot.handle_message(msg(111, "/ngungtheodoi@newsbot Diễn tập Rồng Vàng"))

    assert cs["watch_topics"] == []
    assert "w:diễn tập Rồng Vàng" not in cs["init"]
    assert cs["pending"] == {}
    assert cs["translation_pending"]["queued"]["tags"] == ["campuchia"]
    assert any("Chủ đề đang theo dõi tạm thời" in text for _, text in SENT)
    assert any("Đã ngừng theo dõi" in text for _, text in SENT)


def test_watch_only_chat_fetches_and_delivers_matching_items(bot, monkeypatch):
    cs = bot.chat_state("111")
    cs.update({
        "topics": [],
        "keywords": [],
        "watch_topics": ["diễn tập Rồng Vàng"],
        "scope": {"vn": True, "intl": False},
        "summary": False,
    })
    now = bot.time.time()
    item = {
        "id": "dragon-gold-exercise",
        "title": "Diễn tập Rồng Vàng bắt đầu tại Campuchia",
        "desc": "Cuộc diễn tập kéo dài nhiều ngày.",
        "ts": now,
        "vn": True,
        "official": True,
    }
    delivered = []
    monkeypatch.setattr(bot, "fetch_many", lambda _urls: {"rss:test": [item]})
    monkeypatch.setattr(bot, "filter_new", lambda _cs, _c, entries, _now: entries)
    monkeypatch.setattr(bot, "shadow_observe", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot, "should_defer_to_morning", lambda _now: False)
    monkeypatch.setattr(
        bot, "deliver",
        lambda _cid, _cs, _config, entries, _now, **_kwargs: delivered.extend(entries),
    )

    bot.run_cycle()

    assert len(delivered) == 1
    assert delivered[0][0]["id"] == item["id"]
    assert delivered[0][1] == {"👁 diễn tập Rồng Vàng"}


def test_no_owner_claim_on_actions(bot, monkeypatch):
    bot.STATE["owner"] = None
    monkeypatch.setattr(bot, "IS_ACTIONS", True)
    assert bot.allowed(333) is False
    assert bot.STATE["owner"] is None


def test_owner_claim_still_works_locally(bot, monkeypatch):
    """Chạy local: chỉ /start trong chat riêng (claim=True) mới nhận quyền chủ; tin nhắn khác không tự nhận."""
    bot.STATE["owner"] = None
    monkeypatch.setattr(bot, "IS_ACTIONS", False)
    monkeypatch.setattr(bot, "ALLOWED_USERS", set())
    monkeypatch.delenv("TELEGRAM_OWNER_ID", raising=False)
    assert bot.allowed(333) is False
    assert bot.STATE["owner"] is None
    assert bot.allowed(333, claim=True) is True
    assert bot.STATE["owner"] == "333"



def test_asean_news_rss_replaces_unparseable_homepage(bot):
    url = "https://asean.org/category/news/feed/"
    matching = [source for source in bot.OFFICIAL_SITES if "asean.org" in source.get("url", "")]
    assert len(matching) == 1
    assert matching[0]["url"] == url


def test_foreign_official_asean_feed_requires_cambodia_and_topic_relevance(bot):
    relevant = {
        "id": "asean-cambodia-border",
        "title": "ASEAN discusses Cambodia-Thailand border management and trade",
        "desc": "The meeting reviewed border security and cross-border trade cooperation.",
        "domain": "asean.org",
        "source": "ASEAN Secretariat",
        "official": False,
    }
    unrelated = {
        "id": "asean-laos-event",
        "title": "ASEAN Secretary-General meets Laos social welfare minister",
        "desc": "The meeting discussed a domestic social welfare programme in Laos.",
        "domain": "asean.org",
        "source": "ASEAN Secretariat",
        "official": False,
    }
    assert bot.item_tier(relevant) == 1
    assert bot.fallback_ok(relevant) is True
    assert bot.fallback_ok(unrelated) is False
def test_health_report_includes_failed_proxy_sources(bot, monkeypatch):
    class FixedDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 17, 0, tzinfo=tz)

    sent = []
    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append((cid, text)))
    bot.STATE["hr_day"] = ""
    bot.STATE["health"] = {"px:ADB": {"fail": 3}}

    bot.health_report()

    assert sent
    assert "Nguồn: 0/1 đọc được." in sent[0][1]
    assert "Đang hỏng: ADB." in sent[0][1]



def test_health_report_counts_src_and_proxy_failures_separately(bot, monkeypatch):
    class FixedDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 17, 0, tzinfo=tz)

    sent = []
    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append((cid, text)))
    bot.STATE["hr_day"] = ""
    bot.STATE["health"] = {
        "src:https://example.com/": {"fail": 3},
        "px:bar": {"fail": 2},
        "px:baz": {"fail": 3},
    }
    monkeypatch.setitem(bot.SRC_NAMES, "src:https://example.com/", "Example")

    bot.health_report()

    assert "Nguồn: 1/3 đọc được." in sent[0][1]
    assert "Đang hỏng: Example, baz." in sent[0][1]


def test_health_report_prefers_registered_name_for_proxy_source(bot, monkeypatch):
    class FixedDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 17, 0, tzinfo=tz)

    sent = []
    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append((cid, text)))
    monkeypatch.setitem(bot.SRC_NAMES, "px:custom_key", "Custom Proxy Name")
    bot.STATE["hr_day"] = ""
    bot.STATE["health"] = {"px:custom_key": {"fail": 3}}

    bot.health_report()

    assert "Đang hỏng: Custom Proxy Name." in sent[0][1]


def test_health_report_uses_proxy_fallback_label_for_empty_proxy_key(bot, monkeypatch):
    class FixedDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 17, 0, tzinfo=tz)

    sent = []
    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append((cid, text)))
    bot.STATE["hr_day"] = ""
    bot.STATE["health"] = {"px:": {"fail": 3}}

    bot.health_report()

    assert "Đang hỏng: proxy." in sent[0][1]



def test_configured_telegram_channel_is_reported_when_no_reader_exists(bot, monkeypatch):
    bot.STATE["channels"] = [{"u": "news"}]
    bot.STATE["health"].clear()
    bot.SESSION_STATS["src"].clear()
    bot._feed_cache.clear()
    monkeypatch.setattr(bot, "tg_reader", None)
    monkeypatch.setattr(bot, "web_reader", None)

    assert bot.channel_urls() == ["tgch:news"]
    assert bot.fetch_channel("news") == []
    assert bot.health("tgch:news")["fail"] == 1
    assert bot.SESSION_STATS["src"]["tgch:news"]["fail"] == 1


def test_health_report_includes_failed_telegram_channels(bot, monkeypatch):
    class FixedDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 17, 0, tzinfo=tz)

    sent = []
    monkeypatch.setattr(bot, "datetime", FixedDateTime)
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append((cid, text)))
    bot.STATE["hr_day"] = ""
    bot.STATE["health"] = {"tgch:news": {"fail": 3}}

    bot.health_report()

    assert "Nguồn: 0/1 đọc được." in sent[0][1]
    assert "Đang hỏng: @news." in sent[0][1]


def test_nation_thailand_direct_category_source_is_registered_without_official_bypass(bot):
    url = "https://www.nationthailand.com/category/news"
    assert any(source.get("url") == url for source in bot.OFFICIAL_SITES)
    story = {
        "id": "nation-thailand-border-story",
        "title": "Cambodia-Thailand border security talks resume",
        "desc": "Officials discuss the border and ceasefire.",
        "domain": "nationthailand.com",
        "source": "The Nation Thailand",
        "official": False,
    }
    assert bot.trusted("nationthailand.com") is True
    assert bot.item_tier(story) == 3  # mainstream Thai media is not mislabeled as an official source
    assert bot.fallback_ok(story) is True


def test_nation_thailand_unrelated_local_story_does_not_pass_fallback(bot):
    story = {
        "id": "nation-thailand-local-story",
        "title": "Thailand announces a routine local tourism event",
        "desc": "Local travel promotion and festival schedule.",
        "domain": "nationthailand.com",
        "source": "The Nation Thailand",
        "official": False,
    }
    assert bot.fallback_ok(story) is False


def test_fetch_source_reports_rss_endpoint_failure_and_keeps_parent_cache(bot, monkeypatch):
    home = "https://example.com/"
    endpoint = "https://example.com/feed.xml"
    cached = [{"id": "old", "title": "Cached item", "link": "https://example.com/old"}]
    bot._feed_cache.clear()
    bot._feed_cache["src:" + home] = {"items": cached, "at": 0}
    bot.SESSION_STATS["src"].clear()
    bot.STATE["health"].clear()
    monkeypatch.setattr(bot, "public_url_ok", lambda _u: True)
    monkeypatch.setattr(bot, "robots_allows", lambda *_a, **_kw: True)
    monkeypatch.setattr(bot, "resolve_source", lambda *a, **k: {"type": "rss", "url": endpoint})

    def failed_feed(url):
        bot.mark_fail(url, "HTTP 503")
        return []

    monkeypatch.setattr(bot, "fetch_feed", failed_feed)
    out = bot.fetch_source(home)

    assert out == cached
    assert bot.health("src:" + home)["fail"] == 1
    assert bot.SESSION_STATS["src"]["src:" + home]["fail"] == 1
    assert bot.SESSION_STATS["src"]["src:" + home]["ok"] == 0


def test_fetch_source_accepts_valid_empty_rss_feed(bot, monkeypatch):
    home = "https://example.com/"
    endpoint = "https://example.com/feed.xml"
    bot._feed_cache.clear()
    bot.SESSION_STATS["src"].clear()
    bot.STATE["health"].clear()
    monkeypatch.setattr(bot, "robots_allows", lambda *_a, **_kw: True)
    monkeypatch.setattr(bot, "resolve_source", lambda *a, **k: {"type": "rss", "url": endpoint})

    def valid_empty_feed(url):
        bot.mark_ok(url)  # fetch_feed marks a valid RSS response (including zero entries) healthy
        return []

    monkeypatch.setattr(bot, "fetch_feed", valid_empty_feed)
    assert bot.fetch_source(home) == []
    assert bot.health("src:" + home)["fail"] == 0
    assert bot.SESSION_STATS["src"]["src:" + home]["ok"] == 1
    assert bot.SESSION_STATS["src"]["src:" + home]["fail"] == 0


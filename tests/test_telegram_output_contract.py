import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


def test_single_item_uses_title_source_and_original_link(bot, monkeypatch):
    item = {
        "id": "item-1",
        "title": "Original Khmer headline",
        "link": "https://news.google.com/rss/articles/example",
        "real_link": "https://example.com/story?a=1&b=2",
        "source": "Fresh News",
        "ts": 1795442400,
        "desc": "Cambodia Thailand border development",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: True)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    rendered = bot.fmt_item(item, {"campuchia"}, True)
    assert rendered == (
        "[Biên giới] Tiêu đề tiếng Việt\n"
        "Nguồn: Báo Fresh News\n"
        "https://example.com/story?a=1&amp;b=2"
    )


def test_official_source_keeps_its_institution_name_without_press_prefix(bot, monkeypatch):
    item = {
        "id": "official-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.gov.kh/story",
        "source": "Bộ Ngoại giao",
        "ts": 1795442400,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 1)
    assert bot.fmt_item(item, set(), False) == (
        "Tiêu đề tiếng Việt\n"
        "Nguồn: Bộ Ngoại giao\n"
        "https://example.gov.kh/story"
    )


def test_press_source_with_existing_bao_prefix_is_not_duplicated(bot, monkeypatch):
    item = {
        "id": "prefixed-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/prefixed",
        "source": "Báo Fresh News",
        "ts": 1795442400,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    assert "Nguồn: Báo Fresh News" in bot.fmt_item(item, set(), False)


@pytest.mark.parametrize("source", ["Hãng tin Reuters", "News Agency X"])
def test_news_agency_prefix_is_not_duplicated(bot, monkeypatch, source):
    item = {
        "id": "agency-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/agency",
        "source": source,
        "ts": 1795442400,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    assert f"Nguồn: {source}" in bot.fmt_item(item, set(), False)


@pytest.mark.parametrize("timestamp", [None, "", "not-a-timestamp", 1e100])
def test_invalid_rss_timestamp_is_not_rendered_as_publisher_time(bot, monkeypatch, timestamp):
    item = {
        "id": "bad-time",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/bad-time",
        "source": "Fresh News",
        "published_at": timestamp,
        "ts": timestamp,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    rendered = bot.fmt_item(item, set(), False)
    assert "🕒 Đăng tin:" not in rendered
    assert "không rõ giờ" not in rendered


def test_missing_publisher_page_time_is_not_filled_from_bot_timestamp(bot, monkeypatch):
    item = {
        "id": "missing-time",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/missing-time",
        "source": "Fresh News",
        "ts": 1795442400,
        "published_at": 1795442400,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    rendered = bot.fmt_item(item, set(), False)
    assert "🕒 Đăng tin:" not in rendered
    assert "Nguồn: Báo Fresh News" in rendered


def test_night_batch_uses_same_format_with_moon_at_the_start(bot, monkeypatch):
    item = {
        "id": "night-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/night",
        "source": "Fresh News",
        "ts": 1795442400,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    rendered = bot.format_item_batch([(item, set())], night=True)[0]
    assert rendered == (
        "🌙 Tiêu đề tiếng Việt\n"
        "Nguồn: Báo Fresh News\n"
        "https://example.com/night"
    )


def test_batch_messages_use_the_same_title_source_link_contract(bot, monkeypatch):
    items = [
        ({"id": "1", "title": "Tiêu đề thứ nhất", "link": "https://a.example/1",
          "real_link": "https://a.example/1", "source": "Source A", "ts": 1795442400,
          "desc": "border Cambodia Thailand"}, {"campuchia"}),
        ({"id": "2", "title": "Tiêu đề thứ hai", "link": "https://b.example/2",
          "real_link": "https://b.example/2", "source": "Source B", "ts": 1795442400,
          "desc": "ordinary policy"}, {"campuchia"}),
    ]
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    chunks = bot.format_item_batch(items)
    assert chunks == [
        (
            "[Biên giới] Tiêu đề tiếng Việt\nNguồn: Báo Source A\nhttps://a.example/1\n\n"
            "Tiêu đề tiếng Việt\nNguồn: Báo Source B\nhttps://b.example/2"
        )
    ]


def test_publisher_page_time_is_next_to_source_and_summary_is_rendered(bot, monkeypatch):
    from datetime import datetime

    published = datetime(2026, 11, 23, 13, 5, tzinfo=bot.VN_TZ).timestamp()
    item = {
        "id": "rich-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/rich",
        "real_link": "https://akp.gov.kh/rich",
        "domain": "akp.gov.kh",
        "source": "AKP",
        "published_at": published,
        "publisher_published_at": published,
        "publisher_time_checked": True,
        "ts": published,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {
        "title_vi": "Tiêu đề tiếng Việt",
        "summary": "Chính phủ công bố số liệu mới. Cơ quan chức năng nêu kế hoạch triển khai.",
    })
    monkeypatch.setattr(bot, "item_tier", lambda _item: 1)
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    rendered = bot.fmt_item(item, set(), True)
    assert rendered.splitlines()[0] == "Tiêu đề tiếng Việt"
    assert rendered.splitlines()[1] == "Nguồn: AKP 🕒 Đăng tin: 23/11/2026, 13:05 (giờ Campuchia)"
    assert "📝 Tóm tắt: Chính phủ công bố số liệu mới." in rendered
    assert "🕒 Thời gian đăng:" not in rendered


def test_rss_time_without_publisher_page_verification_is_not_rendered(bot, monkeypatch):
    item = {
        "id": "rss-only",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/rss-only",
        "source": "AKP",
        "published_at": 1795442400,
        "published_raw": "2026-11-23T13:05:00+07:00",
        "time_basis": "source",
        "ts": 1795442400,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "item_tier", lambda _item: 1)
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    rendered = bot.fmt_item(item, set(), False)
    assert rendered == "Tiêu đề tiếng Việt\nNguồn: AKP\nhttps://example.com/rss-only"


def test_unknown_commands_do_not_change_pause_state(bot, monkeypatch):
    chat_state = {"paused": False}
    sent = []
    monkeypatch.setattr(bot, "allowed", lambda _uid: True)
    monkeypatch.setattr(bot, "chat_state", lambda _cid: chat_state)
    monkeypatch.setattr(bot, "ensure_cambodia_preset", lambda *_a, **_kw: None)
    monkeypatch.setattr(bot, "send", lambda _cid, text, *_a, **_kw: sent.append(text))

    def message(command):
        return {
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 123},
            "text": command,
        }

    bot.handle_message(message("/pause"))
    bot.handle_message(message("/resume"))
    bot.handle_message(message("/help"))
    assert chat_state["paused"] is False

    bot.handle_message(message("/tat"))
    assert chat_state["paused"] is True
    bot.handle_message(message("/bat"))
    assert chat_state["paused"] is False
    assert any("Lệnh chưa được nhận diện" in text for text in sent)


def test_profile_exposes_bot_commands_and_project_description(bot, monkeypatch):
    calls = []

    def fake_tg(method, **kwargs):
        calls.append((method, kwargs))
        if method == "getMyName":
            return {"name": bot.BOT_NAME}
        return {}

    monkeypatch.setattr(bot, "tg", fake_tg)
    bot.setup_profile()

    commands = next(kwargs["commands"] for method, kwargs in calls if method == "setMyCommands")
    assert [command["command"] for command in commands] == [
        "tat", "bat", "theodoi", "ngungtheodoi", "dangtheodoi", "hoi",
    ]

    short_description = next(
        kwargs["short_description"] for method, kwargs in calls if method == "setMyShortDescription"
    )
    description = next(
        kwargs["description"] for method, kwargs in calls if method == "setMyDescription"
    )
    assert "tiêu đề và link gốc" in short_description
    assert "tiêu đề và link gốc" in description
    assert "AI tóm tắt" not in description
    assert "/theodoi <chủ đề>" in description

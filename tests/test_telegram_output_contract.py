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
    monkeypatch.setattr(mod, "short_ago", lambda _ts: "3p trước")
    yield mod
    sys.path.remove(ROOT)


def test_single_item_includes_time_source_title_and_original_link(bot, monkeypatch):
    from datetime import datetime

    item = {
        "id": "item-1",
        "title": "Original Khmer headline",
        "link": "https://news.google.com/rss/articles/example",
        "real_link": "https://example.com/story?a=1&b=2",
        "source": "Fresh News",
        "ts": datetime(2026, 11, 23, 13, 0, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "Cambodia Thailand border development",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Ti\u00eau \u0111\u1ec1 ti\u1ebfng Vi\u1ec7t"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: True)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)

    rendered = bot.fmt_item(item, {"campuchia"}, True)

    assert rendered == (
        "[Bi\u00ean gi\u1edbi] 13h00 (3p trước) B\u00e1o Fresh News \u0111\u0103ng tin: "
        "Ti\u00eau \u0111\u1ec1 ti\u1ebfng Vi\u1ec7t\n"
        "https://example.com/story?a=1&amp;b=2"
    )


def test_official_source_keeps_its_institution_name_without_press_prefix(bot, monkeypatch):
    from datetime import datetime

    item = {
        "id": "official-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.gov.kh/story",
        "source": "B\u1ed9 Ngo\u1ea1i giao",
        "ts": datetime(2026, 11, 23, 13, 5, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 1)

    assert bot.fmt_item(item, set(), False) == (
        "13h05 (3p trước) B\u1ed9 Ngo\u1ea1i giao \u0111\u0103ng tin: Tiêu đề tiếng Việt\n"
        "https://example.gov.kh/story"
    )



def test_press_source_with_existing_bao_prefix_is_not_duplicated(bot, monkeypatch):
    from datetime import datetime

    item = {
        "id": "prefixed-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/prefixed",
        "source": "B\u00e1o Fresh News",
        "ts": datetime(2026, 11, 23, 13, 10, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)

    assert bot.fmt_item(item, set(), False).startswith(
        "13h10 (3p trước) B\u00e1o Fresh News \u0111\u0103ng tin: "
    )


@pytest.mark.parametrize("source", ["H\u00e3ng tin Reuters", "News Agency X"])
def test_news_agency_prefix_is_not_duplicated(bot, monkeypatch, source):
    from datetime import datetime

    item = {
        "id": "agency-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/agency",
        "source": source,
        "ts": datetime(2026, 11, 23, 13, 20, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)

    assert bot.fmt_item(item, set(), False).startswith(
        f"13h20 (3p trước) {source} \u0111\u0103ng tin: "
    )


@pytest.mark.parametrize("timestamp", [None, "", "not-a-timestamp", 1e100])
def test_invalid_publication_timestamp_uses_safe_fallback(bot, monkeypatch, timestamp):
    item = {
        "id": "bad-time",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/bad-time",
        "source": "Fresh News",
        "ts": timestamp,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)

    assert bot.fmt_item(item, set(), False).startswith(
        "kh\u00f4ng r\u00f5 gi\u1edd B\u00e1o Fresh News \u0111\u0103ng tin: "
    )


def test_missing_publication_timestamp_uses_safe_fallback(bot, monkeypatch):
    item = {
        "id": "missing-time",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/missing-time",
        "source": "Fresh News",
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)

    assert bot.fmt_item(item, set(), False).startswith(
        "kh\u00f4ng r\u00f5 gi\u1edd B\u00e1o Fresh News \u0111\u0103ng tin: "
    )


def test_night_batch_uses_same_format_with_moon_at_the_start(bot, monkeypatch):
    from datetime import datetime

    item = {
        "id": "night-1",
        "title": "Tiêu đề tiếng Việt",
        "link": "https://example.com/night",
        "source": "Fresh News",
        "ts": datetime(2026, 11, 23, 23, 15, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)

    rendered = bot.format_item_batch([(item, set())], night=True)[0]

    assert rendered == (
        "\U0001f319 23h15 (3p trước) B\u00e1o Fresh News \u0111\u0103ng tin: Tiêu đề tiếng Việt\n"
        "https://example.com/night"
    )


def test_batch_messages_use_the_same_time_source_title_link_contract(bot, monkeypatch):
    from datetime import datetime

    published = datetime(2026, 11, 23, 13, 0, tzinfo=bot.VN_TZ).timestamp()
    items = [
        ({"id": "1", "title": "Tiêu đề thứ nhất", "link": "https://a.example/1",
          "real_link": "https://a.example/1", "source": "Source A", "ts": published,
          "desc": "border Cambodia Thailand"}, {"campuchia"}),
        ({"id": "2", "title": "Tiêu đề thứ hai", "link": "https://b.example/2",
          "real_link": "https://b.example/2", "source": "Source B", "ts": published,
          "desc": "ordinary policy"}, {"campuchia"}),
    ]
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Tiêu đề tiếng Việt"})
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)

    chunks = bot.format_item_batch(items)

    assert chunks == [
        (
            "[Bi\u00ean gi\u1edbi] 13h00 (3p trước) B\u00e1o Source A \u0111\u0103ng tin: Tiêu đề tiếng Việt\nhttps://a.example/1\n\n"
            "13h00 (3p trước) B\u00e1o Source B \u0111\u0103ng tin: Tiêu đề tiếng Việt\nhttps://b.example/2"
        )
    ]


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
        "tat", "bat", "theodoi", "ngungtheodoi", "dangtheodoi",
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



def test_source_publication_time_and_summary_are_rendered(bot, monkeypatch):
    from datetime import datetime
    published = datetime(2026, 11, 23, 13, 5, tzinfo=bot.VN_TZ).timestamp()
    item = {"id": "rich-1", "title": "Tiêu đề tiếng Việt", "link": "https://example.com/rich",
            "source": "AKP", "published_at": published, "ts": published, "desc": ""}
    monkeypatch.setattr(bot, "item_info", lambda _item: {
        "title_vi": "Tiêu đề tiếng Việt",
        "summary": "Chính phủ công bố số liệu mới. Cơ quan chức năng nêu kế hoạch triển khai.",
    })
    monkeypatch.setattr(bot, "item_tier", lambda _item: 1)
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    rendered = bot.fmt_item(item, set(), True)
    assert "🕒 Thời gian đăng: 23/11/2026 13h05 (giờ VN)" in rendered
    assert "📝 Tóm tắt: Chính phủ công bố số liệu mới." in rendered

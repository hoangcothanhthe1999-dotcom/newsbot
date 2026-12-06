import importlib
import time

bot = importlib.import_module("bot")


KHMER_KIRIPOST_HEADLINE = (
    "BREAKING៖ លោក ហ៊ុន ម៉ាណែត បញ្ជាឱ្យអន្តរាគមន៍សង្គ្រោះពលរដ្ឋកម្ពុជាដែល"
    "ត្រូវបានបង្ខំឱ្យចូលរួមក្នុងសង្គ្រាមនៅអ៊ុយក្រែន"
)


def _item(item_id: str, title: str, official: bool = False) -> dict:
    now = time.time()
    return {
        "id": item_id,
        "title": title,
        "desc": "",
        "ts": now - 60,
        "link": f"https://t.me/kiripostkhmer/{item_id}",
        "source": "Kiripost Khmer",
        "domain": "t.me",
        "official": official,
        "vn": False,
        "gnews": False,
    }


def _isolate_topic_collection(monkeypatch):
    monkeypatch.setattr(bot, "topic_feeds", lambda _key: [])
    monkeypatch.setattr(bot, "topic_gnews", lambda _key, intl=True: [])
    monkeypatch.setattr(bot, "global_discovery_urls", lambda _key: [])
    monkeypatch.setattr(bot, "cambodia_channel_urls", lambda: ["tgch:kiripostkhmer"])


def test_cambodia_topic_includes_khmer_press_channel_story(monkeypatch):
    _isolate_topic_collection(monkeypatch)
    item = _item("6808", KHMER_KIRIPOST_HEADLINE)

    result = bot.collect_topic(
        "campuchia",
        {"tgch:kiripostkhmer": [item]},
        time.time(),
        max_age=6 * 3600,
    )

    assert [row["id"] for row in result] == ["6808"]


def test_cambodia_topic_keeps_official_channel_items_for_ai_review(monkeypatch):
    _isolate_topic_collection(monkeypatch)
    item = _item("official-1", "សេចក្តីជូនដំណឹងថ្មី", official=True)

    result = bot.collect_topic(
        "campuchia",
        {"tgch:kiripostkhmer": [item]},
        time.time(),
        max_age=6 * 3600,
    )

    assert [row["id"] for row in result] == ["official-1"]


def test_cambodia_topic_filters_irrelevant_nonofficial_channel_items(monkeypatch):
    _isolate_topic_collection(monkeypatch)
    item = _item("irrelevant-1", "ពិធីបុណ្យសិល្បៈក្នុងស្រុក")

    result = bot.collect_topic(
        "campuchia",
        {"tgch:kiripostkhmer": [item]},
        time.time(),
        max_age=6 * 3600,
    )

    assert result == []


def test_chat_urls_polls_cambodia_channels_without_keyword_subscription(monkeypatch):
    monkeypatch.setattr(bot, "eff_topics", lambda _chat: ["campuchia"])
    monkeypatch.setattr(bot, "topic_urls", lambda _key, _intl: [])
    monkeypatch.setattr(bot, "cambodia_channel_urls", lambda: ["tgch:kiripostkhmer"])
    monkeypatch.setattr(bot, "custom_source_urls", lambda _chat: [])

    chat = {
        "topics": ["campuchia"],
        "keywords": [],
        "scope": {"intl": True},
        "sources": [],
    }

    assert bot.chat_urls(chat) == ["tgch:kiripostkhmer"]


def test_cambodia_channel_urls_include_only_enabled_default_channels(monkeypatch):
    monkeypatch.setattr(
        bot,
        "DEFAULT_CHANNELS",
        [{"u": "kiripostkhmer"}, {"u": "modgovkhm"}],
    )
    monkeypatch.setattr(
        bot,
        "STATE",
        {
            "channels": [
                {"u": "kiripostkhmer"},
                {"u": "modgovkhm", "disabled": True},
                {"u": "custom_unrelated_channel"},
            ]
        },
    )

    assert bot.cambodia_channel_urls() == ["tgch:kiripostkhmer"]

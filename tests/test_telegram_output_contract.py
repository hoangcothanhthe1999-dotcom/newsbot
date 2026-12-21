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
        "[Biên giới] 13h00 (3p trước) Báo Fresh News đăng tin: "
        "Tiêu đề tiếng Việt\n\n"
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
        "13h05 (3p trước) Bộ Ngoại giao đăng tin: Tiêu đề tiếng Việt\n\n"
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
        "13h10 (3p trước) Báo Fresh News đăng tin: "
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
        f"13h20 (3p trước) {source} đăng tin: "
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
        "không rõ giờ Báo Fresh News đăng tin: "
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
        "không rõ giờ Báo Fresh News đăng tin: "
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
        "\U0001f319 23h15 (3p trước) Báo Fresh News đăng tin: Tiêu đề tiếng Việt\n\n"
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
            "[Biên giới] 13h00 (3p trước) Báo Source A đăng tin: Tiêu đề tiếng Việt\n\nhttps://a.example/1\n\n"
            "13h00 (3p trước) Báo Source B đăng tin: Tiêu đề tiếng Việt\n\nhttps://b.example/2"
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
    assert rendered == (
        "13h05 (3p trước) AKP đăng tin: Tiêu đề tiếng Việt\n\n"
        "📰 Tóm tắt: Chính phủ công bố số liệu mới. Cơ quan chức năng nêu kế hoạch triển khai.\n\n"
        "https://example.com/rich"
    )
    assert "Thời gian đăng:" not in rendered
    assert "CHƯA PHÂN LOẠI" not in rendered


@pytest.mark.parametrize("category", [
    "NGOẠI GIAO",
    "CHÍNH TRỊ",
    "QUỐC PHÒNG",
    "AN NINH",
    "KINH TẾ - THƯƠNG MẠI",
    "XÃ HỘI",
    "PHÁP LUẬT",
    "HẠ TẦNG - GIAO THÔNG",
])
def test_new_format_renders_ai_category_summary_and_link(bot, monkeypatch, category):
    from datetime import datetime

    published = datetime(2026, 12, 13, 10, 50, tzinfo=bot.VN_TZ).timestamp()
    item = {
        "id": f"cat-{category}",
        "title": "Original headline",
        "link": "https://example.com/news-1",
        "source": "AKP",
        "ts": published,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {
        "title_vi": "Thủ tướng Campuchia hội đàm song phương",
        "summary": "Ngày 13/12/2026, hai bên trao đổi về hợp tác song phương với 3 thỏa thuận được ký kết.",
        "category": category,
    })
    monkeypatch.setattr(bot, "item_tier", lambda _item: 1)
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)

    rendered = bot.fmt_item(item, set(), True)
    assert rendered == (
        f"{category}\n\n"
        "10h50 (3p trước) AKP đăng tin: Thủ tướng Campuchia hội đàm song phương\n\n"
        "📰 Tóm tắt: Ngày 13/12/2026, hai bên trao đổi về hợp tác song phương với 3 thỏa thuận được ký kết.\n\n"
        "https://example.com/news-1"
    )


def test_missing_or_ambiguous_category_never_guesses_by_keywords(bot, monkeypatch):
    from datetime import datetime

    published = datetime(2026, 12, 13, 8, 30, tzinfo=bot.VN_TZ).timestamp()
    item = {
        "id": "no-guess-1",
        "title": "Quân đội tập trận và ký kết ngoại giao",
        "link": "https://example.com/no-guess",
        "source": "Fresh News",
        "ts": published,
        "desc": "Quốc phòng quân đội tập trận hải quân",
    }
    monkeypatch.setattr(bot, "item_info", lambda _item: {
        "title_vi": "Quân đội tập trận và ký kết ngoại giao",
        "summary": "Nội dung bài viết nhắc tới nhiều mảng.",
        "category": "Lĩnh vực không xác định",
    })
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)

    rendered = bot.fmt_item(item, set(), True)
    assert rendered.startswith("8h30 (3p trước) Báo Fresh News đăng tin: ")
    assert "CHƯA PHÂN LOẠI" not in rendered


def test_summarize_extracts_category_without_extra_ai_calls(bot, monkeypatch):
    import json

    calls = []
    bot._summary_cache.clear()
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "fetch_text", lambda _it: "Nội dung chi tiết đủ dài để tóm tắt chính xác về kim ngạch xuất khẩu đạt 12,5 tỷ USD trong tháng 11/2026.")

    def fake_gemini(prompt):
        calls.append(prompt)
        return json.dumps([{
            "i": 1,
            "summary": "Trong tháng 11/2026, kim ngạch xuất khẩu đạt 12,5 tỷ USD.",
            "hot": 4,
            "title_vi": "",
            "category": "KINH TẾ - THƯƠNG MẠI",
        }])

    monkeypatch.setattr(bot, "gemini", fake_gemini)
    item = {
        "id": "sum-cat-1",
        "source": "Khmer Times",
        "title": "Xuất khẩu Campuchia đạt 12,5 tỷ USD",
        "link": "https://example.com/econ",
        "ts": 1765600000.0,
        "desc": "",
    }
    bot.summarize([item])

    assert len(calls) == 1
    assert "Ngày đăng bài:" in calls[0]
    assert bot._summary_cache["sum-cat-1"]["category"] == "KINH TẾ - THƯƠNG MẠI"
    assert "12,5 tỷ USD" in bot._summary_cache["sum-cat-1"]["summary"]


def test_legacy_pending_summary_edit_without_category_still_updates(bot, monkeypatch):
    import json
    from datetime import datetime

    bot._summary_cache.clear()
    bot._pending_sum.clear()
    item = {
        "id": "legacy-edit-1",
        "source": "AKP",
        "title": "Tiêu đề tiếng Việt",
        "title_vi": "Tiêu đề tiếng Việt",
        "link": "https://example.com/legacy",
        "ts": datetime(2026, 12, 13, 9, 15, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "",
    }
    bot._pending_sum.append({
        "cid": "123",
        "mid": 55,
        "it": item,
        "tags": ["campuchia"],
        "tries": 0,
        "at": 9999999999.0,
    })
    edited = []
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "fetch_text", lambda _it: "Ngày 13/12/2026, Quốc hội tổ chức phiên họp xem xét dự luật mới với đầy đủ nội dung chi tiết.")
    monkeypatch.setattr(bot, "gemini", lambda _prompt: json.dumps([{
        "i": 1,
        "summary": "Ngày 13/12/2026, Quốc hội tổ chức phiên họp xem xét dự luật mới.",
        "hot": 3,
        "title_vi": "",
    }]))
    monkeypatch.setattr(bot, "news_target", lambda _cid: "-100123")
    monkeypatch.setattr(bot, "edit", lambda to, mid, text, kb=None: edited.append((to, mid, text)) or True)
    monkeypatch.setattr(bot, "store_item", lambda *_a, **_k: None)

    bot.process_pending_summaries()

    assert len(edited) == 1
    assert edited[0][0] == "-100123"
    assert edited[0][2].startswith("9h15 (3p trước) Báo AKP đăng tin: Tiêu đề tiếng Việt")
    assert "CHƯA PHÂN LOẠI" not in edited[0][2]
    assert "📰 Tóm tắt: Ngày 13/12/2026, Quốc hội tổ chức phiên họp xem xét dự luật mới." in edited[0][2]


def test_single_paragraph_telegram_post_populates_desc_for_summarize(bot, monkeypatch):
    import json

    long_post = (
        "Vào ngày 12 tháng 12 năm 2026, Tổng cục Xuất nhập cảnh Campuchia (GDI) đã tổ chức "
        "lễ bàn giao nhiệm vụ và triển khai công tác kiểm soát xuất nhập cảnh tại cửa khẩu."
    )
    monkeypatch.setattr(bot, "web_reader", type("WR", (), {
        "fetch": staticmethod(lambda _u, _n: [{
            "id": 31555,
            "channel": "GDI",
            "text": long_post,
            "url": "https://t.me/GDIOfficial/31555",
            "ts": 1765610400.0,
            "published_raw": "2026-12-13T07:20:00+00:00",
            "photo": None,
        }])
    })())
    monkeypatch.setattr(bot, "tg_reader", None)
    monkeypatch.setattr(bot, "mark_ok", lambda *_a, **_k: None)
    monkeypatch.setitem(bot.STATE, "channels", [{"u": "GDIOfficial", "title": "Tổng cục Xuất nhập cảnh Campuchia (GDI)", "official": True}])
    items = bot.fetch_channel("GDIOfficial")
    assert len(items) == 1
    assert len(items[0]["desc"]) >= 80

    bot._summary_cache.clear()
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "FETCH_FULLTEXT", 0)
    monkeypatch.setattr(bot, "gemini", lambda _prompt: json.dumps([{
        "i": 1,
        "summary": "Vào ngày 12/12/2026, Tổng cục Xuất nhập cảnh Campuchia (GDI) tổ chức lễ bàn giao nhiệm vụ.",
        "hot": 3,
        "title_vi": "Tổng cục Xuất nhập cảnh Campuchia tổ chức lễ bàn giao nhiệm vụ",
        "category": "AN NINH",
    }]))
    bot.summarize(items)
    assert bot._summary_cache[items[0]["id"]]["category"] == "AN NINH"
    assert "12/12/2026" in bot._summary_cache[items[0]["id"]]["summary"]


def test_render_includes_comment_when_present_and_omits_when_empty(bot, monkeypatch):
    from datetime import datetime

    published = datetime(2026, 12, 13, 14, 20, tzinfo=bot.VN_TZ).timestamp()
    item = {
        "id": "comment-render-1",
        "title": "ADB duyệt khoản vay 30 triệu USD cho Campuchia",
        "link": "https://example.com/adb-loan",
        "source": "AKP",
        "ts": published,
        "desc": "",
    }
    monkeypatch.setattr(bot, "item_tier", lambda _item: 1)
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)

    monkeypatch.setattr(bot, "item_info", lambda _item: {
        "title_vi": "ADB duyệt khoản vay 30 triệu USD cho Campuchia",
        "summary": "Ngày 13/12/2026, ADB phê duyệt khoản vay 30 triệu USD nâng cấp lưới điện.",
        "comment": "Đây là khoản tài trợ thứ 4 của ADB cho Campuchia trong tháng.",
        "category": "KINH TẾ - THƯƠNG MẠI",
    })
    with_comment = bot.fmt_item(item, set(), True)
    assert with_comment == (
        "KINH TẾ - THƯƠNG MẠI\n\n"
        "14h20 (3p trước) AKP đăng tin: ADB duyệt khoản vay 30 triệu USD cho Campuchia\n\n"
        "📰 Tóm tắt: Ngày 13/12/2026, ADB phê duyệt khoản vay 30 triệu USD nâng cấp lưới điện.\n\n"
        "💡 Nhận xét: Đây là khoản tài trợ thứ 4 của ADB cho Campuchia trong tháng.\n\n"
        "https://example.com/adb-loan"
    )

    monkeypatch.setattr(bot, "item_info", lambda _item: {
        "title_vi": "ADB duyệt khoản vay 30 triệu USD cho Campuchia",
        "summary": "Ngày 13/12/2026, ADB phê duyệt khoản vay 30 triệu USD nâng cấp lưới điện.",
        "comment": "",
        "category": "KINH TẾ - THƯƠNG MẠI",
    })
    without_comment = bot.fmt_item(item, set(), True)
    assert "📰 Tóm tắt:" in without_comment
    assert "💡 Nhận xét:" not in without_comment


def test_summarize_uses_stored_history_and_caches_comment(bot, monkeypatch):
    import json
    import time

    bot._summary_cache.clear()
    now = time.time()
    bot.STATE["items"] = {
        "old-adb-1": {
            "id": "old-adb-1",
            "title": "ADB lends Cambodia 50M USD for roads",
            "title_vi": "ADB cho Campuchia vay 50 triệu USD làm đường",
            "summary": "ADB phê duyệt khoản vay 50 triệu USD nâng cấp quốc lộ tại Campuchia.",
            "category": "KINH TẾ - THƯƠNG MẠI",
            "ts": now - 5 * 86400,
        },
        "unrelated-1": {
            "id": "unrelated-1",
            "title": "Giải bóng đá khu vực khai mạc",
            "title_vi": "Giải bóng đá khu vực khai mạc",
            "summary": "Đội tuyển trẻ thi đấu trận mở màn.",
            "category": "XÃ HỘI",
            "ts": now - 2 * 86400,
        },
    }
    prompts = []
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(
        bot,
        "fetch_text",
        lambda _it: "Ngày 13/12/2026, ADB tiếp tục công bố khoản vay ưu đãi 30 triệu USD cho Campuchia để phát triển lưới điện nông thôn.",
    )

    def fake_gemini(prompt):
        prompts.append(prompt)
        return json.dumps([{
            "i": 1,
            "summary": "Ngày 13/12/2026, ADB công bố khoản vay 30 triệu USD cho Campuchia phát triển lưới điện.",
            "comment": "Khoản vay này nối tiếp gói 50 triệu USD làm đường cách đây vài ngày, cho thấy ADB đang đẩy mạnh giải ngân hạ tầng tại Campuchia.",
            "hot": 4,
            "title_vi": "",
            "category": "KINH TẾ - THƯƠNG MẠI",
        }])

    monkeypatch.setattr(bot, "gemini", fake_gemini)
    item = {
        "id": "new-adb-2",
        "source": "AKP",
        "title": "ADB cho Campuchia vay 30 triệu USD phát triển lưới điện",
        "link": "https://example.com/adb-2",
        "ts": now,
        "desc": "",
    }
    bot.summarize([item])

    assert len(prompts) == 1
    assert "ADB cho Campuchia vay 50 triệu USD làm đường" in prompts[0]
    assert "Giải bóng đá khu vực khai mạc" not in prompts[0]
    cached = bot._summary_cache["new-adb-2"]
    assert "nối tiếp gói 50 triệu USD" in cached["comment"]
    bot.store_item(item)
    assert bot.STATE["items"]["new-adb-2"]["comment"] == cached["comment"]


def test_summarize_strips_invented_pub_date_when_source_has_no_date(bot, monkeypatch):
    import json
    from datetime import datetime

    bot._summary_cache.clear()
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(
        bot,
        "fetch_text",
        lambda _it: (
            "Campuchia dự kiến chi 300 triệu USD mua xe tăng và UAV ANTD.VN - "
            "Chủ tịch Thượng viện Hun Sen cho biết Campuchia đang thúc đẩy kế hoạch phân bổ "
            "300 triệu USD mua sắm xe tăng, UAV, đạn dược và các khí tài quân sự khác nhằm chuẩn bị cho những tình huống cấp bách."
        ),
    )
    monkeypatch.setattr(
        bot,
        "gemini",
        lambda _prompt: json.dumps([{
            "i": 1,
            "summary": "Vào ngày 19/12/2026, Chủ tịch Thượng viện Campuchia Hun Sen cho biết nước này dự kiến chi 300 triệu USD để mua sắm xe tăng, UAV, đạn dược và các khí tài quân sự nhằm chuẩn bị cho tình huống cấp bách.",
            "hot": 4,
            "title_vi": "",
            "category": "QUỐC PHÒNG",
        }]),
    )
    item = {
        "id": "antd-no-date-1",
        "source": "anninhthudo.vn",
        "title": "Campuchia dự kiến chi 300 triệu USD mua xe tăng và UAV",
        "link": "https://www.anninhthudo.vn/campuchia-du-kien-chi-300-trieu-usd-mua-xe-tang-va-uav-post678339.antd",
        "ts": datetime(2026, 12, 19, 19, 56, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "",
    }
    bot.summarize([item])

    summary = bot._summary_cache["antd-no-date-1"]["summary"]
    assert "19/12/2026" not in summary
    assert summary.startswith("Chủ tịch Thượng viện Campuchia Hun Sen cho biết")


def test_summarize_keeps_pub_date_when_source_has_relative_time(bot, monkeypatch):
    import json
    from datetime import datetime

    bot._summary_cache.clear()
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(
        bot,
        "fetch_text",
        lambda _it: (
            "Bộ Quốc phòng Campuchia hôm nay công bố kế hoạch mua sắm thiết bị rà phá bom mìn "
            "phục vụ công tác nhân đạo dọc biên giới trong năm tới."
        ),
    )
    monkeypatch.setattr(
        bot,
        "gemini",
        lambda _prompt: json.dumps([{
            "i": 1,
            "summary": "Vào ngày 19/12/2026, Bộ Quốc phòng Campuchia công bố kế hoạch mua sắm thiết bị rà phá bom mìn dọc biên giới.",
            "hot": 3,
            "title_vi": "",
            "category": "QUỐC PHÒNG",
        }]),
    )
    item = {
        "id": "rel-time-1",
        "source": "AKP",
        "title": "Bộ Quốc phòng công bố kế hoạch mua sắm thiết bị rà phá bom mìn",
        "link": "https://example.com/demining",
        "ts": datetime(2026, 12, 19, 15, 0, tzinfo=bot.VN_TZ).timestamp(),
        "desc": "",
    }
    bot.summarize([item])

    summary = bot._summary_cache["rel-time-1"]["summary"]
    assert summary.startswith("Vào ngày 19/12/2026, Bộ Quốc phòng Campuchia")

"""Test bất biến hợp đồng Telegram đã duyệt: tiêu đề, nguồn, giờ đăng trang gốc, sự kiện, tóm tắt, link.

Không hiển thị giờ tương đối từ ts/RSS như thể đó là giờ cơ quan đăng.
Giờ đăng chỉ xuất hiện cạnh nguồn khi được xác minh từ metadata của trang bài gốc.
"""
import importlib
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VN = timezone(timedelta(hours=7))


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
    monkeypatch.setattr(mod, "item_info", lambda it: {"title_vi": f"Tiêu đề {it['id']}"})
    yield mod
    sys.path.remove(ROOT)


def _item(i, source="Fresh News"):
    return {
        "id": f"inv-{i}",
        "title": f"Headline {i}",
        "link": f"https://news.google.com/rss/articles/{i}",
        "real_link": f"https://publisher.example/story/{i}",
        "source": source,
        "domain": "publisher.example",
        "ts": datetime(2026, 11, 23, 5, 30, tzinfo=VN).timestamp(),
        "desc": "",
    }


@pytest.mark.parametrize("border", [False, True])
def test_press_item_has_title_source_and_original_link(bot, monkeypatch, border):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: border)
    text = bot.fmt_item(_item(1), {"campuchia"}, True)
    mark = "[Biên giới] " if border else ""
    assert text == (
        f"{mark}Tiêu đề inv-1\n"
        "Nguồn: Báo Fresh News\n"
        "https://publisher.example/story/1"
    )


def test_official_source_keeps_its_name(bot, monkeypatch):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 1)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    text = bot.fmt_item(_item(2, "AKP"), {"campuchia"}, True)
    assert text == "Tiêu đề inv-2\nNguồn: AKP\nhttps://publisher.example/story/2"


def test_missing_publisher_page_time_does_not_use_rss_or_discovery_time(bot, monkeypatch):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    it = _item(3)
    it["published_at"] = it["ts"]
    it["published_raw"] = "2026-11-23T05:30:00+07:00"
    text = bot.fmt_item(it, set(), True)
    assert "🕒 Đăng tin:" not in text
    assert "05h30" not in text and "ngày trước" not in text
    assert "Nguồn: Báo Fresh News" in text


def test_verified_publisher_time_is_rendered_next_to_source(bot, monkeypatch):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 1)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    it = _item(4, "AKP")
    it["real_link"] = "https://akp.gov.kh/story/4"
    it["publisher_published_at"] = datetime(2026, 11, 23, 13, 5, tzinfo=VN).timestamp()
    text = bot.fmt_item(it, set(), False)
    assert text.splitlines() == [
        "Tiêu đề inv-4",
        "Nguồn: AKP 🕒 Đăng tin: 23/11/2026, 13:05 (giờ Campuchia)",
        "https://akp.gov.kh/story/4",
    ]


@pytest.mark.parametrize("night", [False, True])
def test_batch_keeps_title_source_link_and_moon_rule(bot, monkeypatch, night):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    chunks = bot.format_item_batch([(_item(1), set()), (_item(2), set())], night=night)
    assert len(chunks) == 1
    moon = "🌙 " if night else ""
    for n, block in enumerate(chunks[0].split("\n\n"), 1):
        assert block == (
            f"{moon}Tiêu đề inv-{n}\n"
            "Nguồn: Báo Fresh News\n"
            f"https://publisher.example/story/{n}"
        )

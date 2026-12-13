"""Test bất biến hợp đồng Telegram của Boss: mỗi tin phải có LĨNH VỰC + GIỜ ĐĂNG + NGUỒN + TÓM TẮT + LINK.

Hợp đồng mới:
<LĨNH VỰC>\n\n[Biên giới] ?H h MM (Xp trước) <nguồn> đăng tin: <tiêu đề>[\n\nTóm tắt: <nội dung>]\n\n<link gốc>.
Nguồn báo thường có tiền tố "Báo "; nguồn tier 1 (cơ quan chính thức) giữ tên gốc.
Tin đêm (16:00–06:00) có thêm "🌙 " đầu dòng đầu tiên.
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
    monkeypatch.setattr(mod, "short_ago", lambda _ts: "3p trước")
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
def test_press_item_has_time_source_title_link(bot, monkeypatch, border):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: border)
    text = bot.fmt_item(_item(1), {"campuchia"}, True)
    mark = "[Biên giới] " if border else ""
    assert text == (
        "CHƯA PHÂN LOẠI\n\n"
        f"{mark}5h30 (3p trước) Báo Fresh News đăng tin: Tiêu đề inv-1\n\n"
        "Tóm tắt: Chưa đủ thông tin để tóm tắt.\n\n"
        "https://publisher.example/story/1"
    )


def test_official_source_keeps_its_name(bot, monkeypatch):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 1)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    text = bot.fmt_item(_item(2, "AKP"), {"campuchia"}, True)
    assert text.startswith(
        "CHƯA PHÂN LOẠI\n\n5h30 (3p trước) AKP đăng tin: Tiêu đề inv-2\n\n"
    )


def test_missing_time_does_not_crash(bot, monkeypatch):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    it = _item(3)
    del it["ts"]
    assert "đăng tin: Tiêu đề inv-3" in bot.fmt_item(it, set(), True)


@pytest.mark.parametrize("night", [False, True])
def test_batch_keeps_time_and_source_day_and_night(bot, monkeypatch, night):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: False)
    chunks = bot.format_item_batch([(_item(1), set()), (_item(2), set())], night=night)
    assert len(chunks) == 1
    moon = "🌙 " if night else ""
    expected = "\n\n".join(
        f"{moon}CHƯA PHÂN LOẠI\n\n"
        f"5h30 (3p trước) Báo Fresh News đăng tin: Tiêu đề inv-{n}\n\n"
        f"https://publisher.example/story/{n}"
        for n in (1, 2)
    )
    assert chunks[0] == expected

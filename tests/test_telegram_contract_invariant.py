"""Test bất biến hợp đồng Telegram của Boss — KHÔNG sửa để hợp thức hóa định dạng mới.

Hợp đồng: mỗi tin chỉ gồm tiêu đề + link gốc; tin biên giới có tiền tố "[Biên giới] ";
tin đêm (16:00–06:00) có tiền tố "🌙 ". Không giờ đăng, không tên nguồn, không chữ "đăng tin".
Muốn đổi hợp đồng: cần quyết định của Boss ghi trong mô tả PR, và sửa tệp này trong PR riêng.
"""
import importlib
import os
import re
import sys
from datetime import datetime

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HHMM = re.compile(r"\b\d{1,2}:\d{2}\b")
FORBIDDEN = ("đăng tin", "Báo ", "Hãng tin ", "News agency ", "không rõ giờ", "Nguồn không xác định")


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
    monkeypatch.setattr(mod, "item_info", lambda _it: {})
    yield mod
    sys.path.remove(ROOT)


def _item(i, tier_source="Fresh News"):
    return {
        "id": f"inv-{i}",
        "title": f"Headline {i}",
        "link": f"https://news.google.com/rss/articles/{i}",
        "real_link": f"https://publisher.example/story/{i}",
        "source": tier_source,
        "domain": "publisher.example",
        "ts": datetime(2026, 11, 23, 23, 45, tzinfo=timezone_vn()).timestamp(),
        "desc": "",
    }


def timezone_vn():
    from datetime import timedelta, timezone
    return timezone(timedelta(hours=7))


def _assert_contract(text, title, link, prefix=""):
    assert text == f"{prefix}{title}\n{link}"
    assert not HHMM.search(text), text
    for word in FORBIDDEN:
        assert word not in text, (word, text)
    assert "Fresh News" not in text and "publisher.example/" not in text.split("\n")[0]


@pytest.mark.parametrize("tier", [1, 2, 3])
@pytest.mark.parametrize("border", [False, True])
def test_single_item_is_title_plus_original_link_only(bot, monkeypatch, tier, border):
    monkeypatch.setattr(bot, "item_tier", lambda _it: tier)
    monkeypatch.setattr(bot, "is_border_news", lambda _it: border)
    it = _item(tier)
    text = bot.fmt_item(it, {"campuchia"}, True)
    _assert_contract(text, it["title"], it["real_link"], "[Biên giới] " if border else "")


@pytest.mark.parametrize("night", [False, True])
def test_batch_keeps_same_contract_day_and_night(bot, monkeypatch, night):
    monkeypatch.setattr(bot, "item_tier", lambda _it: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda it: it["id"] == "inv-1")
    entries = [(_item(1), {"campuchia"}), (_item(2), {"campuchia"})]
    chunks = bot.format_item_batch(entries, night=night)
    assert len(chunks) == 1
    blocks = chunks[0].split("\n\n")
    moon = "🌙 " if night else ""
    _assert_contract(blocks[0], "Headline 1", "https://publisher.example/story/1", moon + "[Biên giới] ")
    _assert_contract(blocks[1], "Headline 2", "https://publisher.example/story/2", moon)

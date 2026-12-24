"""22/12 (sửa gốc): tin nào chưa qua cửa kiểm cuối thì hàm gửi từ chối; nhánh lỗi giữ tin thay vì cho qua."""
import ast
import re
import time
from pathlib import Path

import pytest

import bot

CID = "4242"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    bot._send_permits.clear()


def _it(i):
    return {"id": str(i), "title": f"Tin {i}", "link": f"https://x.kh/{i}", "source": "Báo A", "ts": time.time()}


def test_send_news_refuses_items_without_permit(monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "send", lambda *a, **k: sent.append(a) or {"message_id": 1})
    good, bad = (_it(1), set()), (_it(2), set())
    bot._grant_send_permits(CID, [good], time.time())
    assert bot.send_news("-1", CID, "x", [good]) and len(sent) == 1
    assert bot.send_news("-1", CID, "x", [good, bad]) is None
    assert bot.send_news("-1", CID, "x", []) is None
    assert bot.send_news("-1", "khác", "x", [good]) is None and len(sent) == 1


def test_every_function_that_records_a_sent_item_uses_send_news():
    """Hàm nào ghi store_item (đánh dấu đã gửi tin) phải phát qua send_news và không gọi thẳng send()."""
    tree = ast.parse(Path(bot.__file__).read_text(encoding="utf-8"))
    top = [n for n in tree.body if isinstance(n, ast.FunctionDef)]

    def called(fn):
        return {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    senders = {f.name for f in top if {"store_item", "complete_send_claim"} <= called(f)}
    assert senders == {"deliver", "_deliver_deferred_impl", "_send_batch_groups"}
    for f in top:
        if f.name in senders:
            assert "send_news" in called(f) and "send" not in called(f), f.name
    granters = {f.name for f in top if "_grant_send_permits" in called(f)}
    assert granters == {"_screen_and_permit"}
    assert {f.name for f in top if "_screen_and_permit" in called(f)} == {"deliver", "_deliver_deferred_impl"}


def test_no_failure_branch_lets_items_through():
    src = Path(bot.__file__).read_text(encoding="utf-8")
    body = src[src.index("def _pre_send_screen("):src.index("def _ai_dedupe_morning_batch")]
    assert "gửi như thường" not in body
    assert len(re.findall(r"except Exception", body)) == len(re.findall(r"_DEDUPE_HOLD_IDS\.update", body))


def test_item_without_id_never_gets_a_permit(monkeypatch):
    monkeypatch.setattr(bot, "send", lambda *a, **k: {"message_id": 1})
    entry = ({**_it(1), "id": ""}, set())
    bot._grant_send_permits(CID, [entry], time.time())
    assert not bot._send_permits and bot.send_news("-1", CID, "x", [entry]) is None

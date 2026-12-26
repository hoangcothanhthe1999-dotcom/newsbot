import importlib
import os
import sys
from datetime import datetime

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _legacy_morning_format(monkeypatch):
    """Các kiểm thử này đo cách xả tin đêm cũ (MORNING_DIGEST=0); bản tin sáng gom: tests/test_morning_digest.py."""
    monkeypatch.setenv("MORNING_DIGEST", "0")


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
    def translate_for_test(items):
        for item in items:
            item["title_vi"] = "Campuchia ra mắt nền tảng y tế số"
        return {item["id"] for item in items}
    monkeypatch.setattr(mod, "translate_titles", translate_for_test)
    yield mod
    sys.path.remove(ROOT)


def local_ts(bot, hour, minute):
    return datetime(2026, 12, 7, hour, minute, tzinfo=bot.VN_TZ).timestamp()


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (15, 59, False),
        (16, 0, False),
        (20, 59, False),
        (21, 0, True),
        (23, 59, True),
        (0, 0, True),
        (5, 59, True),
        (6, 0, False),
        (12, 0, False),
    ],
)
def test_after_hours_discoveries_are_queued_until_0600(bot, hour, minute, expected):
    assert bot.should_defer_to_morning(local_ts(bot, hour, minute)) is expected


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (5, 59, False),
        (6, 0, True),
        (6, 1, True),
        (16, 0, True),
        (20, 59, True),
        (21, 0, False),
    ],
)
def test_morning_queue_release_window(bot, hour, minute, expected):
    assert bot.should_release_morning_queue(local_ts(bot, hour, minute)) is expected


def sample_item(bot, item_id="night-1"):
    return {
        "id": item_id,
        "title": "Cambodia border development",
        "link": "https://example.com/story",
        "real_link": "https://example.com/story",
        "source": "Example News",
        "ts": local_ts(bot, 22, 20),
        "desc": "Cambodia Thailand border",
    }


def test_queue_is_persistent_and_pending_items_are_not_queued_twice(bot):
    cs = {"sent": {}, "pending": {}}
    item = sample_item(bot)
    entries = [(item, {"campuchia"})]

    assert bot.queue_deferred_entries(cs, entries, local_ts(bot, 18, 0)) == 1
    assert bot.queue_deferred_entries(cs, entries, local_ts(bot, 19, 0)) == 0

    pending = bot.pending_entries(cs)
    assert len(pending) == 1
    assert pending[0][0]["id"] == item["id"]
    assert pending[0][1] == {"campuchia"}


def test_successful_morning_delivery_clears_queue_and_marks_items_sent(bot, monkeypatch):
    monkeypatch.setattr(bot, "item_info", lambda _item: {"title_vi": "Campuchia ra mắt nền tảng y tế số"})
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    sent_messages = []
    stored = []
    monkeypatch.setattr(
        bot, "send",
        lambda _target, message, **kwargs: sent_messages.append((message, kwargs)) or {"message_id": 7},
    )
    monkeypatch.setattr(bot, "store_item", lambda item, cid, tags: stored.append(item["id"]))
    monkeypatch.setattr(bot, "trace", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot, "summarize", lambda _items: None)

    cs = {"_id": "123", "sent": {}, "titles": [], "pending": {}}
    item = sample_item(bot)
    bot.queue_deferred_entries(cs, [(item, {"campuchia"})], local_ts(bot, 18, 0))
    expected_message = bot.format_item_batch_groups_marked(
        [(item, {"campuchia"})], night=True, want_summary=True
    )[0][0]
    assert expected_message.startswith("\U0001f319 ")
    old_sent_count = bot.SESSION_STATS["sent"]
    try:
        bot.deliver_deferred("123", cs, bot.pending_entries(cs), local_ts(bot, 6, 4))
        assert sent_messages == [(expected_message, {"silent": True})]
        assert cs["pending"] == {}
        assert item["id"] in cs["sent"]
        assert stored == [item["id"]]
        assert bot.SESSION_STATS["sent"] == old_sent_count + 1
    finally:
        bot.SESSION_STATS["sent"] = old_sent_count


def test_failed_morning_delivery_keeps_item_queued_for_retry(bot, monkeypatch):
    monkeypatch.setattr(bot, "send", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot, "trace", lambda *_args, **_kwargs: None)
    cs = {"_id": "123", "sent": {}, "titles": [], "pending": {}}
    item = sample_item(bot, "failed-night-1")
    bot.queue_deferred_entries(cs, [(item, {"campuchia"})], local_ts(bot, 18, 0))

    bot.deliver_deferred("123", cs, bot.pending_entries(cs), local_ts(bot, 6, 4))

    assert item["id"] in cs["pending"]
    assert item["id"] not in cs["sent"]



def test_pending_chat_is_added_for_morning_release_even_without_new_items(bot, monkeypatch):
    cs = {"pending": {"night-1": {"item": sample_item(bot), "tags": ["campuchia"]}}}
    monkeypatch.setattr(bot, "chat_state", lambda cid: cs)
    plan = {}
    active = {"123": {"summary": False, "hot_only": False}}

    result = bot.include_pending_chats_for_morning_release(
        plan, active, local_ts(bot, 6, 4)
    )

    assert result == {"123": []}


def test_pending_chat_is_not_added_before_morning_release(bot, monkeypatch):
    cs = {"pending": {"night-1": {"item": sample_item(bot), "tags": ["campuchia"]}}}
    monkeypatch.setattr(bot, "chat_state", lambda cid: cs)
    plan = {}
    active = {"123": {"summary": False, "hot_only": False}}

    result = bot.include_pending_chats_for_morning_release(
        plan, active, local_ts(bot, 5, 59)
    )

    assert result == {}


def test_pending_queue_is_released_at_start_of_day_window(bot, monkeypatch):
    cs = {"pending": {"night-1": {"item": sample_item(bot), "tags": ["campuchia"]}}}
    delivered = []
    monkeypatch.setattr(bot, "chat_state", lambda cid: cs)
    monkeypatch.setattr(
        bot, "deliver_deferred",
        lambda cid, state, entries, now, **_kwargs: delivered.append((cid, len(entries), now)),
    )

    bot.release_pending_queues({"123": {"summary": False}}, local_ts(bot, 5, 59))
    assert delivered == []

    bot.release_pending_queues({"123": {"summary": False}}, local_ts(bot, 6, 0))
    assert delivered == [("123", 1, local_ts(bot, 6, 0))]


def test_morning_release_marks_night_items_and_uses_vietnamese_title(bot, monkeypatch):
    """Lỗi 09/12 6h05: tin từ hàng đợi bị gửi không có 🌙 và không dịch tiêu đề."""
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "trace", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "store_item", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (list(entries), []))
    def translate_for_test(items):
        for it in items:
            it["title_vi"] = "Tiêu đề tiếng Việt " + it["id"]
        return {it["id"] for it in items}

    monkeypatch.setattr(bot, "translate_titles", translate_for_test)
    sent = []
    monkeypatch.setattr(bot, "send", lambda _to, message, **_k: sent.append(message) or {"message_id": 1})

    cs = {"_id": "123", "sent": {}, "titles": [], "pending": {}}
    late, early = sample_item(bot, "late"), sample_item(bot, "early")
    late["ts"], early["ts"] = local_ts(bot, 23, 16), local_ts(bot, 21, 1)
    late["title"], late["link"], late["real_link"] = "Late title", "https://example.com/late", "https://example.com/late"
    early["title"], early["link"], early["real_link"] = "Early title", "https://example.com/early", "https://example.com/early"
    bot.queue_deferred_entries(cs, [(late, {"c"}), (early, {"c"})], local_ts(bot, 23, 20))
    bot.deliver_deferred("123", cs, bot.pending_entries(cs), local_ts(bot, 6, 5))
    text = "\n".join(sent)
    lines = [ln for ln in text.splitlines() if "đăng tin:" in ln]
    moon_lines = [ln for ln in text.splitlines() if ln.startswith("\U0001f319 ")]
    assert len(lines) == 2 and len(moon_lines) == 2
    assert "Tiêu đề tiếng Việt early" in lines[0] and "Tiêu đề tiếng Việt late" in lines[1]   # cũ -> mới
    assert "Late title" not in text and "Early title" not in text



def test_morning_release_marks_every_queued_item_with_moon_even_if_source_time_is_daytime(bot, monkeypatch):
    monkeypatch.setattr(bot, "item_tier", lambda _item: 2)
    monkeypatch.setattr(bot, "is_border_news", lambda _item: False)
    monkeypatch.setattr(bot, "trace", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "store_item", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (list(entries), []))
    monkeypatch.setattr(bot, "translate_titles", lambda items: ({it.update(title_vi="Tiêu đề tiếng Việt") or it["id"] for it in items}))
    sent = []
    monkeypatch.setattr(bot, "send", lambda _to, message, **_k: sent.append(message) or {"message_id": 9})
    cs = {"_id": "123", "sent": {}, "titles": [], "pending": {}, "summary": False}
    item = sample_item(bot, "published-daytime")
    item["ts"] = local_ts(bot, 14, 30)
    item["title"], item["link"], item["real_link"] = "Daytime source item", "https://example.com/daytime", "https://example.com/daytime"
    bot.queue_deferred_entries(cs, [(item, {"c"})], local_ts(bot, 23, 20))
    bot.deliver_deferred("123", cs, bot.pending_entries(cs), local_ts(bot, 6, 5))
    headers = [line for msg in sent for line in msg.splitlines() if "đăng tin:" in line]
    moon_lines = [line for msg in sent for line in msg.splitlines() if line.startswith("🌙 ")]
    assert len(headers) == 1
    assert len(moon_lines) == 1


@pytest.mark.parametrize(
    ("outcome", "hour", "expected"),
    [("dropped", 6, 1), ("held_for_ai", 6, 0), ("still_pending", 6, 0), ("sent", 6, 0), ("dropped", 9, 0)],
)
def test_bao_mot_dong_khi_hang_doi_dem_bi_loai_het(bot, monkeypatch, outcome, hour, expected):
    """26/12: 18 tin đêm bị loại hết, bot im nên tưởng chết."""
    cs = {"pending": {"night-1": {"item": sample_item(bot), "tags": ["campuchia"]}}}
    messages = []

    def deliver(cid, state, entries, now, **_kwargs):
        if outcome == "still_pending":
            return
        state["pending"].clear()
        if outcome == "held_for_ai":
            state["ai_review"] = {"night-1": {}}
        if outcome == "sent":
            state["morning_cap"] = {"day": "2026-12-07", "sent": 1}

    monkeypatch.setattr(bot, "chat_state", lambda cid: cs)
    monkeypatch.setattr(bot, "deliver_deferred", deliver)
    monkeypatch.setattr(bot, "news_target", lambda cid: "-100")
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: messages.append(text) or {"ok": True})
    active = {"123": {"summary": False}}

    bot.release_pending_queues(active, local_ts(bot, hour, 0))
    bot.release_pending_queues(active, local_ts(bot, hour, 1))

    assert messages == [bot.MORNING_EMPTY_NOTICE] * expected

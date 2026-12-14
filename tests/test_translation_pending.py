"""Tests for translation_pending TTL (24h queued_at / 48h effective_ts) and claim_send cleanup."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_TOKEN = "123456:FAKE-TOKEN_abcDEF"


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "NEWS_CHAT_ID", "-100123456")
    monkeypatch.setattr(mod, "annotate_events", lambda items: None)
    monkeypatch.setattr(mod, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    mod.STATE["chats"] = {}
    with mod._in_flight_lock:
        mod._in_flight.clear()
        mod._in_flight_titles.clear()
    mod._send_fail.clear()
    yield mod
    with mod._in_flight_lock:
        mod._in_flight.clear()
        mod._in_flight_titles.clear()
    mod._send_fail.clear()
    sys.path.remove(ROOT)


def _make_item(
    item_id: str,
    title: str,
    ts: float,
    effective_published_at: float | None = None,
    title_vi: str = "Tiêu đề tiếng Việt hợp lệ về Campuchia",
):
    item = {
        "id": item_id,
        "title": title,
        "title_vi": title_vi,
        "link": f"https://example.com/{item_id}",
        "source": "Example",
        "ts": ts,
        "desc": "",
        "vn": False,
    }
    if effective_published_at is not None:
        item["effective_published_at"] = effective_published_at
    return item


def _setup_chat(bot_mod, cid: str = "123"):
    cs = bot_mod.chat_state(cid)
    cs["topics"] = ["campuchia"]
    cs["summary"] = False
    return cs


def test_similar_title_48h_removes_from_translation_pending_in_deliver(bot_mod, monkeypatch):
    """Tin B trùng tiêu đề với tin A đã gửi phải bị xóa khỏi translation_pending và sau 49h không được gửi."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    monkeypatch.setattr(bot_mod, "translate_titles", lambda items: {str(it["id"]) for it in items})
    sent_calls = []
    monkeypatch.setattr(bot_mod, "send", lambda *a, **k: sent_calls.append(a) or {"message_id": 1})

    cs = _setup_chat(bot_mod, "123")
    item_a = _make_item("a-1", "Cambodia Central Bank raises policy rate today", now - 60)
    bot_mod.remember_sent(cs, item_a, now - 60)

    item_b = _make_item("b-1", "Cambodia Central Bank raises policy rate today", now - 30)
    cs["translation_pending"]["b-1"] = {"item": dict(item_b), "tags": ["campuchia"], "queued_at": now - 30}

    bot_mod.deliver("123", cs, {"summary": False}, [(item_b, {"campuchia"})], now)
    assert sent_calls == []
    assert "b-1" not in cs["translation_pending"]

    # Sau 49h kể từ lúc đăng, kể cả có khôi phục lại cũng không được gửi
    later = now + 49 * 3600
    monkeypatch.setattr(bot_mod.time, "time", lambda: later)
    plan = bot_mod.restore_translation_pending_entries({}, {"123": {"summary": False}})
    assert plan.get("123", []) == []


def test_similar_title_48h_removes_from_translation_pending_in_send_batch_groups(bot_mod, monkeypatch):
    """send_batch_groups cũng phải xóa tin khỏi translation_pending khi claim_send từ chối vì similar_title_48h."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    monkeypatch.setattr(bot_mod, "send", lambda *a, **k: {"message_id": 1})

    cs = _setup_chat(bot_mod, "123")
    item_a = _make_item("a-2", "Thailand and Cambodia hold border talks in Bangkok", now - 60)
    bot_mod.remember_sent(cs, item_a, now - 60)

    item_b = _make_item("b-2", "Thailand and Cambodia hold border talks in Bangkok", now - 30)
    cs["translation_pending"]["b-2"] = {"item": dict(item_b), "tags": ["campuchia"], "queued_at": now - 30}

    bot_mod.send_batch_groups(
        "-100123456", "123", cs, [(item_b, {"campuchia"})], now, False, "sent_overflow_list", "send_error"
    )
    assert "b-2" not in cs["translation_pending"]


def test_already_sent_and_send_failure_limit_remove_from_translation_pending(bot_mod, monkeypatch):
    """already_sent và send_failure_limit đều xóa tin khỏi translation_pending ở cả deliver() và send_batch_groups()."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    monkeypatch.setattr(bot_mod, "translate_titles", lambda items: {str(it["id"]) for it in items})
    monkeypatch.setattr(bot_mod, "send", lambda *a, **k: {"message_id": 1})

    cs = _setup_chat(bot_mod, "123")
    sent_item = _make_item("s-1", "Cambodia exports rice to Europe", now - 20)
    cs["sent"]["s-1"] = now - 10
    cs["translation_pending"]["s-1"] = {"item": dict(sent_item), "tags": ["campuchia"], "queued_at": now - 20}

    fail_item = _make_item("f-1", "Cambodia hydropower dam opens in Koh Kong", now - 20)
    bot_mod._send_fail[("123", "f-1")] = bot_mod.SEND_MAX_FAILS
    cs["translation_pending"]["f-1"] = {"item": dict(fail_item), "tags": ["campuchia"], "queued_at": now - 20}

    bot_mod.deliver("123", cs, {"summary": False}, [(sent_item, {"campuchia"}), (fail_item, {"campuchia"})], now)
    assert "s-1" not in cs["translation_pending"]
    assert "f-1" not in cs["translation_pending"]

    # Lặp lại cho send_batch_groups()
    cs["translation_pending"]["s-1"] = {"item": dict(sent_item), "tags": ["campuchia"], "queued_at": now - 20}
    cs["translation_pending"]["f-1"] = {"item": dict(fail_item), "tags": ["campuchia"], "queued_at": now - 20}
    bot_mod.send_batch_groups(
        "-100123456",
        "123",
        cs,
        [(sent_item, {"campuchia"}), (fail_item, {"campuchia"})],
        now,
        False,
        "sent_overflow_list",
        "send_error",
    )
    assert "s-1" not in cs["translation_pending"]
    assert "f-1" not in cs["translation_pending"]


def test_similar_title_in_flight_keeps_item_in_translation_pending(bot_mod, monkeypatch):
    """KHÔNG xóa khỏi translation_pending khi lý do từ chối là similar_title_in_flight."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    monkeypatch.setattr(bot_mod, "translate_titles", lambda items: {str(it["id"]) for it in items})
    monkeypatch.setattr(bot_mod, "send", lambda *a, **k: {"message_id": 1})

    cs = _setup_chat(bot_mod, "123")
    inflight_item = _make_item("if-1", "Phnom Penh port traffic rises sharply", now - 30)
    assert bot_mod.claim_send(cs, inflight_item) is True

    dup_item = _make_item("if-2", "Phnom Penh port traffic rises sharply", now - 10)
    cs["translation_pending"]["if-2"] = {"item": dict(dup_item), "tags": ["campuchia"], "queued_at": now - 10}

    bot_mod.deliver("123", cs, {"summary": False}, [(dup_item, {"campuchia"})], now)
    assert "if-2" in cs["translation_pending"]

    bot_mod.send_batch_groups(
        "-100123456", "123", cs, [(dup_item, {"campuchia"})], now, False, "sent_overflow_list", "send_error"
    )
    assert "if-2" in cs["translation_pending"]


def test_restore_translation_pending_expires_after_24h_queued_at(bot_mod, monkeypatch):
    """Quá 24h tính từ queued_at thì xóa khỏi hàng chờ và ghi trace lý do."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    traces = []
    monkeypatch.setattr(bot_mod, "trace", lambda *args, **kwargs: traces.append((args, kwargs)))

    cs = _setup_chat(bot_mod, "123")
    item = _make_item("q-old", "Cambodia trade surplus expands", now - 25 * 3600)
    cs["translation_pending"]["q-old"] = {
        "item": dict(item),
        "tags": ["campuchia"],
        "queued_at": now - 24 * 3600 - 10,
    }

    plan = bot_mod.restore_translation_pending_entries({}, {"123": {"summary": False}})
    assert plan.get("123", []) == []
    assert "q-old" not in cs["translation_pending"]
    assert any(args[:3] == ("queue", "dropped", "translation_pending_expired") for args, _ in traces)


def test_restore_translation_pending_expires_after_48h_effective_ts(bot_mod, monkeypatch):
    """Quá 48h tính từ giờ đăng (effective_ts) thì xóa khỏi hàng chờ và ghi trace lý do."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    traces = []
    monkeypatch.setattr(bot_mod, "trace", lambda *args, **kwargs: traces.append((args, kwargs)))

    cs = _setup_chat(bot_mod, "123")
    item = _make_item("pub-old", "Cambodia tourism rebounds", now - 10 * 3600, effective_published_at=now - 49 * 3600)
    cs["translation_pending"]["pub-old"] = {
        "item": dict(item),
        "tags": ["campuchia"],
        "queued_at": now - 2 * 3600,
    }

    plan = bot_mod.restore_translation_pending_entries({}, {"123": {"summary": False}})
    assert plan.get("123", []) == []
    assert "pub-old" not in cs["translation_pending"]
    assert any(args[:3] == ("queue", "dropped", "translation_pending_too_old") for args, _ in traces)


def test_restore_translation_pending_does_not_use_fresh(bot_mod, monkeypatch):
    """Không dùng fresh() cho tin khôi phục từ translation_pending (20h > MAX_AGE_HOURS nhưng < 48h vẫn giữ)."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    monkeypatch.setattr(bot_mod, "fresh", lambda *a, **k: pytest.fail("fresh() must not be called"))

    cs = _setup_chat(bot_mod, "123")
    item = _make_item("keep-20h", "Cambodia infrastructure project", now - 20 * 3600)
    cs["translation_pending"]["keep-20h"] = {
        "item": dict(item),
        "tags": ["campuchia"],
        "queued_at": now - 2 * 3600,
    }

    plan = bot_mod.restore_translation_pending_entries({}, {"123": {"summary": False}})
    assert [it["id"] for it, _tags in plan.get("123", [])] == ["keep-20h"]

"""Tests for permanent Telegram errors, owner private alerting, migrate_to_chat_id, and tg() ReadTimeout."""
import importlib
import os
import sys

import pytest
import requests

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
    monkeypatch.setattr(mod, "NEWS_CHAT_ID", "-100555")
    monkeypatch.setattr(mod, "store_item", lambda *a, **k: None)
    monkeypatch.setattr(mod, "translate_titles", lambda items: {str(it["id"]) for it in items})
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    mod.STATE["owner"] = "111"
    mod.STATE["chats"] = {}
    mod.STATE["tg_perm_alerts"] = {}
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


def _make_item(item_id: str, title: str, ts: float):
    return {
        "id": item_id,
        "title": title,
        "title_vi": "Tiêu đề tiếng Việt hợp lệ về Campuchia",
        "link": f"https://example.com/{item_id}",
        "source": "Example",
        "ts": ts,
        "desc": "",
        "vn": False,
    }


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


@pytest.mark.parametrize(
    "error_payload",
    [
        {"ok": False, "error_code": 403, "description": "Forbidden: bot was kicked from the group chat"},
        {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"},
        {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"},
    ],
)
def test_permanent_errors_do_not_count_send_max_fails_or_remember_sent_in_deliver(
    bot_mod, monkeypatch, error_payload
):
    """Lỗi vĩnh viễn KHÔNG tính vào SEND_MAX_FAILS, KHÔNG gọi remember_sent, giữ tin trong translation_pending."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)

    def _fake_post(url, json=None, timeout=None):
        payload = json or {}
        if str(payload.get("chat_id")) == "-100555":
            return _FakeResp(error_payload)
        return _FakeResp({"ok": True, "result": {"message_id": 99}})

    monkeypatch.setattr(bot_mod.HTTP, "post", _fake_post)

    cs = bot_mod.chat_state("111")
    cs["topics"] = ["campuchia"]
    cs["summary"] = False
    item = _make_item("perm-1", "Cambodia economic outlook", now - 30)

    for _ in range(bot_mod.SEND_MAX_FAILS + 2):
        bot_mod.deliver("111", cs, {"summary": False}, [(item, {"campuchia"})], now)

    assert bot_mod._send_fail.get(("111", "perm-1"), 0) == 0
    assert "perm-1" not in cs["sent"]
    assert "perm-1" in cs["translation_pending"]


def test_permanent_errors_in_deliver_deferred_and_send_batch_groups(bot_mod, monkeypatch):
    """deliver_deferred và send_batch_groups không tính SEND_MAX_FAILS và giữ tin trong hàng chờ khi lỗi vĩnh viễn."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)

    def _fake_post(url, json=None, timeout=None):
        payload = json or {}
        if str(payload.get("chat_id")) == "-100555":
            return _FakeResp({"ok": False, "error_code": 403, "description": "Forbidden: bot was kicked from the group chat"})
        return _FakeResp({"ok": True, "result": {"message_id": 99}})

    monkeypatch.setattr(bot_mod.HTTP, "post", _fake_post)
    monkeypatch.setattr(bot_mod, "drop_irrelevant", lambda entries, held=None: (entries, []))

    cs = bot_mod.chat_state("111")
    cs["topics"] = ["campuchia"]
    cs["summary"] = False

    item_m = _make_item("m-1", "Morning queue Cambodia news", now - 60)
    cs["pending"]["m-1"] = {"item": dict(item_m), "tags": ["campuchia"], "queued_at": now - 60}
    for _ in range(bot_mod.SEND_MAX_FAILS + 1):
        bot_mod.deliver_deferred("111", cs, [(item_m, {"campuchia"})], now)
    assert bot_mod._send_fail.get(("111", "m-1"), 0) == 0
    assert "m-1" not in cs["sent"]
    assert "m-1" in cs["pending"]

    item_b = _make_item("b-1", "Batch Cambodia news", now - 30)
    bot_mod._grant_send_permits("111", [(item_b, {"campuchia"})], bot_mod.time.time())
    cs["translation_pending"]["b-1"] = {"item": dict(item_b), "tags": ["campuchia"], "queued_at": now - 30}
    for _ in range(bot_mod.SEND_MAX_FAILS + 1):
        bot_mod.send_batch_groups(
            "-100555", "111", cs, [(item_b, {"campuchia"})], now, False, "sent_overflow_list", "send_error"
        )
    assert bot_mod._send_fail.get(("111", "b-1"), 0) == 0
    assert "b-1" not in cs["sent"]
    assert "b-1" in cs["translation_pending"]


def test_permanent_error_alerts_owner_private_chat_max_once_per_day(bot_mod, monkeypatch):
    """Cảnh báo chủ bot qua chat riêng (không gửi vào nhóm hỏng), tối đa 1 lần/ngày/chat, lưu mốc trong STATE."""
    clock = {"now": 1_796_700_000.0}
    monkeypatch.setattr(bot_mod.time, "time", lambda: clock["now"])
    sent_targets = []

    def _fake_post(url, json=None, timeout=None):
        payload = json or {}
        cid = str(payload.get("chat_id"))
        sent_targets.append((cid, payload.get("text", "")))
        if cid == "-100555":
            return _FakeResp({"ok": False, "error_code": 403, "description": "Forbidden: bot was kicked from the group chat"})
        return _FakeResp({"ok": True, "result": {"message_id": 100}})

    monkeypatch.setattr(bot_mod.HTTP, "post", _fake_post)

    assert bot_mod.send("-100555", "Tin test 1") is None
    owner_alerts = [(c, t) for c, t in sent_targets if c == "111"]
    assert len(owner_alerts) == 1
    assert "-100555" in owner_alerts[0][1]
    assert bot_mod.STATE["tg_perm_alerts"]["-100555"] == clock["now"]

    # 1 giờ sau: không cảnh báo lại
    clock["now"] += 3600
    assert bot_mod.send("-100555", "Tin test 2") is None
    assert len([c for c, _ in sent_targets if c == "111"]) == 1

    # 25 giờ sau: được cảnh báo lại
    clock["now"] += 24 * 3600
    assert bot_mod.send("-100555", "Tin test 3") is None
    assert len([c for c, _ in sent_targets if c == "111"]) == 2


def test_migrate_to_chat_id_alerts_owner_with_new_id_and_does_not_mutate_secret(bot_mod, monkeypatch):
    """migrate_to_chat_id ghi log + cảnh báo Boss ID mới để tự cập nhật NEWS_CHAT_ID, không tự đổi Secret."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    owner_msgs = []

    def _fake_post(url, json=None, timeout=None):
        payload = json or {}
        cid = str(payload.get("chat_id"))
        if cid == "-100555":
            return _FakeResp(
                {
                    "ok": False,
                    "error_code": 400,
                    "description": "Bad Request: group chat was upgraded to a supergroup chat",
                    "parameters": {"migrate_to_chat_id": -100999888777},
                }
            )
        owner_msgs.append((cid, payload.get("text", "")))
        return _FakeResp({"ok": True, "result": {"message_id": 101}})

    monkeypatch.setattr(bot_mod.HTTP, "post", _fake_post)

    # 20/12: tin được gửi lại ngay tới ID mới Telegram báo; Boss vẫn nhận cảnh báo để tự đổi Secret.
    assert bot_mod.send("-100555", "Tin test migrate") == {"message_id": 101}
    assert bot_mod.NEWS_CHAT_ID == "-100555"
    alerts = [m for m in owner_msgs if m[0] == "111"]
    assert len(alerts) == 1
    assert "-100999888777" in alerts[0][1]
    assert "NEWS_CHAT_ID" in alerts[0][1]
    resent = [m for m in owner_msgs if m[0] == "-100999888777"]
    assert len(resent) == 1 and resent[0][1].strip() == "Tin test migrate"
    assert str(bot_mod.news_target("111")) == "-100999888777"     # các lượt sau đi thẳng tới ID mới


def test_tg_send_message_does_not_retry_on_read_timeout(bot_mod, monkeypatch):
    """Với sendMessage, ReadTimeout không tự gửi lại trong vòng thử lại."""
    calls = []

    def _fake_post(url, json=None, timeout=None):
        calls.append(url)
        raise requests.exceptions.ReadTimeout("read timed out")

    monkeypatch.setattr(bot_mod.HTTP, "post", _fake_post)

    res = bot_mod.tg("sendMessage", chat_id="111", text="hello")
    assert res is None
    assert len(calls) == 1


def test_tg_send_message_still_retries_on_connection_error(bot_mod, monkeypatch):
    """Lỗi kết nối rõ ràng (chưa gửi đi) vẫn được thử lại như cũ."""
    calls = []

    def _fake_post(url, json=None, timeout=None):
        calls.append(url)
        if len(calls) < 3:
            raise requests.exceptions.ConnectionError("connection refused")
        return _FakeResp({"ok": True, "result": {"message_id": 42}})

    monkeypatch.setattr(bot_mod.HTTP, "post", _fake_post)

    res = bot_mod.tg("sendMessage", chat_id="111", text="hello")
    assert res == {"message_id": 42}
    assert len(calls) == 3


def test_read_timeout_allows_one_resend_then_marks_sent_uncertain(bot_mod, monkeypatch):
    """ReadTimeout lần 1: không tính lỗi, giữ tin để gửi lại 1 lần. Lần 2: Telegram thường đã nhận -> đánh dấu đã gửi
    (không chắc chắn) với trace uncertain_timeout, không gửi lại mãi gây trùng. (Thay test cũ khóa hành vi
    'quá hạn -> xếp lại vô hạn' vốn sinh tin trùng.)"""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    traces = []
    monkeypatch.setattr(bot_mod, "trace", lambda *args, **kwargs: traces.append((args, kwargs)))
    posts = []

    def _fake_post(url, json=None, timeout=None):
        posts.append(json)
        raise requests.exceptions.ReadTimeout("read timed out")

    monkeypatch.setattr(bot_mod.HTTP, "post", _fake_post)
    bot_mod._send_timeouts.clear()

    cs = bot_mod.chat_state("111")
    cs["topics"] = ["campuchia"]
    cs["summary"] = False
    item = _make_item("rt-1", "Cambodia port expansion", now - 30)

    bot_mod.deliver("111", cs, {"summary": False}, [(item, {"campuchia"})], now)
    assert "rt-1" not in cs["sent"]
    assert "rt-1" in cs["translation_pending"]
    assert len(posts) == 1

    bot_mod.deliver("111", cs, {"summary": False}, [(item, {"campuchia"})], now)
    assert "rt-1" in cs["sent"]
    assert len(posts) == 2
    assert any(args[:3] == ("send", "uncertain", "uncertain_timeout") for args, _kw in traces)

    bot_mod.deliver("111", cs, {"summary": False}, [(item, {"campuchia"})], now)
    assert len(posts) == 2                       # không gửi lần thứ 3
    assert bot_mod._send_fail.get(("111", "rt-1"), 0) == 0
    timeout_traces = [args for args, _kw in traces if args[:3] == ("send", "error", "send_error_timeout")]
    assert len(timeout_traces) == 2


def test_deliver_resends_to_supergroup_after_migration(bot_mod, monkeypatch):
    """20/12 (đo bỏ sót): nhóm nâng cấp lên supergroup giữa phiên -> tin vẫn tới ID mới, ghi đã gửi, không mất."""
    now = 1_796_700_000.0
    monkeypatch.setattr(bot_mod.time, "time", lambda: now)
    delivered = []

    def _fake_post(url, json=None, timeout=None):
        payload = json or {}
        cid = str(payload.get("chat_id"))
        if cid == "-100555":
            return _FakeResp({"ok": False, "error_code": 400,
                              "description": "Bad Request: group chat was upgraded to a supergroup chat",
                              "parameters": {"migrate_to_chat_id": -100999888777}})
        delivered.append(cid)
        return _FakeResp({"ok": True, "result": {"message_id": 7}})

    monkeypatch.setattr(bot_mod.HTTP, "post", _fake_post)
    cs = bot_mod.chat_state("111")
    cs["topics"] = ["campuchia"]
    cs["summary"] = False
    first = _make_item("mig-1", "Cambodia border statement", now - 30)
    second = _make_item("mig-2", "Cambodia trade figures", now - 20)
    bot_mod.deliver("111", cs, {"summary": False}, [(first, {"campuchia"})], now)
    bot_mod.deliver("111", cs, {"summary": False}, [(second, {"campuchia"})], now)
    assert "mig-1" in cs["sent"] and "mig-2" in cs["sent"]
    assert delivered.count("-100999888777") == 2

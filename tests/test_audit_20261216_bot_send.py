"""Hồi quy cho các sửa lỗi audit 16/12/2026 ở nửa sau bot.py (tóm tắt, Telegram, hàng đợi sáng, chủ bot, worker).
Không gọi mạng thật: HTTP.post / tg / send / gemini đều được thay bằng hàm giả."""
import importlib
import json
import logging
import os
import sys
import threading

import pytest
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_TOKEN = "123456:FAKE-TOKEN_abcDEF"
NOW = 1_796_700_000.0


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    for name in ("GITHUB_ACTIONS", "ALLOWED_USERS", "TELEGRAM_OWNER_ID"):
        monkeypatch.delenv(name, raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "NEWS_CHAT_ID", "-100555")
    monkeypatch.setattr(mod, "store_item", lambda *a, **k: None)
    mod.STATE["owner"] = "111"
    mod.STATE["users"] = {}
    mod.STATE["chats"] = {}
    mod.STATE["tg_perm_alerts"] = {}
    mod.STOP.clear()
    with mod._in_flight_lock:
        mod._in_flight.clear()
        mod._in_flight_titles.clear()
    mod._send_fail.clear()
    mod._send_timeouts.clear()
    yield mod
    mod.STOP.clear()
    sys.path.remove(ROOT)


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def _item(item_id, title, ts=NOW - 3600, **extra):
    it = {"id": item_id, "title": title, "title_vi": "Tiêu đề tiếng Việt hợp lệ về Campuchia", "link": f"https://example.com/{item_id}",
          "source": "Example", "ts": ts, "desc": "", "vn": False}
    it.update(extra)
    return it


def _queue(cs, it, queued_at=NOW - 3600, tags=("campuchia",)):
    cs["pending"][it["id"]] = {"item": dict(it), "tags": list(tags), "queued_at": queued_at}


# ---------------------------------------------------------------- 1. hàng đợi sáng dịch thiếu
def test_morning_queue_sends_translated_and_holds_only_untranslated(bot, monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (entries, []))
    monkeypatch.setattr(bot, "translate_titles", lambda items: {"ok-1"})
    monkeypatch.setattr(bot, "send", lambda to, text, *a, **k: sent.append(text) or {"message_id": 1})
    cs = bot.chat_state("111")
    a = _item("ok-1", "Cambodia opens new port in Kampot")
    b = _item("tr-1", "Thailand reopens checkpoint at Poipet border")
    _queue(cs, a, queued_at=NOW - 5 * 3600)
    _queue(cs, b, queued_at=NOW - 7 * 3600)

    bot.deliver_deferred("111", cs, bot.pending_entries(cs, NOW), NOW)

    assert len(sent) == 1 and "example.com/ok-1" in sent[0] and "tr-1" not in sent[0]
    assert "ok-1" in cs["sent"] and "ok-1" not in cs["pending"]
    assert "tr-1" not in cs["sent"]
    assert cs["pending"]["tr-1"]["queued_at"] == NOW - 7 * 3600      # giữ queued_at gốc
    assert cs["pending"]["tr-1"]["translation_held"] == 1
    assert bot._send_fail.get(("111", "tr-1"), 0) == 0


def test_expired_translation_held_item_is_logged_not_silent(bot, monkeypatch, caplog):
    traces = []
    monkeypatch.setattr(bot, "trace", lambda *a, **k: traces.append((a, k)))
    cs = bot.chat_state("111")
    it = _item("tr-2", "Cambodia trade talks", ts=NOW - 2 * 3600)
    _queue(cs, it, queued_at=NOW - (bot.PENDING_MAX_HOURS + 1) * 3600)
    cs["pending"]["tr-2"]["translation_held"] = 3
    with caplog.at_level(logging.WARNING, logger="newsbot"):
        assert bot.pending_entries(cs, NOW) == []
    assert "tr-2" in cs["sent"]                                       # giữ nguyên ngữ nghĩa hết hạn
    assert any(a[:3] == ("queue", "dropped", "pending_expired") and k.get("untranslated_holds") == 3
               for a, k in traces)
    assert any("chưa dịch được tiêu đề" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------- 2. tóm tắt bù
def test_summary_backfill_runs_when_cache_has_only_title_vi(bot, monkeypatch):
    it = _item("sum-1", "Cambodia approves new budget", title_vi="Campuchia thông qua ngân sách mới")
    bot._summary_cache["sum-1"] = {"title_vi": "Campuchia thông qua ngân sách mới"}   # do translate_titles tạo
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "fetch_text", lambda _it: "Nội dung bài viết đầy đủ về ngân sách. " * 10)
    prompts = []
    monkeypatch.setattr(bot, "gemini", lambda p: prompts.append(p) or json.dumps(
        [{"i": 1, "summary": "Quốc hội thông qua ngân sách 2027.", "hot": 2, "title_vi": ""}]))
    edits = []
    monkeypatch.setattr(bot, "edit", lambda to, mid, text, kb=None: edits.append((to, mid, text)) or {"ok": True})
    bot._pending_sum[:] = [{"cid": "111", "mid": 77, "it": it, "tags": ["campuchia"], "tries": 0, "at": bot.time.time()}]

    bot.process_pending_summaries()

    assert len(prompts) == 1
    assert bot._summary_cache["sum-1"]["summary"] == "Quốc hội thông qua ngân sách 2027."
    assert bot._summary_cache["sum-1"]["title_vi"] == "Campuchia thông qua ngân sách mới"   # không bị xóa
    assert edits and edits[0][1] == 77
    assert bot._pending_sum == []


def test_summarize_skips_items_ai_already_answered(bot, monkeypatch):
    bot._summary_cache["sum-2"] = {"summary": "", "title_vi": "x"}     # AI đã trả lời (dữ liệu không đủ)
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "fetch_text", lambda _it: pytest.fail("không được tải lại bài"))
    monkeypatch.setattr(bot, "gemini", lambda p: pytest.fail("không được gọi AI lại"))
    bot.summarize([_item("sum-2", "Cambodia")])


# ---------------------------------------------------------------- 3. cảnh báo AI
def test_ai_outage_alert_says_delivery_is_held(bot, monkeypatch):
    msgs = []
    monkeypatch.setattr(bot, "send", lambda to, text, *a, **k: msgs.append((to, text)) or {"message_id": 1})
    bot.AI.update(ok=False, status="API key invalid", notified=False)
    bot.STATE.pop("ai_alerted_status", None)
    bot.check_alerts()
    assert len(msgs) == 1
    assert "TẠM GIỮ" in msgs[0][1] and "gửi bình thường" not in msgs[0][1]


# ---------------------------------------------------------------- 4. ReadTimeout không gửi trùng
def test_send_does_not_resend_part_after_timeout(bot, monkeypatch):
    monkeypatch.setattr(bot, "split_message", lambda text: ["p1", "p2"])
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)
    calls = []

    def fake_post(url, json=None, timeout=None):
        calls.append((json or {})["text"])
        if (json or {})["text"] == "p2":
            raise requests.exceptions.ReadTimeout("read timed out")
        return _Resp({"ok": True, "result": {"message_id": 1}})

    monkeypatch.setattr(bot.HTTP, "post", fake_post)
    assert bot.send("-100555", "x") is None
    assert calls == ["p1", "p2"]
    assert bot._is_last_tg_timeout() is True


def test_send_timeout_on_first_part_is_reported_even_if_later_part_ok(bot, monkeypatch):
    monkeypatch.setattr(bot, "split_message", lambda text: ["p1", "p2"])

    def fake_post(url, json=None, timeout=None):
        if (json or {})["text"] == "p1":
            raise requests.exceptions.ReadTimeout("read timed out")
        return _Resp({"ok": True, "result": {"message_id": 2}})

    monkeypatch.setattr(bot.HTTP, "post", fake_post)
    assert bot.send("-100555", "x") is None
    assert bot._is_last_tg_timeout() is True


@pytest.mark.parametrize("exc", [
    requests.exceptions.ConnectionError("('Connection aborted.', RemoteDisconnected('Remote end closed connection'))"),
    requests.exceptions.ChunkedEncodingError("Connection broken"),
])
def test_tg_does_not_retry_send_message_on_ambiguous_network_error(bot, monkeypatch, exc):
    calls = []
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)

    def fake_post(url, json=None, timeout=None):
        calls.append(url)
        raise exc

    monkeypatch.setattr(bot.HTTP, "post", fake_post)
    assert bot.tg("sendMessage", chat_id="1", text="x") is None
    assert len(calls) == 1 and bot._is_last_tg_timeout() is True


def test_tg_still_retries_connect_timeout(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)

    def fake_post(url, json=None, timeout=None):
        calls.append(url)
        if len(calls) == 1:
            raise requests.exceptions.ConnectTimeout("connect timed out")
        return _Resp({"ok": True, "result": {"message_id": 3}})

    monkeypatch.setattr(bot.HTTP, "post", fake_post)
    assert bot.tg("sendMessage", chat_id="1", text="x") == {"message_id": 3}
    assert len(calls) == 2


def test_morning_queue_second_timeout_marks_sent_uncertain(bot, monkeypatch):
    traces = []
    monkeypatch.setattr(bot, "trace", lambda *a, **k: traces.append(a))
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (entries, []))
    monkeypatch.setattr(bot, "translate_titles", lambda items: {str(it["id"]) for it in items})
    posts = []

    def fake_post(url, json=None, timeout=None):
        posts.append(json)
        raise requests.exceptions.ReadTimeout("read timed out")

    monkeypatch.setattr(bot.HTTP, "post", fake_post)
    cs = bot.chat_state("111")
    _queue(cs, _item("q-1", "Cambodia launches rice export drive"))

    bot.deliver_deferred("111", cs, bot.pending_entries(cs, NOW), NOW)
    assert "q-1" in cs["pending"] and "q-1" not in cs["sent"]
    bot.deliver_deferred("111", cs, bot.pending_entries(cs, NOW), NOW)
    assert "q-1" not in cs["pending"] and "q-1" in cs["sent"]
    assert ("send", "uncertain", "uncertain_timeout") in [a[:3] for a in traces]
    bot.deliver_deferred("111", cs, bot.pending_entries(cs, NOW), NOW)
    assert len(posts) == 2


# ---------------------------------------------------------------- 5/13. 429 retry_after
def test_tg_429_waits_retry_after_in_small_steps_then_succeeds(bot, monkeypatch):
    slept = []
    monkeypatch.setattr(bot.time, "sleep", lambda s: slept.append(s))
    replies = iter([{"ok": False, "error_code": 429, "parameters": {"retry_after": 5}},
                    {"ok": True, "result": {"message_id": 9}}])
    monkeypatch.setattr(bot.HTTP, "post", lambda url, json=None, timeout=None: _Resp(next(replies)))
    assert bot.tg("sendMessage", chat_id="1", text="x") == {"message_id": 9}
    assert sum(slept) == pytest.approx(6.0) and max(slept) <= 0.5


def test_tg_429_beyond_cap_returns_failure_without_sleeping(bot, monkeypatch):
    slept, calls = [], []
    monkeypatch.setattr(bot.time, "sleep", lambda s: slept.append(s))

    def fake_post(url, json=None, timeout=None):
        calls.append(url)
        return _Resp({"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 600",
                      "parameters": {"retry_after": 600}})

    monkeypatch.setattr(bot.HTTP, "post", fake_post)
    assert bot.tg("sendMessage", chat_id="1", text="x") is None
    assert slept == [] and len(calls) == 1
    assert bot._is_last_tg_rate_limited() is True
    assert bot._is_last_tg_permanent_error() is None


def test_tg_429_wait_is_interrupted_by_stop(bot, monkeypatch):
    slept = []

    def fake_sleep(s):
        slept.append(s)
        if len(slept) == 3:
            bot.STOP.set()

    monkeypatch.setattr(bot.time, "sleep", fake_sleep)
    calls = []

    def fake_post(url, json=None, timeout=None):
        calls.append(url)
        return _Resp({"ok": False, "error_code": 429, "parameters": {"retry_after": 60}})

    monkeypatch.setattr(bot.HTTP, "post", fake_post)
    assert bot.tg("sendMessage", chat_id="1", text="x") is None
    assert len(slept) == 3 and len(calls) == 1


def test_rate_limited_send_is_requeued_without_counting_failure(bot, monkeypatch):
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)
    monkeypatch.setattr(bot, "translate_titles", lambda items: {str(it["id"]) for it in items})
    monkeypatch.setattr(bot.HTTP, "post", lambda url, json=None, timeout=None: _Resp(
        {"ok": False, "error_code": 429, "parameters": {"retry_after": 900}}))
    cs = bot.chat_state("111")
    it = _item("rl-1", "Cambodia signs trade deal", title_vi="Campuchia ký thỏa thuận thương mại")
    for _ in range(bot.SEND_MAX_FAILS + 1):
        bot.deliver("111", cs, {"summary": False}, [(it, {"campuchia"})], NOW)
    assert bot._send_fail.get(("111", "rl-1"), 0) == 0
    assert "rl-1" not in cs["sent"] and "rl-1" in cs["translation_pending"]


# ---------------------------------------------------------------- 6. trùng sự kiện qua hàng đợi đêm
def test_filter_new_drops_item_matching_queued_pending_event(bot, monkeypatch):
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (entries, []))
    seen_history = []
    monkeypatch.setattr(bot, "ai_dedupe", lambda entries, titles, history=(): (seen_history.append(list(titles)) or entries, []))
    cs = bot.chat_state("111")
    _queue(cs, _item("p-1", "Cambodia and China begin joint military exercise", ts=NOW - 4 * 3600))
    b = _item("n-1", "China, Cambodia launch Golden Dragon drills", ts=NOW - 600)
    c = _item("n-2", "Phnom Penh hosts regional investment forum", ts=NOW - 300)

    out = bot.filter_new(cs, {"topics": []}, [(b, {"campuchia"}), (c, {"campuchia"})], NOW)

    assert [it["id"] for it, _t in out] == ["n-2"]
    assert "n-1" in cs["sent"]
    assert "Cambodia and China begin joint military exercise" in seen_history[0]


def test_morning_batch_deterministic_same_event_dedupe(bot, monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (entries, []))
    monkeypatch.setattr(bot, "translate_titles", lambda items: {str(it["id"]) for it in items})
    monkeypatch.setattr(bot, "send", lambda to, text, *a, **k: sent.append(text) or {"message_id": 1})
    cs = bot.chat_state("111")
    _queue(cs, _item("e-1", "Cambodia and China begin joint military exercise", ts=NOW - 5 * 3600))
    _queue(cs, _item("e-2", "China, Cambodia launch Golden Dragon drills", ts=NOW - 2 * 3600))

    bot.deliver_deferred("111", cs, bot.pending_entries(cs, NOW), NOW)

    assert len(sent) == 1 and "example.com/e-1" in sent[0] and "example.com/e-2" not in sent[0]
    assert cs["pending"] == {} and "e-2" in cs["sent"]


# ---------------------------------------------------------------- 7. worker
def test_worker_runs_cycle_even_if_report_jobs_fail(bot, monkeypatch):
    ran = []

    calls = []

    def boom():
        calls.append(1)
        if len(calls) > 20:          # chốt an toàn: code cũ không bao giờ tới run_cycle -> dừng thay vì treo test
            bot.STOP.set()
        raise RuntimeError("report failed")

    monkeypatch.setattr(bot, "CHECK_INTERVAL", 0)
    for name in ("heartbeat", "health_report", "daily_briefing", "process_pending_summaries", "check_alerts"):
        monkeypatch.setattr(bot, name, boom)
    monkeypatch.setattr(bot, "error_alert", lambda: ran.append("error_alert"))

    def cycle():
        ran.append("run_cycle")
        bot.STOP.set()
        bot.WAKE.set()

    monkeypatch.setattr(bot, "run_cycle", cycle)
    bot.worker()
    assert ran == ["run_cycle"]


# ---------------------------------------------------------------- 8. chủ bot
def test_owner_target_ignores_wildcard_and_non_numeric(bot, monkeypatch):
    bot.STATE["owner"] = None
    monkeypatch.setattr(bot, "ALLOWED_USERS", {"*"})
    assert bot._owner_target() is None
    monkeypatch.setattr(bot, "ALLOWED_USERS", {"*", "abc", "-100123", "222"})
    assert bot._owner_target() == "222"


def test_int_owner_in_state_is_recognised(bot, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USERS", set())
    bot.STATE["owner"] = 456
    assert bot.can_use(456) is True and bot.can_use("456") is True
    assert bot.can_use(789) is False
    assert bot._owner_target() == "456"


def test_env_owner_id_is_honoured_and_validated(bot, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USERS", set())
    monkeypatch.setattr(bot, "IS_ACTIONS", False)
    bot.STATE["owner"] = None
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "123456789")
    assert bot._owner_target() == "123456789"
    assert bot.can_use(123456789) is True
    assert bot.allowed(555, claim=True) is False and bot.STATE["owner"] is None   # có chủ cố định: không tự nhận
    for bad in ("-100123", "0123", "abc", "0"):
        monkeypatch.setenv("TELEGRAM_OWNER_ID", bad)
        assert bot._env_owner_id() is None


def test_only_private_start_claims_owner_and_log_is_masked(bot, monkeypatch, caplog):
    monkeypatch.setattr(bot, "ALLOWED_USERS", set())
    monkeypatch.setattr(bot, "IS_ACTIONS", False)
    monkeypatch.setattr(bot, "send", lambda *a, **k: {"message_id": 1})
    bot.STATE["owner"] = None
    bot._DENIED_AT.clear()
    msg = lambda text, ctype="private": {"from": {"id": 98765}, "chat": {"id": 98765, "type": ctype}, "text": text}
    bot.handle_message(msg("xin chào"))
    assert bot.STATE["owner"] is None
    bot.handle_message(msg("/start", ctype="group"))
    assert bot.STATE["owner"] is None
    with caplog.at_level(logging.INFO, logger="newsbot"):
        bot.handle_message(msg("/start"))
    assert bot.STATE["owner"] == "98765"
    logs = [r.getMessage() for r in caplog.records if "Đã gán chủ bot" in r.getMessage()]
    assert logs and "***765" in logs[0] and "98765" not in logs[0]


# ---------------------------------------------------------------- 9. _last_tg_error theo luồng
def test_last_tg_error_is_thread_local(bot, monkeypatch):
    monkeypatch.setattr(bot.HTTP, "post", lambda url, json=None, timeout=None: _Resp(
        {"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities"}))
    bot._last_tg_error[0] = ""
    seen = []
    th = threading.Thread(target=lambda: (bot.tg("sendMessage", chat_id="1", text="x"),
                                          seen.append(bot._last_tg_error[0])))
    th.start()
    th.join()
    assert "parse entities" in seen[0]
    assert bot._last_tg_error[0] == ""


# ---------------------------------------------------------------- 10. /hoi ưu tiên AI
def test_hoi_ai_call_runs_with_urgent_priority(bot, monkeypatch):
    bot.STATE["items"] = {"i1": {"id": "i1", "title": "Cambodia border talks", "title_vi": "Đàm phán biên giới Campuchia",
                                 "summary": "", "ts": bot.time.time() - 3600, "link": "https://example.com/i1"}}
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    flags = []
    monkeypatch.setattr(bot, "gemini", lambda p: flags.append((getattr(bot._tls, "urgent", False), bot._urgent[0])) or "Trả lời")
    out = bot._answer_from_state_items("/hoi", "biên giới")
    assert flags == [(True, 1)]
    assert bot._urgent[0] == 0 and out.startswith("Trả lời")


# ---------------------------------------------------------------- 11. cache trong RAM có giới hạn
def test_prune_memory_caches_caps_sizes(bot, monkeypatch):
    monkeypatch.setattr(bot, "_MEM_CACHE_LIMITS", {"relevance": 3, "summary": 2, "event": 2, "send": 2})
    for d in (bot._relevance_cache, bot._relevance_audit, bot._summary_cache, bot._event_cache):
        d.clear()
    bot._relevance_lowconf.clear()
    for n in range(6):
        bot._relevance_cache[(f"id{n}", "kw")] = True
        bot._relevance_cache_provider[(f"id{n}", "kw")] = "gemini"
        bot._relevance_lowconf.add((f"id{n}", "kw"))
        bot._summary_cache[f"id{n}"] = {"summary": "s"}
        bot._event_cache[f"id{n}"] = None
        bot._send_fail[("111", f"id{n}")] = 1
        bot._send_timeouts[("111", f"id{n}")] = 1
    bot.prune_memory_caches()
    assert list(bot._relevance_cache) == [("id3", "kw"), ("id4", "kw"), ("id5", "kw")]   # giữ mục mới nhất
    assert set(bot._relevance_cache_provider) <= set(bot._relevance_cache)
    assert bot._relevance_lowconf == set(bot._relevance_cache)
    assert list(bot._summary_cache) == ["id4", "id5"]
    assert len(bot._event_cache) == 2 and len(bot._send_fail) == 2 and len(bot._send_timeouts) == 2


# ---------------------------------------------------------------- 12. EVENT_TIME không tốn AI trên đường gửi
def test_send_paths_do_not_call_annotate_events(bot, monkeypatch):
    monkeypatch.setattr(bot, "EVENT_TIME", 1)
    monkeypatch.setattr(bot, "annotate_events", lambda items: pytest.fail("annotate_events không được gọi khi gửi"))
    monkeypatch.setattr(bot, "translate_titles", lambda items: {str(it["id"]) for it in items})
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (entries, []))
    monkeypatch.setattr(bot.time, "sleep", lambda _s: None)
    sent = []
    monkeypatch.setattr(bot, "send", lambda to, text, *a, **k: sent.append(text) or {"message_id": 1})
    cs = bot.chat_state("111")
    bot.deliver("111", cs, {"summary": False}, [(_item("d-1", "Cambodia budget passes"), {"campuchia"})], NOW)
    _queue(cs, _item("d-2", "Thailand border checkpoint reopens"))
    bot.deliver_deferred("111", cs, bot.pending_entries(cs, NOW), NOW)
    assert len(sent) == 2

"""Hồi quy Lô 1 (audit 17/12/2026): bot.py gửi Telegram, AI, retry. Không gọi mạng thật."""
import importlib
import os
import sys
import threading
import time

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
    mod._tg_chat_cooldown.clear() if hasattr(mod, "_tg_chat_cooldown") else None
    monkeypatch.setattr(mod.time, "sleep", lambda *_a, **_k: None)
    yield mod
    mod.STOP.clear()
    sys.path.remove(ROOT)


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status
        self.text = str(payload)
        self.headers = {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _item(item_id, title="Campuchia ký thỏa thuận mới", ts=NOW - 3600, **extra):
    it = {"id": item_id, "title": title, "title_vi": "Tiêu đề tiếng Việt hợp lệ về Campuchia",
          "link": f"https://example.com/{item_id}", "source": "Example", "ts": ts, "desc": "", "vn": False}
    it.update(extra)
    return it


# ---------------------------------------------------------------- 1, 2: send nhiều phần
def test_send_stops_after_first_part_fails_without_sending_rest(bot, monkeypatch):
    calls = []

    def fake_tg(method, **params):
        calls.append(params["text"])
        bot._last_tg_error[0] = "Bad Gateway: temporary"

    monkeypatch.setattr(bot, "tg", fake_tg)
    text = "\n".join(["x" * 3000, "y" * 3000, "z" * 3000])
    assert bot.send("42", text) is None
    assert len(calls) == 1


def test_send_does_not_blindly_retry_rate_limited_or_rejected_part(bot, monkeypatch):
    calls = []
    outcomes = iter([{"ok": True}, None, None])

    def fake_tg(method, **params):
        calls.append(params["text"][:1])
        res = next(outcomes)
        if res is None:
            bot._tg_error_ctx.rate_limited = True
        return res

    monkeypatch.setattr(bot, "tg", fake_tg)
    text = "\n".join(["x" * 3000, "y" * 3000])
    assert bot.send("42", text) is None
    assert len(calls) == 2     # phần 1 ok, phần 2 bị 429 vượt trần: không gọi lại lần 3


# ---------------------------------------------------------------- 3, 4: tg()
def test_tg_retry_sleep_stops_on_stop_event(bot, monkeypatch):
    posts = []

    def post(*a, **k):
        posts.append(1)
        bot.STOP.set()
        raise requests.exceptions.ConnectTimeout("x")

    monkeypatch.setattr(bot.HTTP, "post", post)
    waited = []
    monkeypatch.setattr(bot.time, "sleep", lambda s: waited.append(s))
    assert bot.tg("getMe") is None
    assert len(posts) == 1


def test_tg_502_without_json_on_send_message_is_not_retried(bot, monkeypatch):
    posts = []

    def post(*a, **k):
        posts.append(1)
        return _Resp(ValueError("no json"), status=502)

    monkeypatch.setattr(bot.HTTP, "post", post)
    assert bot.tg("sendMessage", chat_id=1, text="x") is None
    assert len(posts) == 1
    assert bot._is_last_tg_timeout()


def test_tg_non_dict_json_does_not_raise(bot, monkeypatch):
    monkeypatch.setattr(bot.HTTP, "post", lambda *a, **k: _Resp([1, 2], status=200))
    assert bot.tg("getMe") is None


def test_tg_send_message_5xx_json_is_never_retried(bot, monkeypatch):
    posts = []

    def post(*a, **k):
        posts.append(1)
        return _Resp({"ok": False, "error_code": 500, "description": None}, status=500)

    monkeypatch.setattr(bot.HTTP, "post", post)
    assert bot.tg("sendMessage", chat_id=1, text="x") is None
    assert len(posts) == 1
    assert bot._is_last_tg_timeout()


def test_tg_5xx_json_is_retried_a_limited_number_of_times(bot, monkeypatch):
    posts = []

    def post(*a, **k):
        posts.append(1)
        if len(posts) < 2:
            return _Resp({"ok": False, "error_code": 500, "description": "Internal"}, status=500)
        return _Resp({"ok": True, "result": {"message_id": 1}})

    monkeypatch.setattr(bot.HTTP, "post", post)
    assert bot.tg("getMe") == {"message_id": 1}
    assert len(posts) == 2


# ---------------------------------------------------------------- 5, 6, 7: HTML
def test_split_message_long_line_is_escaped_for_html(bot):
    line = "<b>" + ("a &lt;x&gt; b &amp; c " * 400) + "</b>"
    for part in bot.split_message(line, limit=3800):
        assert "<x>" not in part
        assert len(part) <= 3800
    assert any("&lt;x&gt;" in p for p in bot.split_message(line, limit=3800))


def test_safe_truncate_html_never_cuts_entity_or_tag(bot):
    s = "a" * 96 + "&amp;bbb"
    cut = bot.safe_truncate_html(s, 98)
    assert "&amp" not in cut or cut.count("&amp;") == cut.count("&amp")
    s2 = "<b>" + "a" * 20 + "</b>" + "c" * 10
    out = bot.safe_truncate_html(s2, 26)
    assert out.count("<b>") == out.count("</b>")
    assert len(out) <= 26
    assert bot.safe_truncate_html("short", 100) == "short"


def test_edit_falls_back_to_plain_text_on_parse_entities_error(bot, monkeypatch):
    seen = []

    def fake_tg(method, **params):
        seen.append(params)
        if "parse_mode" in params:
            bot._last_tg_error[0] = "Bad Request: can't parse entities"
            return None
        return {"ok": True}

    monkeypatch.setattr(bot, "tg", fake_tg)
    assert bot.edit("1", 2, "<b>xin chào") == {"ok": True}
    assert len(seen) == 2 and "parse_mode" not in seen[1]


# ---------------------------------------------------------------- 8: summarize
def test_summarize_one_bad_row_does_not_drop_the_batch(bot, monkeypatch):
    it = _item("s1", desc="x" * 200)
    bot._summary_cache.pop("s1", None)
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "fetch_text", lambda _it: "n" * 200)
    monkeypatch.setattr(bot, "gemini", lambda prompt: "ignored")
    monkeypatch.setattr(bot, "ai_json", lambda raw: ["rác", {"i": 1, "summary": "Tóm tắt", "hot": "cao", "title_vi": "Tiêu đề"}])
    bot.summarize([it])
    assert bot._summary_cache["s1"]["summary"] == "Tóm tắt"
    assert bot._summary_cache["s1"]["hot"] == 0


# ---------------------------------------------------------------- 9: kiểu JSON từ AI
def test_ai_list_ignores_non_list_values(bot):
    assert bot._ai_list("abc") == []
    assert bot._ai_list(None) == []
    assert bot._ai_list(["a"]) == ["a"]


def test_ensure_lang_translations_ignores_string_terms(bot, monkeypatch):
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "gemini", lambda p: "raw")
    monkeypatch.setattr(bot, "ai_json", lambda raw: [{"i": 1, "km": "ហ៊ុន"}, "rác"])
    bot.STATE.setdefault("kt", {}).pop("kw_x", None)
    bot._kt_tried.pop("kw_x", None)
    bot.ensure_lang_translations(["kw_x"], ["km"])      # không được ném TypeError
    assert "km" not in bot.STATE["kt"].get("kw_x", {})


def test_run_cycle_survives_expansion_failure(bot, monkeypatch):
    bot.STATE["chats"]["9"] = {}
    cs = bot.chat_state("9")
    cs["keywords"] = ["abc"]
    monkeypatch.setattr(bot, "release_pending_queues", lambda *a: None)
    monkeypatch.setattr(bot, "ensure_expansions", lambda kws: (_ for _ in ()).throw(RuntimeError("boom")))
    reached = []
    monkeypatch.setattr(bot, "chat_urls", lambda c: reached.append(1) or [])
    monkeypatch.setattr(bot, "fetch_many", lambda urls: (_ for _ in ()).throw(KeyError("stop")))   # 3.11 đổi StopIteration
    with pytest.raises(KeyError):
        bot.run_cycle()
    assert reached


# ---------------------------------------------------------------- 10, 11, 13: Gemini
def _gemini_post(status, text=""):
    return lambda *a, **k: _Resp({}, status=status) if not text else _mk(status, text)


def _mk(status, text):
    r = _Resp({}, status=status)
    r.text = text
    return r


def test_403_does_not_count_as_key_error(bot, monkeypatch):
    """403 của riêng một model không kết tội khóa (mọi model đều 403: xem test xoay khóa ở cuối tệp)."""
    monkeypatch.setattr(bot, "model_candidates", lambda: ["m1", "m2"])
    monkeypatch.setattr(bot, "discover_models", lambda api_key=None: [])
    monkeypatch.setattr(bot.requests, "post", lambda url, **k: _mk(403, "PERMISSION_DENIED model access") if "m1" in url
                        else _mk(400, "bad request"))
    _text, status, _cd = bot._gemini_call_with_key("p", "A" * 40, time.time() + 60)
    assert status == "other"


def test_401_still_counts_as_key_error(bot, monkeypatch):
    monkeypatch.setattr(bot, "model_candidates", lambda: ["m1"])
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: _mk(401, "nope"))
    assert bot._gemini_call_with_key("p", "A" * 40, time.time() + 60)[1] == "key_error"


def test_empty_200_does_not_start_gemini_cooldown(bot, monkeypatch):
    monkeypatch.setattr(bot, "GEMINI_KEY", "A" * 40)
    monkeypatch.setattr(bot, "GROQ_KEY", "B" * 40)
    monkeypatch.setitem(bot.AI, "disabled_until", 0)
    bot._gem_cool[0] = 0
    monkeypatch.setattr(bot, "_active_gemini_keys", lambda now=None: ["A" * 40])
    monkeypatch.setattr(bot, "model_candidates", lambda: ["m1"])
    bot._gem_key_cool.clear()
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: _Resp({"candidates": []}, status=200))
    assert bot._try_gemini_provider("p") is None
    assert bot._gem_cool[0] == 0


def test_discover_models_failure_is_retried_later(bot, monkeypatch):
    bot._models["discovered"] = False
    bot._models.pop("discover_retry_at", None)

    def boom(*a, **k):
        raise requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(bot.requests, "get", boom)
    assert bot.discover_models(api_key="A" * 40) == []
    assert bot._models["discovered"] is False


# ---------------------------------------------------------------- 12, 14: quota / header
def test_daily_quota_recognises_run_together_quota_id(bot):
    body = ('{"error": {"code": 429, "details": [{"violations": [{"quotaId": '
            '"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}')
    assert bot._is_daily_quota_error(body)


def test_ratelimit_reset_header_accepts_milliseconds(bot):
    assert bot._rate_limit_cooldown({"x-ratelimit-reset-requests": "2500ms"}, default=60.0, body="x") == 2.5


# ---------------------------------------------------------------- 15, 16, 17: gửi
def _chat(bot, cid="7"):
    bot.STATE["chats"][cid] = {}
    cs = bot.chat_state(cid)
    cs["_id"] = cid
    return cs


def test_deliver_stops_chat_after_rate_limit(bot, monkeypatch):
    cs = _chat(bot)
    c = {"summary": False, "hot_only": False, "lang_order": ["vi", "en"]}
    items = [(_item(f"r{i}", title=f"Tin {i} khác biệt hoàn toàn số {i * 97}"), {"t"}) for i in range(3)]
    monkeypatch.setattr(bot, "translate_titles", lambda its: {str(i["id"]) for i in its})
    sends = []

    def fake_send(to, text, *a, **k):
        sends.append(text)
        bot._tg_error_ctx.rate_limited = True
        bot._tg_error_ctx.retry_after = 500.0

    monkeypatch.setattr(bot, "send", fake_send)
    bot.deliver("7", cs, c, items, NOW)
    assert len(sends) == 1
    assert bot._tg_chat_cooling(bot.news_target("7"))


def test_deliver_deferred_releases_claims_on_exception(bot, monkeypatch):
    cs = _chat(bot)
    it = _item("d1")
    monkeypatch.setattr(bot, "drop_irrelevant", lambda entries, held=None: (entries, []))
    monkeypatch.setattr(bot, "_dedupe_morning_batch", lambda cid, cs_, e, now: e)
    monkeypatch.setattr(bot, "_ai_dedupe_morning_batch", lambda cid, cs_, e, now: e)
    monkeypatch.setattr(bot, "translate_titles", lambda its: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        bot.deliver_deferred("7", cs, [(it, {"t"})], NOW)
    assert not bot._in_flight


def test_release_pending_queues_isolates_chat_failures(bot, monkeypatch):
    for cid in ("1", "2"):
        _chat(bot, cid)["pending"] = {"x": {}}
    monkeypatch.setattr(bot, "should_release_morning_queue", lambda now: True)
    done = []

    def fake_deliver(cid, cs, entries, now, dispatch_guard=None):
        if cid == "1":
            raise RuntimeError("hỏng")
        done.append(cid)

    monkeypatch.setattr(bot, "deliver_deferred", fake_deliver)
    monkeypatch.setattr(bot, "pending_entries", lambda cs, now=None: [])
    bot.release_pending_queues({"1": {}, "2": {}}, NOW)
    assert done == ["2"]


# ---------------------------------------------------------------- 19
def test_hot_filter_keeps_unscored_items(bot, monkeypatch):
    cs = _chat(bot)
    cs["sent"] = {}
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    bot.AI["ok"] = True
    bot._summary_cache["h1"] = {"summary": "s"}          # chưa có khóa hot
    bot._summary_cache["h2"] = {"hot": 2}
    out = bot.apply_hot_filter(cs, {"hot_only": True}, [(_item("h1"), {"t"}), (_item("h2"), {"t"})], NOW)
    assert [it["id"] for it, _ in out] == ["h1"]
    assert "h1" not in cs["sent"] and "h2" in cs["sent"]


# ---------------------------------------------------------------- 20
def test_daily_briefing_only_includes_items_sent_to_that_chat(bot, monkeypatch):
    from datetime import datetime
    now = datetime(2026, 12, 13, 16, 5, tzinfo=bot.VN_TZ)
    bot.STATE["chats"] = {"a": {"paused": False, "revoked": False, "topics": [], "keywords": [], "watch_topics": [], "init": {}},
                          "b": {"paused": False, "revoked": False, "topics": [], "keywords": [], "watch_topics": [], "init": {}}}
    bot.STATE["items"] = {
        "i1": {"id": "i1", "title_vi": "Tin riêng chat A", "source": "S", "hot": 4, "ts": now.timestamp() - 600, "to": {"a": 1}},
        "i2": {"id": "i2", "title_vi": "Tin riêng chat B", "source": "S", "hot": 4, "ts": now.timestamp() - 600, "to": {"b": 1}},
    }
    bot.STATE["briefing_day"] = ""
    bot.STATE.pop("briefing_try_at", None)
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    sent = {}
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.setdefault(cid, text) or True)
    assert bot.daily_briefing(now=now) is True
    assert "chat A" in sent["a"] and "chat B" not in sent["a"]
    assert "chat B" in sent["b"] and "chat A" not in sent["b"]


def test_daily_briefing_failure_does_not_call_ai_every_minute(bot, monkeypatch):
    from datetime import datetime, timedelta
    now = datetime(2026, 12, 13, 16, 5, tzinfo=bot.VN_TZ)
    bot.STATE["chats"] = {"a": {"paused": False, "revoked": False, "topics": [], "keywords": [], "watch_topics": [], "init": {}}}
    bot.STATE["items"] = {"i1": {"id": "i1", "title_vi": "Tin", "source": "S", "hot": 4, "ts": now.timestamp() - 600}}
    bot.STATE["briefing_day"] = ""
    bot.STATE.pop("briefing_try_at", None)
    calls = []
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "gemini", lambda p: calls.append(1) or "ok")
    monkeypatch.setattr(bot, "send", lambda *a, **k: None)
    assert bot.daily_briefing(now=now) is False
    assert bot.daily_briefing(now=now + timedelta(minutes=1)) is False
    assert len(calls) == 1


def test_daily_briefing_for_owner_goes_to_news_group_not_private_chat(bot, monkeypatch):
    from datetime import datetime
    now = datetime(2026, 12, 13, 16, 5, tzinfo=bot.VN_TZ)
    bot.STATE["chats"] = {"42": {"paused": False, "revoked": False, "topics": [], "keywords": [], "watch_topics": [], "init": {}}}
    bot.STATE["items"] = {"i1": {"id": "i1", "title_vi": "Tin", "source": "S", "hot": 4, "ts": now.timestamp() - 600, "to": {"42": 1}}}
    bot.STATE["briefing_day"] = ""
    bot.STATE.pop("briefing_try_at", None)
    monkeypatch.setattr(bot, "_owner_target", lambda: "42")
    monkeypatch.setattr(bot, "NEWS_CHAT_ID", "-100777")
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append(cid) or True)
    assert bot.daily_briefing(now=now) is True
    assert sent == ["-100777"]


def test_daily_briefing_owner_without_group_on_actions_is_not_sent_privately(bot, monkeypatch):
    from datetime import datetime
    now = datetime(2026, 12, 13, 16, 5, tzinfo=bot.VN_TZ)
    bot.STATE["chats"] = {"42": {"paused": False, "revoked": False, "topics": [], "keywords": [], "watch_topics": [], "init": {}}}
    bot.STATE["items"] = {"i1": {"id": "i1", "title_vi": "Tin", "source": "S", "hot": 4, "ts": now.timestamp() - 600}}
    bot.STATE["briefing_day"] = ""
    bot.STATE.pop("briefing_try_at", None)
    monkeypatch.setattr(bot, "_owner_target", lambda: "42")
    monkeypatch.setattr(bot, "NEWS_CHAT_ID", "")
    monkeypatch.setattr(bot, "IS_ACTIONS", True)
    monkeypatch.setattr(bot, "ai_available", lambda: False)
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, text, *a, **k: sent.append(cid) or True)
    assert bot.daily_briefing(now=now) is False
    assert sent == []


# ---------------------------------------------------------------- 22, 23
def test_perm_alert_mark_only_written_after_owner_notified(bot, monkeypatch):
    monkeypatch.setattr(bot, "send", lambda *a, **k: None)
    bot._alert_permanent_tg_error("-100777", {"description": "chat <not> found"})
    assert "-100777" not in bot.STATE["tg_perm_alerts"]
    sent = []
    monkeypatch.setattr(bot, "send", lambda cid, msg, **k: sent.append(msg) or {"ok": True})
    bot._alert_permanent_tg_error("-100777", {"description": "chat <not> found"})
    assert "-100777" in bot.STATE["tg_perm_alerts"]
    assert "&lt;not&gt;" in sent[0]


def test_heartbeat_and_error_alert_marks_only_after_send(bot, monkeypatch):
    monkeypatch.setattr(bot, "_owner_target", lambda: "111")
    monkeypatch.setattr(bot, "send", lambda *a, **k: None)
    bot.STATE.pop("err_alert_at", None)
    bot.error_alert()
    assert not bot.STATE.get("err_alert_at")
    monkeypatch.setattr(bot, "send", lambda *a, **k: {"ok": True})
    bot.error_alert()
    assert bot.STATE.get("err_alert_at")


# ---------------------------------------------------------------- 25
def test_worker_clears_wake_before_cycle_not_after_wait(bot, monkeypatch):
    order = []

    class FakeWake:
        def clear(self):
            order.append("clear")

        def wait(self, timeout=None):
            order.append("wait")
            bot.STOP.set()
            return True

        def set(self):
            pass

    monkeypatch.setattr(bot, "WAKE", FakeWake())
    monkeypatch.setattr(bot, "run_cycle", lambda: order.append("run"))
    monkeypatch.setattr(bot, "_run_aux_job", lambda job: None)
    monkeypatch.setattr(bot, "_mark_scan_completed", lambda: None)
    t = threading.Thread(target=bot.worker)
    t.start()
    t.join(5)
    assert order[:3] == ["clear", "run", "wait"]


# ---------------------------------------------------------------- 26
def test_event_key_exercise_restraint_and_us_pronoun(bot):
    assert bot.event_key("Cambodia and Thailand exercise restraint after border clash") is None
    assert bot.event_key("Cambodia and China hold joint military exercise") is not None
    assert bot.event_key("China helps Cambodia as it says the pact is for us all") is None
    assert bot.event_key("U.S. and Cambodia hold joint naval exercise") is not None


# ---------------------------------------------------------------- 28
def test_state_items_without_timestamp_are_not_returned(bot):
    bot.STATE["items"] = {"n1": {"id": "n1", "title": "Campuchia vay vốn ADB", "title_vi": "Campuchia vay vốn ADB", "summary": ""}}
    assert bot._query_state_items("Campuchia vay vốn ADB", days=45) == []


def test_hoi_survives_unparseable_ts(bot):
    bot.STATE["items"] = {"n2": {"id": "n2", "title_vi": "Campuchia vay vốn ADB", "title": "x", "summary": "",
                                 "ts": "không phải số", "stored": time.time()}}
    out = bot._answer_from_state_items("/hoi", "Campuchia vay vốn ADB")
    assert "Campuchia" in out


def test_warn_open_owner_claim(bot, monkeypatch, caplog):
    monkeypatch.setattr(bot, "ALLOWED_USERS", set())
    monkeypatch.setattr(bot, "IS_ACTIONS", False)
    monkeypatch.setattr(bot, "_env_owner_id", lambda: None)
    bot.STATE["owner"] = None
    assert bot.warn_open_owner_claim() is True
    bot.STATE["owner"] = "111"
    assert bot.warn_open_owner_claim() is False


# ---------------------------------------------------------------- bổ sung khi soát trước merge
def test_event_key_keeps_us_written_in_capitals(bot):
    us_drill = "Why Cambodia is reviving US military drills despite close China ties"
    golden_dragon = "Cambodia, China conclude Golden Dragon military exercise, reaffirm defence ties"
    assert not bot.same_event_rule(us_drill, golden_dragon)      # mất "US" thì bị coi là trùng và bỏ tin
    assert bot.same_event_rule("Cambodia and US launch joint military exercise Angkor Sentinel",
                               "US, Cambodia begin Angkor Sentinel joint drills")
    assert bot.event_key("Cambodia tells China: join us in military exercise") == (
        frozenset({"kh", "cn"}), frozenset({"exercise"}))


def test_event_key_restraint_and_troop_exercises(bot):
    assert bot.event_key("Thai military urged to exercise maximum restraint with Cambodia") is None
    assert bot.event_key("US State Department warns travelers to exercise caution in Cambodia") is None
    assert bot.event_key("Chinese troops arrive in Cambodia for exercise Golden Dragon-2026") is not None


def test_key_denied_on_every_model_rotates_to_next_key(bot, monkeypatch):
    monkeypatch.setattr(bot, "_gemini_keys", lambda: ["K1", "K2"])
    monkeypatch.setattr(bot, "_gem_key_cool", {})
    monkeypatch.setattr(bot, "model_candidates", lambda: ["gemini-a", "gemini-b"])
    monkeypatch.setitem(bot._models, "discovered", True)

    def post(_url, *, headers, **_k):
        if headers["x-goog-api-key"] == "K1":
            return _Resp({"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "key reported as leaked"}}, 403)
        return _Resp({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    monkeypatch.setattr(bot.requests, "post", post)
    assert bot._gemini_call("p") == "ok"
    assert bot._gem_key_cool["K1"] > time.time() + 3000


def test_model_specific_403_still_uses_the_next_model(bot, monkeypatch):
    monkeypatch.setattr(bot, "model_candidates", lambda: ["gemini-a", "gemini-b"])
    monkeypatch.setitem(bot._models, "discovered", True)
    ok = _Resp({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
    monkeypatch.setattr(bot.requests, "post", lambda url, **_k: _Resp("denied", 403) if "gemini-a" in url else ok)
    text, status, _cd = bot._gemini_call_with_key("p", "A" * 40, time.time() + 60)
    assert (text, status) == ("ok", "ok")


def test_cooling_chat_keeps_new_items_for_the_next_cycle(bot):
    cs = bot.chat_state("7")
    bot._tg_chat_cooldown[str(bot.news_target("7"))] = time.time() + 600
    bot.deliver("7", cs, {"summary": False}, [(_item("c1"), {"t"})], time.time())
    assert "c1" in cs["translation_pending"] and "c1" not in cs.get("sent", {})

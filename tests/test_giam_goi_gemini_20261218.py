"""4 bản sửa Boss duyệt 18/12 để giảm gọi Gemini: tạm dừng chat đã nâng cấp + nhớ kết luận soát trùng,
nhớ key hết lượt ngày qua lần chạy, chia đôi lô lọc quá lớn, đếm lượt AI theo khâu trong RUNSUM."""
import json
from datetime import datetime

import pytest

import bot

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"
FINAL_MARK = "soát tin trùng lần cuối"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    for k, v in (("items", {}), ("event_merge_calls", {}), ("event_merged", []), ("event_merge_seen", {}),
                 ("final_dedupe_ok", {}), ("tg_migrated", {}), ("gemini_key_cool", {}), ("tg_perm_alerts", {})):
        monkeypatch.setitem(bot.STATE, k, v)
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "log_dropped", lambda *a, **k: None)
    monkeypatch.setattr(bot, "save_state", lambda: None)
    for k in ("FINAL_DEDUPE", "EVENT_MERGE", "EVENT_MERGE_MAX_CALLS", "DEDUPE_HOLD"):
        monkeypatch.delenv(k, raising=False)


def _item(item_id, title_vi):
    bot._summary_cache[item_id] = {"summary": "", "title_vi": title_vi}
    return {"id": item_id, "title": title_vi, "title_vi": title_vi, "desc": "", "source": "t",
            "link": f"https://example.com/{item_id}", "ts": NOW}


def _sent(item_id, title_vi):
    bot.STATE["items"][item_id] = {"id": item_id, "title": "orig", "title_vi": title_vi, "summary": "",
                                   "to": {CID: NOW - 20 * 3600}}


FAIR = "Khai mạc Hội chợ Thương mại Campuchia lần thứ 19"


# 1. Chat đã nâng cấp: 20/12 gửi thẳng tới ID mới Telegram báo (không đổi Secret); chỉ tạm dừng khi ID mới
#    cũng đã báo nâng cấp (gửi chắc chắn lỗi): không soát AI, tin vẫn trong hàng chờ.
def test_migrated_chat_is_forwarded_to_new_id(monkeypatch):
    monkeypatch.setattr(bot, "_owner_target", lambda: None)
    bot._alert_permanent_tg_error(CID, {"migrate_to_chat_id": -1009})
    assert bot._chat_migrated(CID) == "-1009"
    assert str(bot.news_target(CID)) == "-1009"
    assert bot._chat_migrated(CID, now=bot.time.time() + bot.TG_MIGRATED_PAUSE_SEC + 1) is None


def test_migrated_chain_pauses_pre_send_screen_without_ai(monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "gemini", lambda p: calls.append(p))
    monkeypatch.setattr(bot, "_owner_target", lambda: None)
    monkeypatch.setattr(bot, "news_target", lambda cid: "-1009")
    bot._alert_permanent_tg_error("-1009", {"migrate_to_chat_id": -1010})
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc")
    cs = {"pending": {"new": {}}}
    assert bot._pre_send_screen(CID, cs, [(_item("new", FAIR), set())], bot.time.time()) == []
    assert calls == [] and "new" in cs["pending"]


def test_other_chats_are_not_paused():
    bot.STATE["tg_migrated"] = {"-1": {"to": "-1009", "ts": NOW}}
    assert bot._chat_migrated(CID, NOW) is None


# 1b. Kết luận "không trùng" của AI được nhớ: tin kẹt hàng chờ không bị hỏi lại mỗi vòng
def test_final_dedupe_verdict_is_reused_until_candidates_change(monkeypatch):
    calls = []

    def fake(prompt):
        calls.append(prompt)
        return json.dumps([{"i": 1, "dup": False}]) if FINAL_MARK in prompt else None

    monkeypatch.setattr(bot, "gemini", fake)
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc")
    entries = [(_item("new", FAIR), set())]
    assert bot._final_dedupe_ids(CID, entries, NOW) == set()
    asked = sum(FINAL_MARK in p for p in calls)
    assert asked == 1
    assert bot._final_dedupe_ids(CID, entries, NOW + 600) == set()
    assert sum(FINAL_MARK in p for p in calls) == asked          # không hỏi lại
    _sent("old2", "Hội chợ Thương mại Campuchia lần 19 đón 300 gian hàng")
    bot._final_dedupe_ids(CID, entries, NOW + 1200)
    assert sum(FINAL_MARK in p for p in calls) == asked + 1      # ứng viên đổi thì hỏi lại


def test_final_dedupe_invalid_answer_is_not_remembered(monkeypatch):
    monkeypatch.setattr(bot, "gemini", lambda p: None)
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc")
    bot._final_dedupe_ids(CID, [(_item("new", FAIR), set())], NOW)
    assert not bot.STATE["final_dedupe_ok"]


# 2. Key hết lượt ngày được nhớ qua lần chạy sau (theo dấu vân tay, không lưu key)
class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)
        self.headers = {}

    def json(self):
        return self._payload


def test_daily_quota_key_is_skipped_next_run_until_pacific_reset(monkeypatch):
    monkeypatch.setattr(bot, "_gemini_keys", lambda: ["K1-secret", "K2-secret"])
    monkeypatch.setattr(bot, "_gem_key_cool", {})
    monkeypatch.setattr(bot, "model_candidates", lambda: ["gemini-a"])
    monkeypatch.setitem(bot._models, "discovered", True)

    def post(_url, *, headers, **_k):
        if headers["x-goog-api-key"] == "K1-secret":
            return _Resp(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                         "message": "Daily quota exceeded"}})
        return _Resp(200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    monkeypatch.setattr(bot.requests, "post", post)
    assert bot._gemini_call("p") == "ok"
    book = bot.STATE.get("gemini_model_cool", {})
    assert f'{bot._gemini_key_fp("K1-secret")}:gemini-a' in book
    assert bot.STATE.get("gemini_key_cool", {}) == {}
    assert "secret" not in json.dumps(book)
    reset = bot._next_gemini_quota_reset()
    assert abs(book[f'{bot._gemini_key_fp("K1-secret")}:gemini-a'] - reset) < 5
    monkeypatch.setattr(bot, "_gem_key_cool", {})                  # lần chạy mới: bộ nhớ trong RAM trống
    assert bot._active_gemini_keys() == ["K1-secret", "K2-secret"]
    bot._tls.gemini_key_fp = bot._gemini_key_fp("K1-secret")
    assert bot._gemini_model_is_cooled(bot._tls.gemini_key_fp, "gemini-a")
    bot._tls.gemini_key_fp = bot._gemini_key_fp("K2-secret")
    assert not bot._gemini_model_is_cooled(bot._tls.gemini_key_fp, "gemini-a")
    assert bot._active_gemini_keys(now=reset + 1) == ["K1-secret", "K2-secret"]


def test_next_reset_is_pacific_midnight():
    ts = datetime(2026, 12, 18, 10, 0, tzinfo=bot.VN_TZ).timestamp()   # 19:00 ngày 17/12 giờ Thái Bình Dương
    assert bot._next_gemini_quota_reset(ts) == datetime(2026, 12, 18, 15, 1, tzinfo=bot.VN_TZ).timestamp()


# 3. Lô lọc liên quan không được chấm bài nào thì chia đôi thử lại một lần
def _pairs(n):
    return [({"id": f"r{i}", "title": f"Campuchia ký thỏa thuận số {i}", "desc": "", "source": "t",
              "link": f"https://example.com/r{i}", "ts": NOW}, "Campuchia") for i in range(n)]


def test_unscored_large_relevance_batch_is_split_once(monkeypatch):
    monkeypatch.setattr(bot, "ai_fallback_batch_size", lambda n: n)
    monkeypatch.setattr(bot, "RELEVANCE_SPLIT_SLOW_SEC", 0.0)   # 19/12: chỉ chia khi lời gọi chậm; giả lập quá thời gian
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    sizes = []

    def fake(prompt):
        n = prompt.count("Theo dõi: «")
        sizes.append(n)
        if n > 6:
            return None                                               # lô to: quá thời gian
        return json.dumps([{"i": i, "ok": False, "c": "hi", "s": 1, "level": "C", "domain": 1, "r": "x"}
                           for i in range(1, n + 1)])

    monkeypatch.setattr(bot, "gemini", fake)
    bot.ai_relevant(_pairs(10))
    assert sizes == [10, 5, 5]
    assert all((f"r{i}", "Campuchia") in bot._relevance_cache for i in range(10))


def test_small_or_scored_batch_is_not_split(monkeypatch):
    monkeypatch.setattr(bot, "ai_fallback_batch_size", lambda n: n)
    monkeypatch.setattr(bot, "_relevance_cache", {})
    monkeypatch.setattr(bot, "_relevance_cache_provider", {})
    sizes = []
    monkeypatch.setattr(bot, "gemini", lambda p: sizes.append(p.count("Theo dõi: «")))
    bot.ai_relevant(_pairs(5))
    assert sizes == [5]


# 4. RUNSUM có số lượt AI theo khâu
def test_ai_calls_are_counted_per_stage(monkeypatch):
    monkeypatch.setitem(bot.SESSION_STATS, "ai_stage", {})
    monkeypatch.setattr(bot, "GEMINI_KEY", "k")
    monkeypatch.setattr(bot, "_try_gemini_provider", lambda p: "ok")

    def summarize_stage():
        return bot.gemini("p")

    summarize_stage()
    summarize_stage()
    assert bot.SESSION_STATS["ai_stage"] == {"summarize_stage": 2}
    lines = []
    monkeypatch.setattr(bot.log, "info", lambda fmt, *a: lines.append(fmt % a))
    bot.log_run_ledger()
    runsum = json.loads(next(x for x in lines if x.startswith("RUNSUM "))[7:])
    assert runsum["ai_stage"] == {"summarize_stage": 2}

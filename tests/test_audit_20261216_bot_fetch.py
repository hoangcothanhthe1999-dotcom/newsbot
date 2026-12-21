"""Hồi quy cho các lỗi audit 16/12/2026 ở phần đầu bot.py (cấu hình, state, sức khỏe nguồn, đọc nguồn, AI provider)."""
import hashlib
import importlib
import json
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "123456:FAKE-TOKEN_test"


def _import_bot(monkeypatch, tmp_path, **env):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    return importlib.import_module("bot")


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    mod = _import_bot(monkeypatch, tmp_path, NEWSBOT_LOG_FILE="")
    monkeypatch.setattr(mod, "robots_allows", lambda *_a, **_kw: True)
    monkeypatch.setattr(mod, "public_url_ok", lambda *_a, **_kw: True)
    yield mod


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _resp(status, text="<html></html>", url="https://example.com/", headers=None, content=b""):
    def raise_for_status():
        if status >= 400:
            raise RuntimeError(f"HTTP {status}")
    return SimpleNamespace(status_code=status, text=text, url=url, headers=headers or {}, content=content,
                           raise_for_status=raise_for_status)


# ------------------------------------------------------------------ 1. móc cho test: log file / .env
def _file_handlers(path):
    return [h for h in logging.getLogger().handlers
            if isinstance(h, RotatingFileHandler) and h.baseFilename == os.path.abspath(path)]


def test_log_file_env_empty_disables_file_handler(monkeypatch, tmp_path):
    default = os.path.join(ROOT, "newsbot.log")
    before = len(_file_handlers(default))
    _import_bot(monkeypatch, tmp_path, NEWSBOT_LOG_FILE="")
    assert len(_file_handlers(default)) == before


def test_log_file_env_path_is_used_once_across_reimports(monkeypatch, tmp_path):
    path = str(tmp_path / "custom.log")
    try:
        _import_bot(monkeypatch, tmp_path, NEWSBOT_LOG_FILE=path)
        _import_bot(monkeypatch, tmp_path, NEWSBOT_LOG_FILE=path)
        _import_bot(monkeypatch, tmp_path, NEWSBOT_LOG_FILE=path)
        assert len(_file_handlers(path)) == 1
    finally:
        for h in _file_handlers(path):
            logging.getLogger().removeHandler(h)
            h.close()


def test_disable_dotenv_skips_loading(monkeypatch, tmp_path):
    calls = []
    real_exists = os.path.exists

    def spy(p):
        if str(p).endswith(os.sep + ".env"):
            calls.append(p)
        return real_exists(p)

    monkeypatch.setattr(os.path, "exists", spy)
    _import_bot(monkeypatch, tmp_path, NEWSBOT_LOG_FILE="", NEWSBOT_DISABLE_DOTENV="1")
    assert calls == []
    _import_bot(monkeypatch, tmp_path, NEWSBOT_LOG_FILE="", NEWSBOT_DISABLE_DOTENV=None)
    assert calls, "mặc định vẫn đọc .env"


# ------------------------------------------------------------------ 2. 503 là lỗi tạm, không phải bị chặn
def test_503_is_not_a_block_code_and_not_deliberate(bot):
    assert 503 not in bot.BLOCK_CODES
    err = bot.SourceTemporarilyUnavailable(503, 120)
    assert "bị từ chối" not in str(err)
    assert not bot._is_deliberate_block(str(err))
    assert bot._is_deliberate_block("HTTP 403 (bị từ chối)")


def test_feed_503_short_cooldown_for_critical_and_retry_after(bot, monkeypatch):
    url = "https://mef.gov.kh/feed/"
    monkeypatch.setattr(bot, "_is_critical_source", lambda u: True)
    monkeypatch.setattr(bot, "domain_slot", lambda _u: _Null())
    monkeypatch.setattr(bot.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(bot, "robots_get", lambda *a, **k: _resp(503, headers={"Retry-After": ""}))
    for _ in range(8):   # nhiều lần lỗi liên tiếp: vẫn trần 30 phút của nguồn chính thức lỗi tạm
        bot.health(url)["skip_until"] = 0
        assert bot._fetch_feed(url) == []
    h = bot.health(url)
    assert "bị từ chối" not in h["err"] and "503" in h["err"]
    assert h["skip_until"] - time.time() <= 1800 + 5
    # Retry-After vẫn được tôn trọng
    bot.health(url)["skip_until"] = 0
    monkeypatch.setattr(bot, "robots_get", lambda *a, **k: _resp(503, headers={"Retry-After": "5400"}))
    bot._fetch_feed(url)
    assert bot.health(url)["skip_until"] - time.time() >= 5400 - 5


def test_fetch_page_503_tries_reader_and_keeps_retry_after(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: _resp(503, headers={"Retry-After": "900"}))
    monkeypatch.setattr(bot, "_reader_links", lambda url, base_url=None: calls.append(url) or (None, None))
    with pytest.raises(bot.SourceTemporarilyUnavailable) as ei:
        bot.fetch_page("https://example.com/", "Example")
    assert calls == ["https://example.com/"]
    assert ei.value.retry_after == 900
    bot.mark_fail("src:https://example.com/", ei.value)
    assert bot.health("src:https://example.com/")["skip_until"] - time.time() >= 900 - 5


def test_article_503_blocks_briefly_not_six_hours(bot, monkeypatch):
    monkeypatch.setattr(bot, "domain_slot", lambda _u: _Null())
    monkeypatch.setattr(bot, "robots_get", lambda *a, **k: _resp(503))
    bot._article_block.clear()
    assert bot._fetch_article_text({"real_link": "https://news.example/a"}, require_fulltext_setting=False) == ""
    assert bot._article_block["news.example"] - time.time() <= 1800 + 5


# ------------------------------------------------------------------ 3. resolve_source non-200
def test_resolve_source_non_200_is_short_lived(bot, monkeypatch):
    monkeypatch.setattr(bot, "domain_slot", lambda _u: _Null())
    calls = []
    monkeypatch.setattr(bot, "robots_get", lambda u, **k: calls.append(u) or _resp(403, url=u))
    url = "https://blocked.example/"
    res = bot.resolve_source(url)
    assert res["error"] == "HTTP 403"
    # quá ROBOTS_RETRY_TTL thì dò lại (không khóa 7 ngày)
    bot.STATE["resolved"][url]["at"] = time.time() - bot.ROBOTS_RETRY_TTL - 1
    bot.resolve_source(url)
    assert len(calls) == 2


# ------------------------------------------------------------------ 4. Google -> Bing: truy vấn gốc không bị lọc tiêu đề
def test_collect_topic_base_query_via_bing_not_title_filtered(bot, monkeypatch):
    monkeypatch.setitem(bot.TOPICS, "zz_test", {"gnews": ["foo query"], "filter": ["zzqqxx"]})
    monkeypatch.setattr(bot, "topic_feeds", lambda key: [])
    monkeypatch.setattr(bot, "google_news_temporarily_blocked", lambda: True)
    monkeypatch.setattr(bot, "global_discovery_urls", lambda key: [])
    monkeypatch.setattr(bot, "fresh", lambda *a, **k: True)
    monkeypatch.setattr(bot, "has_protected_news_signal", lambda it: False)
    url = bot.bing_news_url("foo query", "vi")
    assert bot.topic_gnews("zz_test") == [url]
    it = {"id": "1", "title": "Weather is nice", "desc": "", "link": "https://x.example/a"}
    assert bot.collect_topic("zz_test", {url: [it]}, time.time()) == [it]


# ------------------------------------------------------------------ 5. sổ link trang: không cắt link còn trên trang
def test_page_registry_never_prunes_links_still_on_page(bot, monkeypatch):
    page = "https://page.example/"
    now = time.time()
    evergreen = [f"https://page.example/news/evergreen-{i}" for i in range(3)]
    seen = {lk: now - 40 * 86400 for lk in evergreen}   # thấy lần đầu đã lâu, vẫn ở trên trang
    seen.update({f"https://page.example/news/old-{i}": now - 5 * 86400 for i in range(805)})
    bot.STATE["pg"][page] = dict(seen)
    links = {lk: f"Evergreen story number {i}" for i, lk in enumerate(evergreen)}
    monkeypatch.setattr(bot, "domain_slot", lambda _u: _Null())
    monkeypatch.setattr(bot, "robots_get", lambda u, **k: _resp(200, url=u))
    monkeypatch.setattr(bot, "_page_links", lambda text, url: dict(links))
    items = bot.fetch_page(page, "Page")
    reg = bot.STATE["pg"][page]
    assert len(reg) == 800
    for lk in evergreen:
        assert reg[lk] == pytest.approx(now - 40 * 86400)   # giữ mốc lần đầu thấy (độ mới của tin)
        assert bot.STATE["pg_last"][page][lk] >= int(now)
    assert all(it["effective_published_at"] < now - 30 * 86400 for it in items)
    assert set(bot.STATE["pg_last"][page]) <= set(reg)


def test_page_registry_prunes_by_last_seen(bot, monkeypatch):
    page = "https://page2.example/"
    now = time.time()
    on_page = [f"https://page2.example/n/{i}" for i in range(3)]
    old_first_recent_last = "https://page2.example/n/old-but-recently-seen"
    seen = {lk: now - 3600 for lk in on_page}
    seen[old_first_recent_last] = now - 90 * 86400
    seen.update({f"https://page2.example/n/gone-{i}": now - 10 * 86400 for i in range(800)})
    bot.STATE["pg"][page] = seen
    bot.STATE["pg_last"] = {page: {old_first_recent_last: int(now - 60)}}
    monkeypatch.setattr(bot, "domain_slot", lambda _u: _Null())
    monkeypatch.setattr(bot, "robots_get", lambda u, **k: _resp(200, url=u))
    monkeypatch.setattr(bot, "_page_links", lambda text, url: {lk: f"Story {lk[-1]} headline" for lk in on_page})
    bot.fetch_page(page, "Page")
    reg = bot.STATE["pg"][page]
    assert len(reg) == 800
    assert old_first_recent_last in reg   # lần đầu thấy cũ nhất nhưng lần cuối thấy mới: không bị cắt trước


# ------------------------------------------------------------------ 6. Groq/Cerebras: hạn mức ngày có gợi ý chờ
GROQ_TPD = ("Rate limit reached for model `openai/gpt-oss-120b` on tokens per day (TPD): Limit 200000, "
            "Used 199500, Requested 1200. Please try again in 10m48.5s.")


def test_daily_quota_prefers_hint_when_trusted(bot):
    assert bot._rate_limit_cooldown({"retry-after": "900"}, body=GROQ_TPD, trust_daily_hint=True) == 900.0
    assert bot._rate_limit_cooldown({}, body=GROQ_TPD, trust_daily_hint=True) == pytest.approx(648.5)
    assert bot._rate_limit_cooldown({}, body="Daily quota exceeded", trust_daily_hint=True) == 86400.0
    assert bot._rate_limit_cooldown({"Retry-After": "999999"}, body=GROQ_TPD, trust_daily_hint=True) == 86400.0
    # mặc định (Gemini/Cloudflare/OpenRouter): giữ hành vi cũ, hạn mức ngày nghỉ 24 giờ
    assert bot._rate_limit_cooldown({"retry-after": "648"}, body=GROQ_TPD) == 86400.0


@pytest.mark.parametrize("call,state", [("_groq_call", "_groq"), ("_cerebras_call", "_cerebras")])
def test_groq_cerebras_tpd_with_hint_not_disabled_for_a_day(bot, monkeypatch, call, state):
    monkeypatch.setattr(bot, "GROQ_KEY", "fake")
    monkeypatch.setattr(bot, "CEREBRAS_KEY", "fake")
    getattr(bot, state).update(off_until=0.0, last=0.0)
    monkeypatch.setattr(bot.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: SimpleNamespace(
        status_code=429, text=GROQ_TPD, headers={"retry-after": "649"}))
    now = time.time()
    assert getattr(bot, call)("p") is None
    off = getattr(bot, state)["off_until"]
    assert now + 600 <= off <= now + 700


# ------------------------------------------------------------------ 7. save_state: bản chụp cũ không ghi đè bản mới
def test_save_state_older_snapshot_never_overwrites_newer(bot, monkeypatch):
    gate, a_waiting = threading.Event(), threading.Event()
    real_lock = threading.Lock()

    class GateLock:
        def __enter__(self):
            if threading.current_thread().name == "older":
                a_waiting.set()
                gate.wait(5)
            real_lock.acquire()
            return self

        def __exit__(self, *_a):
            real_lock.release()
            return False

    monkeypatch.setattr(bot, "_save_file_lock", GateLock())
    bot.STATE["marker"] = "old"
    t = threading.Thread(target=bot.save_state, name="older")
    t.start()
    assert a_waiting.wait(5)
    bot.STATE["marker"] = "new"
    bot.save_state()
    gate.set()
    t.join(5)
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        assert json.load(f)["marker"] == "new"


def test_save_state_while_holding_state_lock_does_not_deadlock(bot):
    done = []

    def worker():
        with bot.state_lock:
            bot.save_state()
        done.append(1)

    threads = [threading.Thread(target=worker) for _ in range(4)] + [threading.Thread(target=bot.save_state)
                                                                       for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(done) == 4 and not any(t.is_alive() for t in threads)


# ------------------------------------------------------------------ 8. kênh Telegram ngoài cấu hình / kênh đã tắt
class _FakeReader:
    def fetch(self, username, n):
        return [{"id": 1, "text": "Tiêu đề tin\nNội dung", "channel": username, "photo": None,
                 "url": f"https://t.me/{username}/1", "published_raw": None, "ts": time.time()}]


def test_unconfigured_channel_is_not_official(bot, monkeypatch):
    monkeypatch.setattr(bot, "tg_reader", None)
    monkeypatch.setattr(bot, "web_reader", _FakeReader())
    bot.STATE["channels"] = [{"u": "conf_chan", "title": "Conf"}]
    assert bot.fetch_channel("not_configured_xyz")[0]["official"] is False
    assert bot.fetch_channel("conf_chan")[0]["official"] is True


def test_fallback_skips_disabled_channel(bot, monkeypatch):
    import source_intelligence
    bot.STATE["channels"] = [{"u": "OffChan", "title": "Off", "disabled": True}]
    monkeypatch.setattr(source_intelligence, "resolve_fallback_plan", lambda key, h: [
        {"source_id": "tgch:offchan", "method": "telegram_web"},
        {"source_id": "rss:https://feed.example/rss", "method": "rss"},
    ])
    fetched = []
    monkeypatch.setattr(bot, "fetch_channel", lambda u: fetched.append(u) or [{"link": "x1"}])
    monkeypatch.setattr(bot, "fetch_feed", lambda u: fetched.append(u) or [{"link": "y1"}])
    out = bot._fetch_fallback_items("src:https://primary.example/")
    assert fetched == ["https://feed.example/rss"]
    assert out == [{"link": "y1"}]


# ------------------------------------------------------------------ 9. tăng trưởng không giới hạn
def test_trace_seen_cleared_on_new_vn_day(bot, monkeypatch):
    bot._trace_seen.clear()
    bot._trace_seen_day[0] = "2000-01-01"
    bot._trace_seen.add(("old", "x", "y"))
    bot.trace("collect", "dropped", "test_reason", {"title": "T", "link": "https://a.example/1"})
    assert ("old", "x", "y") not in bot._trace_seen
    assert len(bot._trace_seen) == 1


def test_trace_seen_capped(bot, monkeypatch):
    monkeypatch.setattr(bot, "TRACE_SEEN_MAX", 3)
    bot._trace_seen.clear()
    for i in range(10):
        bot.trace("collect", "dropped", "r", {"title": f"T{i}", "link": f"https://a.example/{i}"})
    assert len(bot._trace_seen) <= 3


def test_prune_state_drops_stale_resolved_and_pg(bot):
    now = time.time()
    old, recent = now - 40 * 86400, now - 86400
    bot.STATE["resolved"] = {
        "https://gone.example/": {"type": "page", "url": "https://gone.example/", "at": old},
        "https://live.example/": {"type": "rss", "url": "https://live.example/f", "at": recent},
        "https://noat.example/": {"type": "rss", "url": "https://noat.example/f"},
    }
    bot.STATE["health"] = {"https://polled.example/feed": {"last_attempt": recent, "last_ok": recent}}
    bot.STATE["pg"] = {
        "https://gone.example/": {"https://gone.example/a": old},
        "https://static.example/": {"https://static.example/a": old},   # trang tĩnh nhưng vẫn còn thấy link
        "px:Old": {"https://px.example/a": old},
        "disc:https://polled.example/feed": {"id1": old},   # nguồn vẫn đọc: giữ
        "disc:https://unpolled.example/feed": {"id2": old},
        "https://fresh.example/": {"https://fresh.example/a": recent},
    }
    bot.STATE["pg_last"] = {"https://static.example/": {"https://static.example/a": int(recent)},
                            "https://gone.example/": {"https://gone.example/a": int(old)}}
    bot.prune_state()
    assert set(bot.STATE["resolved"]) == {"https://live.example/", "https://noat.example/"}
    assert set(bot.STATE["pg"]) == {"https://static.example/", "disc:https://polled.example/feed",
                                    "https://fresh.example/"}
    assert set(bot.STATE["pg_last"]) == {"https://static.example/"}


# ------------------------------------------------------------------ 10. không ghi chat id thô ra sổ quyết định
def test_trace_hashes_chat_id(bot):
    bot._trace_seen.clear()
    bot.trace("send", "sent", "sent", {"title": "T", "link": "https://a.example/c"}, chat="987654321")
    with open(bot.DECISIONS_FILE, encoding="utf-8") as f:
        recs = [json.loads(line) for line in f if line.strip()]
    rec = [r for r in recs if r.get("stage") == "send"][-1]
    assert "987654321" not in json.dumps(rec)
    assert rec["chat"] == bot.trace_chat_ref("987654321")
    assert rec["chat"].startswith("c:") and len(rec["chat"]) == 12
    assert rec["chat"] != "c:" + hashlib.sha256(b"987654321").hexdigest()[:10]   # có token: khóa HMAC, không dò ngược
    assert bot.trace_chat_ref("987654321") == bot.trace_chat_ref(987654321)


# ------------------------------------------------------------------ 11. PDF watchlist tải theo luồng, có trần
class _StreamResp:
    def __init__(self, chunks, headers=None):
        self.status_code = 200
        self.headers = headers or {}
        self._chunks = chunks
        self.read = 0
        self.closed = False

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        for c in self._chunks:
            self.read += len(c)
            yield c

    def close(self):
        self.closed = True


def test_watchlist_bytes_rejects_large_content_length(bot, monkeypatch):
    r = _StreamResp([b"x" * 10], headers={"Content-Length": str(10 * 1024 * 1024)})
    kw = {}
    monkeypatch.setattr(bot, "safe_get", lambda url, **k: kw.update(k) or r)
    assert bot._fetch_watchlist_bytes("https://x.example/a.pdf") == b""
    assert kw.get("stream") is True and r.read == 0 and r.closed


def test_watchlist_bytes_stops_reading_past_limit(bot, monkeypatch):
    chunks = [b"x" * 1024] * 100
    r = _StreamResp(chunks)
    monkeypatch.setattr(bot, "safe_get", lambda url, **k: r)
    assert bot._fetch_watchlist_bytes("https://x.example/a.pdf", max_bytes=4096) == b""
    assert r.read <= 5 * 1024 and r.closed
    r2 = _StreamResp([b"%PDF", b"-1.4"])
    monkeypatch.setattr(bot, "safe_get", lambda url, **k: r2)
    assert bot._fetch_watchlist_bytes("https://x.example/b.pdf") == b"%PDF-1.4"

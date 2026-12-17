"""Hồi quy kiểm toán 17/12/2026, Lô 2: bot.py quét nguồn, state, log. Không gọi mạng thật."""
import importlib
import json
import logging
import os
import sys
import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:" + "A" * 40)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    mod.STATE["chats"] = {}
    mod.STATE["health"] = {}
    mod.STATE["pg"] = {}
    mod.STATE["pg_last"] = {}
    mod.STATE["pg_sig"] = {}
    mod._feed_cache.clear()
    yield mod
    sys.path.remove(ROOT)


# ---- 1. _is_deliberate_block
@pytest.mark.parametrize("err", [
    "Read timed out. url: https://a.example/feed/14031",
    "Connection reset for https://a.example/feed/403/index.xml",
    "HTTPConnectionPool(host='a.example', port=4290): timed out",
    "lỗi mạng sau 14010 ms",
])
def test_01_digits_inside_url_or_number_are_not_a_block(bot, err):
    assert not bot._is_deliberate_block(err)


@pytest.mark.parametrize("err", [
    "HTTP 403 (bị từ chối)", "401 Client Error: Unauthorized for url: https://a.example/x",
    "HTTP 429", "robots.txt không xác minh được (HTTP 403)", "robots.txt không cho phép theo dõi",
])
def test_01_real_blocks_still_detected(bot, err):
    assert bot._is_deliberate_block(err)


# ---- 2. fetch_page: bài mới ở vị trí > 120
def test_02_new_link_beyond_120_is_returned(bot, monkeypatch):
    url = "https://paper.example/"
    links = {f"https://paper.example/news/{i}": f"Article number {i}" for i in range(150)}
    resp = SimpleNamespace(status_code=200, text="<title>P</title>", url=url, headers={},
                           raise_for_status=lambda: None)
    monkeypatch.setattr(bot, "robots_allows", lambda u: True)
    monkeypatch.setattr(bot, "domain_slot", lambda u: nullcontext())
    monkeypatch.setattr(bot, "robots_get", lambda u, **k: resp)
    monkeypatch.setattr(bot, "_page_links", lambda t, u: dict(links))
    assert len(bot.fetch_page(url)) == 120   # lần đầu: không đổ cả trang
    new = "https://paper.example/news/brand-new"
    links[new] = "Brand new article at the bottom"
    got = [it["link"] for it in bot.fetch_page(url)]
    assert new in got
    assert len(got) == 121


# ---- 3. _retry_after_seconds
def test_03_superscript_digit_does_not_raise(bot):
    assert bot._retry_after_seconds(SimpleNamespace(headers={"Retry-After": "\u00b2"})) is None


def test_03_http_date_is_parsed(bot):
    from email.utils import formatdate
    got = bot._retry_after_seconds(SimpleNamespace(headers={"Retry-After": formatdate(time.time() + 600, usegmt=True)}))
    assert got is not None and 500 < got <= 601


@pytest.mark.parametrize("raw", ["inf", "nan"])
def test_03_non_finite_is_ignored(bot, raw):
    assert bot._retry_after_seconds(SimpleNamespace(headers={"Retry-After": raw})) is None


# ---- 4. fetch_page giữ Retry-After của 429
def test_04_reader_blocked_carries_retry_after(bot, monkeypatch):
    resp = SimpleNamespace(status_code=429, headers={"Retry-After": "7200"})
    monkeypatch.setattr(bot, "robots_allows", lambda u: True)
    monkeypatch.setattr(bot, "domain_slot", lambda u: nullcontext())
    monkeypatch.setattr(bot, "robots_get", lambda u, **k: resp)
    with pytest.raises(bot.ReaderBlocked) as ei:
        bot.fetch_page("https://paper.example/")
    assert getattr(ei.value, "retry_after", None) == 7200


# ---- 5. detect_lang
@pytest.mark.parametrize("text", ["Le Cambodge a signé un accord à Paris", "Camboya firmó un acuerdo económico"])
def test_05_french_spanish_are_not_vietnamese(bot, text):
    assert bot.detect_lang(text) != "vi"


@pytest.mark.parametrize("text", ["Hun Manet meets Chinese envoy 王 in Phnom Penh", "Cambodia opens new ក border post with Thailand"])
def test_05_single_foreign_character_does_not_flip(bot, text):
    assert bot.detect_lang(text) == "en"


@pytest.mark.parametrize("text,want", [
    ("Thủ tướng Campuchia thăm Trung Quốc", "vi"), ("Biên giới được mở lại", "vi"),
    ("柬埔寨首相访华", "zh"), ("កម្ពុជា និងថៃ", "km"), ("カンボジアの首相", "ja"), ("Cambodia GDP grows", "en"),
])
def test_05_existing_detection_kept(bot, text, want):
    assert bot.detect_lang(text) == want


# ---- 6. ghi state bền
def test_06_save_state_fsyncs_and_uses_unique_tmp(bot, monkeypatch):
    synced, sources = [], []
    real_replace = os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: synced.append(fd))

    def spy(src, dst):
        sources.append(src)
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    bot.save_state()
    bot.save_state()
    assert synced
    assert len(set(sources)) == 2
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        assert isinstance(json.load(f), dict)


def test_06_failed_write_leaves_no_tmp(bot, monkeypatch, tmp_path):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(json, "dump", boom)
    with pytest.raises(OSError):
        bot.save_state()
    assert [p for p in os.listdir(tmp_path) if "tmp" in p] == []


# ---- 7. nguồn dự phòng rỗng không bị gọi lại mỗi vòng
def test_07_empty_fallback_not_repeated_every_scan(bot, monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "_fetch_fallback_items", lambda key, **k: calls.append(key) or [])
    bot.health("src:https://down.example/")["skip_until"] = time.time() + 3600
    bot.fetch_source("https://down.example/")
    bot.fetch_source("https://down.example/")
    assert len(calls) == 1


# ---- 8. không gửi query / userinfo cho dịch vụ trung gian
def test_08_reader_strips_query(bot, monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "READER_FALLBACK", True)
    monkeypatch.setattr(bot, "domain_slot", lambda u: nullcontext())
    monkeypatch.setattr(bot.HTTP, "get", lambda u, **k: sent.append(u) or SimpleNamespace(status_code=404))
    bot._reader_links("https://paper.example/news?session=" + "A" * 40 + "#top")
    assert sent == ["https://r.jina.ai/https://paper.example/news"]


def test_08_reader_refuses_userinfo(bot, monkeypatch):
    sent = []
    monkeypatch.setattr(bot, "READER_FALLBACK", True)
    monkeypatch.setattr(bot, "domain_slot", lambda u: nullcontext())
    monkeypatch.setattr(bot.HTTP, "get", lambda u, **k: sent.append(u) or SimpleNamespace(status_code=404))
    assert bot._reader_links("https://" + "u:p" + "@paper.example/news") == (None, None)
    assert sent == []


# ---- 9. WordPress: chỉ tin date_gmt
def test_09_wp_local_date_is_not_used_as_utc(bot, monkeypatch):
    seen = []
    rows = [{"link": "https://wp.example/a", "title": {"rendered": "A"}, "date": "2026-12-17T19:00:00"},
            {"link": "https://wp.example/b", "title": {"rendered": "B"}, "date": "2026-12-17T19:00:00",
             "date_gmt": "2026-12-17T12:00:00"}]
    resp = SimpleNamespace(status_code=200, headers={}, json=lambda: rows, raise_for_status=lambda: None,
                           text=json.dumps(rows), content=json.dumps(rows).encode())
    monkeypatch.setattr(bot, "robots_get", lambda u, **k: resp)
    monkeypatch.setattr(bot, "robots_allows", lambda u: True)
    monkeypatch.setattr(bot, "domain_slot", lambda u: nullcontext())
    monkeypatch.setattr(bot, "stamp_feed_time", lambda it, key, raw, ts, now: seen.append(raw))
    bot._fetch_wp_json_backup("https://en.kampucheathmey.com/")
    assert seen == [None, "2026-12-17T12:00:00"]


# ---- 10. .env
@pytest.mark.parametrize("line,want", [
    ("X_AUDIT=abc # ghi chú", "abc"), ('X_AUDIT="a # b" # ghi chú', "a # b"), ("X_AUDIT='a # b'", "a # b"),
    ("X_AUDIT=abc#def", "abc#def"), ("X_AUDIT= # chỉ có ghi chú", ""),
])
def test_10_dotenv_inline_comment(bot, monkeypatch, tmp_path, line, want):
    monkeypatch.setenv("X_AUDIT", "x")
    monkeypatch.delenv("X_AUDIT")
    p = tmp_path / ".env"
    p.write_text(line + "\n", encoding="utf-8")
    bot._load_dotenv(str(p))
    assert os.environ["X_AUDIT"] == want


# ---- 11. không nuốt lỗi im lặng
def test_11_source_stats_write_failure_is_logged(bot, monkeypatch, caplog, tmp_path):
    monkeypatch.setattr(bot, "DECISIONS_FILE", str(tmp_path), raising=False)
    bot.SESSION_STATS["src"]["src:x"] = {"n": 1, "ok": 1, "fail": 0, "err": ""}
    import builtins
    real_open = builtins.open

    def bad_open(path, mode="r", *a, **k):
        if "a" in mode:
            raise PermissionError("read-only")
        return real_open(path, mode, *a, **k)

    monkeypatch.setattr(builtins, "open", bad_open)
    with caplog.at_level(logging.WARNING, logger="newsbot"):
        bot.log_session_summary()
    assert any("PermissionError" in r.getMessage() for r in caplog.records)


def test_11_runsum_failure_is_logged(bot, monkeypatch, caplog):
    def boom(*a, **k):
        raise KeyError("x")

    monkeypatch.setattr(bot, "run_flags", boom)
    with caplog.at_level(logging.WARNING, logger="newsbot"):
        bot.log_run_ledger()
    assert any("KeyError" in r.getMessage() for r in caplog.records)


def test_11_wp_backup_failure_is_logged(bot):
    with open(os.path.join(ROOT, "bot.py"), encoding="utf-8") as f:
        src = f.read()
    i = src.index("wp_items = _fetch_wp_json_backup(home, name=name)")
    block = src[i:i + 400]
    assert "log.warning" in block


# ---- 12. khóa state
def test_12_fetch_feed_iterates_snapshot_of_chats(bot, monkeypatch):
    class Chat(dict):
        def get(self, key, default=None):
            bot.STATE["chats"].setdefault("late", {"sources": []})   # luồng khác thêm chat giữa lúc duyệt
            return super().get(key, default)

    bot.STATE["chats"]["1"] = Chat(sources=[])
    bot.STATE["chats"]["2"] = Chat(sources=[])
    monkeypatch.setattr(bot, "fetch_source", lambda home, name="": [])
    assert bot._fetch_feed("src:https://unnamed.example/") == []


def test_12_watchlist_write_keeps_concurrent_entries(bot, monkeypatch):
    bot.STATE["dynamic_watchlist"] = {"old": {"v": 1}, "expired": {"v": 1}}
    monkeypatch.setattr(bot.dynamic_watchlist, "extract_watchlist_candidates", lambda *a, **k: [])
    monkeypatch.setattr(bot.dynamic_watchlist, "register_watchlist_candidates", lambda *a, **k: 0)
    monkeypatch.setattr(bot.dynamic_watchlist, "ensure_watchlist_state", lambda st: st["dynamic_watchlist"])

    def poll(snapshot, **k):
        snapshot["dynamic_watchlist"]["old"]["v"] = 2
        del snapshot["dynamic_watchlist"]["expired"]
        bot.STATE["dynamic_watchlist"]["added_meanwhile"] = {"v": 1}
        return []

    monkeypatch.setattr(bot.dynamic_watchlist, "poll_watchlist_due", poll)
    bot.run_dynamic_watchlist([])
    assert bot.STATE["dynamic_watchlist"] == {"old": {"v": 2}, "added_meanwhile": {"v": 1}}


# ---- 13. trần dung lượng
class _Stream:
    status_code = 200

    def __init__(self, chunks):
        self.headers = {"Content-Type": "text/html"}
        self.pulled = 0
        self._chunks = chunks
        self._content: bool | bytes = False
        self._content_consumed = False

    def iter_content(self, size):
        for _ in range(self._chunks):
            self.pulled += 1
            yield b"x" * 1_000_000

    def raise_for_status(self):
        pass

    def close(self):
        pass

    @property
    def content(self):
        if self._content is False:
            self._content = b"".join(self.iter_content(1))
        return self._content

    @property
    def text(self):
        body = self.content
        assert isinstance(body, bytes)
        return body.decode()


def test_13_watchlist_html_is_capped(bot, monkeypatch):
    r = _Stream(200)
    seen = {}
    monkeypatch.setattr(bot, "safe_get", lambda u, **k: seen.update(k) or r)
    with pytest.raises(Exception, match="quá lớn"):
        bot._fetch_watchlist_html("https://big.example/")
    assert seen.get("stream") is True and r.pulled < 15


def test_13_feed_is_capped(bot, monkeypatch):
    r = _Stream(200)
    monkeypatch.setattr(bot, "domain_slot", lambda u: nullcontext())
    monkeypatch.setattr(bot, "robots_get", lambda u, **k: r)
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)
    assert bot._fetch_feed("https://big.example/rss") == []
    assert r.pulled < 25
    assert "quá lớn" in bot.health("https://big.example/rss")["err"]


def test_13_article_is_capped(bot, monkeypatch):
    r = _Stream(200)
    monkeypatch.setattr(bot, "FETCH_FULLTEXT", True)
    monkeypatch.setattr(bot, "robots_allows", lambda u: True)
    monkeypatch.setattr(bot, "domain_slot", lambda u: nullcontext())
    monkeypatch.setattr(bot, "robots_get", lambda u, **k: r)
    link = "https://big.example/a"
    assert bot._fetch_article_text({"real_link": link, "link": link}) == ""
    assert r.pulled < 15


# ---- 14. log không mang userinfo
def test_14_article_error_log_has_no_userinfo(bot, monkeypatch, caplog):
    def boom(u):
        raise RuntimeError("x")

    monkeypatch.setattr(bot, "FETCH_FULLTEXT", True)
    monkeypatch.setattr(bot, "robots_allows", boom)
    link = "https://" + "bob:hunter2" + "@paper.example/a"
    with caplog.at_level(logging.DEBUG, logger="newsbot"):
        bot._fetch_article_text({"real_link": link, "link": link})
    assert caplog.records
    assert all("hunter2" not in r.getMessage() for r in caplog.records)


def test_14_robots_log_has_no_userinfo(bot, monkeypatch, caplog):
    bot._robots.clear()
    monkeypatch.setattr(bot, "safe_get", lambda u, **k: SimpleNamespace(status_code=403))
    with caplog.at_level(logging.INFO, logger="newsbot"):
        bot.robots_allows("https://" + "bob:hunter2" + "@paper.example/a")
    assert caplog.records
    assert all("hunter2" not in r.getMessage() for r in caplog.records)


# ---- 15. URL Google/Bing đổi giữa lúc tải và lúc gom
def test_15_items_survive_google_to_bing_flip(bot, monkeypatch):
    monkeypatch.setitem(bot.TOPICS, "audit_t", {"name": "T", "gnews": ["cambodia"]})
    monkeypatch.setattr(bot, "topic_feeds", lambda key: [])
    monkeypatch.setattr(bot, "global_discovery_urls", lambda key: [])
    blocked = [False]
    monkeypatch.setattr(bot, "google_news_temporarily_blocked", lambda: blocked[0])
    urls = bot.topic_urls("audit_t", False)
    now = time.time()
    item = {"id": "1", "title": "cambodia news", "desc": "", "link": "https://a.example/1", "ts": now}
    fetched = {u: [item] for u in urls}
    blocked[0] = True
    monkeypatch.setattr(bot, "fresh", lambda *a, **k: True)
    assert [it["id"] for it in bot.collect_topic("audit_t", fetched, now, intl=False)] == ["1"]


# ---- 16. urgent_ai lồng nhau
def test_16_urgent_ai_nested(bot):
    bot._tls.urgent = False
    with bot.urgent_ai():
        with bot.urgent_ai():
            pass
        assert bot._tls.urgent is True
    assert bot._tls.urgent is False


# ---- 17. _redact
@pytest.mark.parametrize("param", ["key", "token", "access_token", "sig"])
@pytest.mark.parametrize("sep", ["?", "&"])
def test_17_redact_query_secrets(bot, param, sep):
    secret = "A" * 40
    out = bot._redact(f"GET https://api.example/v3{sep}{param}={secret}&part=snippet failed")
    assert secret not in out
    assert "part=snippet" in out

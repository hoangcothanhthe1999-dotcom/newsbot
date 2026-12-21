"""Hồi quy kiểm toán 17/12/2026, Lô 3: lọc tin, thời gian và các công cụ báo cáo. Không gọi mạng thật."""
import asyncio
import io
import subprocess
import threading
import time
import urllib.error
from email.message import Message
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import ai_pipeline
import bangkokbiznews_sitemap
import check_run
import daily_alert
import daily_table
import event_time
import filter_rules
import item_time
import semantic_filter
import silence_monitor
import telegram_delivery
import tg_reader
import watchdog
import web_reader


# ---- 1. has_cambodia xét cả desc
def test_01_cambodia_in_description_is_not_foreign_noise():
    country = filter_rules.FOREIGN_INCIDENT_COUNTRIES[0]
    crime = filter_rules.FOREIGN_INCIDENT_CRIME_MARKERS[0]
    base = {"title": f"{country} police: {crime}"}
    assert filter_rules.is_clear_non_news_noise({**base, "desc": "Officers gave no further detail."})
    assert not filter_rules.is_clear_non_news_noise({**base, "desc": "Three Cambodian nationals were involved."})


# ---- 2. "ream" theo ranh giới từ; urlparse dị dạng
@pytest.mark.parametrize("word", ["mainstream", "dream", "stream"])
def test_02_ream_substring(word):
    it = {"title": f"A {word} story about Brazil football", "link": "https://a.example/world/1"}
    assert filter_rules.is_pure_international_news(it)


def test_02_ream_word_still_regional():
    assert not filter_rules.is_pure_international_news({"title": "Ships dock at Ream base", "link": "https://a.example/world/1"})


def test_02_malformed_link_filter():
    assert filter_rules.is_pure_international_news({"title": "x", "link": "http://[bad/world/1"}) in (True, False)


def test_02_malformed_link_web_reader():
    html_ = '<a href="http://[bad/x">a</a><a href="https://kiripost.com/a">b</a>'
    assert web_reader._preferred_article_link(html_, "kiripostmedia") == "https://kiripost.com/a"


def test_02_malformed_link_sitemap():
    xml = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
           'xmlns:n="http://www.google.com/schemas/sitemap-news/0.9"><url><loc>https://[bad/x</loc>'
           '<n:news><n:title>T</n:title></n:news></url>'
           '<url><loc>https://www.bangkokbiznews.com/a/1</loc><n:news><n:title>OK</n:title></n:news></url></urlset>')
    assert [it["title"] for it in bangkokbiznews_sitemap.parse_items(xml.encode(), "t")] == ["OK"]


# ---- 3. ngoại lệ tuổi tin
@pytest.mark.parametrize("it", [
    {"title": "Cambodia beach resort updates its cancellation policy"},
    {"title": "Cambodia hotel opens new pool", "link": "https://a.example/policy/123"},
    {"title": "Cambodian blogger reviews a film about legislation"},
])
def test_03_generic_policy_word_is_not_protected(it):
    assert not filter_rules.is_protected_timely_report(it)


@pytest.mark.parametrize("title", [
    "Cambodia announces new policy on rice exports", "Cambodia adopts national policy on AI",
    "Cambodia parliament passes draft legislation on cybercrime", "Cambodia economic policy shift",
    "Cambodia monthly report on tourism",
])
def test_03_real_policy_still_protected(title):
    assert filter_rules.is_protected_timely_report({"title": title})


# ---- 4. regex bậc hai
def test_04_filter_amount_regex_is_linear():
    t0 = time.perf_counter()
    filter_rules.FALLBACK_FINANCE_AMOUNT_RE.search("1," * 20_000)
    assert time.perf_counter() - t0 < 2


def test_04_semantic_number_regex_is_linear():
    t0 = time.perf_counter()
    semantic_filter._NUMBER_UNIT_RE.search("1" * 40_000)
    assert time.perf_counter() - t0 < 2


@pytest.mark.parametrize("text", ["$1,250.5 million", "300 million", "usd 45,000", "10 ล้าน", "贷款5亿"])
def test_04_amounts_still_match(text):
    assert filter_rules.FALLBACK_FINANCE_AMOUNT_RE.search(text)


# ---- 5. semantic_filter
def test_05_vietnamese_tokens_are_whole_words():
    assert semantic_filter._semantic_tokens("trưởng đường") == {"trưởng", "đường"}


def test_05_score_with_slash(monkeypatch):
    monkeypatch.setattr(semantic_filter, "evaluate_semantic_profile",
                        lambda it: {"critical_protected": False, "importance_score": 3, "relevance_score": 0.9})
    out = semantic_filter.route_filtering_decision({}, {"ok": True, "c": "hi", "s": "4/5"})
    assert "route" in out


# ---- 6. tiêu đề Việt có tên gốc trong ngoặc; lỗi một tin không hủy lô
@pytest.mark.parametrize("title", ["Thủ tướng Campuchia gặp ông Vương Nghị (王毅)", "Campuchia mở cửa khẩu Poipet (ប៉ោយប៉ែត) với Thái Lan"])
def test_06_original_name_in_parentheses(title):
    assert ai_pipeline._vietnamese_title_level(title) > 0


@pytest.mark.parametrize("title", ["王毅访问柬埔寨", "(王毅访问柬埔寨)", "Thủ tướng gặp 王毅"])
def test_06_foreign_outside_parentheses_still_rejected(title):
    assert ai_pipeline._vietnamese_title_level(title) == 0


def test_06_one_bad_item_does_not_cancel_batch():
    def fmt(it, tags, summary):
        if it["id"] == "bad":
            raise ValueError("no title")
        return it["id"]

    entries = [({"id": "a"}, set()), ({"id": "bad"}, set()), ({"id": "b"}, set())]
    groups = telegram_delivery.batch_telegram_items(entries, fmt_fn=fmt)
    assert [it["id"] for _t, g in groups for it, _ in g] == ["a", "b"]


# ---- 7. ai_json
def test_07_json_after_bracketed_prose():
    assert ai_pipeline.ai_json('Note [see below]: [{"i": 1}]') == [{"i": 1}]


def test_07_truncated_json_is_not_partially_accepted():
    assert ai_pipeline.ai_json('[{"i": 1}, {"i": 2') is None


# ---- 8. ICT / WIB / +07
@pytest.mark.parametrize("raw", [
    "Thu, 17 Dec 2026 19:00:00 ICT", "Thu, 17 Dec 2026 19:00:00 WIB", "Thu, 17 Dec 2026 19:00:00 +07", "2026-12-17 19:00:00 ICT",
])
def test_08_indochina_time(raw):
    assert item_time.parse_raw_datetime(raw) == item_time.parse_raw_datetime("2026-12-17T12:00:00+00:00")


def test_08_classify_overrides_feedparser_utc_guess():
    utc_guess = item_time.parse_raw_datetime("2026-12-17T19:00:00+00:00")
    assert utc_guess is not None
    out = item_time.classify("Thu, 17 Dec 2026 19:00:00 ICT", parsed_ts=utc_guess)
    assert out["ts"] == utc_guess - 7 * 3600
    assert "tz_assumed_utc" not in out["flags"]


# ---- 9. t.me/s bài trả lời
def test_09_reply_quote_is_not_the_message(monkeypatch):
    page = ('<div class="tgme_widget_message_wrap"><div data-post="chan/7">'
            '<a class="tgme_widget_message_reply"><div class="tgme_widget_message_text js-message_reply_text">old quoted post</div></a>'
            '<div class="tgme_widget_message_text js-message_text">the new message</div>'
            '<time datetime="2026-12-17T12:00:00+00:00"></time></div></div>')
    monkeypatch.setattr(web_reader.requests, "get", lambda *a, **k: SimpleNamespace(status_code=200, text=page))
    assert [m["text"] for m in web_reader.fetch("chan")] == ["the new message"]


# ---- 10. dấu Khmer/Thái
def test_10_event_norm_keeps_combining_marks():
    assert event_time.norm("កម្ពុជា") == "កម្ពុជា"
    assert event_time.norm("ที่นี่") == "ที่นี่"


@pytest.mark.parametrize("title", ["រដ្ឋាភិបាលកម្ពុជាអនុម័តថវិកាជាតិឆ្នាំថ្មី", "รัฐบาลกัมพูชาอนุมัติงบประมาณแห่งชาติ"])
def test_10_find_dup_sent_sees_khmer_thai(title):
    assert check_run.find_dup_sent([title, title]) == [(title, title)]


# ---- 11. tin quá dài; "thái"
def test_11_single_long_item_fits_limit(monkeypatch):
    monkeypatch.setattr(telegram_delivery, "_valid_vietnamese_translation", lambda *a: True)
    monkeypatch.setattr(telegram_delivery, "_resolve_category", lambda it, info: "")
    it = {"id": "x", "link": "https://a.example/p?" + "q=1&" * 2000, "source": "S", "ts": time.time()}
    text = telegram_delivery.render_telegram_item(
        it, set(), False, item_info_fn=lambda _: {"title_vi": "tin " * 2000}, item_tier_fn=lambda _: 1,
        short_ago_fn=lambda _: "", is_border_fn=lambda _: False, tz=ZoneInfo("UTC"))
    assert len(text) < 3600
    assert text.endswith("https://a.example/p")


@pytest.mark.parametrize("title", ["Thái độ của dân vùng biên giới Lào", "Du lịch sinh thái ở biên giới Lào"])
def test_11_thai_substring_is_not_border_news(title):
    assert not telegram_delivery.is_border_news_item({"title": title})


@pytest.mark.parametrize("title", ["Biên giới Thái Lan căng thẳng", "Quân Thái áp sát biên giới", "Thai border closed", "Biên giới Campuchia"])
def test_11_border_news_kept(title):
    assert telegram_delivery.is_border_news_item({"title": title})


# ---- 13. tg_reader
def test_13_reconnect_disconnects_old_client(monkeypatch):
    closed = []

    class Client:
        def __init__(self, *a):
            pass

        async def connect(self):
            pass

        async def is_user_authorized(self):
            return True

        async def disconnect(self):
            closed.append(self)

    monkeypatch.setattr(tg_reader, "TelegramClient", Client)
    r = tg_reader.Reader(1, "h", "s")
    try:
        assert r.connect()
        first = r.client
        assert r.connect()
        assert closed == [first]
    finally:
        r.loop.call_soon_threadsafe(r.loop.stop)


def test_13_timeout_cancels_future():
    cancelled = threading.Event()

    async def slow():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    r = tg_reader.Reader(1, "h", "s")
    try:
        with pytest.raises(TimeoutError):
            r._run(slow(), 0.05)
        assert cancelled.wait(2)
    finally:
        r.loop.call_soon_threadsafe(r.loop.stop)


def test_13_get_reader_does_not_wait_for_slow_connect(monkeypatch):
    monkeypatch.setenv("TG_API_ID", "1")
    monkeypatch.setenv("TG_API_HASH", "h")
    monkeypatch.setattr(tg_reader, "HAVE_TELETHON", True)
    monkeypatch.setattr(tg_reader, "_reader", SimpleNamespace(ok=False, connect=lambda: False))
    monkeypatch.setattr(tg_reader, "_lock", threading.Lock())
    monkeypatch.setattr(tg_reader, "_LOCK_WAIT", 0.05, raising=False)
    tg_reader._lock.acquire()
    done = threading.Event()

    def call():
        tg_reader.get_reader()
        done.set()

    t = threading.Thread(target=call)
    t.start()
    ok = done.wait(2)
    tg_reader._lock.release()
    t.join(5)
    assert ok


# ---- 14. công cụ báo cáo
def test_14_daily_alert_timeout_sends_error_report(monkeypatch):
    sent = []

    def run(*a, **k):
        raise subprocess.TimeoutExpired("check_run.py", 600)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake")
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "111")
    monkeypatch.setattr(daily_alert.urllib.request, "urlopen", lambda url, data=None, timeout=None: sent.append(data) or io.BytesIO())
    daily_alert.main()
    assert len(sent) == 1


@pytest.mark.parametrize("mod", [daily_alert, watchdog])
def test_14_telegram_429_is_retried(monkeypatch, mod):
    calls, slept = [], []

    def urlopen(url, data=None, timeout=None):
        calls.append(1)
        if len(calls) == 1:
            raise urllib.error.HTTPError("u", 429, "Too Many", Message(), io.BytesIO(b'{"parameters":{"retry_after":3}}'))
        return io.BytesIO()

    monkeypatch.setattr(mod.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(time, "sleep", slept.append)
    mod.send_telegram("fake", "111", "hi")
    assert len(calls) == 2 and slept == [3]


@pytest.mark.parametrize("owner", ["-5", "0", "abc"])
def test_14_load_owner_rejects_non_positive(monkeypatch, tmp_path, owner):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NEWSBOT_STATE_PATH", raising=False)
    monkeypatch.setenv("TELEGRAM_OWNER_ID", owner)
    assert daily_alert.load_owner() is None


def test_14_check_run_reports_unreadable_logs(monkeypatch, capsys):
    monkeypatch.setattr(check_run, "list_day_run_ids", lambda day: ["1", "2"])

    def get_log(rid):
        raise RuntimeError("no access")

    monkeypatch.setattr(check_run, "get_log", get_log)
    check_run.main(["check_run.py", "--day", "2026-12-17"])
    assert "2/2" in capsys.readouterr().out


def test_14_daily_table_reports_unreadable_logs(monkeypatch, capsys):
    monkeypatch.setattr(daily_table, "list_window_run_ids", lambda day: ["1", "2"])

    def get_log(rid):
        if rid == "2":
            raise RuntimeError("no access")
        return ""

    monkeypatch.setattr(check_run, "get_log", get_log)
    daily_table.main(["daily_table.py", "2026-12-17"])
    assert "1/2" in capsys.readouterr().out


@pytest.mark.parametrize("rec", [{"last_ok": "hỏng", "fail": 5}, {"last_ok": 0, "fail": "nhiều"}])
def test_14_silence_monitor_bad_numbers(rec):
    out = silence_monitor.detect_silent_sources({"https://mef.gov.kh": rec}, now=1_800_000_000)
    assert isinstance(out, list)


def test_14_analyse_runsum_missing_keys():
    out = check_run.analyse('RUNSUM {"v": 2}')
    assert any("gửi=" in line for line in out)

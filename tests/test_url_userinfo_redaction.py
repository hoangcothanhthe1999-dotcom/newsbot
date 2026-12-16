"""GD13-C R3: URL chứa user:pass@ không được lọt vào state.json, decisions.jsonl, log, exception.

Dùng thông tin xác thực GIẢ LẬP. Offline, không chạm production.
"""
import hashlib
import importlib
import json
import logging
import os
import subprocess
import sys
from urllib.parse import urlparse

import pytest
from conftest import scrub_secret_env

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER = "fakeuser"
PW = "FakePass123"
# Lưu ý: token trong query/fragment (R1/R2) NGOÀI phạm vi R3 nên không nằm trong danh sách kiểm tra này.
SECRETS = (USER, PW, "p%40ss", "Us%3Ar", "pa/ss", "p@ss")

# (nhãn, URL có credential, phần host+path mong đợi sau khi bỏ userinfo)
CRED_CASES = [
    ("http", f"http://{USER}:{PW}@news.example/a/b", "news.example/a/b"),
    ("https", f"https://{USER}:{PW}@news.example/a/b", "news.example/a/b"),
    ("pw_at", f"https://{USER}:p@ss{PW}@news.example/a", "news.example/a"),
    ("pct", f"https://Us%3Ar:p%40ss{PW}@news.example/a", "news.example/a"),
    ("ipv4", f"http://{USER}:{PW}@192.0.2.10/x", "192.0.2.10/x"),
    ("ipv6", f"http://{USER}:{PW}@[2001:db8::1]/x", "[2001:db8::1]/x"),
    ("ipv6_port", f"http://{USER}:{PW}@[2001:db8::1]:8443/x", "[2001:db8::1]:8443/x"),
    ("port", f"https://{USER}:{PW}@news.example:8443/a", "news.example:8443/a"),
    ("full", f"https://{USER}:{PW}@news.example:8443/a/b?token=S3cr3t&x=1#frag", "news.example:8443/a/b"),
    ("user_only", f"https://{USER}@news.example/a", "news.example/a"),
    ("pw_slash", f"https://{USER}:pa/ss{PW}@news.example/a", "news.example/a"),   # URL hỏng: mật khẩu chứa "/"
]

# URL KHÔNG có userinfo: kết quả _trace_url phải đúng bằng công thức cũ (netloc + path)[:160]
PLAIN_URLS = [
    "https://news.example/a/b",
    "http://news.example/a/b?utm=1&token=S3cr3t#f",
    "https://news.example:8443/a",
    "http://192.0.2.10/x",
    "http://[2001:db8::1]:8443/x",
    "https://medium.com/@someone/post-1",          # '@' hợp lệ trong path
    "https://news.example/a@b/c",
    "https://news.example/?email=a@b.c",
    "https://news.example",
    "",
    None,
]

MALFORMED = ["http://", "https:///path", "not a url", "http://[::1", "://x@y", "http://user:pw@", "ftp://u:p@h/f"]


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "d.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))   # save_state THẬT, ghi vào thư mục tạm
    yield mod
    sys.path.remove(ROOT)


def _old_trace_url(u):
    p = urlparse(str(u or ""))
    return (p.netloc + p.path)[:160]


def _assert_clean(text):
    for s in SECRETS:
        assert s not in text, f"credential {s!r} lọt vào: {text[:300]}"


# ---------- _trace_url ----------
@pytest.mark.parametrize("label,url,expected", CRED_CASES, ids=[c[0] for c in CRED_CASES])
def test_trace_url_strips_userinfo(bot, label, url, expected):
    out = bot._trace_url(url)
    _assert_clean(out)
    assert out == expected


@pytest.mark.parametrize("url", PLAIN_URLS, ids=[repr(u)[:40] for u in PLAIN_URLS])
def test_trace_url_plain_unchanged(bot, url):
    assert bot._trace_url(url) == _old_trace_url(url)


@pytest.mark.parametrize("url", MALFORMED)
def test_trace_url_malformed_no_crash_no_leak(bot, url):
    out = bot._trace_url(url)
    assert isinstance(out, str)
    _assert_clean(out)
    assert "user:pw" not in out and "u:p@" not in out


def test_trace_url_truncates_after_stripping(bot):
    long = f"https://{USER}:{PW}@news.example/" + "a" * 400
    out = bot._trace_url(long)
    assert len(out) == 160 and out.startswith("news.example/aaa")
    _assert_clean(out)


# ---------- decisions.jsonl ----------
def _read_raw(bot):
    with open(bot.DECISIONS_FILE, encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("label,url,expected", CRED_CASES, ids=[c[0] for c in CRED_CASES])
def test_decisions_jsonl_has_no_credentials(bot, label, url, expected):
    it = {"title": "Tin thử", "link": url, "source": "S"}
    bot.trace("age", "dropped", "too_old", it, note=f"fetch {url} lỗi", ref=[url])
    raw = _read_raw(bot)
    _assert_clean(raw)
    rec = json.loads(raw.splitlines()[0])
    assert rec["url"] == expected


def test_decisions_plain_record_unchanged(bot):
    it = {"title": "Bài", "link": "https://news.example/x?utm=1", "source": "S"}
    bot.trace("age", "dropped", "too_old", it, age_h=8.4, note="https://medium.com/@someone/p")
    rec = json.loads(_read_raw(bot).splitlines()[0])
    assert rec["url"] == "news.example/x" and rec["age_h"] == 8.4
    assert rec["note"] == "https://medium.com/@someone/p"


def test_trace_does_not_change_identity_or_item(bot):
    link = f"https://{USER}:{PW}@news.example/a?id=1"
    it = {"title": "Bài", "link": link, "source": "S"}
    before_tid = bot.trace_id(it)
    bot.trace("age", "dropped", "too_old", it)
    assert it["link"] == link                                   # không sửa item gốc
    assert bot.trace_id(it) == before_tid == hashlib.sha1(link.encode()).hexdigest()[:8]   # tid vẫn băm link gốc


# ---------- state.json ----------
@pytest.mark.parametrize("label,url,expected", CRED_CASES, ids=[c[0] for c in CRED_CASES])
def test_state_json_values_have_no_credentials(bot, label, url, expected):
    bot.STATE["items"]["id1"] = {"id": "id1", "link": url, "title": "t"}
    bot.STATE["dropped"] = [{"t": 1, "why": "x", "title": "t", "link": url[:200]}]
    bot.STATE["resolved"] = {"https://clean.example/": {"type": "rss", "url": url, "at": 1}}
    bot.save_state()
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        raw = f.read()
    _assert_clean(raw)
    saved = json.loads(raw)
    assert expected in saved["items"]["id1"]["link"]


def test_state_in_memory_untouched_and_keys_preserved(bot):
    url = f"https://{USER}:{PW}@news.example/a"
    bot.STATE["items"]["id1"] = {"id": "id1", "link": url}
    keys_before = {k: sorted(v) if isinstance(v, dict) else None for k, v in bot.STATE.items()}
    bot.save_state()
    assert bot.STATE["items"]["id1"]["link"] == url              # bộ nhớ giữ link gốc
    assert keys_before == {k: sorted(v) if isinstance(v, dict) else None for k, v in bot.STATE.items()}
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        saved = json.load(f)
    assert set(saved["items"]) == {"id1"}                        # id bài không đổi
    assert saved["items"]["id1"]["id"] == "id1"


def test_state_plain_content_byte_identical(bot):
    bot.STATE["items"]["id1"] = {"id": "id1", "title": "Bài", "link": "https://medium.com/@someone/p?x=1#f",
                                 "desc": "mail a@b.c ở https://news.example:8443/a@b", "ts": 5, "tags": {"1": ["a"]}}
    plain = json.dumps(bot.STATE, ensure_ascii=False, indent=1)
    bot.save_state()
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        assert f.read() == plain


def test_state_dict_keys_are_scrubbed_gd13d(bot):
    """GD13-D thay đặc tả GD13-C (R3-K): khoá dict cũng bị bỏ userinfo; lookup đi qua `_sk()` nên dedup không đổi."""
    key = f"https://{USER}:{PW}@news.example/page"
    bot.STATE["pg"][key] = {"https://news.example/a": 1}
    bot.save_state()
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        saved = json.load(f)["pg"]
    assert key not in saved and "https://news.example/page" in saved


# ---------- _redact / log / exception ----------
@pytest.mark.parametrize("label,url,expected", CRED_CASES, ids=[c[0] for c in CRED_CASES])
def test_redact_strips_userinfo(bot, label, url, expected):
    _assert_clean(bot._redact(f"Lỗi tải {url}: timeout"))


def test_redact_keeps_existing_behaviour(bot):
    assert bot._redact("https://x.example/a?k=SECRET&z=1") == "https://x.example/a?k=***&z=1"
    assert bot._redact("https://script.google.com/macros/s/ABC-123/exec") == "https://script.google.com/macros/s/***/exec"


@pytest.mark.parametrize("label,url,expected", CRED_CASES, ids=[c[0] for c in CRED_CASES])
def test_log_formatter_scrubs_message_args_and_traceback(bot, label, url, expected):
    fmt = bot._ScrubFormatter("%(levelname)s %(message)s")
    try:
        raise RuntimeError(f"connect to {url} failed")
    except RuntimeError:
        exc_info = sys.exc_info()
    rec = logging.LogRecord("t", logging.ERROR, __file__, 1, "Lỗi tải %s: %s", (url, f"HTTP {url}"), exc_info)
    _assert_clean(fmt.format(rec))


def test_log_formatter_plain_unchanged(bot):
    fmt = bot._ScrubFormatter("%(message)s")
    msg = "Nguồn https://medium.com/@someone/p -> rss https://news.example:8443/feed?a=1#x"
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "%s", (msg,), None)
    assert fmt.format(rec) == msg


def test_real_process_log_and_exception_output_has_no_credentials(tmp_path):
    """Chạy bot.py thật trong tiến trình con: handler logging do bot cài phải che credential, kể cả traceback."""
    code = (
        "import sys, bot\n"
        f"u = 'https://{USER}:{PW}@news.example:8443/a?x=1'\n"
        "bot.log.warning('Lỗi tải %s', u)\n"
        "try:\n"
        "    raise ValueError('boom ' + u)\n"
        "except ValueError:\n"
        "    bot.log.exception('hỏng %s', u)\n"
        "print('DONE', file=sys.stderr)\n"
    )
    env = scrub_secret_env(TELEGRAM_BOT_TOKEN="123456:FAKE-TOKEN_abcDEF", PYTHONPATH=ROOT,
               STATE_FILE=str(tmp_path / "s.json"), DECISIONS_FILE=str(tmp_path / "d.jsonl"))
    env.pop("GITHUB_ACTIONS", None)
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", f"import sys; sys.path.insert(0, {ROOT!r})\n{code}"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, cwd=str(tmp_path), timeout=120, check=False)
    out = r.stdout + r.stderr
    assert "DONE" in out, out[-500:]
    assert "Lỗi tải" in out and "boom" in out
    _assert_clean(out)


# ---------- không đổi nghiệp vụ ----------
def test_domain_of_and_event_store_canonical_unchanged(bot):
    import event_store_shadow_ingest as ing

    url = f"https://{USER}:{PW}@News.Example:8443/a/?utm=1&b=2&a=1#f"
    d_before = bot.domain_of(url)
    c_before = ing.canonical_url(url, ["utm"])
    bot.trace("age", "dropped", "too_old", {"title": "t", "link": url, "source": "S"})
    bot.STATE["items"]["i"] = {"link": url}
    bot.save_state()
    assert bot.domain_of(url) == d_before
    assert ing.canonical_url(url, ["utm"]) == c_before
    assert USER not in c_before and PW not in c_before        # canonical vốn đã dùng hostname (không userinfo)


def test_out_of_scope_r1_r2_query_and_fragment_not_touched(bot):
    """Đặc tả: R3 không đụng query/fragment (R1/R2 xử lý riêng): link không có userinfo giữ nguyên query + fragment."""
    url = "https://news.example/a?token=S3cr3t#frag-tok"
    assert bot.strip_userinfo_text(url) == url
    assert bot.scrub_userinfo_obj({"link": url}) == {"link": url}

"""GD13-E: URL KHÔNG scheme ("user:pass@host/path"), khoá state trùng, và script migration decisions.jsonl.

Chỉ dùng credential GIẢ LẬP. Offline, không chạm production, không chạy migration trên dữ liệu thật.
Nhóm E1 (URL không scheme) -> E2 (khoá state trùng) -> E3 (migration).
"""
import hashlib
import importlib
import io
import json
import logging
import os
import pathlib
import re
import stat
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "scrub_decisions_jsonl.py")
USER, PW = "fakeuser", "FakePass123"
SECRETS = (USER, PW, "p@ss", "FakeP", "SecretTwo")


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "d.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    yield mod
    sys.path.remove(ROOT)


@pytest.fixture()
def scrub():
    sys.path.insert(0, ROOT)
    import userinfo_scrub
    yield userinfo_scrub
    sys.path.remove(ROOT)


def _rb(path):
    return pathlib.Path(path).read_bytes()


def _clean(text):
    for s in SECRETS:
        assert s not in text, f"credential {s!r} lọt vào: {text[:300]}"


# ======================================================================================
# E1 – URL không scheme
# ======================================================================================
@pytest.mark.parametrize("url,exp", [
    # có scheme (hồi quy GD13-C/D)
    (f"https://{USER}:{PW}@news.example/a/b", "https://news.example/a/b"),
    (f"http://{USER}:{PW}@news.example/a/b", "http://news.example/a/b"),
    # KHÔNG scheme
    (f"{USER}:{PW}@news.example/a/b", "news.example/a/b"),
    (f"{USER}:{PW}@news.example", "news.example"),
    # mật khẩu chứa nhiều "@"
    (f"{USER}:p@ss@w@rd@news.example/a", "news.example/a"),
    (f"https://{USER}:p@ss@w@rd@news.example/a", "https://news.example/a"),
    # có port, query, fragment
    (f"{USER}:{PW}@news.example:8443/a?x=1#f", "news.example:8443/a?x=1#f"),
    (f"{USER}:{PW}@localhost:8080/a", "localhost:8080/a"),
    (f"{USER}:{PW}@db:5432/x", "db:5432/x"),
    (f"{USER}:{PW}@192.0.2.10:8080/x", "192.0.2.10:8080/x"),
    (f"{USER}:{PW}@[2001:db8::1]:8443/x", "[2001:db8::1]:8443/x"),
    (f"{USER}:{PW}@news.example/a?e=1&f=a@b.c#frag", "news.example/a?e=1&f=a@b.c#frag"),
    # nằm trong chuỗi / thông báo lỗi
    (f"Lỗi tải {USER}:{PW}@news.example/feed: timeout", "Lỗi tải news.example/feed: timeout"),
    (f"HTTPSConnectionPool('{USER}:{PW}@news.example', port=443)", "HTTPSConnectionPool('news.example', port=443)"),
    (f"(xem {USER}:{PW}@news.example/x), rồi {USER}:{PW}@other.example:81/y.",
     "(xem news.example/x), rồi other.example:81/y."),
    # tiền tố khoá nội bộ được giữ
    (f"src:{USER}:{PW}@news.example/a", "src:news.example/a"),
    (f"src:https://{USER}:{PW}@news.example/a", "src:https://news.example/a"),
])
def test_e1_userinfo_stripped_with_and_without_scheme(scrub, url, exp):
    out = scrub.strip_userinfo_text(url)
    assert out == exp
    _clean(out)
    assert scrub.strip_userinfo_text(out) == out                       # idempotent


@pytest.mark.parametrize("text", [
    "https://news.example/a/b?x=1#frag",
    "news.example/a/b",
    "news.example:8443/a/b",
    "medium.com/@someone/bài-viết",
    "https://medium.com/@someone/p",
    "liên hệ: a@b.com và john@example.com",
    "mailto:john@example.com",
    "https://news.example/?e=x:y@z.com",              # "user:pass@host" nằm TRONG query: không phải userinfo
    "https://news.example/?next=a:b@c.example/x",
    "Tỷ số 1:2@3 lúc 12:30@hội nghị",                 # chuỗi thường có ":" và "@"
    "http://192.0.2.10/x",
    "host:8080/path",
    "tin nhắn @abc: xin chào",
    "email@host.com",
    "",
    "không có gì",
])
def test_e1_non_userinfo_text_unchanged(scrub, text):
    assert scrub.strip_userinfo_text(text) == text
    assert scrub.scrub_userinfo_obj({text: [text, (text,)]}) == {text: [text, [text]]}


def test_e1_nested_dict_list_tuple_schemeless(scrub):
    u = f"{USER}:{PW}@h.example/p"
    obj = {"a": [{u: (u, 1, None, True)}, [u, {"k": {u: u}}]], "n": 5}
    out = scrub.scrub_userinfo_obj(obj)
    _clean(json.dumps(out))
    assert out == {"a": [{"h.example/p": ["h.example/p", 1, None, True]},
                         ["h.example/p", {"k": {"h.example/p": "h.example/p"}}]], "n": 5}


def test_e1_trace_url_output_has_no_userinfo(bot):
    for link, exp in [
        (f"https://{USER}:{PW}@news.example/a/b?x=1#f", "news.example/a/b"),
        (f"{USER}:{PW}@news.example/a/b?x=1#f", "news.example/a/b"),
        (f"{USER}:p@ss@{PW}@news.example/a/b", "news.example/a/b"),
        (f"{USER}:{PW}@news.example:8443/a/b?x=1", "news.example:8443/a/b"),     # port không bị mất
        ("https://news.example/a/b?x=1", "news.example/a/b"),
        ("news.example/a/b", "news.example/a/b"),
    ]:
        out = bot._trace_url(link)
        assert out == exp, (link, out)
        _clean(out)


def test_e1_scrub_happens_before_truncate_in_trace_url(bot):
    pad = "a" * 120
    link = f"{USER}:{PW}@news.example/{pad}/" + "b" * 80
    out = bot._trace_url(link)
    _clean(out)
    assert out == ("news.example/" + pad + "/" + "b" * 80)[:160]


def test_e1_new_decisions_records_clean_schemeless(bot):
    link = f"{USER}:{PW}@news.example/a/b?x=1"
    # userinfo không scheme nằm quanh mốc cắt 140 của tiêu đề và 24/40 của nguồn
    long_title = "x" * 125 + f" {USER}:{PW}@news.example/zz " + "y" * 50
    src = "s" * 20 + f" {USER}:{PW}@src.example/"
    bot.trace("s", "dropped", "r", {"link": link, "title": long_title, "source": src}, why=f"{USER}:{PW}@x.example/")
    with open(os.environ["DECISIONS_FILE"], encoding="utf-8") as f:
        text = f.read()
    _clean(text)
    rec = json.loads(text.splitlines()[0])
    assert rec["url"] == "news.example/a/b" and rec["tid"] == hashlib.sha1(link.encode()).hexdigest()[:8]
    _clean(" ".join(bot.DEC_BUF) + " ".join(bot.LEDGER_BUF))


def test_e1_state_save_scrubs_schemeless_keys_and_values(bot):
    url = f"{USER}:{PW}@news.example/page"
    bot.STATE["pg"][url] = {f"{USER}:{PW}@news.example/a": 100}
    bot.STATE["health"][f"src:{url}"] = {"fail": 1, "err": f"boom {url}"}
    bot.save_state()
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        raw = f.read()
    _clean(raw)
    data = json.loads(raw)
    assert data["pg"] == {"news.example/page": {"news.example/a": 100}}
    assert "src:news.example/page" in data["health"]


@pytest.mark.parametrize("scheme", ["https://", ""])
def test_e1_error_text_is_scrubbed_before_truncation_in_state(bot, scheme, monkeypatch):
    """Cắt ngắn TRƯỚC khi che làm lọt 'user:FakeP' (không còn '@' nên regex không bắt được)."""
    for n in (40, 55, 60, 100, 110, 118, 125):
        err = "e" * n + f" {scheme}{USER}:{PW}@news.example/x"
        bot.STATE["health"].clear()
        bot.STATE["resolved"].clear()
        bot.SESSION_STATS["src"].clear()
        bot.mark_fail("https://src.example/feed", RuntimeError(err))
        bot.mark_not_reported("https://src2.example/feed", err)
        bot.stat_src("k", err=err)

        def boom(_u, _err=err):
            raise RuntimeError(_err)
        monkeypatch.setattr(bot, "robots_allows", boom)
        bot.resolve_source("https://src3.example/", force=True)
        bot.log_dropped({}, [{"title": err, "link": f"{scheme}{USER}:{PW}@news.example/x", "source": err}], "r")
        _clean(json.dumps(bot.STATE["health"]) + json.dumps(bot.STATE["resolved"]) + json.dumps(bot.SESSION_STATS["src"]))


def test_e1_dropped_log_entries_scrubbed(bot):
    cs = {}
    bot.log_dropped(cs, [{"title": "t " + f"{USER}:{PW}@news.example/x", "link": f"{USER}:{PW}@news.example/x"}], "r")
    _clean(json.dumps(cs))
    assert cs["dropped"][0]["l"] == "news.example/x"


# ======================================================================================
# E2 – khoá state trùng sau khi che: gộp xác định, không âm thầm ghi đè/xoá dữ liệu
# ======================================================================================
DIRTY = f"https://{USER}:{PW}@h.example/p"
CLEAN = "https://h.example/p"
DIRTY2 = "https://other:SecretTwo@h.example/p"      # khoá bẩn thứ hai, userinfo khác


def _take(scrub):
    return scrub.take_scrub_report()


def test_e2_health_record_conflict_newest_wins_loser_preserved(scrub):
    scrub.take_scrub_report()
    newer = {"fail": 5, "ok": 2, "err": "A", "last_attempt": 200, "skip_until": 900}
    older = {"fail": 1, "ok": 9, "err": "B", "last_attempt": 100, "skip_until": 0}
    out = scrub.scrub_userinfo_obj({"health": {CLEAN: older, DIRTY: newer}})
    assert out == {"health": {CLEAN: newer}}                      # bản ghi MỚI HƠN thắng nguyên khối (không trộn trường)
    rep = _take(scrub)
    assert rep["stats"]["key_collisions"] == 1 and rep["stats"]["conflict_fields"] == 1
    assert rep["conflicts"] == [{"path": ["health", CLEAN], "other": older}]   # bản thua được giữ lại, không mất


def test_e2_resolved_record_conflict_uses_at(scrub):
    scrub.take_scrub_report()
    a = {"type": "page", "url": CLEAN, "at": 10}
    b = {"type": "rss", "url": CLEAN + "/feed", "at": 20}
    assert scrub.scrub_userinfo_obj({"resolved": {DIRTY: a, CLEAN: b}}) == {"resolved": {CLEAN: b}}
    assert _take(scrub)["conflicts"] == [{"path": ["resolved", CLEAN], "other": a}]


def test_e2_pg_union_keeps_every_link_and_oldest_first_seen(scrub):
    scrub.take_scrub_report()
    out = scrub.scrub_userinfo_obj({"pg": {DIRTY: {"l1": 50, "l2": 60}, CLEAN: {"l1": 90, "l3": 70}}})
    assert out == {"pg": {CLEAN: {"l1": 50, "l2": 60, "l3": 70}}}   # hợp tất cả link; link xung đột lấy giờ thấy SỚM nhất
    rep = _take(scrub)
    assert rep["stats"]["conflict_fields"] == 1
    assert rep["conflicts"] == [{"path": ["pg", CLEAN, "l1"], "other": 90}]


def test_e2_pg_sig_merge_born_min_last_seen_max(scrub):
    scrub.take_scrub_report()
    out = scrub.scrub_userinfo_obj({"pg_sig": {DIRTY: {"s1": [10, 80], "s2": [5, 6]}, CLEAN: {"s1": [20, 90]}}})
    assert out == {"pg_sig": {CLEAN: {"s1": [10, 90], "s2": [5, 6]}}}
    rep = _take(scrub)
    assert rep["stats"]["conflict_fields"] == 1
    assert rep["conflicts"][0]["path"] == ["pg_sig", CLEAN, "s1"]


def test_e2_equal_records_merge_without_conflict(scrub):
    scrub.take_scrub_report()
    rec = {"fail": 1, "last_attempt": 5}
    assert scrub.scrub_userinfo_obj({"health": {DIRTY: dict(rec), CLEAN: dict(rec)}}) == {"health": {CLEAN: rec}}
    rep = _take(scrub)
    assert rep["stats"]["key_collisions"] == 1 and rep["stats"]["conflict_fields"] == 0 and rep["conflicts"] == []


def test_e2_unmergeable_generic_conflict_is_reported_not_silent(scrub):
    scrub.take_scrub_report()
    out = scrub.scrub_userinfo_obj({"x": {DIRTY: {"n": "one", "only_a": 1}, CLEAN: {"n": "two", "only_b": 2}}})
    assert out == {"x": {CLEAN: {"n": "two", "only_a": 1, "only_b": 2}}}     # khoá sạch ưu tiên, trường riêng của hai bên đều còn
    assert _take(scrub)["conflicts"] == [{"path": ["x", CLEAN, "n"], "other": "one"}]


def test_e2_type_mismatch_is_reported(scrub):
    scrub.take_scrub_report()
    out = scrub.scrub_userinfo_obj({"x": {DIRTY: {"a": 1}, CLEAN: "chuỗi"}})
    assert out == {"x": {CLEAN: "chuỗi"}}
    assert _take(scrub)["conflicts"] == [{"path": ["x", CLEAN], "other": {"a": 1}}]


def test_e2_result_independent_of_key_order(scrub):
    import itertools
    recs = {CLEAN: {"fail": 1, "last_attempt": 100, "err": "c"},
            DIRTY: {"fail": 5, "last_attempt": 200, "err": "d1"},
            DIRTY2: {"fail": 9, "last_attempt": 200, "err": "d2"}}        # hoà last_attempt: quy tắc hoà phải xác định
    results = set()
    for perm in itertools.permutations(recs):
        scrub.take_scrub_report()
        out = scrub.scrub_userinfo_obj({"health": {k: recs[k] for k in perm}})
        rep = _take(scrub)
        results.add(json.dumps([out, rep], sort_keys=True))
    assert len(results) == 1


def test_e2_report_never_contains_credentials(scrub):
    scrub.take_scrub_report()
    scrub.scrub_userinfo_obj({"health": {DIRTY: {"fail": 5, "err": f"x {DIRTY}", "last_attempt": 9},
                                         CLEAN: {"fail": 1, "err": "y", "last_attempt": 1}}})
    _clean(json.dumps(_take(scrub)))


def _legacy_state(path):
    legacy = {
        "offset": 7, "owner": 1,
        "health": {"src:" + DIRTY: {"fail": 3, "ok": 1, "last_attempt": 300, "err": "e1"},
                   "src:" + CLEAN: {"fail": 0, "ok": 4, "last_attempt": 100, "err": ""}},
        "resolved": {DIRTY: {"type": "rss", "url": DIRTY + "/feed", "at": 50}},
        "pg": {DIRTY: {f"https://{USER}:{PW}@h.example/a1": 111, "https://h.example/a2": 222},
               CLEAN: {"https://h.example/a1": 999, "https://h.example/a3": 333}},
        "pg_sig": {DIRTY: {"s": [1, 2]}, CLEAN: {"s": [3, 4]}},
        "chats": {"1": {"sent": {"abcd1234abcd1234": 5}, "titles": [[["a"], 5, "tiêu đề"]]}},
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(legacy, f)
    return legacy


def test_e2_load_state_reports_counts_and_keeps_conflicts(bot, caplog):
    _legacy_state(bot.STATE_FILE)
    with caplog.at_level("WARNING"):
        st = bot.load_state()
    _clean(json.dumps(st))
    assert st["health"] == {"src:" + CLEAN: {"fail": 3, "ok": 1, "last_attempt": 300, "err": "e1"}}
    assert st["pg"] == {CLEAN: {"https://h.example/a1": 111, "https://h.example/a2": 222, "https://h.example/a3": 333}}
    assert st["pg_sig"] == {CLEAN: {"s": [1, 4]}}
    assert st["resolved"] == {CLEAN: {"type": "rss", "url": CLEAN + "/feed", "at": 50}}
    paths = sorted(json.dumps(c["path"]) for c in st["scrub_conflicts"])
    assert len(paths) == 3 and any("health" in p for p in paths)         # health, pg(a1), pg_sig(s) — giá trị thua còn trong state
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "khoá trùng" in msgs and "xung đột" in msgs
    _clean(msgs)
    assert st["chats"] == {"1": {"sent": {"abcd1234abcd1234": 5}, "titles": [[["a"], 5, "tiêu đề"]]}}   # trạng thái ĐÃ GỬI giữ nguyên


def test_e2_second_load_is_stable_no_new_conflicts(bot):
    _legacy_state(bot.STATE_FILE)
    st1 = bot.load_state()
    bot.STATE = st1
    bot.save_state()
    st2 = bot.load_state()
    assert st2 == st1                                                    # idempotent: không thêm xung đột, không đổi gì
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        _clean(f.read())


# ---- bất biến nghiệp vụ -----------------------------------------------------------------
def test_e2_invariant_seen_links_not_new_and_article_id_unchanged(bot, monkeypatch):
    link = f"https://{USER}:{PW}@news.example/a1"
    links = {link: "Tin A", "https://news.example/a2": "Tin B", "https://news.example/a3": "Tin C"}
    legacy = {"pg": {"https://news.example/": {link: 111, "https://news.example/a2": 222, "https://news.example/a3": 333}}}
    with open(bot.STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(legacy, f)
    bot.STATE = bot.load_state()

    class R:
        status_code, text, url, content = 200, "<html></html>", "https://news.example/", b""

        def raise_for_status(self):
            return None
    monkeypatch.setattr(bot, "robots_allows", lambda *_a, **_k: True)
    monkeypatch.setattr(bot, "robots_get", lambda *_a, **_k: R())
    monkeypatch.setattr(bot, "_page_links", lambda *_a, **_k: dict(links))
    items = {i["link"]: i for i in bot.fetch_page("https://news.example/")}
    assert items[link]["id"] == hashlib.sha1(link.encode()).hexdigest()[:16]     # Article ID tính từ link GỐC
    assert items[link]["link"] == link
    assert items[link]["ts"] == 111 and items["https://news.example/a2"]["ts"] == 222   # bài đã thấy KHÔNG thành bài mới
    _clean(json.dumps(bot.STATE["pg"]))


def test_e2_invariant_claim_send_unchanged(bot):
    cs = {"_id": "1", "sent": {"id_sent": 1.0}, "titles": []}
    assert bot.claim_send(cs, {"id": "id_sent", "title": "Tin đã gửi"}) is False
    assert bot.claim_send(cs, {"id": "id_new", "title": "Một bản tin hoàn toàn khác biệt về nội dung"}) is True
    assert "id_new" not in cs["sent"]       # claim chưa gửi, chưa ghi nhận sent
    bot.complete_send_claim(cs, {"id": "id_new", "title": "Một bản tin hoàn toàn khác biệt về nội dung"})
    assert "id_new" in cs["sent"]
    assert bot.claim_send(cs, {"id": "id_new", "title": "Một bản tin hoàn toàn khác biệt về nội dung"}) is False


def test_e2_invariant_canonical_url_untouched():
    """canonical_url KHÔNG thuộc phạm vi sửa (tệp event_store_shadow_ingest.py không có trong diff GD13-E);
    giá trị kỳ vọng được đo trên commit GD13-D (068e98a) trước khi sửa."""
    sys.path.insert(0, ROOT)
    try:
        import event_store_shadow_ingest as ing
    finally:
        sys.path.remove(ROOT)
    keys = ("utm_source",)
    assert ing.canonical_url(f"https://{USER}:{PW}@News.Example/a?utm_source=x&b=1", keys) == "https://news.example/a?b=1"
    assert ing.canonical_url("https://News.Example/a?utm_source=x&b=1", keys) == "https://news.example/a?b=1"


# ======================================================================================
# E3 – scripts/scrub_decisions_jsonl.py: permissions, SHA-256 đầy đủ, an toàn, restore, idempotent
# ======================================================================================

POSIX = os.name == "posix"
HEX64 = re.compile(r"^[0-9a-f]{64}$")


@pytest.fixture()
def mig(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "scripts"))
    monkeypatch.syspath_prepend(ROOT)
    sys.modules.pop("scrub_decisions_jsonl", None)
    mod = importlib.import_module("scrub_decisions_jsonl")
    yield mod
    sys.modules.pop("scrub_decisions_jsonl", None)


def _mkfile(tmp_path, mode=0o600, name="decisions.jsonl"):
    u = f"https://{USER}:{PW}@news.example/a/b"
    lines = [
        json.dumps({"ts": "T1", "tid": "aaaa1111", "url": f"{USER}:{PW}@news.example/a/b", "title": "Tiêu đề é", "stage": "s"}, ensure_ascii=False),
        json.dumps({"ts": "T2", "tid": "bbbb2222", "url": "news.example/ok", "title": "sạch", "stage": "s"}, ensure_ascii=False),
        json.dumps({"ts": "T3", "tid": "cccc3333", "title": f"lỗi {USER}:{PW}@db.example:5432/x kết thúc",
                    "extra": {f"{USER}:{PW}@k.example/p": [f"{USER}:p@ss@{PW}@v.example/q", u]}}, ensure_ascii=False),
        "{không phải json, sạch}",
        "{hỏng " + f"{USER}:{PW}@bad.example/z",
        "",
    ]
    p = tmp_path / name
    p.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    os.chmod(p, mode)
    return str(p), lines


def _run_main(mig, *args):
    out = io.StringIO()
    rc = mig.process(args[0], apply="--apply" in args, check="--check" in args, out=out)
    return rc, out.getvalue()


def _summary(text):
    return json.loads(text.strip().splitlines()[-1])


def _cli(*args):
    return subprocess.run([sys.executable, "-I", "-X", "utf8", SCRIPT, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)


def test_e3_dry_run_changes_nothing_and_reports_full_sha256(tmp_path):
    p, _ = _mkfile(tmp_path)
    before, st0 = _rb(p), os.stat(p)
    r = _cli(p)
    assert r.returncode == 0
    assert _rb(p) == before and os.stat(p).st_mtime_ns == st0.st_mtime_ns
    assert sorted(os.listdir(tmp_path)) == ["decisions.jsonl"]              # không backup, không tệp tạm
    s = _summary(r.stdout)
    assert HEX64.match(s["sha256_before"]) and s["sha256_before"] == hashlib.sha256(before).hexdigest()
    assert s["mode"] == "dry-run"
    _clean(r.stdout + r.stderr)


def test_e3_apply_backup_matches_full_sha256_and_reports_hashes(tmp_path):
    p, _ = _mkfile(tmp_path)
    orig = _rb(p)
    full = hashlib.sha256(orig).hexdigest()
    r = _cli("--apply", p)
    assert r.returncode == 0, r.stderr
    s = _summary(r.stdout)
    assert s["sha256_before"] == full and s["sha256_backup"] == full and HEX64.match(s["sha256_after"])
    assert s["sha256_after"] == hashlib.sha256(_rb(p)).hexdigest() != full
    bak = [f for f in os.listdir(tmp_path) if ".bak-" in f]
    assert len(bak) == 1 and bak[0].endswith(full[:12])
    assert _rb(tmp_path / bak[0]) == orig                   # nguyên trạng từng byte
    _clean(r.stdout + r.stderr)


@pytest.mark.skipif(not POSIX, reason="permissions kiểu POSIX")
@pytest.mark.parametrize("mode,bak_mode", [(0o600, 0o600), (0o640, 0o600), (0o644, 0o600), (0o400, 0o400)])
def test_e3_permissions_preserved(tmp_path, mode, bak_mode):
    old = os.umask(0o022)                      # umask thoáng: tệp tạm KHÔNG được thừa hưởng 0644
    try:
        p, _ = _mkfile(tmp_path, mode)
        st0 = os.stat(p)
        r = _cli("--apply", p)
        assert r.returncode == 0, r.stderr
        st1 = os.stat(p)
        assert stat.S_IMODE(st1.st_mode) == mode
        assert (st1.st_uid, st1.st_gid) == (st0.st_uid, st0.st_gid)
        bak = next(f for f in os.listdir(tmp_path) if ".bak-" in f)
        bm = stat.S_IMODE(os.stat(tmp_path / bak).st_mode)
        assert bm == bak_mode and bm & 0o077 == 0 if mode & 0o077 else bm == mode     # backup (chứa credential gốc) không rộng hơn 0600
        s = _summary(r.stdout)
        assert s["mode_before"] == s["mode_after"] == oct(mode)
    finally:
        os.umask(old)
        for f in os.listdir(tmp_path):
            os.chmod(tmp_path / f, 0o600)


def test_e3_no_userinfo_left_and_valid_lines_preserved(tmp_path):
    p, old = _mkfile(tmp_path)
    assert _cli("--apply", p).returncode == 0
    raw = _rb(p).decode("utf-8")
    _clean(raw)
    new = raw.split("\n")
    assert len(new) == len(old) + 1 and new[1] == old[1] and new[3] == old[3] and new[5] == old[5]   # dòng sạch giữ từng byte
    r0 = json.loads(new[0])
    assert r0["url"] == "news.example/a/b" and r0["title"] == "Tiêu đề é"
    r2 = json.loads(new[2])
    assert r2["title"] == "lỗi db.example:5432/x kết thúc"
    assert r2["extra"] == {"k.example/p": ["v.example/q", "https://news.example/a/b"]}
    assert "hỏng" in new[4] and "bad.example/z" in new[4]                  # dòng JSON hỏng: che theo văn bản, không bị xoá
    assert _cli("--check", p).returncode == 0


def test_e3_second_run_is_idempotent(tmp_path):
    p, _ = _mkfile(tmp_path)
    assert _cli("--apply", p).returncode == 0
    after, files, st = _rb(p), sorted(os.listdir(tmp_path)), os.stat(p)
    r = _cli("--apply", p)
    assert r.returncode == 0 and "đã sạch" in r.stdout
    assert _rb(p) == after and sorted(os.listdir(tmp_path)) == files and os.stat(p).st_mtime_ns == st.st_mtime_ns


def test_e3_failure_at_replace_keeps_original_and_valid_backup(tmp_path, mig, monkeypatch):
    p, _ = _mkfile(tmp_path)
    orig = _rb(p)

    def boom(*_a, **_k):
        raise OSError("giả lập: đĩa lỗi")
    monkeypatch.setattr(mig.os, "replace", boom)
    rc, _out = _run_main(mig, p, "--apply")
    assert rc == 2
    assert _rb(p) == orig                                   # tệp gốc còn nguyên
    names = sorted(os.listdir(tmp_path))
    assert len(names) == 2 and not any("tmp" in n for n in names)         # không để tệp dở dang
    bak = next(n for n in names if ".bak-" in n)
    assert _rb(tmp_path / bak) == orig


def test_e3_interrupt_during_write_leaves_no_partial_file(tmp_path, mig, monkeypatch):
    p, _ = _mkfile(tmp_path)
    orig = _rb(p)

    def interrupt(*_a, **_k):
        raise KeyboardInterrupt
    monkeypatch.setattr(mig.os, "fsync", interrupt)
    with pytest.raises(KeyboardInterrupt):
        mig.process(p, apply=True, out=io.StringIO())
    assert _rb(p) == orig
    assert not any("tmp" in n for n in os.listdir(tmp_path))


def test_e3_corrupt_backup_aborts_before_touching_original(tmp_path, mig, monkeypatch):
    p, _ = _mkfile(tmp_path)
    orig = _rb(p)

    def bad_copy(src, dst, mode):
        with open(dst, "wb") as f:
            f.write(b"hong")
    monkeypatch.setattr(mig, "_secure_copy", bad_copy)
    rc, _ = _run_main(mig, p, "--apply")
    assert rc == 2 and _rb(p) == orig
    assert sorted(os.listdir(tmp_path)) == ["decisions.jsonl"]            # backup hỏng bị gỡ, không tin cậy


def test_e3_existing_backup_with_other_content_refuses(tmp_path):
    p, _ = _mkfile(tmp_path)
    full = hashlib.sha256(_rb(p)).hexdigest()
    (tmp_path / f"decisions.jsonl.bak-{full[:12]}").write_bytes(b"khac")
    orig = _rb(p)
    r = _cli("--apply", p)
    assert r.returncode == 2 and _rb(p) == orig
    assert (tmp_path / f"decisions.jsonl.bak-{full[:12]}").read_bytes() == b"khac"     # không đè backup lạ


def test_e3_restore_from_backup_roundtrip(tmp_path):
    p, _ = _mkfile(tmp_path)
    orig = _rb(p)
    full = hashlib.sha256(orig).hexdigest()
    assert _cli("--apply", p).returncode == 0
    cleaned = _rb(p)
    bak = str(tmp_path / f"decisions.jsonl.bak-{full[:12]}")
    d = _cli("--restore", bak, p)                                           # dry-run mặc định
    assert d.returncode == 0 and _rb(p) == cleaned
    r = _cli("--restore", bak, "--apply", p)
    assert r.returncode == 0, r.stderr
    assert _rb(p) == orig and hashlib.sha256(_rb(p)).hexdigest() == full
    s = _summary(r.stdout)
    assert s["sha256_restored"] == full and HEX64.match(s["sha256_replaced"])
    assert any(".pre-restore-" in n for n in os.listdir(tmp_path))          # bản đã làm sạch được giữ lại, không mất
    assert os.path.exists(bak)                                              # không tự xoá backup


def test_e3_restore_refuses_tampered_backup(tmp_path):
    p, _ = _mkfile(tmp_path)
    full = hashlib.sha256(_rb(p)).hexdigest()
    assert _cli("--apply", p).returncode == 0
    cleaned = _rb(p)
    bak = tmp_path / f"decisions.jsonl.bak-{full[:12]}"
    data = bytearray(bak.read_bytes())
    data[10] ^= 1
    bak.write_bytes(bytes(data))
    r = _cli("--restore", str(bak), "--apply", p)
    assert r.returncode == 2 and _rb(p) == cleaned


def test_e3_restore_expect_sha256_must_be_full_64(tmp_path):
    p, _ = _mkfile(tmp_path)
    full = hashlib.sha256(_rb(p)).hexdigest()
    assert _cli("--apply", p).returncode == 0
    bak = str(tmp_path / f"decisions.jsonl.bak-{full[:12]}")
    assert _cli("--restore", bak, "--expect-sha256", full[:12], "--apply", p).returncode == 2      # hash cụt bị từ chối
    assert _cli("--restore", bak, "--expect-sha256", "0" * 64, "--apply", p).returncode == 2
    assert _cli("--restore", bak, "--expect-sha256", full, "--apply", p).returncode == 0


def test_e3_has_userinfo_detects_schemeless(scrub, mig):
    assert mig.has_userinfo(f"x {USER}:{PW}@news.example/a")
    assert mig.has_userinfo(f"https://{USER}:{PW}@news.example/a")
    assert not mig.has_userinfo("medium.com/@abc/p và a@b.com")


# ======================================================================================
# Quét bảo mật cuối: credential nằm quanh MỌI mốc cắt ngắn, ở mọi đường ghi thuộc phạm vi GD13-E
# ======================================================================================
_FORMS = [f"https://{USER}:{PW}@news.example/x", f"{USER}:{PW}@news.example/x", f"{USER}:p@ss@{PW}@news.example:8443/x?q=1#f"]


@pytest.mark.parametrize("form", _FORMS)
def test_final_scan_every_truncation_offset(bot, form, monkeypatch):
    stream = io.StringIO()
    h = logging.StreamHandler(stream)
    h.setFormatter(bot._ScrubFormatter("%(levelname)s %(message)s"))
    bot.log.addHandler(h)
    try:
        for pad in range(0, 190, 3):
            filler = "z" * pad
            text = f"{filler} {form} kết thúc"
            bot.STATE["health"].clear()
            bot.STATE["resolved"].clear()
            bot.STATE["dropped"] = []
            bot.SESSION_STATS["src"].clear()
            bot.DEC_BUF.clear()
            bot.LEDGER_BUF.clear()
            bot._trace_seen.clear()
            it = {"link": f"{filler[:40]}{form}", "title": text, "source": text, "domain": "d"}
            bot.trace("st", "dropped", f"r{pad}", it, why=text, extra=[text, {text: text}])
            bot.mark_fail("https://src.example/f", RuntimeError(text))
            bot.mark_not_reported("https://src2.example/f", text)
            bot.stat_src("k", err=text)
            bot.note_dropped(text, it)
            bot.log_dropped({}, [it], text)
            bot.log.warning("Lỗi tải %s: %s", bot._sk(it["link"])[:90], text)
            _trace_clean(bot)
            bot.save_state()                       # chỉ nội dung ĐƯỢC GHI RA đĩa mới tính (STATE trong bộ nhớ giữ giá trị gốc)
            with open(bot.STATE_FILE, encoding="utf-8") as sf:
                _clean(sf.read())
            _clean(json.dumps(bot.SESSION_STATS["src"]) + " ".join(bot.DEC_BUF + bot.LEDGER_BUF))
            _clean(stream.getvalue())
            with open(os.environ["DECISIONS_FILE"], encoding="utf-8") as f:
                _clean(f.read())
    finally:
        bot.log.removeHandler(h)


def _trace_clean(bot):
    for line in bot.DEC_BUF + bot.LEDGER_BUF:
        _clean(line)


def test_final_scan_schemeless_in_trace_url_all_forms(bot):
    for form in _FORMS:
        for pad in range(0, 200, 5):
            _clean(bot._trace_url("a" * pad + form if pad == 0 else form + "/" + "b" * pad))

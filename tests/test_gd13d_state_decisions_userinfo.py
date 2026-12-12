"""GD13-D: userinfo ("user:pass@") không được lọt vào state.json (cả KHOÁ lẫn giá trị) và decisions.jsonl (mới + cũ).

Dùng credential GIẢ LẬP. Offline, không chạm production. Mỗi test ứng với 1 mục trong danh sách 14 trường hợp bắt buộc
của lệnh GD13-D (số trong tên test).
"""
import hashlib
import importlib
import io
import json
import os
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "scrub_decisions_jsonl.py")
USER, PW = "fakeuser", "FakePass123"
SECRETS = (USER, PW, "p@ss", "Us%3Ar")
PLAIN = "https://news.example/a/b?x=1#frag"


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


def _b(path):
    with open(path, "rb") as f:
        return f.read()


def _clean(text):
    for s in SECRETS:
        assert s not in text, f"credential {s!r} lọt vào: {text[:300]}"


def _saved(bot):
    bot.save_state()
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        raw = f.read()
    return raw, json.loads(raw)


# 1. userinfo trong khoá dict
def test_01_dict_key_with_userinfo_is_scrubbed(bot):
    url = f"https://{USER}:{PW}@news.example/page"
    bot.STATE["pg"][url] = {f"https://{USER}:{PW}@news.example/a": 100}
    bot.STATE["health"][f"src:{url}"] = {"fail": 1, "ok": 2}
    bot.STATE["resolved"][url] = {"type": "page", "url": url, "at": 1}
    bot.STATE["pg_sig"][url] = {"sig": [1, 2]}
    raw, data = _saved(bot)
    _clean(raw)
    assert data["pg"] == {"https://news.example/page": {"https://news.example/a": 100}}
    assert "src:https://news.example/page" in data["health"]
    assert list(data["resolved"]) == ["https://news.example/page"] == list(data["pg_sig"])


# 2. userinfo trong giá trị
def test_02_dict_value_with_userinfo_is_scrubbed(bot):
    bot.STATE["items"]["id1"] = {"id": "id1", "link": f"https://{USER}:{PW}@news.example/a", "n": 3}
    raw, data = _saved(bot)
    _clean(raw)
    assert data["items"]["id1"] == {"id": "id1", "link": "https://news.example/a", "n": 3}


# 3. dữ liệu lồng nhau (dict/list/tuple), khoá và giá trị
def test_03_nested_structures(scrub):
    u = f"http://{USER}:{PW}@h.example/p"
    obj = {"a": [{u: (u, 1, None, True)}, [u, {"k": {u: u}}]], "n": 5}
    out = scrub.scrub_userinfo_obj(obj)
    _clean(json.dumps(out))
    assert out == {"a": [{"http://h.example/p": ["http://h.example/p", 1, None, True]},
                         ["http://h.example/p", {"k": {"http://h.example/p": "http://h.example/p"}}]], "n": 5}
    assert obj["a"][0][u][0] == u                       # đối tượng gốc không bị sửa


# 4. URL có port
@pytest.mark.parametrize("url,exp", [
    (f"https://{USER}:{PW}@news.example:8443/a", "https://news.example:8443/a"),
    (f"http://{USER}:{PW}@[2001:db8::1]:8443/x", "http://[2001:db8::1]:8443/x"),
])
def test_04_url_with_port(scrub, url, exp):
    assert scrub.strip_userinfo_text(url) == exp
    assert scrub.scrub_userinfo_obj({url: url}) == {exp: exp}


# 5. mật khẩu chứa "@" (và mã hoá phần trăm)
@pytest.mark.parametrize("url,exp", [
    (f"https://{USER}:p@ss{PW}@news.example/a", "https://news.example/a"),
    (f"https://Us%3Ar:p%40ss{PW}@news.example:9/a", "https://news.example:9/a"),
])
def test_05_password_contains_at(scrub, url, exp):
    out = scrub.scrub_userinfo_obj({url: [url]})
    assert out == {exp: [exp]}
    _clean(json.dumps(out))


# 6. URL không có userinfo giữ nguyên (khoá, giá trị, byte)
def test_06_plain_urls_unchanged(bot, scrub):
    plain = {PLAIN: {"https://medium.com/@someone/p": "mail a@b.c ở https://news.example:8443/a@b",
                     "list": ["http://192.0.2.10/x", "https://news.example/?e=a@b.c"]}}
    assert scrub.scrub_userinfo_obj(plain) == plain
    bot.STATE["pg"].update(plain)
    expected = json.dumps(bot.STATE, ensure_ascii=False, indent=1)
    bot.save_state()
    with open(bot.STATE_FILE, encoding="utf-8") as f:
        assert f.read() == expected


# 7. state ghi rồi đọc lại không còn userinfo; đọc tệp CŨ có userinfo thì chuẩn hoá khoá, dữ liệu không mất
def test_07_roundtrip_and_legacy_file(bot):
    url = f"https://{USER}:{PW}@news.example/page"
    legacy = {"offset": 7, "pg": {url: {f"{url}/a": 11, "https://news.example/b": 22}}, "health": {"src:" + url: {"fail": 0}}}
    with open(bot.STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(legacy, f)
    st = bot.load_state()
    _clean(json.dumps(st))
    assert st["offset"] == 7
    assert st["pg"] == {"https://news.example/page": {"https://news.example/page/a": 11, "https://news.example/b": 22}}
    bot.STATE = st
    raw, data = _saved(bot)
    _clean(raw)
    assert data["pg"] == st["pg"]


def test_07b_key_collision_keeps_all_data(scrub):
    a, b = f"https://{USER}:{PW}@h.example/p", "https://h.example/p"
    scrub.SCRUB_STATS["key_collisions"] = 0
    out = scrub.scrub_userinfo_obj({a: {"x": 1, "only_a": 1}, b: {"x": 2, "only_b": 2}})
    assert out == {"https://h.example/p": {"x": 2, "only_a": 1, "only_b": 2}}   # khoá vốn sạch thắng khi xung đột lá
    assert scrub.SCRUB_STATS["key_collisions"] == 1


# 8. bản ghi decisions.jsonl mới (trace + source_stats + trường extra + tiêu đề bị cắt)
def test_08_new_decisions_records_clean(bot):
    link = f"https://{USER}:{PW}@news.example/a/b?x=1"
    long_title = "x" * 120 + f" https://{USER}:{PW}@news.example/zz " + "y" * 50   # userinfo nằm quanh mốc cắt 140
    bot.trace("s", "dropped", "r", {"link": link, "title": long_title, "source": f"https://{USER}:{PW}@src.example/"},
              why=f"https://{USER}:{PW}@x.example/")
    with open(os.environ["DECISIONS_FILE"], encoding="utf-8") as f:
        text = f.read()
    _clean(text)
    rec = json.loads(text.splitlines()[0])
    assert rec["url"] == "news.example/a/b" and rec["tid"] == hashlib.sha1(link.encode()).hexdigest()[:8]
    assert not any(s in " ".join(bot.DEC_BUF) for s in SECRETS)


# 9-10. migration: không mất dữ liệu, chạy lại không đổi
def _old_file(path):
    u = f"https://{USER}:{PW}@news.example/a/b"
    lines = [
        json.dumps({"ts": "T1", "tid": "aaaa1111", "url": f"{USER}:{PW}@news.example/a/b", "title": "Tiêu đề é", "stage": "s",
                    "status": "d", "reason": "r"}, ensure_ascii=False),
        json.dumps({"ts": "T2", "tid": "bbbb2222", "url": "news.example/ok", "title": "sạch", "stage": "s", "status": "k",
                    "reason": "r"}, ensure_ascii=False),
        json.dumps({"ts": "T3", "tid": "cccc3333", "extra": {u: [u]}, "title": "t"}),
        "{không phải json " + u,
        "{không phải json, sạch}",
        "",
    ]
    with open(path, "wb") as f:
        f.write(("\n".join(lines) + "\n").encode("utf-8"))
    return lines


def _run(*args):
    return subprocess.run([sys.executable, "-I", "-X", "utf8", SCRIPT, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)


def test_09_migration_preserves_data(tmp_path):
    p = str(tmp_path / "decisions.jsonl")
    old = _old_file(p)
    before = _b(p)
    dry = _run(p)                                    # dry-run: không ghi gì
    assert dry.returncode == 0 and _b(p) == before and not os.path.exists(p + ".scrub-tmp")
    _clean(dry.stdout + dry.stderr)
    assert _run("--check", p).returncode == 1
    r = _run("--apply", p)
    assert r.returncode == 0, r.stderr
    _clean(r.stdout + r.stderr)
    backups = [f for f in os.listdir(tmp_path) if ".bak-" in f]
    assert len(backups) == 1 and _b(tmp_path / backups[0]) == before    # backup nguyên trạng
    new = _b(p).decode("utf-8").split("\n")
    assert len(new) == len(old) + 1                  # số dòng không đổi
    _clean("\n".join(new))
    assert new[1] == old[1] and new[4] == old[4] and new[5] == old[5]     # dòng sạch giữ nguyên từng byte
    r0, r2 = json.loads(new[0]), json.loads(old[0])
    assert r0["url"] == "news.example/a/b" and {k: v for k, v in r0.items() if k != "url"} == {k: v for k, v in r2.items() if k != "url"}
    assert json.loads(new[2])["extra"] == {"https://news.example/a/b": ["https://news.example/a/b"]}
    assert "không phải json" in new[3]               # dòng hỏng được che theo văn bản, vẫn còn dấu vết
    assert _run("--check", p).returncode == 0


def test_10_migration_rerun_is_idempotent(tmp_path):
    p = str(tmp_path / "decisions.jsonl")
    _old_file(p)
    assert _run("--apply", p).returncode == 0
    after_first = _b(p)
    nfiles = len(os.listdir(tmp_path))
    r = _run("--apply", p)
    assert r.returncode == 0 and "đã sạch" in r.stdout
    assert _b(p) == after_first and len(os.listdir(tmp_path)) == nfiles   # không đổi, không backup mới


def test_10b_migration_refuses_when_file_changes_midway(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import scrub_decisions_jsonl as m  # pyright: ignore[reportMissingImports]
    p = str(tmp_path / "decisions.jsonl")
    _old_file(p)
    orig = m.sha256_file
    calls = []

    def racing(path):
        calls.append(path)
        if len(calls) == 1:
            with open(p, "ab") as f:
                f.write(b"{}\n")                    # có tiến trình khác ghi nối tiếp
        return orig(path)
    monkeypatch.setattr(m, "sha256_file", racing)
    assert m.process(p, apply=True, out=io.StringIO()) == 2
    assert not os.path.exists(p + ".scrub-tmp")
    assert _b(p).endswith(b"{}\n") and USER in _b(p).decode("utf-8")   # tệp gốc còn nguyên
    sys.path.remove(os.path.join(ROOT, "scripts"))


# 11. canonical URL không đổi
def test_11_canonical_url_unchanged(bot):
    import event_store_shadow_ingest as ing
    url = f"https://{USER}:{PW}@News.Example:8443/a?utm=1"
    before = (ing.canonical_url(url, ["utm"]), bot.domain_of(url))
    bot.trace("s", "k", "r", {"link": url, "title": "t"})
    bot.STATE["items"]["i"] = {"id": "i", "link": url}
    bot.save_state()
    assert (ing.canonical_url(url, ["utm"]), bot.domain_of(url)) == before
    _clean(before[0])


# 12. Article ID không đổi (trace_id, id bài của trang theo dõi, khoá items)
# 13. dedup: theo dõi trang giữ nguyên "đã thấy" qua save/load dù khoá có userinfo
def _page(bot, monkeypatch, html):
    class R:
        status_code, text, url = 200, html, "https://news.example/"

        def raise_for_status(self):
            pass
    monkeypatch.setattr(bot, "robots_allows", lambda u: True)
    monkeypatch.setattr(bot, "robots_get", lambda *a, **k: R())


def test_12_13_article_id_and_page_dedup_stable(bot, monkeypatch):
    html = "".join(f'<a href="https://news.example/2026/12/a{i}">Tin số {i} dài đủ để thành tiêu đề</a>' for i in range(5))
    _page(bot, monkeypatch, html)
    src = f"https://{USER}:{PW}@news.example/"
    first = bot.fetch_page(src, "n")
    assert first, "cần có bài"
    for it in first:
        assert it["id"] == hashlib.sha1(it["link"].encode()).hexdigest()[:16]
    raw, data = _saved(bot)
    _clean(raw)
    assert list(data["pg"]) == ["https://news.example/"]
    bot.STATE.clear()
    bot.STATE.update(bot.load_state())           # chạy mới nạp lại state đã che
    second = bot.fetch_page(src, "n")
    assert [i["id"] for i in second] == [i["id"] for i in first]
    assert [i["ts"] for i in second] == [i["ts"] for i in first]      # "đã thấy" được giữ: không thành tin mới
    # so với tệp state CŨ (khoá còn userinfo): hành vi như nhau
    legacy = {"pg": {src: {i["link"]: i["ts"] for i in first}}}
    bot.STATE.clear()
    with open(bot.STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(legacy, f)
    bot.STATE.update(bot.load_state())
    third = bot.fetch_page(src, "n")
    assert [i["ts"] for i in third] == [i["ts"] for i in first]


def test_13b_health_and_resolved_lookups_follow_scrubbed_keys(bot):
    src = f"https://{USER}:{PW}@news.example/"
    bot.health(src)["fail"] = 3
    assert bot.is_unhealthy(src) and "https://news.example/" in bot.STATE["health"]
    bot.STATE["resolved"]["https://news.example/"] = {"type": "rss", "url": "https://news.example/f", "at": time.time()}
    assert bot.resolve_source(src)["type"] == "rss"       # tìm thấy, không dò lại
    assert not any(USER in k for k in bot.STATE["health"]) and not any(USER in k for k in bot.STATE["resolved"])


# 14. hành vi lọc và gửi không đổi
def test_14_filter_and_send_behaviour_unchanged(bot, monkeypatch):
    link = f"https://{USER}:{PW}@news.example/a"
    it = {"id": hashlib.sha1(link.encode()).hexdigest()[:16], "title": "Tin riêng biệt số một", "link": link, "source": "s"}
    cs = {"_id": "1", "sent": {}, "titles": []}
    assert bot.claim_send(cs, it) is True
    assert bot.claim_send(cs, it) is False                # đang gửi → không gửi trùng
    bot.complete_send_claim(cs, it)
    bot.STATE["chats"]["1"] = cs
    raw, data = _saved(bot)
    _clean(raw)
    assert it["id"] in data["chats"]["1"]["sent"]         # khoá "đã gửi" (băm link gốc) giữ nguyên
    assert bot.claim_send({"_id": "1", "sent": dict(data["chats"]["1"]["sent"]), "titles": []}, it) is False
    assert it["link"] == link                              # item trong bộ nhớ không bị sửa

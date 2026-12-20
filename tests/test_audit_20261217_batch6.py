"""Kiểm toán 17/12/2026, Lô 6: scripts, CI, triển khai, phụ thuộc. Tên test mang số mục trong danh sách."""
from __future__ import annotations

import gzip
import hashlib
import http.client
import io
import json
import os
import shutil
import sqlite3
import subprocess
import urllib.request
from pathlib import Path

import pytest

from scripts import (
    backup_and_rollback as bar,
)
from scripts import (
    build_review_diff,
    cloudflare_review,
    diff_safety_check,
    eval_rnd108_live,
    groq_review,
    intelligence_snapshot_branch,
    openrouter_review,
    osint_ask,
    scrub_decisions_jsonl,
    shadow_snapshot_branch,
    source_probe,
    validate_telegram_group,
)

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8-sig")


# --- 1. backup_and_rollback -------------------------------------------------------------------------

def _make_db(path: Path, value: str) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t VALUES (?)", (value,))
    conn.commit()
    conn.close()


def _value(path: Path) -> str:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT v FROM t").fetchone()[0]
    finally:
        conn.close()


def _db_backup(tmp_path: Path) -> Path:
    src = tmp_path / "src.db"
    _make_db(src, "good")
    bdir = tmp_path / "backup"
    bar.backup_artifacts(bdir, db_file=src)
    return bdir


def test_01_restore_does_not_replay_stale_wal(tmp_path):
    bdir = _db_backup(tmp_path)
    live = tmp_path / "live.db"
    _make_db(live, "old")
    conn = sqlite3.connect(live)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("UPDATE t SET v = 'stale'")
    conn.commit()
    # Chụp nguyên trạng như sau khi tiến trình bị kill: DB + WAL chưa checkpoint, không ai còn mở.
    crashed = tmp_path / "crashed"
    crashed.mkdir()
    for suffix in ("", "-wal", "-shm"):
        shutil.copy2(f"{live}{suffix}", crashed / f"event.db{suffix}")
    conn.close()
    dest = crashed / "event.db"
    bar.restore_backup(bdir, db_dest=dest)
    assert _value(dest) == "good"
    saved = list(crashed.glob("*.pre-rollback.bak"))
    assert len(saved) == 1 and _value(saved[0]) == "stale"


def test_01_second_restore_keeps_first_pre_rollback_copies(tmp_path):
    src = tmp_path / "state-src.json"
    src.write_text('{"v": "good"}', encoding="utf-8")
    db_src = tmp_path / "src.db"
    _make_db(db_src, "good")
    bdir = tmp_path / "backup"
    bar.backup_artifacts(bdir, state_file=src, db_file=db_src)
    state = tmp_path / "state.json"
    db = tmp_path / "live.db"
    state.write_text('{"v": "first"}', encoding="utf-8")
    _make_db(db, "first")
    bar.restore_backup(bdir, state_dest=state, db_dest=db)
    state.write_text('{"v": "second"}', encoding="utf-8")
    bar.restore_backup(bdir, state_dest=state, db_dest=db)
    states = {json.loads(p.read_text())["v"] for p in tmp_path.glob("state.json.pre-rollback.bak*")}
    assert states == {"first", "second"}
    first = db.with_suffix(".db.pre-rollback.bak")
    assert _value(first) == "first"
    assert len(list(tmp_path.glob("live.db.pre-rollback.bak*"))) == 2


def test_01_restore_refuses_while_another_connection_is_open(tmp_path):
    bdir = _db_backup(tmp_path)
    dest = tmp_path / "live.db"
    _make_db(dest, "old")
    holder = sqlite3.connect(dest)
    holder.execute("PRAGMA journal_mode=WAL")
    holder.execute("SELECT v FROM t").fetchall()
    try:
        with pytest.raises(RuntimeError, match="in use"):
            bar.restore_backup(bdir, db_dest=dest)
    finally:
        holder.close()
    assert _value(dest) == "old"


def test_01_restore_is_byte_identical_and_audited(tmp_path, monkeypatch):
    bdir = _db_backup(tmp_path)
    dest = tmp_path / "new.db"
    audited: list[Path] = []
    real = bar._audit_sqlite

    def spy(path: Path) -> list[str]:
        audited.append(Path(path))
        return real(path)

    monkeypatch.setattr(bar, "_audit_sqlite", spy)
    bar.restore_backup(bdir, db_dest=dest)
    assert dest in audited
    expected = json.loads((bdir / "backup_manifest.json").read_text())["artifacts"]["db"]["sha256"]
    assert hashlib.sha256(dest.read_bytes()).hexdigest() == expected


# --- 2. validate_telegram_group ---------------------------------------------------------------------

@pytest.mark.parametrize("token", ["123:fake token", "123:fake\ntoken", "123:fake/../x", "123:fake?x=1"])
def test_02_token_with_unexpected_characters_is_rejected_before_network(token):
    def opener(*_a, **_k):
        pytest.fail("network must not be touched")

    with pytest.raises(ValueError) as err:
        validate_telegram_group.validate_group_destination(token, "-12345", opener)
    assert "fake" not in str(err.value)


def test_02_main_does_not_print_foreign_exception_text(monkeypatch):
    def boom(*_a, **_k):
        raise http.client.InvalidURL("URL can't contain control characters. '/botFAKE-MARKER/getChat'")

    monkeypatch.setattr(validate_telegram_group, "validate_group_destination", boom)
    with pytest.raises(SystemExit) as err:
        validate_telegram_group.main()
    assert "FAKE-MARKER" not in str(err.value)
    assert "InvalidURL" in str(err.value)


def test_02_title_newlines_are_flattened(monkeypatch, capsys):
    monkeypatch.setattr(validate_telegram_group, "validate_group_destination", lambda *_: ("group", "a\nb"))
    validate_telegram_group.main()
    assert "title='a b'" in capsys.readouterr().out


# --- 3. build_review_diff ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["--output=" + "x" * 31, "A" * 40, "g" * 40, "a" * 39 + "\n"])
def test_03_non_sha_revision_never_reaches_git(monkeypatch, bad):
    calls: list[tuple] = []
    monkeypatch.setattr(build_review_diff, "_run_git", lambda *a: calls.append(a) or b"")
    for base, head in ((bad, SHA), (SHA, bad)):
        with pytest.raises(build_review_diff.UnsafeDiffError):
            build_review_diff.build_review_diff(base, head)
    assert calls == []


def test_03_revisions_follow_end_of_options(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(build_review_diff, "_run_git", lambda *a: calls.append(a) or b"")
    build_review_diff.build_review_diff(SHA, "b" * 40)
    assert len(calls) == 2
    for args in calls:
        assert args[args.index(f"{SHA}...{'b' * 40}") - 1] == "--end-of-options"


# --- 4. ba reviewer ---------------------------------------------------------------------------------

_ERRORS = [
    ConnectionResetError("reset"),
    http.client.RemoteDisconnected("closed"),
    http.client.IncompleteRead(b"x"),
]


def _review_workspace(tmp_path, monkeypatch) -> Path:
    review = tmp_path / ".gemini-review"
    review.mkdir()
    (tmp_path / "GEMINI.md").write_text("policy", encoding="utf-8")
    (review / "pr_info.txt").write_text(f"SHA: {SHA}\n", encoding="utf-8")
    (review / "pr.diff").write_text(
        "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a = 1\n+a = 2\n", encoding="utf-8")
    (tmp_path / "x.py").write_text("a = 2\n", encoding="utf-8")
    output = tmp_path / "github_output"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("PR_HEAD_ROOT", str(tmp_path))
    return output


@pytest.mark.parametrize("exc", _ERRORS, ids=lambda e: type(e).__name__)
def test_04_groq_connection_errors_fail_closed(monkeypatch, exc):
    def urlopen(*_a, **_k):
        raise exc

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert groq_review.request_groq_review("fake", "s", "u", SHA) == (None, "network_or_timeout")


@pytest.mark.parametrize("exc", _ERRORS, ids=lambda e: type(e).__name__)
def test_04_openrouter_connection_errors_fail_closed(tmp_path, monkeypatch, exc):
    output = _review_workspace(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")

    def urlopen(*_a, **_k):
        raise exc

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert openrouter_review.main() == 1
    assert "NETWORK_OR_TIMEOUT" in output.read_text()


@pytest.mark.parametrize("exc", _ERRORS, ids=lambda e: type(e).__name__)
def test_04_cloudflare_connection_errors_fail_closed(tmp_path, monkeypatch, exc):
    output = _review_workspace(tmp_path, monkeypatch)
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("CF_ACCOUNT_ID", "0" * 32)
    monkeypatch.setenv("CF_API_TOKEN", "fake")
    monkeypatch.delenv("CF_REVIEW_MODEL", raising=False)

    def urlopen(*_a, **_k):
        raise exc

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert cloudflare_review.main() == 1
    assert "NETWORK_OR_TIMEOUT" in output.read_text()


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


@pytest.mark.parametrize("payload", [[], "text", 7, None])
def test_04_openrouter_non_object_response_fails_closed(tmp_path, monkeypatch, payload):
    output = _review_workspace(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_a, **_k: _Response(payload))
    assert openrouter_review.main() == 1
    assert "INVALID_API_RESPONSE_SHAPE" in output.read_text()


def _redirected_auth(request: urllib.request.Request) -> str | None:
    redirected = urllib.request.HTTPRedirectHandler().redirect_request(
        request, io.BytesIO(), 302, "Found", http.client.HTTPMessage(), "https://other.example/")
    assert redirected is not None
    return redirected.get_header("Authorization")


@pytest.mark.parametrize("which", ["groq", "openrouter", "cloudflare"])
def test_04_authorization_is_not_forwarded_on_redirect(tmp_path, monkeypatch, which):
    _review_workspace(tmp_path, monkeypatch)
    for name in ("OPENROUTER_API_KEY", "CF_API_TOKEN"):
        monkeypatch.setenv(name, "fake")
    monkeypatch.setenv("CF_REVIEW_ENABLED", "true")
    monkeypatch.setenv("CF_ACCOUNT_ID", "0" * 32)
    monkeypatch.delenv("CF_REVIEW_MODEL", raising=False)
    seen: list[urllib.request.Request] = []

    def urlopen(request, timeout):
        seen.append(request)
        raise TimeoutError

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    if which == "groq":
        groq_review.request_groq_review("fake", "s", "u", SHA)
    elif which == "openrouter":
        openrouter_review.main()
    else:
        cloudflare_review.main()
    assert seen[0].get_header("Authorization") == "Bearer fake"
    assert _redirected_auth(seen[0]) is None


def test_04_openrouter_repair_request_does_not_forward_authorization(tmp_path, monkeypatch):
    _review_workspace(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    seen: list[urllib.request.Request] = []

    def urlopen(request, timeout):
        seen.append(request)
        if len(seen) > 1:
            raise TimeoutError
        return _Response({"model": openrouter_review.DEFAULT_MODEL,
                          "choices": [{"finish_reason": "stop", "message": {"content": "sai mẫu"}}]})

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert openrouter_review.main() == 1
    assert len(seen) == 2
    assert _redirected_auth(seen[1]) is None


# --- 5. snapshot branch -----------------------------------------------------------------------------

def _git_init(path: Path, *args: str) -> None:
    subprocess.run(["git", "init", "-q", *args, str(path)], check=True)


def _fake_push(monkeypatch, module, *, lands: bool, stderr: bytes):
    real = module._git
    pushes: list[tuple] = []

    def fake(repo, *args, **kwargs):
        if args[0] == "push":
            pushes.append(args)
            if lands:
                real(repo, *args)
            return subprocess.CompletedProcess(list(args), 1, b"", stderr)
        return real(repo, *args, **kwargs)

    monkeypatch.setattr(module, "_git", fake)
    return pushes


@pytest.fixture(params=["shadow", "intel"])
def branch_save(request, tmp_path, monkeypatch):
    bare, repo = tmp_path / "bare.git", tmp_path / "repo"
    _git_init(bare, "--bare")
    _git_init(repo)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(bare)], check=True)
    db = tmp_path / "x.db"
    db.write_bytes(b"placeholder")
    counts = {"articles": 0, "events": 0, "db_bytes": 1}

    def fake_snapshot(_db, out: Path, *_a, **_k):
        out.write_bytes(b"gz")
        out.with_name(out.name + ".manifest.json").write_text("{}", encoding="utf-8")
        return counts

    module = shadow_snapshot_branch if request.param == "shadow" else intelligence_snapshot_branch
    if module is shadow_snapshot_branch:
        snap = shadow_snapshot_branch.snap
        monkeypatch.setattr(snap, "snapshot", fake_snapshot)
        monkeypatch.setattr(snap, "verify", lambda *_a: counts)
    else:
        monkeypatch.setattr(module, "_snapshot_db", fake_snapshot)
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    return module, repo, db, sleeps


def test_05_push_that_landed_but_reported_stale_is_success(branch_save, monkeypatch):
    module, repo, db, _ = branch_save
    _fake_push(monkeypatch, module, lands=True, stderr=b"! [rejected] (stale info)")
    commit = module.save(repo, db, "")
    assert module._remote_head(repo) == commit


def test_05_push_retries_back_off(branch_save, monkeypatch):
    module, repo, db, sleeps = branch_save
    pushes = _fake_push(monkeypatch, module, lands=False, stderr=b"connection reset")
    with pytest.raises(RuntimeError, match="push failed"):
        module.save(repo, db, "")
    assert len(pushes) == 3
    assert len(sleeps) == 2 and 0 < sleeps[0] < sleeps[1] <= 10


@pytest.mark.parametrize("step", ["ls-remote", "fetch"])
def test_05_read_retries_back_off(branch_save, monkeypatch, step):
    module, repo, _db, sleeps = branch_save
    monkeypatch.setattr(module, "_git", lambda *_a, **_k: subprocess.CompletedProcess([], 128, b"", b""))
    with pytest.raises(RuntimeError):
        if step == "fetch":
            module._fetch(repo, SHA)
        else:
            module._remote_head(repo)
    assert len(sleeps) == 2 and 0 < sleeps[0] < sleeps[1] <= 10


def test_05_shadow_restore_survives_zlib_error(tmp_path, monkeypatch):
    gz = tmp_path / "s.db.gz"
    data = bytearray(gzip.compress(b"hello" * 100, mtime=0))
    data[10] = 0xFF  # byte đầu của luồng deflate: kiểu khối không hợp lệ => zlib.error
    gz.write_bytes(bytes(data))
    manifest = {"version": 1, "schema_version": 8, "snapshot_sha256": hashlib.sha256(bytes(data)).hexdigest()}
    gz.with_name(gz.name + ".manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(shadow_snapshot_branch, "_remote_head", lambda _r: SHA)
    monkeypatch.setattr(shadow_snapshot_branch, "_fetch", lambda *_a: None)
    monkeypatch.setattr(shadow_snapshot_branch, "_extract", lambda *_a: gz)
    out = shadow_snapshot_branch.restore(tmp_path, tmp_path / "out" / "shadow.db")
    assert out["status"] == "off" and out["db"] == ""


def test_05_shadow_restore_survives_keyerror_in_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow_snapshot_branch, "_remote_head", lambda _r: SHA)
    monkeypatch.setattr(shadow_snapshot_branch, "_fetch", lambda *_a: None)
    monkeypatch.setattr(shadow_snapshot_branch, "_extract", lambda *_a: tmp_path / "s.db.gz")

    def no_articles(_snap, _db):
        raise KeyError("articles")

    monkeypatch.setattr(shadow_snapshot_branch.snap, "restore", no_articles)
    out = shadow_snapshot_branch.restore(tmp_path, tmp_path / "shadow.db")
    assert out["status"] == "off"


def _intel_gz(tmp_path: Path, raw: bytes, *, truncate: int = 0) -> Path:
    gz = tmp_path / "i.db.gz"
    data = gzip.compress(raw, mtime=0)
    if truncate:
        data = data[:-truncate]
    gz.write_bytes(data)
    manifest = {"gz_sha256": hashlib.sha256(data).hexdigest(), "db_sha256": hashlib.sha256(raw).hexdigest()}
    gz.with_name(gz.name + ".manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return gz


@pytest.mark.parametrize("truncate", [0, 12], ids=["sqlite-DatabaseError", "EOFError"])
def test_05_intel_restore_survives_bad_snapshot_and_cleans_tmp(tmp_path, monkeypatch, truncate):
    gz = _intel_gz(tmp_path, b"this is not a sqlite database " * 400, truncate=truncate)
    m = intelligence_snapshot_branch
    monkeypatch.setattr(m, "_remote_head", lambda _r: SHA)
    monkeypatch.setattr(m, "_fetch", lambda *_a: None)
    monkeypatch.setattr(m, "_extract", lambda *_a: gz)
    dest = tmp_path / "out" / "intelligence.db"
    out = m.restore(tmp_path, dest)
    assert out["status"] == "off" and out["db"] == ""
    assert list(dest.parent.glob("*.tmp*")) == []
    assert not dest.exists()


def test_05_intel_restore_survives_manifest_without_counts(tmp_path, monkeypatch):
    m = intelligence_snapshot_branch
    monkeypatch.setattr(m, "_remote_head", lambda _r: SHA)
    monkeypatch.setattr(m, "_fetch", lambda *_a: None)
    monkeypatch.setattr(m, "_extract", lambda *_a: tmp_path / "i.db.gz")

    def no_counts(_gz, _db):
        raise KeyError("articles")

    monkeypatch.setattr(m, "_restore_gz", no_counts)
    assert m.restore(tmp_path, tmp_path / "intelligence.db")["status"] == "off"


# --- 6. splitlines / trần số chunk ------------------------------------------------------------------

@pytest.mark.parametrize("sep", ["\x0c", "\u2028", "\x85"], ids=["formfeed", "u2028", "nel"])
def test_06_split_review_diff_only_splits_on_newline(sep):
    diff = ("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1,1 +1,40 @@\n-a\n"
            + "".join(f"+v{i} = 'left{sep}right'\n" for i in range(40)))
    chunks = groq_review.split_review_diff(diff, max_bytes=400)
    assert chunks is not None and len(chunks) > 1
    assert sum(c.count(f"left{sep}right") for c in chunks) == 40


def test_06_openrouter_context_counts_lines_like_git(tmp_path):
    (tmp_path / "x.py").write_text("# a\u2028b\u2028c\n" + "".join(f"l{n}\n" for n in range(2, 41)), encoding="utf-8")
    diff = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -30 +30 @@\n-old\n+l30\n"
    context = openrouter_review.collect_changed_context(tmp_path, diff)
    assert context is not None and "30: l30" in context


def test_06_groq_refuses_too_many_chunks_before_any_request(tmp_path, monkeypatch):
    output = _review_workspace(tmp_path, monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    monkeypatch.setattr(groq_review, "split_review_diff", lambda _d: ["chunk"] * 40)

    def no_request(*_a):
        pytest.fail("must refuse before calling Groq")

    monkeypatch.setattr(groq_review, "request_groq_review", no_request)
    monkeypatch.setattr(groq_review.time, "sleep", lambda _s: None)
    assert groq_review.main() == 1
    assert "DIFF_TOO_MANY_CHUNKS" in output.read_text()


# --- 7. danh sách đường dẫn cấm dùng chung ----------------------------------------------------------

@pytest.mark.parametrize("path", [
    "golden/golden_holdout.jsonl", "data/holdout_x.jsonl", "a/secrets/k.txt", ".env.local", "x/credentials.json",
])
def test_07_all_three_gates_block_holdout_and_secrets(path):
    diff = f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-a\n+b\n"
    assert openrouter_review.has_forbidden_paths(diff)
    assert groq_review.has_forbidden_paths(diff)
    assert diff_safety_check.find_diff_safety_violations(diff)


@pytest.mark.parametrize("path", ["golden/event_update_golden_16.jsonl", "golden/golden_set.jsonl"])
def test_07_golden_is_kept_from_ai_reviewers_but_allowed_in_ci(path):
    """Chủ repo chốt 17/12: PR thêm tin chấm vào golden/ không được làm đỏ CI; chỉ chặn holdout."""
    diff = f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-a\n+b\n"
    assert openrouter_review.has_forbidden_paths(diff)
    assert groq_review.has_forbidden_paths(diff)
    assert diff_safety_check.find_diff_safety_violations(diff) == []


@pytest.mark.parametrize("path", ["bot.py", "tests/test_golden_set.py", "docs/notes.md"])
def test_07_ordinary_paths_stay_allowed(path):
    diff = f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-a\n+b\n"
    assert diff_safety_check.find_diff_safety_violations(diff) == []


# --- 8. scrub / source_probe / osint_ask / eval_rnd108 ----------------------------------------------

def test_08_scrub_sees_json_escaped_at_sign():
    raw = b'{"url": "https://fakeuser:fakepass\\u0040example.com/a"}\n'
    new, status = scrub_decisions_jsonl.scrub_line(raw)
    assert status == "json"
    assert new is not None and b"fakepass" not in new


def test_08_scrub_apply_accepts_file_with_escaped_at_sign(tmp_path):
    path = tmp_path / "decisions.jsonl"
    path.write_bytes(b'{"url": "https://fakeuser:fakepass\\u0040example.com/a"}\n{"ok": 1}\n')
    assert scrub_decisions_jsonl.main([str(path), "--apply"]) == 0
    assert b"fakepass" not in path.read_bytes()


def test_08_restore_refuses_backup_of_another_file(tmp_path):
    data = b'{"from": "other"}\n'
    backup = tmp_path / f"other.jsonl.bak-{hashlib.sha256(data).hexdigest()[:12]}"
    backup.write_bytes(data)
    target = tmp_path / "decisions.jsonl"
    target.write_bytes(b'{"from": "mine"}\n')
    assert scrub_decisions_jsonl.restore(str(target), str(backup), apply=True) == 2
    assert target.read_bytes() == b'{"from": "mine"}\n'


@pytest.mark.parametrize("ip", ["64:ff9b::7f00:1", "64:ff9b::a9fe:a9fe", "fec0::1"])
def test_08_source_probe_blocks_nat64_and_site_local(ip):
    assert source_probe._resolve_public_ip(ip, 443) is None


def test_08_source_probe_has_a_total_deadline(monkeypatch):
    clock = [0.0]
    reads = [0]

    class Drip:
        status = 200

        def read(self, _n=-1):
            reads[0] += 1
            clock[0] += 15.0  # mỗi lần đọc vẫn dưới timeout từng thao tác (20s)
            return b"x" if reads[0] < 50 else b""

        read1 = read

        def getheader(self, _name):
            return None

    class Conn:
        sock = None

        def __init__(self, *_a):
            pass

        def request(self, *_a, **_k):
            pass

        def getresponse(self):
            return Drip()

        def close(self):
            pass

    monkeypatch.setattr(source_probe, "PinnedHTTPSConnection", Conn)
    monkeypatch.setattr(source_probe, "_resolve_public_ip", lambda *_a: "93.184.216.34")
    monkeypatch.setattr("time.monotonic", lambda: clock[0])
    assert source_probe.probe("https://example.com/feed") == ("ERR", "TotalTimeout")
    assert reads[0] < 10


def test_08_osint_ask_does_not_create_a_mistyped_db(tmp_path):
    missing = tmp_path / "typo" / "intel.db"
    with pytest.raises(SystemExit):
        osint_ask.main(["--db", str(missing), "--warnings"])
    assert not missing.parent.exists()


def test_08_eval_rnd108_ignores_inherited_state_paths(tmp_path, monkeypatch):
    real_state, real_dec = str(tmp_path / "real-state.json"), str(tmp_path / "real-decisions.jsonl")
    monkeypatch.setenv("STATE_FILE", real_state)
    monkeypatch.setenv("DECISIONS_FILE", real_dec)

    class Stop(Exception):
        pass

    def stop(_path):
        raise Stop

    monkeypatch.setattr(eval_rnd108_live, "load_cases", stop)
    with pytest.raises(Stop):
        eval_rnd108_live.main(["--dry-run"])
    assert os.environ["STATE_FILE"] != real_state
    assert os.environ["DECISIONS_FILE"] != real_dec


# --- 10–13. workflows -------------------------------------------------------------------------------

def test_10_holdout_is_removed_before_gemini_reads_the_workspace():
    wf = _read(".github/workflows/gemini-review.yml")
    cmd = "rm -f golden/golden_holdout.jsonl .pr-head/golden/golden_holdout.jsonl"
    assert cmd in wf
    assert wf.index(cmd) < wf.index("- name: Gemini kiểm định\n")


def test_10_gemini_md_and_prompt_ask_for_the_same_output_format():
    doc = _read("GEMINI.md")
    assert "bảng (" not in doc
    assert "đúng 8 dòng" in doc
    for label in ("Kiểm tra logic:", "Lỗi nghiêm trọng:", "Lỗi thông thường:",
                  "Test đối kháng đề xuất:", "Test hồi quy đủ sức:", "Phạm vi thay đổi:"):
        assert label in doc


def test_11_staging_e2e_has_no_hardcoded_branch_or_checkout():
    wf = _read(".github/workflows/telegram-staging-e2e.yml")
    assert "fix/newsbot-resilience-final-ci-20261211" not in wf
    assert "staging_ref" not in wf
    assert "actions/checkout" not in wf
    assert "github.ref == 'refs/heads/main'" in wf
    assert "inputs.confirm_staging_only == true" in wf


@pytest.mark.parametrize("glob", ["golden/**", "tests/**"])
def test_12_ci_push_paths_cover(glob):
    paths_line = next(ln for ln in _read(".github/workflows/ci.yml").splitlines() if ln.strip().startswith("paths:"))
    assert f'"{glob}"' in paths_line


@pytest.mark.parametrize(("name", "count"), [("newsbot.yml", 5), ("state-migration.yml", 1)])
def test_13_bare_base64_is_masked_right_after_the_header(name, count):
    lines = [ln.strip() for ln in _read(f".github/workflows/{name}").splitlines()]
    header = 'echo "::add-mask::$GIT_CONFIG_VALUE_0"'
    at = [i for i, ln in enumerate(lines) if ln == header]
    assert len(at) == count
    for i in at:
        assert lines[i + 1] == 'echo "::add-mask::${GIT_CONFIG_VALUE_0#AUTHORIZATION: basic }"'


def test_13_mask_expansion_yields_only_the_base64_part():
    if os.name == "nt":
        pytest.skip("GitHub Actions environment masking runs under Linux Bash")
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash not available")
    env = dict(os.environ, GIT_CONFIG_VALUE_0="AUTHORIZATION: basic ZmFrZQ==")
    out = subprocess.run([bash, "-c", 'echo "::add-mask::${GIT_CONFIG_VALUE_0#AUTHORIZATION: basic }"'],
                         env=env,
                         capture_output=True, text=True, check=True).stdout
    assert out == "::add-mask::ZmFrZQ==\n"


# --- 15–16. triển khai, tệp .bat --------------------------------------------------------------------

def test_15_upload_file_is_private_before_scp():
    ps1 = _read("deploy/deploy_vps.ps1")
    prep = "umask 077 && rm -f /tmp/3x_upload.tgz && (set -C; : > /tmp/3x_upload.tgz)"
    assert prep in ps1
    assert ps1.index(prep) < ps1.index("& scp ")
    assert "mkdir -m 700 /tmp/3x_upload" in ps1


def test_15_ssh_key_is_recommended():
    assert "khoa SSH" in _read("deploy/deploy_vps.ps1")


def test_15_ps1_keeps_utf8_bom():
    assert (ROOT / "deploy" / "deploy_vps.ps1").read_bytes().startswith(b"\xef\xbb\xbf")


def test_15_exit_code_2_does_not_restart_loop():
    unit = _read("deploy/install_server.sh").split("<<UNIT", 1)[1].split("\nUNIT", 1)[0]
    assert "\nRestartPreventExitStatus=2\n" in unit


def test_16_run_windows_installs_with_constraints():
    installs = [ln for ln in _read("run_windows.bat").splitlines() if "-r requirements.txt" in ln]
    assert len(installs) == 2
    assert all("-c constraints.txt" in ln for ln in installs)


@pytest.mark.parametrize("package", ["pypdf", "googlenewsdecoder"])
def test_16_run_windows_import_check_covers(package):
    check = next(ln for ln in _read("run_windows.bat").splitlines() if "import requests" in ln)
    assert package in check


@pytest.mark.parametrize("name", ["DANG_NHAP_TELEGRAM.bat", "LAY_CHUOI_PHIEN.bat"])
def test_16_telethon_is_pinned(name):
    line = next(ln for ln in _read(name).splitlines() if "pip install" in ln)
    assert "telethon==1.46.0" in line


# --- 17–19. phụ thuộc, README, .gitignore -----------------------------------------------------------

@pytest.mark.parametrize("package", ["urllib3", "idna"])
def test_17_direct_imports_are_declared_and_pinned(package):
    assert any(ln.startswith(f"{package}>=") for ln in _read("requirements.txt").splitlines())
    assert any(ln.startswith(f"{package}==") for ln in _read("constraints.txt").splitlines())


def test_17_ci_tools_live_in_dev_requirements():
    dev = _read("dev-requirements.txt")
    for tool in ("ruff==", "pyright==", "pytest=="):
        assert tool in dev
    ci = _read(".github/workflows/ci.yml")
    assert "-r dev-requirements.txt" in ci
    assert "ruff==" not in ci


def test_18_readme_check_interval_matches_code():
    line = next(ln for ln in _read("README.md").splitlines() if "CHECK_INTERVAL" in ln)
    assert "mặc định 60" in line


def test_18_readme_does_not_advertise_dead_excel_button():
    assert "📊 **Xuất Excel**" not in _read("README.md")


def test_18_readme_says_actions_does_not_pass_telegram_session():
    assert "`newsbot.yml` không truyền" in _read("README.md")


@pytest.mark.parametrize("path", [
    ".env.production", "other.session", "venv/bin/python", ".pytest_cache/v/x", ".pr-head/bot.py",
])
def test_19_gitignore_covers(path):
    proc = subprocess.run(["git", "-c", "core.excludesFile=", "check-ignore", "--no-index", "-v", path],
                          cwd=ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 0 and proc.stdout.startswith(".gitignore:"), proc.stdout


def test_19_env_example_stays_tracked():
    proc = subprocess.run(["git", "check-ignore", "--no-index", "-q", ".env.example"], cwd=ROOT, check=False)
    assert proc.returncode == 1


@pytest.mark.parametrize("name", ["requirements.txt", "constraints.txt", "run_windows.bat"])
def test_17_unused_openpyxl_is_removed(name):
    assert "openpyxl" not in _read(name)

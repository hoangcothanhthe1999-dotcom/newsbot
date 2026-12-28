"""Kiểm toán 21/12 đợt 7: hồi quy cho các lỗi còn mở (mục A–H).

Chuỗi giống bí mật luôn dựng lúc chạy, không viết literal, để cổng diff safety không chặn chính PR này.
"""
import importlib.util
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import bot
import economic_audit
import economic_intelligence
import entity_graph
import semantic_filter
from intelligence_db import IntelligenceDB
from scripts import groq_review, openrouter_review

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(f"kt_{name}", ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- A. Khớp chữ
def test_a1_marker_dai_khop_chu_nguyen_ven_va_bien_the():
    hit = semantic_filter._matched_concepts
    assert hit("important news", ("import",)) == []
    assert hit("new imports rise", ("import",)) == ["import"]
    assert hit("goods imported", ("import",)) == ["import"]
    assert hit("ensuring supply", ("surin",)) == []


def test_a2_may_mar_chi_la_thang_khi_canh_so():
    assert economic_audit.has_material_update_delta(
        "Cambodia may hit 6% growth in 2026", "Cambodia to hit 6% growth in 2026") is False
    periods = economic_audit._extract_periods
    assert periods("Cambodia may hit growth") == set()
    assert periods("The march of prices") == set()
    assert "may" in periods("exports in May 2026")
    assert "march" in periods("data for March, 2026")
    assert "may" in periods("figures 5 May")
    assert "mar" in periods("2026 mar")


def test_a3_milestone_khop_nguyen_tu():
    detect = economic_intelligence._detect_milestone
    assert detect("executed") != "revised"
    assert detect("design") != "signed"
    assert detect("Signing ceremony") == "signed"
    assert detect("Chính phủ phê duyệt") == "approved"   # chữ không phải ASCII vẫn khớp chuỗi con


# ---------------------------------------------------------------- B. Bộ dò bí mật
def _secret_like():
    return "1" + "BVtsOK" * 60


def test_b_hai_danh_sach_giong_het_nhau_va_bat_dung():
    assert [p.pattern for p in groq_review.SECRET_PATTERNS] == [p.pattern for p in openrouter_review.SECRET_PATTERNS]
    for mod in (groq_review, openrouter_review):
        pats = mod.SECRET_PATTERNS
        assert any(p.search("session_token = " + "a1" * 20) for p in pats)
        assert any(p.search('"api_key": "' + "Zz9" * 12 + '"') for p in pats)
        assert any(p.search(_secret_like()) for p in pats)
        # mã bình thường không bị bắt
        for benign in ("session_id = request.session", "token_count = 12", "max_token_length = 4096",
                       "password = None", "secret_name = 'x'", "import important_things"):
            assert not any(p.search(benign) for p in pats), benign


def test_b_khong_bat_nham_ma_nguon_co_san():
    new = openrouter_review.SECRET_PATTERNS[-2:]
    files = subprocess.run(["git", "ls-files", "*.py", "*.yml", "*.md", "*.sh", "*.gs", "*.ps1", "*.bat"],
                           cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    for f in files:
        if f == "tests/test_kiem_toan_con_lai_21_12.py":
            continue
        text = (ROOT / f).read_text(encoding="utf-8", errors="ignore")
        for p in new:
            assert not p.search(text), f


# ---------------------------------------------------------------- C. bot.py
def test_c1_robots_get_dong_phan_hoi_chuyen_huong(monkeypatch):
    monkeypatch.setattr(bot, "public_url_ok", lambda *_a, **_k: True)
    monkeypatch.setattr(bot, "robots_allows", lambda *_a, **_k: True)
    closed = []

    class Redirect:
        status_code = 302

        def __init__(self):
            self.headers = {"Location": "/dich"}

        def close(self):
            closed.append(True)

    final = SimpleNamespace(status_code=200, headers={})   # không có close: không được lỗi
    seq = [Redirect(), SimpleNamespace(status_code=301, headers={"Location": "/x"}), final]
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_k: seq.pop(0))
    assert bot.robots_get("https://a.example/") is final
    assert closed == [True]


def test_c2_tim_watchlist_dung_robots_get_va_doc_co_gioi_han(monkeypatch):
    calls = {}
    feed = b"<rss><channel><item><title>t</title><link>https://x.example/a</link></item></channel></rss>"

    def fake_get(url, **kw):
        calls["kw"] = kw
        return SimpleNamespace(status_code=calls.get("status", 200))

    monkeypatch.setattr(bot, "robots_get", fake_get)
    monkeypatch.setattr(bot, "_read_capped", lambda r, cap: calls.setdefault("cap", cap) and feed)
    monkeypatch.setattr(bot, "_close_unread", lambda r: calls.setdefault("closed", True))
    assert bot._search_official_watchlist_urls("q") == ["https://x.example/a"]
    assert calls["kw"]["stream"] is True and calls["kw"]["timeout"] == 15
    assert calls["cap"] == bot.MAX_FEED_BYTES
    calls.clear()
    calls["status"] = 503
    with pytest.raises(RuntimeError):
        bot._search_official_watchlist_urls("q")
    assert calls["closed"] is True


def test_c3_rss_hong_du_phong_co_tin_van_tinh_la_loi(monkeypatch):
    home = "https://rss-hong-c3.example/"
    endpoint = "https://rss-hong-c3.example/feed.xml"
    key = "src:" + home
    monkeypatch.setattr(bot, "resolve_source", lambda *_a, **_k: {"type": "rss", "url": endpoint})
    monkeypatch.setattr(bot, "robots_allows", lambda *_a, **_k: True)
    monkeypatch.setattr(bot, "fetch_feed", lambda *_a, **_k: [])
    monkeypatch.setattr(bot, "_fetch_wp_json_backup", lambda *_a, **_k: [])
    monkeypatch.setattr(bot, "_fetch_fallback_items",
                        lambda *_a, **_k: [{"id": "fb1", "title": "t", "link": "https://t.me/x/1"}])
    bot._feed_cache.pop(key, None)
    bot.mark_fail(endpoint, "HTTP 500")
    items = bot.fetch_source(home)
    assert len(items) == 1
    h = bot.health(key)
    assert h["fail"] >= 1 and h["since"]               # vẫn là lỗi, không được mark_ok xóa
    assert h["last_status"] != "ok" and h["last_ok"] == 0
    assert h["last_items"] == 1
    assert h["last_note"] == "dự phòng: 1 tin"


def test_c4_reader_links_dung_base_url_sau_chuyen_huong(monkeypatch):
    seen = {}
    monkeypatch.setattr(bot, "READER_FALLBACK", True)
    monkeypatch.setattr(bot, "_page_links", lambda text, base: seen.setdefault("base", base) and {"a": 1, "b": 2, "c": 3})
    monkeypatch.setattr(bot, "domain_slot", lambda *_a, **_k: __import__("contextlib").nullcontext())
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_k: SimpleNamespace(status_code=200, text="<html/>"))
    bot._reader_links("https://goc.example/", base_url="https://dich.example/trang/")
    assert seen["base"] == "https://dich.example/trang/"
    seen.clear()
    bot._reader_links("https://goc.example/")
    assert seen["base"] == "https://goc.example/"


def test_c4_fetch_page_truyen_url_cuoi_cho_reader(monkeypatch):
    monkeypatch.setattr(bot, "robots_allows", lambda *_a, **_k: True)
    monkeypatch.setattr(bot, "domain_slot", lambda *_a, **_k: __import__("contextlib").nullcontext())

    def boom(*_a, **_k):
        raise RuntimeError("lỗi")

    resp = SimpleNamespace(status_code=200, text="", url="https://dich.example/home/", headers={},
                           raise_for_status=lambda: None)
    monkeypatch.setattr(bot, "robots_get", lambda *_a, **_k: resp)
    monkeypatch.setattr(bot, "_page_links", boom)
    got = {}
    monkeypatch.setattr(bot, "_reader_links", lambda url, base_url=None: got.update(url=url, base=base_url) or (None, None))
    with pytest.raises(RuntimeError):
        bot.fetch_page("https://goc.example/")
    assert got == {"url": "https://goc.example/", "base": "https://dich.example/home/"}


def test_c5_proxy_khong_con_nhanh_get_co_khoa(monkeypatch):
    assert not hasattr(bot, "APPS_PROXY_METHOD")
    monkeypatch.setattr(bot, "APPS_PROXY_KEY", "khoa-thu-nghiem")
    monkeypatch.setattr(bot, "_proxy_host_ok", lambda _u: True)
    sent = {}
    ok = SimpleNamespace(status_code=200, headers={}, text="[]")
    monkeypatch.setattr(bot.HTTP, "post", lambda url, **kw: sent.update(kw) or ok)
    monkeypatch.setattr(bot.HTTP, "get", lambda *a, **k: pytest.fail("không được GET kèm khóa"))
    bot._proxy_fetch("https://script.google.com/macros/s/x/exec")
    assert sent["data"] == {"k": "khoa-thu-nghiem"}
    src = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert "APPS_PROXY_METHOD" not in src


# ---------------------------------------------------------------- D. Apps Script + workflow
def test_d_appscript_chi_nhan_khoa_trong_than_post():
    gs = (ROOT / "deploy" / "appscript_proxy_auth.gs").read_text(encoding="utf-8")
    assert "function bodyKey_(e)" in gs
    assert "application/x-www-form-urlencoded" in gs
    assert "e.parameter" not in re.sub(r"//.*", "", gs)
    assert re.search(r"function doGet\(e\)\s*\{\s*return out_\(JSON\.stringify\(\{error: 'unauthorized'\}\)\)", gs)
    assert "handle_(bodyKey_(e))" in gs


def test_d_workflow_proxy_auth_khoa_nam_trong_tep():
    y = (ROOT / ".github" / "workflows" / "proxy-auth-test.yml").read_text(encoding="utf-8")
    assert "$RUNNER_TEMP/px_key" in y and "umask 077" in y
    assert '--data-urlencode "k@$KEYFILE"' in y and "-K " in y
    assert 'k=$KEY' not in y and '"$URL"' not in y.split("Bot lấy tin")[0].split("show()")[1]
    assert "rm -f" in y and "T4 GET khóa đúng (phải bị từ chối)" in y


# ---------------------------------------------------------------- E. intelligence + event_store
def test_e1_gieo_thuc_the_khong_chay_lai_tren_cung_ket_noi():
    with IntelligenceDB(":memory:") as db:
        first = entity_graph.ensure_seed_entities(db)
        assert first > 0
        stmts = []
        db.conn.set_trace_callback(stmts.append)
        assert entity_graph.ensure_seed_entities(db) == 0
        db.conn.set_trace_callback(None)
        assert stmts == []


def test_e2_t06_chuan_hoa_created_at():
    src = (ROOT / "event_store_t06.py").read_text(encoding="utf-8")
    assert src.count('created_at = utc_timestamp(created_at, "created_at")') == 2
    rc = src.index("def record_candidate")
    sr = src.index("def submit_review")
    assert rc < src.index('utc_timestamp(created_at, "created_at")') < sr
    assert src.index('utc_timestamp(created_at, "created_at")', sr) > sr


def test_e3_assessment_la_bang_co_kiem_soat():
    import event_store
    assert {"assessment", "assessment_input"} <= event_store.CONTROLLED_WRITE_TABLES


# ---------------------------------------------------------------- F. scripts
def test_f1_weekly_recall_cua_so_theo_gio_viet_nam():
    wr = _load("weekly_recall")
    lo, hi = wr._window({"date": "2026-12-12"})
    vn = timezone(timedelta(hours=7))
    assert datetime.fromtimestamp(lo, vn).hour == 0
    assert lo == datetime(2026, 12, 12, tzinfo=vn).timestamp() - wr.WINDOW_BEFORE * 86400
    assert datetime.fromtimestamp(hi, vn).hour == 0


def test_f2_feedback_rules_ghi_nguyen_tu(tmp_path, monkeypatch):
    fr = _load("feedback_rules")
    target = tmp_path / "ra" / "f.txt"
    target.parent.mkdir()
    target.write_text("cu", encoding="utf-8")
    fr._write_atomic(str(target), "moi\n")
    assert target.read_text(encoding="utf-8") == "moi\n"
    assert [p.name for p in target.parent.iterdir()] == ["f.txt"]
    # lỗi giữa chừng: tệp đích giữ nguyên, tệp tạm được dọn
    monkeypatch.setattr(fr.os, "replace", lambda *_a: (_ for _ in ()).throw(OSError("hỏng")))
    with pytest.raises(OSError):
        fr._write_atomic(str(target), "hong")
    assert target.read_text(encoding="utf-8") == "moi\n"
    assert [p.name for p in target.parent.iterdir()] == ["f.txt"]


def test_f3_provider_smoke_xoa_du_cac_khoa():
    ps = _load("provider_smoke")
    for name in ("GEMINI_API_KEYS", "GEMINI_API_KEYS_EXTRA"):
        assert name in ps.ALL_PROVIDER_KEYS


def test_f4_snapshot_branch_manifest_sai_kieu(tmp_path):
    sb = _load("intelligence_snapshot_branch")
    gz = tmp_path / "intelligence.db.gz"
    gz.write_bytes(b"x")
    (tmp_path / (gz.name + sb.MANIFEST_SUFFIX)).write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(sb.IntelBranchError):
        sb._restore_gz(gz, tmp_path / "out.db")


def test_f4_snapshot_branch_loi_ghi_github_output_chi_canh_bao(tmp_path, monkeypatch, capsys):
    sb = _load("intelligence_snapshot_branch")
    monkeypatch.setattr(sb, "restore", lambda repo, db: {"db": "", "status": "off"})
    out_dir = tmp_path / "la_thu_muc"
    out_dir.mkdir()
    rc = sb.main(["restore", "--repo", str(tmp_path), "--db", str(tmp_path / "x.db"),
                  "--github-output", str(out_dir)])
    assert rc == 0
    assert "::warning::" in capsys.readouterr().out


# ---------------------------------------------------------------- G. Workflow
@pytest.mark.parametrize("name", ["feedback-rules.yml", "weekly-recall.yml"])
def test_g1_vong_thu_lai_khong_chet_khi_fetch_loi(name):
    y = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
    assert "if ! git -C .newsbot-state fetch origin main || ! git -C .newsbot-state reset --hard origin/main; then" in y
    assert "continue" in y.split("reset --hard origin/main; then")[1].split("fi")[0]
    if name == "weekly-recall.yml":
        assert 'cat ".newsbot-state/${OUT}" >> "$GITHUB_STEP_SUMMARY"' not in y
        assert 'echo "Đã ghi báo cáo bỏ sót hằng tuần vào kho riêng tư newsbot-ops (${OUT})." >> "$GITHUB_STEP_SUMMARY"' in y


def test_g2_gemini_review_co_buoc_diff_safety_truoc_holdout():
    y = (ROOT / ".github" / "workflows" / "gemini-review.yml").read_text(encoding="utf-8")
    a = y.index("Diff Safety (0-token, mã kiểm tra từ base)")
    assert a < y.index("Gỡ tập holdout")
    block = y[a:y.index("Gỡ tập holdout")]
    assert "BASE_SHA: ${{ steps.base.outputs.sha }}" in block
    assert "SHA: ${{ github.event.pull_request.head.sha }}" in block
    assert 'python -I -S scripts/diff_safety_check.py --base "$BASE_SHA" --head "$SHA"' in block


# ---------------------------------------------------------------- H. Triển khai
def test_h1_install_server_doi_chu_bot_va_giu_chown():
    sh = (ROOT / "deploy" / "install_server.sh").read_text(encoding="utf-8")
    assert sh.index("TELEGRAM_OWNER_ID") < sh.index('echo "==> Cài thư viện Python..."')
    assert 'chown -R "$BOT_USER:$BOT_USER" "$APP"' in sh
    subprocess.run(["bash", "-n", str(ROOT / "deploy" / "install_server.sh")], check=True)


def test_h1_doan_kiem_tra_chu_bot_chay_dung(tmp_path):
    sh = (ROOT / "deploy" / "install_server.sh").read_text(encoding="utf-8")
    start = sh.index("owner_ok=0")
    end = sh.index('echo "==> Cài thư viện Python..."')
    snippet = sh[start:end]

    def run(env_text, state_text):
        app = tmp_path / f"app{abs(hash((env_text, state_text)))}"
        app.mkdir()
        if env_text is not None:
            (app / ".env").write_text(env_text, encoding="utf-8")
        if state_text is not None:
            (app / "state.json").write_text(state_text, encoding="utf-8")
        return subprocess.run(["bash", "-c", f'APP="{app}"\n{snippet}\necho OK'],
                              capture_output=True, text=True, check=False).returncode

    assert run("TELEGRAM_BOT_TOKEN=x\n", None) == 1
    assert run("TELEGRAM_OWNER_ID=\n", '{"owner": null}') == 1
    assert run("TELEGRAM_OWNER_ID=12345\n", None) == 0
    assert run("ALLOWED_USERS=777,888\n", None) == 0
    assert run("TELEGRAM_BOT_TOKEN=x\n", '{"owner": 12345}') == 0


def test_h2_run_windows_bat_them_owner_id_va_giu_crlf():
    raw = (ROOT / "run_windows.bat").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")   # vẫn thuần CRLF
    assert b"TELEGRAM_OWNER_ID=>>.env" in raw
    assert b"TELEGRAM_OWNER_ID roi chay lai" in raw
    assert b"copy .env.example .env" in raw


def test_h3_deploy_vps_xac_minh_may_chu_va_giu_bom():
    raw = (ROOT / "deploy" / "deploy_vps.ps1").read_bytes()
    assert raw[:3] == b"\xef\xbb\xbf"
    txt = raw.decode("utf-8")
    assert "accept-new" not in txt
    assert txt.count("StrictHostKeyChecking=yes") == 3
    block = txt[:txt.index("# Goi chua .env va phien Telegram: tao san")]
    for need in ("ssh-keygen -F", "ssh-keyscan", "ssh-keygen -lf", '"CO"', "known_hosts"):
        assert need in block, need
    assert block.index('$ErrorActionPreference = "Continue"') < block.index("2>$null")
    assert block.rstrip().endswith('$ErrorActionPreference = "Stop"')

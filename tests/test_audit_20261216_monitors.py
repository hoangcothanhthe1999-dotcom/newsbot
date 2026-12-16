"""Kiểm thử hồi quy audit 16/12: silence_monitor, watchdog, báo cáo ngày, dynamic_watchlist, YouTube, narrative diff, PDF.

Không gọi mạng: đồng hồ, log run và trang HTML đều là dữ liệu giả.
"""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import check_run
import daily_alert
import daily_table
import dynamic_watchlist as dw
import narrative_diff
import pdf_intelligence
import silence_monitor
import watchdog
import youtube_reader
from intelligence_db import IntelligenceDB

VN = timezone(timedelta(hours=7))


# 1. silence_monitor đọc khóa "fail" của bản ghi health trong bot.py
def test_silence_monitor_reports_never_ok_source_from_bot_fail_counter():
    health = {
        "src:https://mef.gov.kh/": {"fail": 5, "ok": 0, "last_ok": 0, "last_status": "failed", "err": "HTTP 503"},
        "src:https://customs.gov.kh/": {"fail": 1, "ok": 0, "last_ok": 0, "last_status": "failed"},
    }
    alerts = silence_monitor.detect_silent_sources(health, now=1_700_000_000.0)
    assert [a["source_key"] for a in alerts] == ["src:https://mef.gov.kh/"]
    assert alerts[0]["err_streak"] == 5 and alerts[0]["silent_hours"] is None


# 2. watchdog: chỉ tính lần watchdog THÀNH CÔNG; không chặn trên cửa sổ báo; run lỗi tính từ lần watchdog trước
def _wd(run_id, started, conclusion="success"):
    return {"id": run_id, "status": "completed", "conclusion": conclusion, "run_started_at": started}


def test_previous_run_time_ignores_failed_watchdog_runs():
    now = datetime(2026, 12, 16, 7, 10, tzinfo=timezone.utc)
    runs = [_wd(3, "2026-12-16T07:10:00Z"), _wd(2, "2026-12-16T06:10:00Z", "failure"), _wd(1, "2026-12-16T05:10:00Z")]
    assert watchdog.previous_run_time(runs, "3", now) == datetime(2026, 12, 16, 5, 10, tzinfo=timezone.utc)


def test_failed_watchdog_run_does_not_suppress_next_alert():
    last = datetime(2026, 12, 16, 8, 0, tzinfo=VN)
    now = datetime(2026, 12, 16, 13, 10, tzinfo=VN)       # im 5h10
    runs = [_wd(9, now.isoformat()), _wd(8, (now - timedelta(hours=1)).isoformat(), "failure"),
            _wd(7, (now - timedelta(hours=2)).isoformat())]
    prev = watchdog.previous_run_time(runs, "9", now)
    assert prev == now - timedelta(hours=2)
    assert watchdog.decide(now, last, prev) is not None


def test_delayed_cron_still_alerts_without_upper_bound():
    last = datetime(2026, 12, 16, 7, 0, tzinfo=VN)
    prev = datetime(2026, 12, 16, 10, 10, tzinfo=VN)       # lần trước: mới im 3h10
    now = datetime(2026, 12, 16, 13, 5, tzinfo=VN)         # cron trễ, lần này đã im 6h05
    assert watchdog.decide(now, last, prev) is not None
    assert watchdog.decide(now + timedelta(hours=1), last, now) is None   # đã báo: không lặp


def test_failed_runs_since_previous_successful_watchdog_run():
    now = datetime(2026, 12, 16, 9, 10, tzinfo=timezone.utc)
    prev = datetime(2026, 12, 16, 6, 10, tzinfo=timezone.utc)   # 2 lượt watchdog bị bỏ/lỗi
    runs = [{"status": "completed", "conclusion": "failure", "updated_at": "2026-12-16T07:00:00Z", "run_number": 5},
            {"status": "completed", "conclusion": "failure", "updated_at": "2026-12-16T06:00:00Z", "run_number": 4}]
    msg = watchdog.failed_runs_alert(now, runs, prev)
    assert msg is not None and "#5" in msg and "#4" not in msg
    assert watchdog.failed_runs_alert(now, runs, None) is None   # không biết prev: chỉ xét FAIL_WINDOW


# 3. watchdog canh cả phiên đêm, giữ yên 16:15-20:00
def test_watchdog_covers_night_session_and_keeps_quiet_window():
    def at(d, h, m=0):
        return datetime(2026, 12, d, h, m, tzinfo=VN)

    assert watchdog.decide(at(16, 18), at(16, 13)) is None              # giờ nghỉ
    assert watchdog.decide(at(16, 19, 59), None) is None
    assert watchdog.decide(at(16, 23, 0), at(16, 16, 15)) is None       # mốc 20:00, mới 3 giờ
    msg = watchdog.decide(at(17, 0, 10), at(16, 16, 15))                # phiên đêm không chạy: 4h10 từ 20:00
    assert msg is not None and "20:00" in msg
    assert watchdog.decide(at(17, 2, 30), at(16, 22, 0)) is not None    # phiên đêm chết lúc 22:00
    assert watchdog.active_since(at(17, 5)) == at(16, 20)
    assert watchdog.active_since(at(16, 17)) is None


# 4. báo cáo ngày: cửa sổ 16:15 -> 16:15, gồm phiên đêm
class _FakeGh:
    def __init__(self, runs):
        self.runs = runs
        self.urls = []

    def __call__(self, cmd, capture_output=True, check=True):
        self.urls.append(cmd[2])
        return SimpleNamespace(stdout=json.dumps({"workflow_runs": self.runs}).encode())


def test_day_report_includes_night_session_runs(monkeypatch):
    runs = [
        {"id": 1, "created_at": "2026-12-15T09:00:00Z"},   # 16:00 VN 15/12: cửa sổ trước
        {"id": 2, "created_at": "2026-12-15T13:05:00Z"},   # 20:05 VN 15/12: phiên đêm
        {"id": 3, "created_at": "2026-12-15T20:00:00Z"},   # 03:00 VN 16/12
        {"id": 4, "created_at": "2026-12-16T09:00:00Z"},   # 16:00 VN 16/12
        {"id": 5, "created_at": "2026-12-16T09:20:00Z"},   # 16:20 VN 16/12: cửa sổ sau
    ]
    fake = _FakeGh(runs)
    monkeypatch.setattr(check_run.subprocess, "run", fake)
    day = daily_alert.report_day(datetime(2026, 12, 16, 16, 35, tzinfo=VN))
    assert day == "2026-12-16"
    assert check_run.list_day_run_ids(day) == [2, 3, 4]
    start, end = daily_table.window(day)
    assert f"created={start.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}.." in fake.urls[0]
    assert end - start == timedelta(days=1)


# 5. dynamic_watchlist: trang nhiều link không phát lại link cũ
def test_large_page_does_not_reemit_old_links():
    rec = {"url": "https://www.icj-cij.org/cases", "seen_links": [], "last_checked_at": 0.0}
    links = [{"url": f"https://www.icj-cij.org/case/{i}", "title": f"Case {i}"} for i in range(120)]
    assert len(dw.diff_page_links(rec, links, now=1.0)) == 3          # lần đầu: chỉ 3 link mới nhất
    rec["last_checked_at"] = 1.0
    for poll in range(3):
        assert dw.diff_page_links(rec, links, now=2.0 + poll) == []
    added = [{"url": "https://www.icj-cij.org/case/new", "title": "New"}] + links
    assert [it["link"] for it in dw.diff_page_links(rec, added, now=9.0)] == ["https://www.icj-cij.org/case/new"]
    state = {"dynamic_watchlist": {rec["url"]: rec}}
    dw.ensure_watchlist_state(state)                                    # chuẩn hóa state không cắt mất link của trang
    assert dw.diff_page_links(state["dynamic_watchlist"][rec["url"]], added, now=10.0) == []
    assert len(rec["seen_links"]) <= dw.MAX_SEEN_LINKS


# 6. robots_check False một lần không chặn vĩnh viễn
def test_robots_blocked_entry_retries_and_unblocks():
    now = 1_700_000_000.0
    url = "https://www.icj-cij.org/cases"
    state: dict = {}
    dw.register_watchlist_candidates(state, [{"url": url, "institution_id": "ICJ"}], now=now)
    allow = {"ok": False}
    fetched: list[str] = []

    def fetch(u):
        fetched.append(u)
        return '<a href="/en/cases/cambodia-update">Update</a>'

    def poll(ts):
        return dw.poll_watchlist_due(state, fetch_html=fetch, robots_check=lambda _u: allow["ok"],
                                     public_check=lambda _u: True, now=ts, max_checks=5)

    poll(now)
    rec = state["dynamic_watchlist"][url]
    assert rec["robots_blocked"] is True and rec["status"] == "blocked"
    allow["ok"] = True
    poll(now + 3600)                                                    # chưa tới hạn thử lại
    assert fetched == []
    poll(now + dw.BLOCKED_RETRY_SECONDS + 1)
    assert fetched == [url]
    assert rec["robots_blocked"] is False and rec["status"] == "shadow"
    assert rec["next_check_at"] < now + 2 * dw.BLOCKED_RETRY_SECONDS


# 7. trang con hai bước: tối đa 3 mỗi trang cha, không gia hạn TTL khi trang cha được quét lại
def test_two_hop_children_capped_and_not_renewed():
    now = 1_700_000_000.0
    parent = "https://www.apminebanconvention.org/en/news-and-events/"
    state: dict = {}
    dw.register_watchlist_candidates(state, [{"url": parent, "institution_id": "AP_MINE_BAN",
                                              "reason_title": "Cambodia at 23MSP"}], now=now)
    html = "".join(f'<a href="/en/news/cambodia-item-{i}">Cambodia item {i}</a>' for i in range(10))

    def poll(ts):
        dw.poll_watchlist_due(state, fetch_html=lambda _u: html, robots_check=lambda _u: True,
                              public_check=lambda _u: True, now=ts, max_checks=1)

    poll(now)
    children = {u: r for u, r in state["dynamic_watchlist"].items() if r.get("is_two_hop")}
    assert len(children) == dw.MAX_TWO_HOP_PER_PARENT
    expiry = {u: r["expires_at"] for u, r in children.items()}
    state["dynamic_watchlist"][parent]["next_check_at"] = now + 86400
    poll(now + 86400)                                                   # trang cha quét lại
    assert {u: state["dynamic_watchlist"][u]["expires_at"] for u in children} == expiry
    assert sum(1 for r in state["dynamic_watchlist"].values() if r.get("is_two_hop")) == dw.MAX_TWO_HOP_PER_PARENT
    added = dw.register_watchlist_candidates(state, [{"url": "https://www.icj-cij.org/cases", "institution_id": "ICJ"}],
                                             now=now + 86400)
    assert added == 1


# 8. YouTube: giờ đăng video, không phải giờ thêm vào playlist
def test_youtube_uses_video_published_at():
    calls = []

    def fake_get(url, params=None, timeout=15):
        calls.append(params)
        return SimpleNamespace(status_code=200, json=lambda: {"items": [
            {"snippet": {"title": "Video mới về biên giới", "publishedAt": "2026-12-16T05:00:00Z",
                         "resourceId": {"videoId": "v1"}},
             "contentDetails": {"videoId": "v1", "videoPublishedAt": "2026-12-01T05:00:00Z"}},
            {"snippet": {"title": "Video không có contentDetails", "publishedAt": "2026-12-16T06:00:00Z",
                         "resourceId": {"videoId": "v2"}}},
        ]})

    ch = {"handle": "@x", "name": "Kênh X", "uploads_playlist_id": "UU_X"}
    items = youtube_reader.fetch_channel_videos(ch, "fake-key", http_get=fake_get)
    assert calls[0]["part"] == "snippet,contentDetails"
    assert items[0]["published_raw"] == "2026-12-01T05:00:00Z"
    assert items[0]["ts"] == datetime(2026, 12, 1, 5, tzinfo=timezone.utc).timestamp()
    assert items[1]["published_raw"] == "2026-12-16T06:00:00Z"   # dự phòng snippet.publishedAt


# 9. narrative diff: bài cũ khớp từ khóa trong 14 ngày không bị LIMIT che mất
def test_narrative_diff_finds_older_match_behind_many_newer_articles(tmp_path):
    now = 1_700_000_000.0
    with IntelligenceDB(tmp_path / "intel.db") as idb:
        idb.ingest_article({"id": "old", "link": "https://www.nationthailand.com/news/1",
                            "title": "Landmine clearance talks resume", "desc": "", "source": "The Nation",
                            "domain": "nationthailand.com", "ts": now - 10 * 86400},
                           source_type="press", now=now - 10 * 86400)
        for i in range(130):
            ts = now - 3600 - i * 60
            idb.ingest_article({"id": f"n{i}", "link": f"https://akp.gov.kh/post/{i}", "title": f"Tourism update {i}",
                                "desc": "", "source": "AKP", "domain": "akp.gov.kh", "ts": ts},
                               source_type="official", now=ts)
        diff = narrative_diff.build_cross_side_diff(idb, query="landmine", days=14, now=now)
    assert diff["total_matched"] == 1
    assert diff["sides"]["thailand"][0]["title"] == "Landmine clearance talks resume"


# 10. PDF: truyền max_bytes cho hàm tải nếu hàm nhận được; hàm cũ fetch_bytes(url) vẫn chạy
def test_pdf_fetch_receives_max_bytes_only_when_supported(monkeypatch):
    monkeypatch.setattr(pdf_intelligence, "extract_pdf_text", lambda raw: {"text": "nội dung", "page_count": 1})
    seen = {}

    def capped(url, max_bytes=None):
        seen["max_bytes"] = max_bytes
        return b"%PDF-1.4"

    def legacy(url):
        return b"%PDF-1.4"

    for fetch in (capped, legacy):
        items = [{"link": "https://www.un.org/doc.pdf", "desc": ""}]
        n = pdf_intelligence.enrich_pdf_items(items, fetch_bytes=fetch, robots_check=lambda _u: True,
                                              public_check=lambda _u: True, max_bytes=1234)
        assert n == 1 and items[0]["full_text"] == "nội dung"
    assert seen["max_bytes"] == 1234

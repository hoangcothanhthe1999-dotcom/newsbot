"""Regression tests (FAIL -> FIX -> PASS) for 2026-12-20 EOD audit findings."""
from __future__ import annotations

import importlib
import sys
from datetime import datetime
from pathlib import Path

import pytest

WORKTREE = str(Path(__file__).resolve().parent.parent)


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, WORKTREE)
    sys.modules.pop("bot", None)
    sys.modules.pop("event_age", None)
    sys.modules.pop("filter_rules", None)
    sys.modules.pop("ai_pipeline", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    if WORKTREE in sys.path:
        sys.path.remove(WORKTREE)


def test_fresh_cumulative_economic_report_is_not_dropped_by_old_period_event_date(bot, monkeypatch):
    """Run 50553696855 dropped fresh 2026-12-20 Fresh News '$890M Vietnam FDI (11m 2026)' via event_date_old."""
    now = datetime(2026, 12, 20, 9, 42, tzinfo=bot.VN_TZ).timestamp()
    pub_ts = datetime(2026, 12, 20, 9, 18, tzinfo=bot.VN_TZ).timestamp()
    item = {
        "id": "fn_451691_fdi",
        "title": "១១ខែឆ្នាំ២០២៦ វៀតណាមបោះទុនវិនិយោគនៅកម្ពុជា\u200b ៨៩០លានដុល្លារ",
        "desc": "Data covering January to November 2026.",
        "source": "Fresh News",
        "domain": "freshnews.com.kh",
        "link": "https://freshnews.com.kh/localnews/451691-2026-12-20-09-18-09-129",
        "real_link": "https://freshnews.com.kh/localnews/451691-2026-12-20-09-18-09-129",
        "ts": pub_ts,
        "effective_published_at": pub_ts,
    }
    # AI read a reporting-period cutoff date (2026-11-30) from the article body.
    monkeypatch.setitem(bot._summary_cache, item["id"], {"summary": "Vietnam invested $890M.", "event_date": "2026-11-30"})
    assert bot._event_date_is_old(item, now) is False

    # Control 1: the exact same report published 5 days ago MUST still be dropped.
    stale_pub_ts = datetime(2026, 12, 15, 9, 18, tzinfo=bot.VN_TZ).timestamp()
    stale_item = {**item, "id": "fn_451691_stale", "ts": stale_pub_ts, "effective_published_at": stale_pub_ts}
    monkeypatch.setitem(bot._summary_cache, stale_item["id"], {"summary": "Old report.", "event_date": "2026-11-30"})
    assert bot._event_date_is_old(stale_item, now) is True

    # Control 2: a fresh article about a non-statistical meeting held on 2026-12-17 MUST still be dropped.
    old_meeting = {
        "id": "meeting_old_1",
        "title": "Cambodia ministry holds routine meeting",
        "desc": "Meeting recap from Dec 17.",
        "source": "Fresh News",
        "domain": "freshnews.com.kh",
        "link": "https://freshnews.com.kh/localnews/999",
        "ts": pub_ts,
        "effective_published_at": pub_ts,
    }
    monkeypatch.setitem(bot._summary_cache, old_meeting["id"], {"summary": "Meeting on 17/12.", "event_date": "2026-12-17"})
    assert bot._event_date_is_old(old_meeting, now) is True


def test_pre_send_screen_logs_event_date_in_event_date_old_trace(bot, monkeypatch):
    """event_date_old omitted event=... in decisions.jsonl, hiding which date caused the drop."""
    now = datetime(2026, 12, 20, 9, 42, tzinfo=bot.VN_TZ).timestamp()
    item = {
        "id": "old_ev_trace",
        "title": "Cambodia ministry holds ceremony",
        "desc": "Held on Dec 17.",
        "source": "AKP",
        "domain": "akp.gov.kh",
        "link": "https://akp.gov.kh/post/detail/999",
        "ts": now - 3600,
    }
    monkeypatch.setitem(bot._summary_cache, item["id"], {"summary": "Held on 17/12.", "event_date": "2026-12-17"})
    traced = []
    monkeypatch.setattr(bot, "trace", lambda st, status, reason, it, **kw: traced.append((st, status, reason, it["id"], kw)))
    monkeypatch.setattr(bot, "_final_dedupe_ids", lambda *a, **k: set())
    monkeypatch.setattr(bot, "_event_merge_ids", lambda *a, **k: set())
    monkeypatch.setattr(bot, "_leader_event_cap_ids", lambda *a, **k: set())
    monkeypatch.setattr(bot, "_leader_live_dup_ids", lambda *a, **k: set())
    cs = {"_id": "123", "pending": {}, "translation_pending": {}, "sent": {}, "dedupe_hold": {}}
    kept = bot._pre_send_screen("123", cs, [(item, {bot.CAMBO_TAG})], now)
    assert kept == []
    row = next(r for r in traced if r[0] == "event_date" and r[2] == "event_date_old")
    assert row[4].get("event") == "2026-12-17"
    assert row[4].get("event_src") == "ai"


def test_summarize_prompt_excludes_cumulative_reporting_period_from_event_date(bot):
    """Prompt rule #6 must tell AI not to use statistical reporting period end dates as event_date."""
    prompt = bot.build_summarize_prompt("", ["### BÀI 1\nTiêu đề: 11 months of 2026 Vietnam invests $890M in Cambodia"])
    assert "kỳ báo cáo" in prompt.casefold() or "lũy kế" in prompt.casefold()


@pytest.mark.parametrize("title,expected", [
    ("១១ខែឆ្នាំ២០២៦ វៀតណាមបោះទុនវិនិយោគនៅកម្ពុជា\u200b ៨៩០លានដុល្លារ", True),
    ("Cambodia exports rise in 11 months of 2026", True),
    ("Lũy kế 11 tháng năm 2026, vốn FDI đạt 890 triệu USD", True),
    ("Vào ngày 11 tháng 12, World Bank công bố báo cáo", False),
    ("ថ្ងៃទី១១ ខែធ្នូ ឆ្នាំ២០២៦ កិច្ចប្រជុំធនាគារអភិវឌ្ឍន៍អាស៊ី", False),
])
def test_is_cumulative_period_report_distinguishes_duration_from_calendar_dates(bot, title, expected):
    import event_age

    assert event_age.is_cumulative_period_report(title) is expected


@pytest.mark.parametrize("url,title,expected_noise", [
    ("https://mgronline.com/tags/%E0%B8%9A%E0%B8%B3%E0%B8%A3%E0%B8%B8%E0%B8%87%E0%B8%81%E0%B8%B3%E0%B8%A5%E0%B8%B1%E0%B8%87", "บำรุงกำลัง", True),
    ("https://www.nationthailand.com/tags/Cambodia", "All News Cambodia In Focus", True),
    ("https://www.thairath.co.th/tags/%E0%B9%80%E0%B8%82%E0%B8%A1%E0%B8%A3%E0%B8%A2%E0%B8%B4%E0%B8%87%E0%B9%84%E0%B8%97%E0%B8%A2", "เขมรยิงไทย ล่าสุด", True),
    ("https://www.innnews.co.th/tag/%e0%b9%80%e0%b8%9b%e0%b8%b4%e0%b8%94%e0%b8%9b%e0%b8%b4%e0%b8%94%e0%b8%94%e0%b9%88%e0%b8%b2%e0%b8%99/", "เปิดปิดด่าน", True),
    ("https://www.example.com/en/tags/cambodia-border", "Cambodia border", True),
    ("https://www.example.com/news/2026/12/20/cambodia-price-tag-reform", "Cambodia price tag reform announced", False),
    ("https://www.example.com/tags/policy/cambodia-new-law-2026", "Cambodia approves new investment law", False),
])
def test_tag_index_urls_rejected_as_clear_non_news_noise(bot, url, title, expected_noise):
    """Run 50553696855 leaked 7 /tag/ & /tags/ pages from RSS; mgronline/tags passed AI relevance."""
    import filter_rules

    item = {"title": title, "desc": "", "link": url, "real_link": url, "source": "Test"}
    assert filter_rules.is_clear_non_news_noise(item) is expected_noise

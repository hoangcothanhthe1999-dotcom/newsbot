import json
import os
from types import SimpleNamespace

import pytest


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", os.environ.get("TELEGRAM_BOT_TOKEN", "0:test"))
    import bot as bot_mod

    monkeypatch.setattr(bot_mod, "STATE_FILE", str(tmp_path / "state.json"))
    return bot_mod


def test_is_priority_economic_item_accepts_gov_kh_without_cambodia_word(bot):
    item = {
        "title": "NBC releases Q3 GDP growth and inflation outlook",
        "desc": "",
        "source": "Ngân hàng Quốc gia (NBC)",
        "domain": "nbc.gov.kh",
        "link": "https://nbc.gov.kh/news/articles/999",
    }
    assert bot.is_priority_economic_item(item) is True


def test_same_event_rule_bypassed_when_material_update_delta_present(bot, monkeypatch):
    monkeypatch.setattr(bot, "ai_relevant", lambda pairs: ({(it["id"], kw) for it, kw in pairs}, set()))
    monkeypatch.setattr(bot, "ai_dedupe", lambda entries, sent_titles, history=(): (entries, []))
    cs = {"_id": "1", "sent": {}, "titles": []}
    c = {"topics": ["campuchia"], "keywords": [], "watch_topics": [], "sources": [], "langs": [], "scope": {"vn": False, "intl": True}}
    first = {
        "id": "adb-1",
        "title": "ADB approves $30 million loan for road project in Cambodia",
        "desc": "",
        "source": "ADB",
        "domain": "adb.org",
        "link": "https://www.adb.org/news/1",
        "ts": 1000.0,
        "official": True,
    }
    second = {
        "id": "adb-2",
        "title": "ADB disbursed $30 million financing for road project in Cambodia",
        "desc": "",
        "source": "ADB",
        "domain": "adb.org",
        "link": "https://www.adb.org/news/2",
        "ts": 2000.0,
        "official": True,
    }
    out = bot.filter_new(cs, c, [(first, {"campuchia"}), (second, {"campuchia"})], 2500.0)
    assert sorted(it["id"] for it, _ in out) == ["adb-1", "adb-2"]


def test_summarize_decisions_jsonl_handles_unicode_line_separator(tmp_path):
    import economic_audit

    p = tmp_path / "decisions.jsonl"
    rec = {"stage": "age", "status": "dropped", "reason": "too_old", "econ_cat": "none", "title": "A\u2028B"}
    p.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = economic_audit.summarize_decisions_jsonl(p)
    assert summary["total"] == 1
    assert summary["by_stage_reason"]["age/dropped/too_old"] == 1


def test_resolve_source_skips_comments_feed(bot, monkeypatch):
    html = (
        '<html><head>'
        '<link rel="alternate" type="application/rss+xml" href="https://mod.gov.kh/comments/feed/">'
        '</head><body></body></html>'
    )
    monkeypatch.setattr(bot, "robots_allows", lambda u: True)
    monkeypatch.setattr(
        bot,
        "robots_get",
        lambda u, **kw: SimpleNamespace(status_code=200, url=u, text=html, content=html.encode()),
    )
    res = bot.resolve_source("https://mod.gov.kh/", force=True)
    assert res["type"] == "page"
    assert "/comments/feed" not in res["url"]


def test_nbc_menu_links_filtered_out(bot):
    html = (
        '<a href="https://nbc.gov.kh/statistics/exchange-rate">អត្រាប្តូរប្រាក់</a>'
        '<a href="https://nbc.gov.kh/news/articles/950">NBC issues new monetary policy update</a>'
    )
    links = bot._page_links(html, "https://nbc.gov.kh/")
    assert "https://nbc.gov.kh/statistics/exchange-rate" not in links
    assert "https://nbc.gov.kh/news/articles/950" in links

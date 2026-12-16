"""Unit and integration tests for M1-M4 R&D hardening and modularization."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import scrub_secret_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_m1m4")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, str(ROOT))
    monkeypatch.delitem(sys.modules, "bot", raising=False)   # sau test trả module bot cũ lại sys.modules
    mod = importlib.import_module("bot")
    yield mod
    sys.path.remove(str(ROOT))


def test_m1_ai_cache_persists_across_reload_and_respects_ttl(bot_mod, monkeypatch):
    calls = {"rel": 0, "sum": 0}
    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "test-key")
    it = {
        "id": "m1_adb_001",
        "title": "ADB approves $50 million loan for Cambodia water infrastructure",
        "desc": "The Asian Development Bank approved a $50 million concessional loan for Cambodia.",
        "source": "AKP",
        "domain": "akp.gov.kh",
        "link": "https://akp.gov.kh/post/1",
        "ts": time.time(),
    }

    def fake_gemini(prompt):
        if "Tóm tắt" in prompt:
            calls["sum"] += 1
            return json.dumps([{
                "i": 1,
                "summary": "ADB phê duyệt khoản vay ưu đãi 50 triệu USD cho hạ tầng nước sạch tại Campuchia.",
                "hot": 4,
                "title_vi": "ADB phê duyệt khoản vay 50 triệu USD cho hạ tầng nước Campuchia",
                "category": "KINH TẾ - THƯƠNG MẠI",
            }], ensure_ascii=False)
        calls["rel"] += 1
        return json.dumps([{
            "i": 1,
            "ok": True,
            "c": "hi",
            "s": 5,
            "level": "A",
            "domain": 3,
            "r": "ADB cho Campuchia vay 50 triệu USD.",
        }], ensure_ascii=False)

    monkeypatch.setattr(bot_mod, "gemini", fake_gemini)
    bot_mod._relevance_cache.clear()
    bot_mod._summary_cache.clear()

    ok, unknown = bot_mod.ai_relevant([(it, "campuchia")])
    assert (it["id"], "campuchia") in ok and not unknown
    assert calls["rel"] == 1
    assert bot_mod.ai_pipeline.lookup_persisted_rel(bot_mod.STATE, it["id"], "campuchia") is True

    monkeypatch.setattr(bot_mod, "fetch_text", lambda _it: _it["desc"] + " Detailed project report.")
    bot_mod.summarize([it])
    assert calls["sum"] == 1
    assert it["id"] in bot_mod.STATE["ai_cache"]["sum"]

    bot_mod.save_state()

    # Simulate cold start / new run: clear memory caches and reload state from disk
    bot_mod._relevance_cache.clear()
    bot_mod._summary_cache.clear()
    monkeypatch.setattr(bot_mod, "STATE", bot_mod.load_state())
    assert (it["id"], "campuchia") in bot_mod._relevance_cache
    assert it["id"] in bot_mod._summary_cache

    ok2, _ = bot_mod.ai_relevant([(it, "campuchia")])
    bot_mod.summarize([it])
    assert (it["id"], "campuchia") in ok2
    assert calls["rel"] == 1 and calls["sum"] == 1

    # TTL eviction removes stale entries while keeping prompt version intact
    future_now = time.time() + bot_mod.AI_CACHE_TTL_SEC + 60
    monkeypatch.setattr(bot_mod.time, "time", lambda: future_now)
    bot_mod.prune_state()
    assert bot_mod.STATE["ai_cache"]["rel"] == {}
    assert bot_mod.STATE["ai_cache"]["sum"] == {}


def test_m1_prompt_version_bump_and_lowconf_not_persisted(bot_mod, monkeypatch):
    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "test-key")
    it = {
        "id": "m1_lowconf",
        "title": "Thailand provincial delegation holds general goodwill meeting",
        "desc": "General remarks without concrete measures.",
        "source": "Matichon",
        "domain": "matichon.co.th",
        "link": "https://matichon.co.th/1",
    }
    captured = {}

    def fake_gemini(prompt):
        captured["prompt"] = prompt
        return json.dumps([{
            "i": 1, "ok": True, "c": "lo", "s": 3, "level": "C", "domain": 1, "r": "Không rõ ràng.",
        }], ensure_ascii=False)

    monkeypatch.setattr(bot_mod, "gemini", fake_gemini)
    bot_mod._relevance_cache.clear()
    bot_mod.ai_relevant([(it, "campuchia")])
    assert bot_mod.ai_pipeline.lookup_persisted_rel(bot_mod.STATE, it["id"], "campuchia") is None
    assert len(captured["prompt"]) < 5800

    # Prompt version mismatch invalidates stale state['ai_cache']
    bot_mod.STATE["ai_cache"]["v"] = "stale-v0"
    bot_mod.STATE["ai_cache"]["rel"] = {"x::1234": {"ok": True, "ts": int(time.time())}}
    bot_mod.save_state()
    reloaded = bot_mod.load_state()
    assert reloaded["ai_cache"]["v"] == bot_mod.AI_PROMPT_VERSION
    assert reloaded["ai_cache"]["rel"] == {}


def test_m2_html_meta_and_jsonld_fallback_obeys_robots(bot_mod, monkeypatch):
    import trafilatura

    import collectors

    spa_html = (
        '<html><head>'
        '<meta property="og:description" content="Cambodia Ministry of Economy signs $45M renewable grid expansion facility with ADB.">'
        '<script type="application/ld+json">{"@type":"NewsArticle","articleBody":"Cambodia Ministry of Economy and Finance signed a $45 million green energy transmission upgrade agreement in Phnom Penh with ADB support today."}</script>'
        '</head><body><div id="app"></div></body></html>'
    )
    extracted = collectors.extract_html_meta_description(spa_html)
    assert "45 million green energy transmission" in extracted

    item = {"link": "https://example.org/news/1", "real_link": "https://example.org/news/1", "title": "ADB energy deal"}
    monkeypatch.setattr(bot_mod, "FETCH_FULLTEXT", True)
    monkeypatch.setattr(bot_mod, "robots_allows", lambda _url: True)
    monkeypatch.setattr(bot_mod, "robots_get", lambda _url, **_kw: SimpleNamespace(
        status_code=200,
        url="https://example.org/news/1",
        headers={"Content-Type": "text/html"},
        text=spa_html,
        content=spa_html.encode("utf-8"),
    ))
    monkeypatch.setattr(trafilatura, "extract", lambda *_a, **_kw: "Short")
    body = bot_mod._fetch_article_text(item)
    assert "45 million green energy transmission" in body

    # Fail closed when robots.txt disallows crawling
    monkeypatch.setattr(bot_mod, "robots_allows", lambda _url: False)
    assert bot_mod._fetch_article_text(item) == ""


def test_m2_tg_desc_enrichment_and_fetch_proxy_desc(bot_mod, monkeypatch):
    fetched = {
        "tgch:freshnews": [
            {
                "id": "tg1",
                "title": "ADB approves $52.2 million concessional loan for Cambodia rural roads",
                "desc": "The Asian Development Bank approved a $52.2 million financing package on Tuesday to upgrade rural transport connectivity across five Cambodian provinces.",
            }
        ],
        "https://web.example.com/rss": [
            {
                "id": "web1",
                "title": "ADB approves $52.2 million concessional loan for Cambodia rural roads",
                "desc": "",
            },
            {
                "id": "web2",
                "title": "Existing detailed article",
                "desc": "This article already carries more than eighty characters of source description so it stays untouched.",
            },
        ],
    }
    count = bot_mod.collectors.enrich_short_descriptions_from_fetched(
        fetched, bot_mod.title_tokens, bot_mod.similar
    )
    assert count == 1
    assert "52.2 million financing package" in fetched["https://web.example.com/rss"][0]["desc"]
    assert "more than eighty characters" in fetched["https://web.example.com/rss"][1]["desc"]

    monkeypatch.setattr(bot_mod, "APPS_PROXY_URL", "https://proxy.example.com/feed")
    monkeypatch.setattr(bot_mod, "_proxy_fetch", lambda _u: SimpleNamespace(
        raise_for_status=lambda: None,
        json=lambda: [{
            "source": "ADB",
            "title": "Cambodia Economic Growth Outlook Update",
            "link": "https://adb.org/news/kh-2026",
            "desc": "<p>ADB deploys $30 million concessional financing for Cambodia grid modernization.</p>",
        }],
    ))
    proxy_items = bot_mod.fetch_proxy("proxy:main")
    assert len(proxy_items) == 1
    assert "$30 million concessional financing for Cambodia" in proxy_items[0]["desc"]


def test_m3_eval_rnd108_live_dry_run_and_workflow_secrets():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "eval_rnd108_live.py"), "--dry-run"],
        cwd=str(ROOT),
        env=scrub_secret_env(PYTHONIOENCODING="utf-8"),  # không chuyển khoá/token thật cho tiến trình con
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert "pre_false_drop=0" in proc.stdout
    assert "fallback_keep_drop=0" in proc.stdout

    wf = (ROOT / ".github" / "workflows" / "eval-rnd108.yml").read_text(encoding="utf-8")
    for secret in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "CF_API_TOKEN", "CF_ACCOUNT_ID"):
        assert secret in wf
    assert "eval_rnd108_live.py" in wf
    golden_wf = (ROOT / ".github" / "workflows" / "eval-golden.yml").read_text(encoding="utf-8")
    assert "eval_rnd108_live.py --dry-run" in golden_wf


def test_m4_modular_exports_and_telegram_delegation(bot_mod):
    for sym in (
        "is_priority_economic_item",
        "has_protected_news_signal",
        "is_protected_timely_report",
        "is_clear_non_news_noise",
        "domain_of",
        "_normalize_category",
        "_valid_vietnamese_translation",
        "ai_json",
    ):
        assert hasattr(bot_mod, sym)
    assert bot_mod.is_border_news({"title": "Cambodia–Thailand border talks open", "desc": ""})
    assert bot_mod.is_night_item({"ts": bot_mod.datetime(2026, 12, 13, 2, 0, tzinfo=bot_mod.VN_TZ).timestamp()})

"""Comprehensive R&D verification suite (108+ cases: 8 mandatory + 100 multi-domain/multi-lang)."""
from __future__ import annotations

import importlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "rnd_filter_suite_108.jsonl"


@pytest.fixture(autouse=True)
def _legacy_morning_format(monkeypatch):
    """Các kiểm thử này đo cách xả tin đêm cũ (MORNING_DIGEST=0); bản tin sáng gom: tests/test_morning_digest.py."""
    monkeypatch.setenv("MORNING_DIGEST", "0")


def _load_cases() -> list[dict]:
    return [
        json.loads(line)
        for line in FIXTURE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_rnd108")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.setenv("MAX_AGE_HOURS", "24")
    monkeypatch.setenv("GDELT_MAX_AGE_HOURS", "24")
    monkeypatch.setenv("ECONOMIC_PRIORITY_MAX_AGE_HOURS", "168")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "short_ago", lambda _ts: "3p trước")
    mod.STATE["last_end"] = 0
    yield mod
    sys.path.remove(str(ROOT))


def _make_item(row: dict, now: float) -> dict:
    age_h = float(row.get("age_hours", 1.0))
    return {
        "id": row["id"],
        "title": row["title"],
        "desc": row.get("desc", ""),
        "domain": row.get("domain", ""),
        "source": row.get("source", ""),
        "official": bool(row.get("official", False)),
        "vn": bool(row.get("vn", False)),
        "lang": row.get("lang", "en"),
        "link": row.get("link") or f"https://{row.get('domain') or 'example.com'}/article/{row['id']}",
        "ts": now - age_h * 3600,
        "timestamp_type": "gdelt_seen" if age_h >= 48 else "rss",
    }


def test_rnd_fixture_meets_108_case_coverage_requirements():
    cases = _load_cases()
    assert len(cases) >= 108
    mandatory = [c for c in cases if c.get("mandatory")]
    assert len(mandatory) == 8

    import economic_audit

    domains = {c["domain_category"] for c in cases}
    assert set(economic_audit.DOMAIN_CATEGORIES) == domains

    langs = {c["lang"] for c in cases}
    assert {"km", "th", "zh", "en", "vi"} <= langs

    levels = {c["relevance_level"] for c in cases}
    assert {"A", "B", "C"} == levels

    # Must include kept stories without 'Cambodia' in title and junk stories with 'Cambodia'
    no_cambodia_kept = [
        c for c in cases
        if c["expected_keep"]
        and "cambodia" not in c["title"].lower()
        and "campuchia" not in c["title"].lower()
        and "កម្ពុជា" not in c["title"]
    ]
    junk_with_cambodia = [
        c for c in cases
        if not c["expected_keep"]
        and ("cambodia" in c["title"].lower() or "phnom penh" in c["title"].lower() or "cambodian" in c["title"].lower())
    ]
    assert len(no_cambodia_kept) >= 8
    assert len(junk_with_cambodia) >= 5


def test_tax_gov_kh_country_identity_and_routine_tax_drop(bot_mod, monkeypatch):
    import sources

    gdt = next(row for row in sources.OFFICIAL_SITES if "tax.gov.kh" in row["url"])
    assert "Campuchia" in gdt["name"]

    tax_item = {
        "id": "tax-kh-live",
        "title": "សេចក្តីជូនដំណឹងស្តីពីការប្រកាស និងបង់ពន្ធប្រចាំខែតុលា ឆ្នាំ២០២៦",
        "desc": "",
        "domain": "tax.gov.kh",
        "source": gdt["name"],
        "link": "https://www.tax.gov.kh/kh/article?key=5134214772431314122",
        "official": True,
    }
    assert bot_mod._source_country_context(tax_item) == "Campuchia"
    # Dropped across CAMBO_TAG, REGION_TAGS, AND user custom keyword tag
    assert bot_mod.pre_decide(bot_mod.CAMBO_TAG, tax_item) is False
    assert bot_mod.pre_decide(sources.TOPICS["kinhte_taichinh"]["name"], tax_item) is False
    assert bot_mod.pre_decide("🔎 thuế", tax_item) is False

    # Even when summarizing a substantive tax reform from tax.gov.kh, prompt pins country=Campuchia
    prompts = []
    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(bot_mod, "fetch_text", lambda _it: "Thông báo cải cách thuế suất doanh nghiệp mới áp dụng cho các dự án đầu tư tại đặc khu kinh tế.")
    monkeypatch.setattr(bot_mod, "gemini", lambda p: prompts.append(p) or "[]")
    bot_mod._summary_cache.clear()
    tax_reform = {
        "id": "tax-kh-reform",
        "title": "New corporate tax incentive reform for SEZs",
        "desc": "",
        "domain": "tax.gov.kh",
        "source": "Tổng cục Thuế Campuchia (GDT)",
        "link": "https://www.tax.gov.kh/kh/article?key=999",
    }
    bot_mod.summarize([tax_reform])
    assert len(prompts) == 1
    assert "Domain: tax.gov.kh" in prompts[0]
    assert "Quốc gia/tổ chức nguồn: Campuchia" in prompts[0]
    assert "TUYỆT ĐỐI không nhầm thành cơ quan của Việt Nam" in prompts[0]


def test_no_false_drops_across_all_108_cases_before_ai(bot_mod, monkeypatch):
    """Zero important items in the 108-case suite may be dropped by pre_decide, fresh, or collect_topic."""
    cases = _load_cases()
    now = time.time()

    monkeypatch.setattr(bot_mod, "topic_feeds", lambda _k: ["https://www.bangkokpost.com/rss/data/topstories.xml"])
    monkeypatch.setattr(bot_mod, "topic_gnews", lambda _k, intl=True: [])
    monkeypatch.setattr(bot_mod, "global_discovery_urls", lambda _k: [])
    monkeypatch.setattr(bot_mod, "cambodia_channel_urls", list)

    kept_cases = [c for c in cases if c["expected_keep"]]
    drop_cases = [c for c in cases if not c["expected_keep"]]

    # 1. None of the important items may be dropped by fresh() or pre_decide()
    for row in kept_cases:
        it = _make_item(row, now)
        assert bot_mod.fresh(it, now) is True, f"Important item dropped as too_old: {row['id']} {row['title']}"
        pd = bot_mod.pre_decide(bot_mod.CAMBO_TAG, it)
        assert pd is not False, f"Important item dropped by pre_decide: {row['id']} {row['title']}"

    # 2. Protected items coming through filtered_feeds (e.g. without 'Cambodia' in title) survive collect_topic()
    filtered_feed_items = [
        _make_item(c, now)
        for c in kept_cases
        if c["id"] in {"M03", "M04", "M06", "M07", "R016", "R019", "R029", "R033", "R045"}
    ]
    collected = bot_mod.collect_topic(
        "campuchia",
        {"https://www.bangkokpost.com/rss/data/topstories.xml": filtered_feed_items},
        now,
    )
    collected_ids = {it["id"] for it in collected}
    assert collected_ids == {it["id"] for it in filtered_feed_items}

    # 3. Clear domestic/non-news junk items are never auto-kept by pre_decide() or fallback_decision()
    for row in drop_cases:
        it = _make_item(row, now)
        if it.get("vn"):
            continue
        assert bot_mod.pre_decide(bot_mod.CAMBO_TAG, it) is not True, f"Junk auto-kept by pre_decide: {row['id']}"
        assert bot_mod.fallback_decision(it) != "KEEP", f"Junk auto-kept by fallback_decision: {row['id']} {row['title']}"


def test_mandatory_8_cases_wiring_through_ai_filter(bot_mod, monkeypatch):
    """Kiểm tra ĐẤU NỐI (wiring) M01-M08 qua drop_irrelevant: prompt có đủ thang A/B/C + 8 lĩnh vực, mỗi tin đi tới
    AI với đúng số thứ tự, và phán quyết AI được áp đúng vào kept/dropped.

    KHÔNG đo chất lượng lọc: AI giả trả đúng `expected_keep` của từng ca, nên test này không chứng minh 0 FP/FN.
    Chất lượng lọc thật cần AI thật (scripts/eval_rnd108_live.py)."""
    cases = {c["id"]: c for c in _load_cases() if c.get("mandatory")}
    now = time.time()
    items = [_make_item(cases[k], now) for k in sorted(cases)]

    # AI giả trả về đúng nhãn mong đợi (chỉ để kiểm tra đấu nối, không phải chất lượng phán quyết)
    expected_map = {k: cases[k]["expected_keep"] for k in cases}
    prompts = []

    def fake_gemini(prompt):
        prompts.append(prompt)
        # Determine order in prompt by checking item titles
        out = []
        # Match chunk items by reading numbered item lines
        import re as _re
        numbered = [ln for ln in prompt.splitlines() if _re.match(r"^\d+\.\s+Theo dõi:", ln)]
        for n, ln in enumerate(numbered, 1):
            matched_id = next(k for k, c in cases.items() if c["title"][:35] in ln)
            keep = expected_map[matched_id]
            out.append({
                "i": n,
                "ok": keep,
                "c": "hi",
                "s": 5 if keep else 1,
                "level": cases[matched_id]["relevance_level"],
                "domain": cases[matched_id]["domain_category"],
                "r": cases[matched_id]["expected_reason"][:60],
            })
        return json.dumps(out, ensure_ascii=False)

    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(bot_mod, "gemini", fake_gemini)
    bot_mod._relevance_cache.clear()

    entries = [(it, {bot_mod.CAMBO_TAG}) for it in items]
    kept, dropped = bot_mod.drop_irrelevant(entries)

    assert prompts and "Cấp độ A" in prompts[0] and "Cấp độ B" in prompts[0] and "Cấp độ C" in prompts[0]
    assert "PHÂN LOẠI 8 LĨNH VỰC" in prompts[0]
    assert {it["id"] for it, _ in kept} == {"M02", "M03", "M04", "M06", "M07"}
    assert {it["id"] for it in dropped} == {"M01", "M05", "M08"}


def test_generic_geo_keywords_never_bypass_ai_and_proxy_protects_adb(bot_mod, monkeypatch):
    item_junk = {
        "id": "geo-junk",
        "title": "Campuchia: Giải bóng đá giao hữu thanh niên quận",
        "desc": "Hoạt động thể thao địa phương tại Campuchia.",
        "domain": "khmertimeskh.com",
    }
    assert bot_mod.strong_match("🔎 Campuchia", item_junk) is False
    assert bot_mod.strong_match("🔎 Thái Lan", item_junk) is False

    # Proxy PX_NEED must NOT drop ADB $52.2M loan missing 'Cambodia' in title
    class _FakeResp:
        status_code = 200
        def raise_for_status(self):
            return None
        def json(self):
            return [{
                "source": "ADB",
                "title": "ADB approves $52.2 million concessional loan for rural road resilience",
                "link": "https://www.adb.org/news/adb-approves-52-2m-rural-road",
                "pub": "2026-12-13T08:00:00Z",
            }]

    monkeypatch.setattr(bot_mod, "APPS_PROXY_URL", "https://script.google.com/macros/s/mock/exec")
    monkeypatch.setattr(bot_mod, "_proxy_fetch", lambda _u: _FakeResp())
    class _NullCtx:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(bot_mod, "domain_slot", lambda _u: _NullCtx())

    proxied = bot_mod.fetch_proxy(bot_mod.APPS_PROXY_URL)
    assert len(proxied) == 1
    assert "52.2 million" in proxied[0]["title"]


def test_ambiguous_short_desc_protected_item_escalates_to_fulltext(bot_mod, monkeypatch):
    calls = []
    item = {
        "id": "esc-1",
        "title": "ADB approves $52.2 million financing for regional connectivity",
        "desc": "",
        "domain": "adb.org",
        "source": "ADB",
        "link": "https://www.adb.org/news/esc-1",
        "official": True,
    }
    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(
        bot_mod,
        "fetch_text",
        lambda _it: "The Asian Development Bank approved a $52.2 million loan to upgrade provincial roads in Siem Reap and Battambang, Cambodia.",
    )

    def fake_gemini(prompt):
        calls.append(prompt)
        if "Siem Reap and Battambang" in prompt:
            return json.dumps([{"i": 1, "ok": True, "c": "hi", "s": 5, "level": "A", "domain": 3, "r": "Khoản vay ADB tại Campuchia"}])
        return json.dumps([{"i": 1, "ok": True, "c": "lo", "s": 3, "level": "B", "domain": 3, "r": "Thiếu rõ quốc gia thụ hưởng"}])

    monkeypatch.setattr(bot_mod, "gemini", fake_gemini)
    bot_mod._relevance_cache.clear()
    bot_mod._relevance_pending.clear()

    ok, unknown = bot_mod.ai_relevant([(item, bot_mod.tag_criterion(bot_mod.CAMBO_TAG))])
    assert len(calls) == 2
    assert (item["id"], bot_mod.tag_criterion(bot_mod.CAMBO_TAG)) in ok
    assert not unknown


def test_deduplication_distinguishes_separate_econ_events_and_updates(bot_mod, monkeypatch):
    import economic_audit

    now = time.time()
    wb = {"id": "wb-1", "title": "World Bank projects Cambodia GDP growth at 5.8% in 2026", "desc": "Macro outlook.", "source": "World Bank", "ts": now}
    adb = {"id": "adb-1", "title": "ADB approves $52.2 million loan for Cambodia agriculture", "desc": "Loan financing.", "source": "ADB", "ts": now + 10}
    mef = {"id": "mef-1", "title": "MEF reports Cambodia public debt ratio at 34.2% in Q3 2026", "desc": "Debt bulletin.", "source": "MEF", "ts": now + 20}

    assert bot_mod.same_event_rule(wb["title"], adb["title"]) is False
    assert bot_mod.same_event_rule(wb["title"], mef["title"]) is False
    assert economic_audit.has_material_update_delta(
        {"title": "GDCE reports Cambodia 11-month trade at $69.5 billion", "desc": ""},
        "GDCE reports Cambodia 10-month trade at $62.1 billion",
    ) is True

    # ai_dedupe prompt includes desc snippet for richer event distinction
    dedupe_prompts = []
    monkeypatch.setattr(bot_mod, "GEMINI_KEY", "test-key")
    monkeypatch.setattr(
        bot_mod,
        "gemini",
        lambda p: dedupe_prompts.append(p) or json.dumps([{"i": 1, "dup": False}, {"i": 2, "dup": False}, {"i": 3, "dup": False}]),
    )
    kept, dropped = bot_mod.ai_dedupe([(wb, {"t"}), (adb, {"t"}), (mef, {"t"})], [])
    assert len(kept) == 3 and dropped == []
    assert "Macro outlook." in dedupe_prompts[0]


def test_telegram_rules_vietnamese_title_morning_moon_and_unknown_time(bot_mod, monkeypatch):
    # 1. Undetermined publish time falls back to bot discovery time (ts / discovered_at)
    disc_ts = datetime(2026, 12, 13, 6, 30, tzinfo=bot_mod.VN_TZ).timestamp()
    undated = {
        "id": "undated-1",
        "title": "Original Khmer headline",
        "link": "https://example.gov.kh/undated",
        "source": "MEF",
        "published_at": None,
        "time_basis": "discovered",
        "discovered_at": disc_ts,
        "ts": disc_ts,
        "desc": "",
    }
    monkeypatch.setattr(bot_mod, "item_info", lambda _it: {"title_vi": "Báo cáo nợ công Campuchia quý III/2026"})
    monkeypatch.setattr(bot_mod, "item_tier", lambda _it: 1)
    monkeypatch.setattr(bot_mod, "is_border_news", lambda _it: False)
    rendered = bot_mod.fmt_item(undated, set(), False)
    assert "chưa xác định giờ đăng" not in rendered
    assert "6h30 (" in rendered

    # 2. Foreign title cannot pass Vietnamese guard
    assert bot_mod._is_vietnamese_title("សេចក្តីជូនដំណឹង") is False
    assert bot_mod._is_vietnamese_title("ADB approves loan for Cambodia") is False
    assert bot_mod._is_vietnamese_title("ADB phê duyệt khoản vay 52,2 triệu USD cho Campuchia") is True

    # 3. 06:00 morning queue adds moon to BOTH night-published and day-published items in that queue
    day_ts = datetime(2026, 12, 12, 14, 0, tzinfo=bot_mod.VN_TZ).timestamp()
    night_ts = datetime(2026, 12, 13, 1, 0, tzinfo=bot_mod.VN_TZ).timestamp()
    day_it = {"id": "d1", "title": "Tiêu đề ngày", "link": "https://a.example/d1", "source": "AKP", "ts": day_ts, "desc": ""}
    night_it = {"id": "n1", "title": "Tiêu đề đêm", "link": "https://a.example/n1", "source": "AKP", "ts": night_ts, "desc": ""}
    monkeypatch.setattr(bot_mod, "item_info", lambda it: {"title_vi": it["title"]})
    monkeypatch.setattr(bot_mod, "translate_titles", lambda items: {it["id"] for it in items})
    monkeypatch.setattr(bot_mod, "news_target", lambda _cid: "-100999")
    sent_msgs = []
    monkeypatch.setattr(bot_mod, "send", lambda _to, text, *a, **k: sent_msgs.append(text) or {"message_id": len(sent_msgs)})

    cs = bot_mod.chat_state("123")
    cs["pending"] = {
        "d1": {"item": day_it, "tags": ["campuchia"], "queued_at": day_ts},
        "n1": {"item": night_it, "tags": ["campuchia"], "queued_at": night_ts},
    }
    bot_mod.deliver_deferred("123", cs, [(day_it, {"campuchia"}), (night_it, {"campuchia"})], night_ts + 3600)
    assert len(sent_msgs) == 2
    assert all(msg.startswith("\U0001f319 ") for msg in sent_msgs)

    # Regular daytime batch has NO moon
    day_batch = bot_mod.format_item_batch([(day_it, {"campuchia"})], night=False)
    assert not day_batch[0].startswith("\U0001f319")


def test_decision_ledger_8_domain_classification_and_metrics(tmp_path):
    import economic_audit

    cases = _load_cases()
    ledger_path = tmp_path / "decisions.jsonl"
    rows = []
    for c in cases:
        cat = economic_audit.classify_domain_category({
            "title": c["title"],
            "desc": c["desc"],
            "domain": c.get("domain", ""),
            "source": c.get("source", ""),
        })
        assert cat != ""
        rows.append(json.dumps({
            "tid": c["id"],
            "src": c["source"],
            "title": c["title"],
            "stage": "send" if c["expected_keep"] else "ai_relevance",
            "status": "sent" if c["expected_keep"] else "dropped",
            "reason": "sent" if c["expected_keep"] else "ai_irrelevant",
            "econ_cat": economic_audit.classify_economic_category(c),
            "domain_cat": c["domain_category"],
        }, ensure_ascii=False))
    ledger_path.write_text("\n".join(rows), encoding="utf-8")

    summary = economic_audit.summarize_decisions_jsonl(ledger_path)
    assert summary["total"] == len(cases)
    assert summary["by_status"]["sent"] == sum(1 for c in cases if c["expected_keep"])
    assert summary["by_status"]["dropped"] == sum(1 for c in cases if not c["expected_keep"])
    assert len(summary["by_domain_cat"]) == 8
    assert "Tổng cục Thuế Campuchia (GDT)" in summary["by_source"]

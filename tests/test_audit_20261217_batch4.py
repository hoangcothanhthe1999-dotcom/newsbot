"""Test hồi quy Lô 4 kiểm toán 17/12/2026: module intelligence. Mục 13 (trace_item.py) ngoài phạm vi."""
from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

import autonomous_intelligence
import dynamic_watchlist as dw
import early_warning
import economic_audit
import economic_intelligence as econ
import eval_golden
import event_intelligence as ev
import forward_calendar
import gdce_stats
import global_discovery
import investigate
import osint_assistant
import pdf_intelligence
import replay_dec
import source_intelligence as si
import strategic_intelligence as strat
import userinfo_scrub
from intelligence_db import IntelligenceDB

NOW = 1_800_000_000.0
DAY = 86400.0


@pytest.fixture
def db():
    d = IntelligenceDB(":memory:")
    yield d
    d.close()


def _article(db, aid, title="Border statement", ts=NOW, **kw):
    return db.ingest_article({"id": aid, "title": title, "link": f"https://example.test/{aid}", "ts": ts, **kw}, now=ts)


def _claims(db, monkeypatch, specs):
    """specs: (claim_id, stance, reported_at, event_id). Chèn thẳng, bỏ qua khóa ngoại của event."""
    db.conn.execute("PRAGMA foreign_keys=OFF")
    cols = db.conn.execute("PRAGMA table_info(claim)").fetchall()
    for cid, stance, at, event_id in specs:
        _article(db, "a-" + cid, ts=at)
        known = {"claim_id": cid, "article_id": "a-" + cid, "event_id": event_id, "predicate": "ceasefire",
                 "subject_name": "MoD", "subject_entity_id": None, "stance": stance, "reported_at": at}
        row = {}
        for c in cols:
            name, typ, notnull, default = c[1], (c[2] or "").upper(), c[3], c[4]
            if name in known:
                row[name] = known[name]
            elif notnull and default is None:
                row[name] = 0 if typ in ("REAL", "INTEGER") else "x"
        db.conn.execute(f"INSERT INTO claim({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    db.conn.commit()


# ---- 1
def test_01_contradictions_respect_since(db, monkeypatch):
    _claims(db, monkeypatch, [("c1", "asserts", NOW - 100 * DAY, None), ("c2", "denies", NOW - 99 * DAY, None)])
    assert strat.detect_contradictions(db, since=NOW - 14 * DAY, now=NOW) == []
    assert len(strat.detect_contradictions(db)) == 1


def test_01_same_pair_counted_once(db, monkeypatch):
    _claims(db, monkeypatch, [("c1", "asserts", NOW - 2 * DAY, "e1"), ("c2", "denies", NOW - DAY, "e1")])
    assert len(strat.detect_contradictions(db)) == 1


def test_01_early_warning_ignores_old_contradictions(db, monkeypatch):
    _claims(db, monkeypatch, [("c1", "asserts", NOW - 100 * DAY, None), ("c2", "denies", NOW - 99 * DAY, None)])
    alerts = early_warning.evaluate_early_warnings(db, now=NOW, persist=False)
    assert not any("mâu thuẫn" in s for a in alerts for s in a["signals"])


# ---- 2
def test_02_alert_id_stable_when_count_changes(db):
    for i in range(2):
        _article(db, f"b{i}", "Border tension rises", ts=NOW - 3600)
    first = early_warning.evaluate_early_warnings(db, now=NOW)
    _article(db, "b9", "Border tension rises again", ts=NOW - 1800)
    second = early_warning.evaluate_early_warnings(db, now=NOW + 60)
    assert first[0]["alert_id"] == second[0]["alert_id"]
    assert db.conn.execute("SELECT COUNT(*) FROM early_warning_alert").fetchone()[0] == 1


def test_02_resolved_alert_stays_resolved(db):
    for i in range(2):
        _article(db, f"b{i}", "Border tension rises", ts=NOW - 3600)
    early_warning.evaluate_early_warnings(db, now=NOW)
    db.conn.execute("UPDATE early_warning_alert SET resolved_at = ?", (NOW,))
    early_warning.evaluate_early_warnings(db, now=NOW + 60)
    assert [r[0] for r in db.conn.execute("SELECT resolved_at FROM early_warning_alert")] == [NOW]


# ---- 3
def _obs(db, oid, indicator, period, metrics, at):
    db.conn.execute(
        "INSERT INTO econ_observation(obs_id, agency, indicator, period_type, data_period, metrics_json, observed_at) VALUES (?,?,?,?,?,?,?)",
        (oid, "ADB", indicator, "annual", period, metrics, at))


@pytest.mark.parametrize(("indicator", "p1", "p2", "shift"), [
    ("macro_general", "2026", "2026", False),
    ("gdp_forecast", "2026", "2027", False),
    ("gdp_forecast", "2026", "2026", True),
])
def test_03_early_warning_compares_same_series(db, indicator, p1, p2, shift):
    _obs(db, "o1", indicator, p1, '{"pct_value": 6.1}', NOW - 2 * DAY)
    _obs(db, "o2", indicator, p2, '{"pct_value": 4.9}', NOW - DAY)
    alerts = early_warning.evaluate_early_warnings(db, now=NOW, persist=False)
    assert any(a["topic"] == "economic" for a in alerts) is shift


@pytest.mark.parametrize("bad", ["{hong", "[1]", '{"pct_value": "n/a"}'])
def test_03_early_warning_survives_bad_metrics(db, bad):
    _obs(db, "o1", "gdp_forecast", "2026", bad, NOW - 2 * DAY)
    _obs(db, "o2", "gdp_forecast", "2026", '{"pct_value": 4.9}', NOW - DAY)
    early_warning.evaluate_early_warnings(db, now=NOW, persist=False)


def _record(db, monkeypatch, indicator, prev_json) -> dict:
    db.conn.execute("PRAGMA foreign_keys=OFF")
    _obs(db, "o1", indicator, "2026", prev_json, NOW - DAY)
    obs = {"agency": "ADB", "indicator": indicator, "period_type": "annual", "data_period": "2026", "milestone": "",
           "metrics": {"pct_value": 4.9}, "observed_at": NOW, "is_preliminary": False, "item_id": "abcdefgh"}
    monkeypatch.setattr(econ, "extract_economic_observation", lambda item, now=None: obs)
    monkeypatch.setattr(econ, "extract_project_ref", lambda item, o: "")
    out = econ.EconomicIntelligencePlatform(db).record_observation({}, now=NOW)
    assert out is not None
    return out


def test_03_no_delta_for_macro_general(db, monkeypatch):
    assert _record(db, monkeypatch, "macro_general", '{"pct_value": 61.0}')["deltas"] == {}


def test_03_delta_kept_for_named_indicator(db, monkeypatch):
    assert _record(db, monkeypatch, "gdp_forecast", '{"pct_value": 6.1}')["deltas"] == {"pct_value_delta": -1.2}


@pytest.mark.parametrize("bad", ["{hong", "[1]", '{"pct_value": "n/a"}'])
def test_03_record_survives_bad_previous(db, monkeypatch, bad):
    assert _record(db, monkeypatch, "gdp_forecast", bad)["deltas"] == {}


# ---- 4
@pytest.mark.parametrize(("text", "expected"), [
    ("-0.8%", -0.8), ("+6.1%", 6.1), ("6,1%", 6.1), ("range 5-6%", 6.0),
])
def test_04_signed_percent(text, expected):
    m = econ._extract_metrics(f"Inflation was {text} this year")
    assert m.get("pct_value") == expected


# ---- 5
@pytest.mark.parametrize("title", ["New AI model unveiled", "A better method for farmers"])
def test_05_markers_use_word_boundaries(title):
    out = ev.classify_event_development({"title": title}, [{"title": "Completely unrelated earlier story"}])
    assert out["reason"] == "distinct_followup_in_thread"


@pytest.mark.parametrize(("title", "reason"), [
    ("MoD issues note", "actor_reaction_or_statement"),
    ("Officials met in Siem Reap", "substantive_update_or_delta"),
    ("Army deployed engineers", "substantive_update_or_delta"),
])
def test_05_markers_still_match_words(title, reason):
    out = ev.classify_event_development({"title": title}, [{"title": "Completely unrelated earlier story"}])
    assert out["reason"] == reason


def test_05_ream_not_in_stream():
    assert "ream" not in ev.extract_multilingual_event_signature({"title": "Cambodia live stream festival"})["concepts"]
    assert "ream" in ev.extract_multilingual_event_signature({"title": "Cambodia opens Ream port"})["concepts"]
    assert "cambodia" in ev.extract_multilingual_event_signature({"title": "Cambodian ministers travel"})["concepts"]


def test_05_shared_actor_alone_does_not_merge(db):
    eng = ev.EventIntelligenceEngine(db)
    a = eng.process_item({"id": "e1", "title": "Cambodia and China hold naval drill", "link": "https://example.test/1"}, now=NOW)
    b = eng.process_item({"id": "e2", "title": "Cambodia wins football cup", "link": "https://example.test/2"}, now=NOW + 60)
    assert a["event_id"] != b["event_id"]


@pytest.mark.parametrize("title", ["柬埔寨财政部宣布新的年度预算计划", "กระทรวงการคลังประกาศงบประมาณใหม่ประจำปี", "ក្រសួងសេដ្ឋកិច្ចប្រកាសថវិកាថ្មី"])
def test_05_near_duplicate_unspaced_scripts(title):
    out = ev.classify_event_development({"title": title + "!"}, [{"title": title[:-1] + " " + title[-1]}])
    assert out["classification"] == "duplicate"


@pytest.mark.parametrize(("new", "old"), [
    ("Army fired shells at dawn", "Minister did not attend the summit"),
    ("Official denies the claim", "Newspaper reports heavy rain"),
])
def test_05_weak_words_are_not_conflicts(new, old):
    assert ev.detect_event_conflict({"title": new}, [{"title": old, "update_id": "u1"}]) is None


def test_05_real_conflict_still_detected():
    assert ev.detect_event_conflict({"title": "Official denies shelling"}, [{"title": "Army accuses troops", "update_id": "u1"}])


# ---- 6
def _links(n):
    return [{"url": f"https://example.test/p/{i}", "title": f"t{i}"} for i in range(n)]


def test_06_first_success_after_failure_is_baseline():
    rec = {"last_checked_at": NOW - DAY, "seen_links": [], "consecutive_errors": 1}
    assert len(dw.diff_page_links(rec, _links(50), now=NOW)) == 3


def test_06_empty_baseline_then_new_links_all_emitted():
    rec = {"last_checked_at": 0, "seen_links": []}
    assert dw.diff_page_links(rec, [], now=NOW) == []
    assert len(dw.diff_page_links(rec, _links(5), now=NOW + 60)) == 5


# ---- 7
def test_07_full_watchlist_still_renews_existing():
    state = {}
    dw.register_watchlist_candidates(state, [{"url": "https://a.example.test/x"}], now=NOW)
    dw.register_watchlist_candidates(
        state, [{"url": "https://new.example.test/y"}, {"url": "https://a.example.test/x"}], now=NOW + DAY, max_entries=1)
    assert list(state["dynamic_watchlist"]) == ["https://a.example.test/x"]
    assert state["dynamic_watchlist"]["https://a.example.test/x"]["last_signal_at"] == NOW + DAY


@pytest.mark.parametrize("url", ["https://example.test:99999/x", "https://example.test:abc/x", "http://[::1/x"])
def test_07_canonicalize_bad_url(url):
    assert dw.canonicalize_url(url) == ""


def _boom(*a, **k):
    raise OSError("boom")


@pytest.mark.parametrize("which", ["public_check", "robots_check"])
def test_07_poll_check_exception_is_per_entry(which):
    state = {}
    dw.register_watchlist_candidates(state, [{"url": "https://a.example.test/x"}], now=NOW)
    kw = {"public_check": lambda u: True, "robots_check": lambda u: True, which: _boom}
    assert dw.poll_watchlist_due(state, fetch_html=lambda u: "", now=NOW + 1, **kw) == []
    assert state["dynamic_watchlist"]["https://a.example.test/x"]["consecutive_errors"] == 1


@pytest.mark.parametrize("which", ["search_fn", "public_check", "robots_check"])
def test_07_discovery_callbacks_do_not_escape(monkeypatch, which):
    import re
    monkeypatch.setattr(dw, "_EVENT_SIGNAL_RE", re.compile("summit"))
    monkeypatch.setattr(dw, "_match_registry_institution", lambda b: None)
    kw = {"search_fn": lambda q: ["https://unknown-summit.org/a"], "fetch_html": lambda u: "",
          "public_check": lambda u: True, "robots_check": lambda u: True, which: _boom}
    fn = next(f for n, f in vars(dw).items() if callable(f) and not n.startswith("_")
              and "search_fn" in getattr(getattr(f, "__code__", None), "co_varnames", ()))
    assert fn([{"title": "Regional summit announced tomorrow", "desc": ""}], **kw) == []


# ---- 8
def test_08_replay_skips_unknown(monkeypatch, tmp_path, capsys):
    row = {"tid": "t1", "title": "Tin chưa chấm", "src": "s", "status": "passed", "reason": "r"}
    fake = SimpleNamespace(GEMINI_KEY="x", CAMBO_TAG="c", tag_criterion=lambda t: "",
                           ai_relevant=lambda pairs: ([], [("t1", "kw")]))
    monkeypatch.setitem(__import__("sys").modules, "bot", fake)
    monkeypatch.setattr(replay_dec, "old_decisions", lambda text: [row])
    monkeypatch.setattr(replay_dec, "compare", lambda b, rows: ([], rows))
    f = tmp_path / "log"
    f.write_text("x")
    assert replay_dec.main(["x", str(f), "--ai"]) == 0
    assert "giữ→loại" not in capsys.readouterr().out


# ---- 9
FAKE = "A" * 40


@pytest.mark.parametrize("text", [
    f"https://{FAKE}@host.test/x", f"https://h.test/?access_token={FAKE}", f"https://h.test/?auth={FAKE}",
    f"https://h.test/?a=1&sig={FAKE}", f"https://api.telegram.test/bot123456:{FAKE}/sendMessage", f"https://u:p@{FAKE}@host.test/",
])
def test_09_redacts(text):
    assert FAKE not in si.redact_secret_text(text)


def test_09_plain_url_untouched():
    s = "https://h.test/path?page=2 liên hệ a@b.test"
    assert si.redact_secret_text(s) == s


def test_09_domain_field_wins():
    import sources
    dom = next(iter(sources.OFFICIAL_DOMAINS))
    item = {"domain": dom, "link": "https://news.google.test/rss/articles/abc", "title": "x"}
    assert si.classify_content_nature(item) == "official_statement"


# ---- 10
def test_10_summary_counts_items(tmp_path):
    rows = [
        {"stage": "source_stats", "src": "S", "n": 9},
        {"stage": "pre", "status": "passed", "src": "S", "tid": "t1"},
        {"stage": "ai", "status": "dropped", "src": "S", "tid": "t1"},
        {"stage": "pre", "status": "passed", "src": "S", "tid": "t2"},
        {"stage": "send", "status": "sent", "src": "S", "tid": "t2"},
        5, [1],
    ]
    p = tmp_path / "d.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    out = economic_audit.summarize_decisions_jsonl(p)
    assert out["total"] == 4
    assert out["by_source"] == {"S": 2}
    assert out["kept_by_source"] == {"S": 1}


def test_10_long_source_name_matches():
    name = "N" * 60
    out = autonomous_intelligence.score_sources_by_value(
        {"rows": [{"source_id": "id", "source_name": name}]},
        {"by_source": {name[:40]: 4}, "kept_by_source": {name[:40]: 1}})
    assert out[0]["yield_rate"] == 0.25


# ---- 11
def test_11_fts_respects_days(db):
    _article(db, "old", "Funan canal financing", ts=NOW - 400 * DAY)
    assert osint_assistant.OSINTAssistant(db).retrieve_context("Funan canal", days=30, now=NOW)["articles"] == []


def test_11_alias_needs_word_boundary(db, monkeypatch):
    db.conn.execute("PRAGMA foreign_keys=OFF")
    db.conn.execute("INSERT INTO entity_alias(alias, alias_normalized, entity_id) VALUES ('MoD', 'mod', 'e1')")
    import entity_graph
    monkeypatch.setattr(entity_graph, "query_entity_profile", lambda d, a: {"name": a})
    a = osint_assistant.OSINTAssistant(db)
    assert a.retrieve_context("new ai model", now=NOW)["entity_profiles"] == []
    assert a.retrieve_context("what did MoD say", now=NOW)["entity_profiles"]


def test_11_contradictions_filtered_by_query_and_days(db, monkeypatch):
    _claims(db, monkeypatch, [("c1", "asserts", NOW - 2 * DAY, None), ("c2", "denies", NOW - DAY, None)])
    a = osint_assistant.OSINTAssistant(db)
    assert a.retrieve_context("rice exports", now=NOW)["contradictions"] == []
    assert a.retrieve_context("border", now=NOW)["contradictions"]
    assert a.retrieve_context("border", days=1, now=NOW + 30 * DAY)["contradictions"] == []


def test_11_warnings_filtered_by_days(db):
    db.conn.execute("INSERT INTO early_warning_alert(alert_id, level, title, topic, signals_json, evidence_ids_json, confidence, rationale, created_at) "
                    "VALUES ('w', 'Chú ý', 'border', 't', '[]', '[]', 0.5, 'border', ?)", (NOW - 400 * DAY,))
    assert osint_assistant.OSINTAssistant(db).retrieve_context("border", now=NOW)["early_warnings"] == []


# ---- 12
def test_12_failed_pdfs_are_capped():
    calls = []

    def fetch(url):
        calls.append(url)
        raise OSError

    items = [{"link": f"https://example.test/{i}.pdf"} for i in range(30)]
    pdf_intelligence.enrich_pdf_items(items, fetch_bytes=fetch, robots_check=lambda u: True, public_check=lambda u: True, max_items=2)
    assert len(calls) == 6


def test_12_bad_url():
    assert pdf_intelligence.is_pdf_url("http://[::1/a.pdf") is False


# ---- 14
def test_14_sqlite_uri_is_quoted(tmp_path, db):
    p = tmp_path / "a#b%20c.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE article(article_id, canonical_url, original_url, title_original, source_id, source_name, source_family, language, published_at, first_seen_at, ingested_at)")
    c.execute("INSERT INTO article VALUES ('a1', 'https://u@news.example.test:8443/x', '', 'T', 's', 'S', 'f', 'en', NULL, NULL, '2026-12-17T00:00:00+00:00')")
    c.commit()
    c.close()
    assert [r.get("title") for r in ev.read_shadow_articles(p)] == ["T"]
    assert db.sync_from_event_store_v8(p) == 1
    assert db.conn.execute("SELECT domain FROM article").fetchone()[0] == "news.example.test"


def test_14_source_upgraded_to_official(db):
    item = {"title": "a", "link": "https://example.test/1", "source": "S", "domain": "example.test"}
    db.ingest_article({**item, "id": "1"}, source_type="press", now=NOW)
    db.ingest_article({**item, "id": "2"}, source_type="official", now=NOW)
    assert [r[0] for r in db.conn.execute("SELECT source_type FROM source")] == ["official"]
    db.ingest_article({**item, "id": "3"}, source_type="press", now=NOW)
    assert [r[0] for r in db.conn.execute("SELECT source_type FROM source")] == ["official"]


# ---- 15
def test_15_calendar_keeps_ongoing_gdce_window():
    now = datetime(2026, 12, 13, 9, tzinfo=UTC).timestamp()
    out = forward_calendar.build_forward_lookahead({}, now=now, horizon_days=7)
    assert [e["institution_id"] for e in out] == ["KH_GDCE"]


def _xlsx(cells):
    body = "".join(f'<c r="{ref}" t="str"><v>{v}</v></c>' if v is not None else f'<c r="{ref}"/>' for ref, v in cells)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{gdce_stats._M}"><sheetData><row>{body}</row></sheetData></worksheet>')
    return buf.getvalue()


def test_15_gdce_blank_cell_does_not_shift():
    cells = [(f"{c}9", v) for c, v in zip("ABCDEFGHIJK", ["Total:", *range(1, 11)], strict=True)]
    total = gdce_stats.total_row(_xlsx(cells))
    assert total is not None and total["month"] == 3.0
    holed = [(ref, None if ref == "C9" else v) for ref, v in cells] + [("L9", 99)]
    assert gdce_stats.total_row(_xlsx(holed)) is None


@pytest.mark.parametrize(("url", "ok"), [
    (gdce_stats.HOME, True), ("https://evil.test/?u=" + gdce_stats.HOST, False), (f"https://{gdce_stats.HOST}.evil.test/", False),
])
def test_15_gdce_host_match(url, ok):
    assert gdce_stats.is_gdce_stats(url) is ok


def test_15_gdelt_non_json():
    def bad_json():
        raise ValueError("not json")

    resp = SimpleNamespace(raise_for_status=lambda: None, json=bad_json)
    session = SimpleNamespace(get=lambda *a, **k: resp)
    assert global_discovery.fetch_gdelt_articles(session=session) == []


@pytest.mark.parametrize("text", ["reuters:FAKEPW@host:8080", "proxy=ap:FAKEPW@proxy.local", "Reuters:FAKEPW@10.0.0.1"])
def test_15_scrub_is_not_relaxed_for_agency_names(text):
    """Chủ repo chốt 17/12: tên hãng tin không được miễn, vì cùng dạng với user:mật khẩu@máy chủ."""
    assert "FAKEPW" not in userinfo_scrub.strip_userinfo_text(text)


@pytest.mark.parametrize("text", ["Reuters:abc@x.com/private", "https://Reuters:abc@x.com tells", "admin:abc@x.com tells"])
def test_15_scrub_still_strips_credentials(text):
    assert "abc@" not in userinfo_scrub.strip_userinfo_text(text)


@pytest.mark.parametrize("args", [["--min-recall"], ["--min-precision", "abc"]])
def test_15_eval_golden_bad_argv(args):
    assert eval_golden.parse_threshold(args, args[0]) is None


def test_15_eval_golden_good_argv():
    assert eval_golden.parse_threshold(["--min-recall", "0.9"], "--min-recall") == 0.9
    assert eval_golden.parse_threshold([], "--min-recall") == 0.0


def test_15_investigate_missing_fields(tmp_path, capsys):
    p = tmp_path / "d.jsonl"
    p.write_text('{"title": "Cambodia rice"}\n7\n{"stage": "source_stats"}\n', encoding="utf-8")
    assert investigate.main(["x", "rice", str(p)]) == 0
    assert "Cambodia rice" in capsys.readouterr().out
    assert investigate.main(["x", "--stats", str(p)]) == 0

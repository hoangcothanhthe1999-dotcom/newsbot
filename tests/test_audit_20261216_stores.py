"""Audit 2026-12-16 (stores): IntelligenceDB, entity graph, strategic claims, EventStore ledger/shadow/T06/A1.

Mọi DB tạm nằm trong tmp_path. Thông tin đăng nhập chỉ là placeholder "u:p@".
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime

import pytest
from event_store_test_support import open_store
from test_event_store import T06Ledger, _seed_candidate_event, article_record

import entity_graph
import event_intelligence
import event_store_ledger as ledger
import intelligence_db
import intelligence_ingest
import strategic_intelligence
from intelligence_db import IntelligenceDB

CRED = "u:p@"


def _epoch(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


# ---- 1. scrub userinfo trước khi ghi đĩa ----------------------------------------------------------------------
def test_copy_item_scrubs_userinfo_in_every_string_field():
    item = {
        "id": "a1", "title": "Cambodia news", "link": f"https://{CRED}example.org/a",
        "real_link": f"https://{CRED}example.org/real", "desc": f"xem {CRED}example.org/b",
        "discovery": {"via": [f"http://{CRED}proxy.example/x"]}, "ts": 1.0, "unrelated": "dropped",
    }
    copied = intelligence_ingest._copy_item(item)
    blob = json.dumps(copied)
    assert CRED not in blob
    assert copied["link"] == "https://example.org/a" and copied["real_link"] == "https://example.org/real"
    assert "unrelated" not in copied and copied["ts"] == 1.0
    assert item["link"].startswith(f"https://{CRED}")          # bản gốc của bot không bị sửa


def test_ingest_article_scrubs_url_provenance_and_raw_json(tmp_path):
    with IntelligenceDB(tmp_path / "i.db") as db:
        db.ingest_article({
            "id": "a1", "title": "Cambodia exports grow", "link": f"https://{CRED}akp.gov.kh/1",
            "real_link": f"https://{CRED}akp.gov.kh/real", "domain": "akp.gov.kh",
            "published_raw": f"see https://{CRED}akp.gov.kh/x",
        })
        row = db.conn.execute("SELECT canonical_url, provenance_json, raw_json FROM article").fetchone()
    assert row["canonical_url"] == "https://akp.gov.kh/real"
    assert CRED not in row["provenance_json"] and CRED not in row["raw_json"]
    raw = (tmp_path / "i.db").read_bytes()
    assert CRED.encode() not in raw


# ---- 2. rollback khi lỗi giữa chừng ----------------------------------------------------------------------------
def test_ingest_article_rolls_back_on_mid_write_error(tmp_path):
    path = tmp_path / "i.db"
    with IntelligenceDB(path) as db:
        db.conn.execute(
            "CREATE TRIGGER boom BEFORE INSERT ON evidence BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        db.conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="injected"):
            db.ingest_article({"id": "a1", "title": "T", "link": "https://example.org/1", "domain": "example.org"})
        assert not db.conn.in_transaction
        assert db.conn.execute("SELECT COUNT(*) FROM article").fetchone()[0] == 0
        assert db.conn.execute("SELECT COUNT(*) FROM source").fetchone()[0] == 0
        other = sqlite3.connect(path, timeout=0.2)
        try:
            other.execute("BEGIN IMMEDIATE")                    # không còn "database is locked"
            other.rollback()
        finally:
            other.close()


def test_worker_rolls_back_failed_item_so_orphans_are_not_committed(tmp_path, monkeypatch):
    import osint_assistant

    path = tmp_path / "w.db"

    def half_write_then_fail(self, item, *, now=None):
        if item["id"] == "bad":
            self.db.conn.execute(
                "INSERT INTO source(source_id, source_name, domain, source_type, independence_group, updated_at) "
                "VALUES ('src:orphan', 'Orphan', 'orphan.example', 'press', 'g', 0)"
            )
            raise RuntimeError("injected")
        return real(self, item, now=now)

    real = osint_assistant.OSINTPipeline.ingest_item
    monkeypatch.setattr(osint_assistant.OSINTPipeline, "ingest_item", half_write_then_fail)
    intelligence_ingest.reset_totals()
    try:
        assert intelligence_ingest.submit(
            [{"id": "bad", "title": "x", "link": "https://orphan.example/1"},
             {"id": "ok", "title": "Cambodia ADB loan approved", "link": "https://adb.org/1", "domain": "adb.org"}],
            db_path=path,
        )
        assert intelligence_ingest.flush(30)
        other = sqlite3.connect(path, timeout=0.5)
        try:
            other.execute("BEGIN IMMEDIATE")
            other.rollback()
            assert other.execute("SELECT COUNT(*) FROM source WHERE source_id='src:orphan'").fetchone()[0] == 0
            assert other.execute("SELECT COUNT(*) FROM article WHERE article_id='ok'").fetchone()[0] == 1
        finally:
            other.close()
        assert intelligence_ingest.totals()["failed"] == 1
    finally:
        assert intelligence_ingest.shutdown(30)
        intelligence_ingest.reset_totals()


# ---- 3. schema_meta + watermark ---------------------------------------------------------------------------------
def test_schema_version_written_once_and_old_version_not_relabelled(tmp_path, caplog):
    path = tmp_path / "i.db"
    with IntelligenceDB(path) as db:
        assert db._get_meta("schema_version") == str(intelligence_db.SCHEMA_VERSION)
    with IntelligenceDB(path) as db:
        assert db.conn.total_changes == 0                     # mở lại = không ghi gì
    raw = sqlite3.connect(path)
    raw.execute("UPDATE schema_meta SET value='8' WHERE key='schema_version'")
    raw.commit()
    raw.close()
    with caplog.at_level(logging.WARNING, logger="newsbot.intelligence_db"), IntelligenceDB(path) as db:
        assert db._get_meta("schema_version") == "8"
    assert any("schema_version=8" in r.getMessage() for r in caplog.records)


def _seed_v8(path, n):
    with open_store(path) as store:
        for i in range(n):
            store.append("article", article_record(
                f"ART-{i:03d}", canonical_url=f"https://akp.gov.kh/{i}", original_url=f"https://akp.gov.kh/{i}",
                title_original=f"Cambodia story {i}", ingested_at=f"2026-12-0{i + 1}T08:00:00Z",
                content_hash=f"sha256:{i}", text_fingerprint=f"fp-{i}",
            ))


def test_sync_from_event_store_v8_uses_watermark(tmp_path):
    v8 = tmp_path / "v8.db"
    _seed_v8(v8, 3)
    with IntelligenceDB(tmp_path / "i.db") as db:
        assert db.sync_from_event_store_v8(v8, limit=2) == 2
        assert db.sync_from_event_store_v8(v8, limit=2) == 1
        assert db.sync_from_event_store_v8(v8, limit=2) == 0
        ids = {r[0] for r in db.conn.execute("SELECT article_id FROM article")}
    assert ids == {"ART-000", "ART-001", "ART-002"}


# ---- 4. shadow replay đọc đúng cột v8 -----------------------------------------------------------------------
def test_read_shadow_articles_returns_latest_n_in_chronological_order(tmp_path):
    v8 = tmp_path / "v8.db"
    _seed_v8(v8, 3)
    rows = event_intelligence.read_shadow_articles(v8, limit=2)
    assert [r["id"] for r in rows] == ["ART-001", "ART-002"]
    assert rows[0]["title"] == "Cambodia story 1" and rows[0]["domain"] == "akp.gov.kh"
    assert rows[0]["source"] == "Example" and rows[0]["ts"] == _epoch("2026-12-02T08:00:00Z")


def test_read_shadow_articles_logs_sqlite_error(tmp_path, caplog):
    bad = tmp_path / "bad.db"
    con = sqlite3.connect(bad)
    con.execute("CREATE TABLE article (article_id TEXT)")
    con.commit()
    con.close()
    with caplog.at_level(logging.WARNING, logger="newsbot.event_intelligence"):
        assert event_intelligence.read_shadow_articles(bad) == []
    assert any("read_shadow_articles" in r.getMessage() for r in caplog.records)


# ---- 5. khớp alias theo ranh giới từ + ngữ cảnh -------------------------------------------------------------
def _extract(db, title, **extra):
    ing = db.ingest_article({"title": title, "link": "https://example.org/" + str(abs(hash(title))), **extra})
    return entity_graph.extract_entities_and_relations(
        db, {"title": title, **extra}, article_id=ing["article_id"], evidence_id=ing["evidence_id"],
    )


def test_latin_alias_requires_word_boundary(tmp_path):
    with IntelligenceDB(tmp_path / "g.db") as db:
        res = _extract(db, "Cambodia signs cooperation agreement on Indochina heritage")
        ids = {e["entity_id"] for e in res["entities"]}
        assert "ent_china" not in ids and "ent_kh_gov" in ids


def test_short_acronyms_reject_foreign_prefix_suffix_and_missing_context(tmp_path):
    with IntelligenceDB(tmp_path / "g.db") as db:
        us = _extract(db, "US CDC signs cooperation agreement with Thailand on Cambodia border health")
        assert "ent_cdc" not in {e["entity_id"] for e in us["entities"]}
        assert all("ent_cdc" not in (r["src"], r["dst"]) for r in us["relations"])
        nbc = _extract(db, "NBC News: Thailand signed agreement with Cambodia")
        assert "ent_nbc" not in {e["entity_id"] for e in nbc["entities"]}
        no_ctx = _extract(db, "MOD signs cooperation agreement with Thailand")
        assert "ent_mod" not in {e["entity_id"] for e in no_ctx["entities"]}
        assert no_ctx["relations"] == []
        ok = _extract(db, "Cambodia's CDC signs cooperation agreement with Thailand")
        assert "ent_cdc" in {e["entity_id"] for e in ok["entities"]}
        rel_ids = {(r[0], r[1]) for r in db.conn.execute("SELECT src_entity_id, dst_entity_id FROM relation")}
        assert all("ent_nbc" not in pair and "ent_mod" not in pair for pair in rel_ids)


# ---- 6/7. valid_from từ epoch (giờ VN) + claim_fts không trùng ----------------------------------------------
def test_valid_from_uses_vn_date_from_epoch_not_published_raw(tmp_path):
    pub = _epoch("2026-12-09T20:00:00Z")                      # 2026-12-10 03:00 giờ VN
    item = {
        "id": "fin1", "title": "ADB approves loan for Cambodia MEF water project", "link": "https://adb.org/1",
        "domain": "adb.org", "published_raw": "Wed, 09 Dec 2026 20:00:00 +0000", "published_at": pub, "ts": pub,
    }
    assert intelligence_db.item_vn_date(item) == "2026-12-10"
    assert intelligence_db.item_vn_date({"published_raw": "Wed, 09 Dec 2026"}) is None
    with IntelligenceDB(tmp_path / "g.db") as db:
        ing = db.ingest_article(item)
        strategic_intelligence.extract_and_store_claim(
            db, item, article_id=ing["article_id"], evidence_id=ing["evidence_id"], now=pub,
        )
        assert {r[0] for r in db.conn.execute("SELECT valid_from FROM relation")} == {"2026-12-10"}
        assert {r[0] for r in db.conn.execute("SELECT valid_from FROM claim")} == {"2026-12-10"}


def test_reingesting_claim_does_not_duplicate_fts_rows(tmp_path):
    item = {"id": "c1", "title": "Cambodia MFAIC denies border allegations", "link": "https://mfaic.gov.kh/1"}
    with IntelligenceDB(tmp_path / "g.db") as db:
        ing = db.ingest_article(item)
        for _ in range(3):
            strategic_intelligence.extract_and_store_claim(
                db, item, article_id=ing["article_id"], evidence_id=ing["evidence_id"], now=1.0,
            )
        assert db.conn.execute("SELECT COUNT(*) FROM claim").fetchone()[0] == 1
        assert db.conn.execute("SELECT COUNT(*) FROM claim_fts").fetchone()[0] == 1


# ---- 8. ledger: index ledger_seq + FK check theo bảng ----------------------------------------------------------
def test_event_store_has_ledger_seq_indexes_and_batch_lookup_uses_them(tmp_path):
    with open_store(tmp_path / "e.sqlite") as store:
        con = store.connection
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        for table in ("article", "article_identity", "decision_record", "actor", "event_update"):
            assert table + ledger.LEDGER_SEQ_INDEX_SUFFIX in names, table
        plan = " ".join(str(r[3]) for r in con.execute("EXPLAIN QUERY PLAN SELECT * FROM article WHERE ledger_seq=1"))
        assert "article_ledger_seq_idx" in plan


def test_finalize_entry_checks_foreign_keys_per_written_table(tmp_path):
    con = sqlite3.connect(tmp_path / "l.sqlite", timeout=5)
    try:
        ledger.initialize_ledger(con)
        ledger.register_actor(con, actor_id="system-1", actor_type="system", display_label="Synthetic system",
                              created_at="2026-12-05T00:00:00Z")
        con.execute("CREATE TABLE sample_fact (fact_id TEXT PRIMARY KEY, value TEXT NOT NULL, "
                    "ledger_seq INTEGER NOT NULL REFERENCES ledger_entry(ledger_seq))")
        con.commit()
        seen: list[str] = []
        con.set_trace_callback(seen.append)
        ledger.append_batch(
            con, batch_id="B1", entry_type="test", recorded_at="2026-12-05T00:00:00Z", actor_id="system-1",
            objects=[ledger.LedgerObject("sample_fact", "F1")],
            object_table_map={"sample_fact": ("sample_fact", "fact_id")},
            write=lambda db, seq: db.execute("INSERT INTO sample_fact VALUES (?,?,?)", ("F1", "x", seq)),
        )
        con.set_trace_callback(None)
        checks = [s for s in seen if "foreign_key_check" in s]
        assert checks and all("foreign_key_check(" in s for s in checks)
        assert any('"sample_fact"' in s for s in checks)
    finally:
        con.close()


# ---- 9. shadow: worker tự đóng kết nối của nó --------------------------------------------------------------
def test_shadow_shutdown_closes_worker_connections_in_worker_thread(tmp_path, monkeypatch):
    import event_store_shadow_ingest as shadow

    db = tmp_path / "s.db"
    monkeypatch.setenv(shadow.ENV_DB, str(db))
    shadow.reset_totals()
    try:
        assert shadow.submit([{"link": "https://akp.gov.kh/1", "title": "Cambodia story"}],
                             normalize=str.casefold, tracking_keys=())
        assert shadow.flush(30)
        store, _a1 = shadow._open[str(db)]
        assert shadow._owners[str(db)] != threading.get_ident()   # mở bởi luồng worker
        assert shadow.shutdown(30) is True
        assert str(db) not in shadow._open
        with pytest.raises(RuntimeError, match="closed"):        # thật sự đã đóng (trước đây close() lỗi bị nuốt)
            store.connection.execute("SELECT 1")
        # worker vẫn phục vụ tiếp sau khi đóng: phiên mới được mở lại khi cần
        assert shadow.submit([{"link": "https://akp.gov.kh/2", "title": "Cambodia story 2"}],
                             normalize=str.casefold, tracking_keys=())
        assert shadow.flush(30) and shadow.totals()["ingested"] == 2
    finally:
        shadow.close_all()
        shadow.reset_totals()


# ---- 10. T06: cùng một instant viết khác offset = một update ------------------------------------------------
def test_t06_same_instant_with_different_offsets_is_one_update(tmp_path):
    with open_store(tmp_path / "t.sqlite") as store:
        _seed_candidate_event(store, "EVT-001", ("ART-001",))
        t06 = T06Ledger(store)
        actions = []
        for i, eff in enumerate(("2026-12-01T03:00:00Z", "2026-12-01T03:00:00+00:00", "2026-12-01T10:00:00+07:00")):
            actions.append(t06.record_candidate(
                update_id=f"UPD-{i}", review_id=f"REV-{i}", event_id="EVT-001",
                update_type="substantive_update", effective_time=eff, time_precision="instant",
                source_timezone="UTC", fact_delta={"meeting": "completed"}, normalized_fact_delta_hash="x",
                evidence_article_ids=["ART-001"], reported_time="2026-12-01T10:05:00Z",
                created_at="2026-12-01T10:06:00Z", transition_classification="non_transition",
            )["action"])
        assert actions == ["created", "merged_evidence", "merged_evidence"]
        assert [r["effective_time"] for r in store.rows("event_update")] == ["2026-12-01T03:00:00Z"]


# ---- 11. A1 view: last_updated_at theo instant, không theo chuỗi ---------------------------------------------
def test_event_view_last_updated_at_orders_by_instant():
    import event_store_a1_schema as a1

    sql = a1.A1_EVENT_VIEW_SQL
    assert "MAX(decided_at)" not in sql and "julianday(decided_at) DESC" in sql
    con = sqlite3.connect(":memory:")
    try:
        con.execute("CREATE TABLE d(decided_at TEXT)")
        con.executemany("INSERT INTO d VALUES (?)", [("2026-12-07T10:00:00+07:00",), ("2026-12-07T04:00:00Z",)])
        latest = con.execute("SELECT decided_at FROM d ORDER BY julianday(decided_at) DESC, decided_at DESC LIMIT 1")
        assert latest.fetchone()[0] == "2026-12-07T04:00:00Z"
    finally:
        con.close()


"""Hồi quy kiểm toán 17/12/2026, Lô 5: event_store (số mục theo docs/archive/PROMPT_ANTIGRAVITY_LOI_CON_LAI.md)."""
from __future__ import annotations

import inspect
import re
import sqlite3
from datetime import UTC, datetime
from typing import Any

import pytest
from event_store_test_support import TEST_HUMAN, context, open_store, provision
from test_event_store_a1 import T0, article, seed

import event_store as es
import event_store_shadow_ingest as shadow
from event_store import EventStore
from event_store_a1 import A1Ledger
from event_store_audit import audit
from event_store_t06 import T06Ledger
from event_store_text import validate_script
from event_store_transition import TransitionRegistry

LOCAL = "2026-12-07T10:00:00+07:00"
UTC_Z = "2026-12-07T03:00:00Z"
NAIVE = "2026-12-07T10:00:00"


# -- 1: hai tiến trình cùng mở DB trống ---------------------------------------------------------------

def test_01_second_opener_survives_schema_created_between_read_and_lock(tmp_path, monkeypatch):
    path = tmp_path / "race.sqlite"
    real_connect = sqlite3.connect
    fired: list[bool] = []

    class Racing(sqlite3.Connection):
        def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
            if sql == "BEGIN IMMEDIATE" and not fired:
                fired.append(True)
                EventStore(path).close()      # tiến trình kia tạo xong schema đúng ở khe hở
            return super().execute(sql, parameters)

    def connect(database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        if not fired:
            kwargs["factory"] = Racing
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(es.sqlite3, "connect", connect)
    EventStore(path).close()
    assert fired
    with real_connect(path) as raw:
        assert raw.execute("SELECT count(*) FROM schema_meta WHERE key='schema_version'").fetchone()[0] == 1


def test_01_race_with_a_foreign_database_is_still_rejected(tmp_path, monkeypatch):
    path = tmp_path / "foreign.sqlite"
    real_connect = sqlite3.connect
    fired: list[bool] = []

    class Racing(sqlite3.Connection):
        def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
            if sql == "BEGIN IMMEDIATE" and not fired:
                fired.append(True)
                other = real_connect(path)
                other.execute("CREATE TABLE somebody_else(x)")
                other.commit()
                other.close()
            return super().execute(sql, parameters)

    monkeypatch.setattr(es.sqlite3, "connect", lambda db, **kw: real_connect(db, factory=Racing, **kw))
    with pytest.raises(RuntimeError, match="Unversioned non-empty"):
        EventStore(path)
    with real_connect(path) as raw:
        assert [r[0] for r in raw.execute("SELECT name FROM sqlite_master")] == ["somebody_else"]


# -- 2: lỗi một item không hủy lô -------------------------------------------------------------------

def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _item(n: int, **extra: Any) -> dict[str, Any]:
    return {"link": f"https://example.com/{n}", "title": f"title {n}", "source": "S", "lang": "en", **extra}


@pytest.fixture
def shadow_db(tmp_path, monkeypatch):
    shadow.close_all()
    shadow.reset_totals()
    path = tmp_path / "shadow.sqlite"
    monkeypatch.setenv(shadow.ENV_DB, str(path))
    yield path
    shadow.close_all()
    shadow.reset_totals()


def _ingest(items: list[dict[str, Any]]):
    return shadow.shadow_ingest(items, normalize=_norm, tracking_keys=())


def test_02_invalid_language_is_rejected_at_build_time():
    with pytest.raises(ValueError, match="language"):
        shadow.build_rows(_item(1, lang="not_a_tag!"), normalize=_norm, tracking_keys=(), now=T0)


def test_02_invalid_language_skips_only_that_item(shadow_db):
    stats = _ingest([_item(1), _item(2, lang="not_a_tag!"), _item(3)])
    assert stats is not None
    assert (stats.ingested, stats.skipped, stats.failed) == (2, 1, 0)


def test_02_integrity_conflict_counts_as_duplicate_and_batch_continues(shadow_db):
    assert _ingest([_item(0)]) is not None
    row, _ = shadow.build_rows(_item(2), normalize=_norm, tracking_keys=(), now=T0)
    shadow._open[str(shadow_db)][0].append("article", row)      # article có sẵn nhưng thiếu khóa identity
    stats = _ingest([_item(1), _item(2), _item(3)])
    assert stats is not None
    assert (stats.ingested, stats.duplicate, stats.failed) == (2, 1, 0)


@pytest.mark.parametrize("error", [ValueError, TypeError])
def test_02_item_specific_write_error_counts_failed_and_batch_continues(shadow_db, monkeypatch, error):
    real = A1Ledger.ingest_article

    def flaky(self: A1Ledger, *, article: dict[str, Any], identities: list[dict[str, Any]]) -> None:
        if article["title_original"] == "title 2":
            raise error("synthetic")
        real(self, article=article, identities=identities)

    monkeypatch.setattr(A1Ledger, "ingest_article", flaky)
    stats = _ingest([_item(1), _item(2), _item(3)])
    assert stats is not None
    assert (stats.ingested, stats.failed) == (2, 1)
    assert shadow.totals()["failed"] == 1
    assert shadow.totals()["last_failure"] == {"stage": "write", "error": error.__name__}


def test_02_non_unique_integrity_error_is_not_called_a_duplicate(shadow_db, monkeypatch):
    def broken(self: A1Ledger, **_kw: Any) -> None:
        raise sqlite3.IntegrityError("synthetic trigger abort")

    monkeypatch.setattr(A1Ledger, "ingest_article", broken)
    stats = _ingest([_item(1)])
    assert stats is not None
    assert (stats.duplicate, stats.failed) == (0, 1)


def test_02_operational_error_still_aborts_the_batch(shadow_db, monkeypatch):
    calls: list[int] = []

    def locked(self: A1Ledger, **_kw: Any) -> None:
        calls.append(1)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(A1Ledger, "ingest_article", locked)
    assert _ingest([_item(1), _item(2), _item(3)]) is None
    assert calls == [1]


# -- 3: mốc thời gian phải aware, lưu UTC "Z" --------------------------------------------------------

@pytest.fixture
def store(tmp_path):
    with open_store(tmp_path / "s.sqlite") as opened:
        yield opened


def _claim(store: EventStore, claim_id: str, reported_time: str) -> None:
    store.append("claim", {"claim_id": claim_id, "event_id": "EVT-1", "article_id": "ART-1", "subject_id": "ENT-1",
                           "predicate": "p", "object_value": "v", "reported_time": reported_time,
                           "attribution": "a", "verification_status": "unverified"})


def _alias(store: EventStore, alias_id: str, **times: str) -> None:
    store.append("entity_alias", {"alias_id": alias_id, "entity_id": "ENT-1", "alias": alias_id, "language": "en",
                                  "script": "Latn", "source_article_id": "ART-1", "created_at": T0, **times})


@pytest.mark.parametrize("bad", [NAIVE, "2026-12-07", "yesterday"])
def test_03_ingested_at_must_be_aware(store, bad):
    with pytest.raises(ValueError, match="ingested_at"):
        article(store, "ART-BAD", ingested_at=bad)


def test_03_ingested_at_is_stored_in_utc(store):
    article(store, "ART-TZ", ingested_at=LOCAL)
    assert store.connection.execute("SELECT ingested_at FROM article WHERE article_id='ART-TZ'").fetchone()[0] == UTC_Z


def test_03_claim_reported_time(store):
    seed(store)
    with pytest.raises(ValueError, match="reported_time"):
        _claim(store, "CLM-NAIVE", NAIVE)
    _claim(store, "CLM-TZ", LOCAL)
    assert store.connection.execute("SELECT reported_time FROM claim WHERE claim_id='CLM-TZ'").fetchone()[0] == UTC_Z


@pytest.mark.parametrize("field", ["valid_from", "valid_to"])
def test_03_entity_alias_validity_bounds(store, field):
    seed(store)
    with pytest.raises(ValueError, match=field):
        _alias(store, "AL-NAIVE", **{field: NAIVE})
    _alias(store, "AL-TZ", **{field: LOCAL})
    assert store.connection.execute(f"SELECT {field} FROM entity_alias WHERE alias_id='AL-TZ'").fetchone()[0] == UTC_Z


@pytest.mark.parametrize("field", ["valid_from", "valid_to"])
def test_03_alias_decision_validity_bounds(store, field):
    a1 = seed(store)
    _alias(store, "AL-1")

    def decide(value: str) -> None:
        a1.decide("entity_alias_decision", decision_id="AD-1", rationale="r", decided_at=T0,
                  fields={"alias_id": "AL-1", "alias_status": "active", "provenance": "synthetic", field: value})

    with pytest.raises(ValueError, match=field):
        decide(NAIVE)
    decide(LOCAL)
    assert store.connection.execute(f"SELECT {field} FROM entity_alias_decision").fetchone()[0] == UTC_Z


def test_03_a1_fact_timestamps_are_stored_in_utc(store):
    a1 = seed(store)
    a1.record_article_identity(identity_id="I1", article_id="ART-1", identity_type="content_hash", identity_value="h",
                               normalization_version="t", observed_at=LOCAL)
    a1.record_candidate(candidate_record_id="C1", input_article_id="ART-1", candidate_event_id="EVT-1",
                        retrieval_method="m", retrieval_version="1", matching_dimensions={}, score=None,
                        rationale="r", created_at=LOCAL)
    a1.link_claim_evidence(link_id="L1", claim_id="CLM-1", evidence_id="EV-ART-1", created_at=LOCAL, linker_version="t")
    a1.record_assessment(assessment_id="AS1", event_id="EVT-1", summary_of_known_facts="s", uncertainties=[],
                         conflicts=[], confidence_band="low", assessed_at=LOCAL, method_version="t",
                         inputs=[("claim", "CLM-1")])
    db = store.connection
    assert db.execute("SELECT observed_at FROM article_identity WHERE identity_id='I1'").fetchone()[0] == UTC_Z
    assert db.execute("SELECT created_at FROM event_candidate_decision").fetchone()[0] == UTC_Z
    assert db.execute("SELECT created_at FROM claim_evidence_link").fetchone()[0] == UTC_Z
    assert db.execute("SELECT assessed_at FROM assessment").fetchone()[0] == UTC_Z


def test_03_ingest_article_identity_observed_at_is_stored_in_utc(store):
    a1 = A1Ledger(store, actor_id=TEST_HUMAN)
    a1.ingest_article(
        article={"article_id": "A", "original_url": "https://e.test/a", "title_original": "t", "title_normalized": "t",
                 "language": "en", "ingested_at": T0},
        identities=[{"identity_id": "I", "identity_type": "content_hash", "identity_value": "h",
                     "normalization_version": "t", "observed_at": LOCAL}],
    )
    assert store.connection.execute("SELECT observed_at FROM article_identity").fetchone()[0] == UTC_Z


def _candidate(store: EventStore, update_id: str, reported_time: str = T0, effective_time: str = T0,
               precision: str = "instant", zone: str | None = None) -> dict[str, Any]:
    return T06Ledger(store, actor_id=TEST_HUMAN).record_candidate(
        update_id=update_id, review_id="REV-" + update_id, event_id="EVT-1", update_type="substantive_update",
        effective_time=effective_time, time_precision=precision, source_timezone=zone,
        fact_delta={"k": "v"}, normalized_fact_delta_hash="", evidence_article_ids=["ART-1"],
        reported_time=reported_time, created_at=T0, transition_classification="non_transition",
    )


def test_03_t06_candidate_reported_time(store):
    seed(store)
    with pytest.raises(ValueError, match="reported_time"):
        _candidate(store, "U-NAIVE", reported_time=NAIVE)
    _candidate(store, "U-TZ", reported_time=LOCAL)
    assert store.connection.execute("SELECT reported_time FROM event_update").fetchone()[0] == UTC_Z


def test_03_t06_reaction_reported_time(store):
    seed(store)
    ledger = T06Ledger(store, actor_id=TEST_HUMAN)

    def react(value: str) -> None:
        ledger.create_reaction(update_id="R1", event_id="EVT-1", reported_time=value, fact_delta={"s": "deny"},
                               evidence_article_ids=["ART-1"], decided_at=T0)

    with pytest.raises(ValueError, match="reported_time"):
        react(NAIVE)
    react(LOCAL)
    assert store.connection.execute("SELECT reported_time FROM event_update").fetchone()[0] == UTC_Z


def test_03_t06_review_approval_stores_reported_time_in_utc(store):
    seed(store)
    ledger = T06Ledger(store, actor_id=TEST_HUMAN)
    review_id = ledger.submit_review(
        review_id="REV-1", event_id="EVT-1", proposed_update_type="substantive_update", effective_time=None,
        time_precision=None, source_timezone=None, fact_delta={"k": "v"}, normalized_fact_delta_hash="",
        evidence_article_ids=["ART-1"], created_at=T0, transition_classification="non_transition",
        time_issue="other", review_reason="synthetic",
    )
    ledger.decide_review(
        decision_id="RD-1", review_id=review_id, outcome="approved_new", update_id="U-APPROVED",
        resolved_transition_classification="non_transition",
        resolved_effective_time=T0, resolved_time_precision="instant", resolved_source_timezone=None,
        evidence_article_ids=["ART-1"], rationale="ok", decided_at=LOCAL,
    )
    assert store.connection.execute("SELECT reported_time FROM event_update").fetchone()[0] == UTC_Z


def test_03_existing_non_utc_rows_stay_readable_and_untouched(tmp_path):
    path = tmp_path / "old.sqlite"
    with open_store(path) as first:
        article(first, "ART-OLD")
    raw = sqlite3.connect(path, isolation_level=None)
    trigger = raw.execute("SELECT sql FROM sqlite_master WHERE name='article_no_update'").fetchone()[0]
    raw.execute("DROP TRIGGER article_no_update")
    raw.execute("UPDATE article SET ingested_at=? WHERE article_id='ART-OLD'", (NAIVE,))
    raw.execute(trigger)
    raw.close()
    with open_store(path) as again:
        assert again.connection.execute("SELECT ingested_at FROM article").fetchone()[0] == NAIVE


# -- 4: index cho revokes_decision_id -----------------------------------------------------------------

INDEX = "decision_record_revokes"


def _plan(path) -> str:
    with sqlite3.connect(path) as raw:
        return "\n".join(str(r[3]) for r in raw.execute("EXPLAIN QUERY PLAN SELECT * FROM decision_effective"))


def test_04_decision_effective_uses_the_revokes_index(tmp_path):
    path = tmp_path / "i.sqlite"
    EventStore(path).close()
    with sqlite3.connect(path) as raw:
        row = raw.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (INDEX,)).fetchone()
    assert row is not None and "WHERE revokes_decision_id IS NOT NULL" in row[0]
    assert INDEX in _plan(path)


def test_04_existing_database_gets_the_index_on_next_open(tmp_path):
    path = tmp_path / "i.sqlite"
    provision(path)
    with sqlite3.connect(path) as raw:
        raw.execute(f"DROP INDEX IF EXISTS {INDEX}")
    EventStore(path, actor_context=context(TEST_HUMAN)).close()
    with sqlite3.connect(path) as raw:
        assert raw.execute("SELECT count(*) FROM sqlite_master WHERE name=?", (INDEX,)).fetchone()[0] == 1
        assert audit(raw) == []


# -- 5: decided_at phải là dạng julianday() đọc được ---------------------------------------------------

@pytest.mark.parametrize("value", [
    "20261207T100000+0700", "2026-12-07T10:00:00+0700", "2026-12-07T10:00:00+07", "2026-12-07T10:00:00,5+07:00",
    "2026-12-07T10:00:00+07:00:30", "2026-W50-1T10:00:00+07:00",
])
def test_05_decided_at_that_julianday_cannot_read_is_rejected(store, value):
    a1 = seed(store)
    with pytest.raises(ValueError, match="decided_at"):
        a1.decide("event_attribute_decision", decision_id="D1", rationale="r", decided_at=value,
                  fields={"event_id": "EVT-1", "attribute_name": "topic", "attribute_value_json": '"a"'})
    assert store.connection.execute("SELECT count(*) FROM decision_record WHERE decision_id='D1'").fetchone()[0] == 0


@pytest.mark.parametrize("value", [
    T0, LOCAL, "2026-12-07T10:00:00.123456+00:00", "2026-12-07 10:00:00-05:30", "2026-12-07T10:00+07:00",
    datetime(2026, 12, 7, 3, tzinfo=UTC).isoformat(),
])
def test_05_usual_decided_at_formats_are_kept_as_written(store, value):
    a1 = seed(store)
    a1.decide("event_attribute_decision", decision_id="D1", rationale="r", decided_at=value,
              fields={"event_id": "EVT-1", "attribute_name": "topic", "attribute_value_json": '"a"'})
    row = store.connection.execute(
        "SELECT decided_at, julianday(decided_at) FROM decision_record WHERE decision_id='D1'").fetchone()
    assert row[0] == value and row[1] is not None


# -- 6: khóa thời gian day/hour ----------------------------------------------------------------------

@pytest.mark.parametrize(("precision", "first", "second", "stored"), [
    ("day", "2026-12-16", "20261216", "2026-12-16"),
    ("hour", "2026-12-16T10", "20261216T10", "2026-12-16T10"),
])
def test_06_same_day_or_hour_in_two_spellings_is_one_update(store, precision, first, second, stored):
    seed(store)
    assert _candidate(store, "U1", effective_time=first, precision=precision, zone="Asia/Phnom_Penh")["update_id"] == "U1"
    result = _candidate(store, "U2", effective_time=second, precision=precision, zone="Asia/Phnom_Penh")
    assert result == {"action": "merged_evidence", "update_id": "U1"}
    assert [r[0] for r in store.connection.execute("SELECT effective_time FROM event_update")] == [stored]


@pytest.mark.parametrize(("day", "start", "end"), [
    # Havana 2019 (dữ liệu tz lịch sử, ổn định): 10/03 không có 00:00 (nhảy lên 01:00); 03/11 có hai lần 00:00.
    ("2019-03-10", datetime(2019, 3, 10, 5, tzinfo=UTC), datetime(2019, 3, 11, 4, tzinfo=UTC)),
    ("2019-03-09", datetime(2019, 3, 9, 5, tzinfo=UTC), datetime(2019, 3, 10, 5, tzinfo=UTC)),
    ("2019-11-03", datetime(2019, 11, 3, 4, tzinfo=UTC), datetime(2019, 11, 4, 5, tzinfo=UTC)),
    ("2019-11-02", datetime(2019, 11, 2, 4, tzinfo=UTC), datetime(2019, 11, 3, 4, tzinfo=UTC)),
])
def test_06_day_with_dst_change_at_midnight_is_accepted(day, start, end):
    assert T06Ledger._time_interval(day, "day", "America/Havana") == (start, end)


# -- 7: canonical_url ------------------------------------------------------------------------------

def _canon(link: str) -> str:
    return shadow.canonical_url(link, ())


def test_07_path_params_are_kept():
    assert _canon("https://e.test/x;id=1") != _canon("https://e.test/x;id=2")
    assert _canon("https://e.test/x;id=1") == "https://e.test/x;id=1"


@pytest.mark.parametrize(("a", "b"), [
    ("https://e.test/%7Euser/a", "https://e.test/~user/a"),
    ("https://e.test/%e1%9e%80", "https://e.test/%E1%9E%80"),
    ("https://e.test/ក", "https://e.test/%E1%9E%80"),
])
def test_07_equivalent_percent_encodings_match(a, b):
    assert _canon(a) == _canon(b)


@pytest.mark.parametrize(("a", "b"), [
    ("https://e.test/a%2Fb", "https://e.test/a/b"),
    ("https://e.test/a%3Bb", "https://e.test/a;b"),
    ("https://e.test/a%3Fb", "https://e.test/a?b"),
])
def test_07_encoded_reserved_characters_stay_distinct(a, b):
    assert _canon(a) != _canon(b)


@pytest.mark.parametrize("key", ["PHPSESSID", "jsessionid", "sessionid", "session_id"])
def test_07_session_query_keys_are_dropped(key):
    assert _canon(f"https://e.test/a?id=7&{key}=AAA") == "https://e.test/a?id=7"


def test_07_jsessionid_path_param_is_dropped():
    assert _canon("https://e.test/a;jsessionid=AAA?id=7") == "https://e.test/a?id=7"
    assert _canon("https://e.test/a;id=1;JSESSIONID=BBB") == "https://e.test/a;id=1"


def test_07_url_stored_under_the_old_escape_spelling_is_still_a_duplicate(shadow_db):
    link = "https://example.com/%e1%9e%80"
    assert _ingest([_item(0)]) is not None
    row, identities = shadow.build_rows(_item(9, link=link), normalize=_norm, tracking_keys=(), now=T0)
    old = "https://example.com/%e1%9e%80"                       # giá trị mã cũ đã lưu
    row.update(article_id="ART-old", canonical_url=old)
    identities[0].update(identity_id="IDN-U-ART-old", identity_value=old)
    identities[1].update(identity_id="IDN-C-ART-old")
    shadow._open[str(shadow_db)][1].ingest_article(article=row, identities=identities)
    stats = _ingest([_item(9, link=link)])
    assert stats is not None
    assert (stats.ingested, stats.duplicate) == (0, 1)


# -- 8: không đọc cả bảng identity ------------------------------------------------------------------

def test_08_exact_match_path_does_not_scan_all_identities(store, monkeypatch):
    seed(store)
    _candidate(store, "U1")
    seen: list[str] = []
    from event_store_write import ScopedWriteCapability
    real = ScopedWriteCapability.execute

    def spy(self: Any, sql: str, parameters: Any = ()) -> Any:
        seen.append(" ".join(sql.split()))
        return real(self, sql, parameters)

    monkeypatch.setattr(ScopedWriteCapability, "execute", spy)
    assert _candidate(store, "U2")["action"] == "merged_evidence"
    reads = [s for s in seen if s.startswith("SELECT") and "replaces_voided_update_id FROM event_update_t06_identity" in s]
    assert reads and all(" WHERE replaces_voided_update_id IN (" in s for s in reads)


def test_08_no_unfiltered_replacement_lookup_remains():
    source = inspect.getsource(T06Ledger.record_candidate)
    reads = re.findall(r'replaces_voided_update_id FROM event_update_t06_identity"\s*"([^"]*)"', source)
    assert reads == [" WHERE replaces_voided_update_id IN ("] * 2
    assert source.count("replaces_voided_update_id FROM event_update_t06_identity") == 2


# -- 9: script phải có trong registry (UNIQUE của entity_alias giữ nguyên, chờ chủ repo quyết) ----------

@pytest.mark.parametrize("value", ["Abcd", "Xxxx", "Qqqq"])
def test_09_unregistered_script_is_rejected(value):
    with pytest.raises(ValueError, match="ISO 15924"):
        validate_script(value)


@pytest.mark.parametrize("value", ["Khmr", "Thai", "Latn", "Hans", "Hant", "Zyyy"])
def test_09_registered_scripts_are_accepted(value):
    assert validate_script(value) == value


# -- 10 --------------------------------------------------------------------------------------------

def test_10a_assessment_input_ids_do_not_collide_on_colons(store):
    a1 = seed(store)
    for claim_id in ("r:claim:z", "z"):
        _claim(store, claim_id, T0)

    def assess(assessment_id: str, ref: str) -> None:
        a1.record_assessment(assessment_id=assessment_id, event_id="EVT-1", summary_of_known_facts="s", uncertainties=[],
                             conflicts=[], confidence_band="low", assessed_at=T0, method_version="t", inputs=[("claim", ref)])

    assess("AS", "r:claim:z")
    assess("AS:claim:r", "z")
    ids = [r[0] for r in store.connection.execute("SELECT input_id FROM assessment_input")]
    assert len(set(ids)) == 2


def test_10a_input_id_without_colons_is_unchanged(store):
    a1 = seed(store)
    a1.record_assessment(assessment_id="AS1", event_id="EVT-1", summary_of_known_facts="s", uncertainties=[],
                         conflicts=[], confidence_band="low", assessed_at=T0, method_version="t", inputs=[("claim", "CLM-1")])
    assert store.connection.execute("SELECT input_id FROM assessment_input").fetchone()[0] == "AIN:AS1:claim:CLM-1"


@pytest.mark.parametrize(("as_int", "as_float"), [(1, 1.0), (0, -0.0), ({"n": [2]}, {"n": [2.0]})])
def test_10b_state_key_is_the_same_for_equal_json_numbers(store, as_int, as_float):
    seed(store)
    registry = TransitionRegistry(store)
    registry.register_path(path_id="P1", subject_type="entity", canonical_fact_path="count", normalization_version="v1",
                           rationale="r", actor_id=TEST_HUMAN, created_at=T0)

    def key(value: Any) -> str:
        return registry.derive_keys(event_id="EVT-1", path_id="P1", subject_id="ENT-1", state_value=value,
                                    actor_id=TEST_HUMAN, created_at=T0).state_key

    assert key(as_int) == key(as_float)


def test_10b_distinct_values_stay_distinct():
    canon = TransitionRegistry._canonical_json
    assert len({canon(v) for v in (1, 1.5, True, "1")}) == 4


def _force_sqlite_rollback(store: EventStore) -> None:
    store._writer.begin(entry_type="test.auto_rollback")
    row = ("ENT-DUP", "place", "x", T0)
    sql = "INSERT OR ROLLBACK INTO entity(entity_id,entity_type,canonical_name,created_at,ledger_seq) VALUES (?,?,?,?,?)"
    seq = store._writer._ledger_seq_for(None)
    store._writer.execute(sql, (*row, seq))
    with pytest.raises(sqlite3.IntegrityError):
        store._writer.execute(sql, ("ENT-NULL", "place", None, T0, seq))   # NOT NULL + OR ROLLBACK
    assert not store._writer.in_transaction, "SQLite phải tự rollback thì test mới có nghĩa"


def test_10c_rollback_after_sqlite_rolled_back_by_itself_releases_the_coordinator(store):
    _force_sqlite_rollback(store)
    store._writer.rollback_batch()
    assert not store._writer.batch_active
    article(store, "ART-AFTER")
    assert store.count("article") == 1


def test_10c_commit_after_sqlite_rolled_back_by_itself_fails_and_releases(store):
    _force_sqlite_rollback(store)
    with pytest.raises(RuntimeError, match="rolled back by SQLite"):
        store._writer.commit_batch()
    assert not store._writer.batch_active
    assert store.count("entity") == 0
    article(store, "ART-AFTER")
    assert store.count("article") == 1


def test_10d_audit_pragma_count_does_not_grow_with_ledger_entries(tmp_path):
    path = tmp_path / "audit.sqlite"

    def pragmas() -> int:
        seen: list[str] = []
        raw = sqlite3.connect(path)
        raw.set_trace_callback(seen.append)
        try:
            assert audit(raw) == []
        finally:
            raw.close()
        return sum("table_info" in s or "table_xinfo" in s or "foreign_key_list" in s for s in seen)

    with open_store(path) as opened:
        article(opened, "ART-0")
    few = pragmas()
    with open_store(path) as opened:
        for n in range(1, 9):
            article(opened, f"ART-{n}")
    assert pragmas() == few


# ---- token= / access_token= in shadow URLs (Boss approved 2026-12-17) ----
@pytest.mark.parametrize(("link", "expected"), [
    ("https://x.example/a?token=FAKE", "https://x.example/a"),
    ("https://x.example/a?b=2&Access_Token=FAKE&a=%2f", "https://x.example/a?b=2&a=%2f"),
    ("https://x.example/a?%74oken=FAKE&id=1", "https://x.example/a?id=1"),
    ("https://x.example/a?id=1#access_token=FAKE", "https://x.example/a?id=1"),
    ("https://x.example/a?id=1#access_token=FAKE&state=z", "https://x.example/a?id=1#state=z"),
    ("https://x.example/a?tokenizer=1&mytoken=2#top", "https://x.example/a?tokenizer=1&mytoken=2#top"),
    ("https://x.example/a?", "https://x.example/a?"),
])
def test_shadow_original_url_drops_only_token_params(link, expected):
    row, _ = shadow.build_rows({"title": "t", "link": link}, normalize=str.lower, tracking_keys=(),
                               now="2026-12-17T00:00:00Z")
    assert row["original_url"] == expected


def test_shadow_rotating_token_is_one_article_and_never_reaches_the_db(tmp_path):
    path = str(tmp_path / "s.db")
    items = [{"title": "t", "link": f"https://x.example/a?id=1&token=FAKE-ROTATING-{n}"} for n in (1, 2)]
    try:
        stats = shadow.shadow_ingest(items, normalize=str.lower, tracking_keys=(), path=path)
    finally:
        shadow.close_all()
    assert stats is not None and (stats.ingested, stats.duplicate) == (1, 1)
    con = sqlite3.connect(path)
    try:
        assert "FAKE-ROTATING" not in "\n".join(con.iterdump())
    finally:
        con.close()


@pytest.mark.parametrize("stored", [
    "https://x.example/%7ea?id=1&token=FAKE-OLD",   # as main stores it today
    "https://x.example/~a?id=1&token=FAKE-OLD",     # as batch 5 stored it
])
def test_shadow_row_stored_with_a_token_is_not_recorded_again(tmp_path, monkeypatch, stored):
    path = str(tmp_path / "s.db")
    items = [{"title": "t", "link": "https://x.example/%7ea?id=1&token=FAKE-OLD"}]
    try:
        with monkeypatch.context() as m:
            m.setattr(shadow, "canonical_url", lambda *a, **k: stored)
            first = shadow.shadow_ingest(items, normalize=str.lower, tracking_keys=(), path=path)
        again = shadow.shadow_ingest(items, normalize=str.lower, tracking_keys=(), path=path)
    finally:
        shadow.close_all()
    assert first is not None and first.ingested == 1
    assert again is not None and (again.ingested, again.duplicate) == (0, 1)

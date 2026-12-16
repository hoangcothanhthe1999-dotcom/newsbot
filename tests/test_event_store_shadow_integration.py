"""PR219 phase 5: isolated shadow integration of bot filters -> A1 store.

Evidence tier: REAL bot code (bot.pre_decide / norm / detect_lang) on REAL labelled golden titles with SYNTHETIC
links, written to a temporary local SQLite store. Not production data, not the live pipeline, no network, no AI.
"""
from __future__ import annotations

import ast
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import scrub_secret_env
from event_store_shadow import (
    ROOT,
    URL_NORMALIZATION,
    build,
    canonical_url,
    fingerprint,
    golden_items,
    golden_rows,
    ingest,
    orphan_articles,
    synthetic_items,
)
from event_store_test_support import TEST_HUMAN, open_store
from test_trace_item import (
    bot,  # noqa: F401  (fixture: bot.py imported with fake token and temp decisions file)
)

from event_store import ENUM_VALUES
from event_store_a1 import A1Ledger
from event_store_audit import audit

SHADOW_WORKER = str(ROOT / "tests" / "event_store_shadow.py")


def fresh(tmp_path: Path, name: str = "s.db"):
    store = open_store(tmp_path / name)
    return store, A1Ledger(store, actor_id=TEST_HUMAN)


def head(store) -> int:
    return int(store.connection.execute("SELECT last_ledger_seq FROM ledger_clock WHERE clock_id=1").fetchone()[0])


def audit_path(path: Path) -> list[str]:
    connection = sqlite3.connect(path)
    try:
        return audit(connection)
    finally:
        connection.close()


def test_bot_hard_rules_never_contradict_the_golden_labels(bot):  # noqa: F811
    verdicts: dict[tuple[str, object], int] = {}
    for item in golden_items(bot):
        key = (item["_label"], bot.pre_decide(bot.CAMBO_TAG, item))
        verdicts[key] = verdicts.get(key, 0) + 1
    assert verdicts.get(("keep", False), 0) == 0, verdicts   # a wanted item must never be hard-dropped
    assert verdicts.get(("drop", True), 0) == 0, verdicts    # an unwanted item must never be hard-kept
    assert sum(verdicts.values()) == len(golden_rows())


def test_shadow_ingest_keeps_only_what_the_bot_does_not_drop(bot, tmp_path):  # noqa: F811
    items = golden_items(bot)
    store, a1 = fresh(tmp_path)
    stats = ingest(store, a1, bot, items)
    dropped = {i["link"] for i in items if bot.pre_decide(bot.CAMBO_TAG, i) is False}
    assert stats.dropped_upstream == len(dropped) > 0
    assert stats.ingested == len(items) - len(dropped) and stats.duplicate == 0
    stored_urls = {r[0] for r in store.connection.execute("SELECT original_url FROM article")}
    assert stored_urls.isdisjoint(dropped)          # event matching never rescues off-topic material
    assert store.count("article") == stats.ingested
    assert audit_path(tmp_path / "s.db") == []
    assert orphan_articles(store.connection) == []


def test_rerun_is_idempotent_and_burns_no_ledger_sequence(bot, tmp_path):  # noqa: F811
    items = golden_items(bot) + synthetic_items(bot, 40)
    store, a1 = fresh(tmp_path)
    first = ingest(store, a1, bot, items)
    seq, before = head(store), fingerprint(tmp_path / "s.db")
    second = ingest(store, a1, bot, items)
    assert second.ingested == 0 and second.duplicate == first.ingested and second.repaired == 0
    assert head(store) == seq and fingerprint(tmp_path / "s.db") == before
    assert audit_path(tmp_path / "s.db") == []


def test_tracking_parameter_variant_is_recognised_as_the_same_article(bot, tmp_path):  # noqa: F811
    store, a1 = fresh(tmp_path)
    base = synthetic_items(bot, 1)[0]
    variant = {**base, "link": base["link"] + "/?utm_source=fb&fbclid=abc#top"}
    assert canonical_url(bot, variant["link"]) == canonical_url(bot, base["link"])
    ingest(store, a1, bot, [base])
    seq = head(store)
    stats = ingest(store, a1, bot, [variant])
    assert (stats.ingested, stats.duplicate) == (0, 1) and head(store) == seq and store.count("article") == 1


def test_identical_input_order_gives_identical_state_in_two_fresh_stores(bot, tmp_path):  # noqa: F811
    items = golden_items(bot) + synthetic_items(bot, 60)
    prints = []
    for name in ("a.db", "b.db"):
        store, a1 = fresh(tmp_path, name)
        ingest(store, a1, bot, items)
        store.close()
        prints.append(fingerprint(tmp_path / name))
    assert prints[0] == prints[1]


def test_crash_inside_the_single_article_batch_leaves_no_orphan_and_resume_equals_clean_run(bot, tmp_path):  # noqa: F811
    items = synthetic_items(bot, 5)
    store, a1 = fresh(tmp_path)
    writer = store._writer
    original_execute = writer.execute
    calls = {"n": 0}

    def die_on_third_identity(sql, parameters=()):
        if sql.startswith("INSERT INTO article_identity"):
            calls["n"] += 1
            if calls["n"] == 5:  # items 1-2 done (2 identities each); item 3's article row is written, its first identity is not
                raise KeyboardInterrupt("simulated process death between article row and identity rows")
        return original_execute(sql, parameters)

    writer.execute = die_on_third_identity
    with pytest.raises(KeyboardInterrupt):
        ingest(store, a1, bot, items)
    writer.execute = original_execute
    assert orphan_articles(store.connection) == []             # article and identities are ONE batch: nothing half-written
    assert store.count("article") == 2 and audit_path(tmp_path / "s.db") == []
    stats = ingest(store, a1, bot, items)
    assert (stats.ingested, stats.duplicate, stats.repaired) == (3, 2, 0)
    reference, ref_a1 = fresh(tmp_path, "ref.db")
    ingest(reference, ref_a1, bot, items)
    store.close()
    reference.close()
    assert fingerprint(tmp_path / "s.db") == fingerprint(tmp_path / "ref.db")


def test_duplicate_identity_key_rolls_back_the_article_too(bot, tmp_path):  # noqa: F811
    items = synthetic_items(bot, 1)
    store, a1 = fresh(tmp_path)
    article, identities = build(bot, items[0])
    a1.ingest_article(article=article, identities=identities)
    seq = head(store)
    clash = dict(article, article_id="ART-OTHER")
    clash_ids = [dict(i, identity_id=i["identity_id"] + "-X") for i in identities]
    with pytest.raises(sqlite3.IntegrityError):
        a1.ingest_article(article=clash, identities=clash_ids)
    assert store.count("article") == 1 and head(store) == seq and audit_path(tmp_path / "s.db") == []


def test_ingest_article_rejects_bad_input_before_any_batch(bot, tmp_path):  # noqa: F811
    store, a1 = fresh(tmp_path)
    article, identities = build(bot, synthetic_items(bot, 1)[0])
    seq = head(store)
    with pytest.raises(ValueError):
        a1.ingest_article(article=article, identities=[])
    with pytest.raises(ValueError):
        a1.ingest_article(article=article, identities=[dict(identities[0], observed_at="2026-12-07T00:00:01")])
    with pytest.raises(ValueError):
        a1.ingest_article(article=article, identities=[identities[0], dict(identities[1], identity_id=identities[0]["identity_id"])])
    assert store.count("article") == 0 and head(store) == seq


def test_legacy_orphan_article_from_the_old_two_batch_path_is_still_repaired(bot, tmp_path):  # noqa: F811
    items = synthetic_items(bot, 3)
    store, a1 = fresh(tmp_path)
    legacy_article, _ = build(bot, items[1])
    store.append("article", legacy_article)                    # what the old path left behind after a crash
    assert len(orphan_articles(store.connection)) == 1
    stats = ingest(store, a1, bot, items)
    assert (stats.ingested, stats.repaired) == (2, 1)
    assert orphan_articles(store.connection) == [] and store.count("article") == 3


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="SIGKILL is unavailable on this platform")
def test_sigkill_in_the_middle_of_a_run_then_resume_equals_an_uninterrupted_run(bot, tmp_path):  # noqa: F811
    synthetic = 150
    items = golden_items(bot) + synthetic_items(bot, synthetic)
    reference, ref_a1 = fresh(tmp_path, "ref.db")
    ingest(reference, ref_a1, bot, items)
    reference.close()

    victim = tmp_path / "victim.db"
    env = scrub_secret_env(PYTHONDONTWRITEBYTECODE="1")  # không chuyển khoá/token thật
    worker = subprocess.Popen([sys.executable, SHADOW_WORKER, str(victim), str(synthetic)], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, cwd=str(tmp_path), env=env)
    try:
        assert worker.stdout is not None
        for line in worker.stdout:
            if line.strip() == "70":
                worker.send_signal(signal.SIGKILL)
                break
        worker.wait(timeout=30)
    finally:
        if worker.poll() is None:
            worker.kill()
    assert worker.returncode == -signal.SIGKILL

    assert audit_path(victim) == []                            # hard kill left a consistent ledger
    store = open_store(victim)                                  # reopening runs the store's own integrity checks
    a1 = A1Ledger(store, actor_id=TEST_HUMAN)
    partial = store.count("article")
    assert 0 < partial < len(items) - sum(1 for i in items if bot.pre_decide(bot.CAMBO_TAG, i) is False)
    ingest(store, a1, bot, items)
    store.close()
    assert audit_path(victim) == []
    check = sqlite3.connect(victim)
    try:
        assert orphan_articles(check) == []
    finally:
        check.close()
    # same rows; ledger_seq may differ only by the repair batch if the kill hit the window, so compare keys not seqs
    def keys(path):
        c = sqlite3.connect(path)
        try:
            return (sorted(r[0] for r in c.execute("SELECT article_id FROM article")),
                    sorted(r[0] for r in c.execute("SELECT identity_id FROM article_identity")))
        finally:
            c.close()
    assert keys(victim) == keys(tmp_path / "ref.db")


def test_backup_restore_round_trip_then_ingest_continues(bot, tmp_path):  # noqa: F811
    items = golden_items(bot) + synthetic_items(bot, 30)
    store, a1 = fresh(tmp_path, "live.db")
    ingest(store, a1, bot, items[:40])
    store.close()
    backup = tmp_path / "live.db.pre-pr219.bak"
    source = sqlite3.connect(tmp_path / "live.db")
    target = sqlite3.connect(backup)
    try:
        source.backup(target)                                   # same online-safe mechanism as `sqlite3 .backup`
    finally:
        target.close()
        source.close()
    assert fingerprint(backup) == fingerprint(tmp_path / "live.db") and audit_path(backup) == []

    live = open_store(tmp_path / "live.db")
    live_a1 = A1Ledger(live, actor_id=TEST_HUMAN)
    ingest(live, live_a1, bot, items)                           # live drifts past the backup
    live.close()
    assert fingerprint(tmp_path / "live.db") != fingerprint(backup)

    restored = tmp_path / "restored.db"
    restored.write_bytes(backup.read_bytes())                   # rollback = put the backup file back
    assert audit_path(restored) == []
    again = open_store(restored)
    again_a1 = A1Ledger(again, actor_id=TEST_HUMAN)
    stats = ingest(again, again_a1, bot, items)                 # rolled-back store accepts the same feed again
    again.close()
    assert stats.ingested > 0 and audit_path(restored) == []
    assert fingerprint(restored) == fingerprint(tmp_path / "live.db")   # converges to the state it would have had


def test_a_legacy_non_v8_database_is_rejected_without_being_modified(tmp_path):
    legacy = tmp_path / "legacy.db"
    connection = sqlite3.connect(legacy)
    connection.executescript("CREATE TABLE seen(link TEXT PRIMARY KEY, ts REAL); INSERT INTO seen VALUES ('https://a.test/1', 1.0);")
    connection.commit()
    connection.close()
    before = legacy.read_bytes()
    with pytest.raises(RuntimeError, match="Unversioned non-empty EventStore database rejected before DDL"):
        open_store(legacy)
    assert legacy.read_bytes() == before


def test_production_code_does_not_import_the_event_store_and_the_store_does_not_import_bot():
    probe = (
        "import os, sys, tempfile\n"
        "os.environ['TELEGRAM_BOT_TOKEN']='123456:FAKE'\n"
        "os.environ['DECISIONS_FILE']=os.path.join(tempfile.mkdtemp(),'d.jsonl')\n"
        "import bot\n"
        "assert not [m for m in sys.modules if m.startswith('event_store')], 'bot pulled in the event store'\n"
        "for m in [m for m in sys.modules if m == 'bot']: del sys.modules[m]\n"
        "import event_store, event_store_a1, event_store_projection, event_store_audit\n"
        "assert 'bot' not in sys.modules, 'event store pulled in bot'\n"
    )
    done = subprocess.run([sys.executable, "-c", probe], cwd=str(ROOT), capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    # The only sanctioned production touchpoint: bot.shadow_observe imports the default-OFF adapter lazily,
    # inside a function (so the import-time probe above still proves bot does not load the store).
    importers = []
    for path in sorted(ROOT.glob("*.py")):
        if path.name.startswith("event_store"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            top_level = tree.body
            for node in ast.walk(fn):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                if not any(n.split(".")[0].startswith("event_store") for n in names):
                    continue
                lazy_ok = (
                    path.name == "bot.py" and node not in top_level and names == ["event_store_shadow_ingest"]
                )
                if not lazy_ok:
                    importers.append(path.name)
    assert sorted(set(importers)) == []


def test_golden_16_scenarios_use_classifications_the_store_can_represent():
    """CAPABILITY ONLY (no classifier exists): every expected classification is an accepted event_article class."""
    allowed = ENUM_VALUES[("event_article", "classification")]
    expected = set()
    with open(ROOT / "golden" / "event_update_golden_16.jsonl", encoding="utf-8") as handle:
        import json
        expected = {json.loads(line)["expected_classification"] for line in handle if line.strip()}
    assert expected <= allowed, expected - allowed


@pytest.mark.parametrize("count", [1500])
def test_bulk_ingest_completes_and_stays_consistent(bot, tmp_path, count, record_property):  # noqa: F811
    items = synthetic_items(bot, count)
    store, a1 = fresh(tmp_path)
    started = time.perf_counter()
    stats = ingest(store, a1, bot, items)
    elapsed = time.perf_counter() - started
    record_property("articles_per_second", round(stats.ingested / elapsed, 1))
    record_property("db_bytes", (tmp_path / "s.db").stat().st_size)
    print(f"\nBULK {stats.ingested} articles in {elapsed:.1f}s = {stats.ingested / elapsed:.1f}/s, "
          f"db {(tmp_path / 's.db').stat().st_size / 1e6:.2f} MB, ledger head {head(store)}")
    assert stats.ingested == count and elapsed < 300
    assert audit_path(tmp_path / "s.db") == [] and orphan_articles(store.connection) == []
    assert URL_NORMALIZATION and build(bot, items[0])[0]["article_id"].startswith("ART-")

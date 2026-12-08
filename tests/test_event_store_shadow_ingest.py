"""Default-OFF shadow ingest adapter: off is inert, on writes idempotently, failures never propagate."""
from __future__ import annotations

import sqlite3

import pytest

import event_store_shadow_ingest as shadow

ITEMS = [
    {"title": "Cambodia news A", "link": "https://Example.com/a/?utm_source=x&id=1#frag", "source": "S", "lang": "en", "desc": "d"},
    {"title": "Cambodia news B", "link": "https://example.com/b", "source": "S", "lang": "en"},
]
KEYS = ("utm_source",)


def norm(text: str) -> str:
    return " ".join(text.lower().split())


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(shadow.ENV_DB, raising=False)
    yield
    shadow.close_all()


def run(items=ITEMS) -> shadow.ShadowStats:
    stats = shadow.shadow_ingest(items, normalize=norm, tracking_keys=KEYS)
    assert stats is not None
    return stats


def test_off_is_inert(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert shadow.shadow_ingest(ITEMS, normalize=norm, tracking_keys=KEYS) is None
    assert list(tmp_path.iterdir()) == []


def test_on_ingests_then_dedupes(tmp_path, monkeypatch):
    db = tmp_path / "s.db"
    monkeypatch.setenv(shadow.ENV_DB, str(db))
    first = run()
    assert (first.ingested, first.duplicate, first.skipped) == (2, 0, 0)
    second = run()
    assert (second.ingested, second.duplicate) == (0, 2)
    con = sqlite3.connect(db)
    assert con.execute("SELECT count(*) FROM article").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM article_identity").fetchone()[0] == 4
    con.close()


def test_tracking_params_collapse_to_one_article(tmp_path, monkeypatch):
    monkeypatch.setenv(shadow.ENV_DB, str(tmp_path / "s.db"))
    run([ITEMS[0]])
    again = run([{**ITEMS[0], "link": "https://example.com/a?id=1"}])
    assert again.duplicate == 1


def test_bad_item_is_skipped_not_fatal(tmp_path, monkeypatch):
    monkeypatch.setenv(shadow.ENV_DB, str(tmp_path / "s.db"))
    stats = run([{"title": "no link"}, ITEMS[1]])
    assert (stats.skipped, stats.ingested) == (1, 1)


def test_store_failure_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv(shadow.ENV_DB, str(tmp_path / "missing" / "dir" / "s.db"))
    assert shadow.shadow_ingest(ITEMS, normalize=norm, tracking_keys=KEYS) is None


def test_survives_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv(shadow.ENV_DB, str(tmp_path / "s.db"))
    run()
    shadow.close_all()
    assert run().duplicate == 2


def _bot():
    import bot
    return bot


def test_bot_hook_off_does_not_import_adapter(monkeypatch):
    import sys
    sys.modules.pop("event_store_shadow_ingest", None)
    monkeypatch.delenv(shadow.ENV_DB, raising=False)
    _bot().shadow_observe([(ITEMS[0], set())])
    assert "event_store_shadow_ingest" not in sys.modules


def test_bot_hook_on_writes_and_swallows_errors(tmp_path, monkeypatch):
    db = tmp_path / "s.db"
    monkeypatch.setenv(shadow.ENV_DB, str(db))
    bot = _bot()
    bot.shadow_observe([(ITEMS[1], set())])
    import importlib
    assert importlib.import_module("event_store_shadow_ingest").flush(30)   # GD15: writer thread (module as bot sees it)
    assert sqlite3.connect(db).execute("SELECT count(*) FROM article").fetchone()[0] == 1
    monkeypatch.setenv(shadow.ENV_DB, str(tmp_path / "no" / "x.db"))
    bot.shadow_observe([(ITEMS[1], set())])  # must not raise
    bot.shadow_observe([("not-a-dict", set())])  # must not raise

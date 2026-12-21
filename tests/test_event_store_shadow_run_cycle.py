"""PR219 GD11 / F4: ``bot.run_cycle()`` driven through the real shadow hook in an isolated sandbox.

Evidence tier: REAL ``run_cycle`` / ``filter_new`` / ``deliver`` / ``shadow_observe`` / adapter on SYNTHETIC items.
Network (``fetch_many``), AI (no provider keys), Telegram (``send``) and ``time.sleep`` are stubbed; state, decision
log and shadow DB live in a temporary directory. No production database, secret, Telegram or AI is touched.
"""
from __future__ import annotations

import importlib
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ENV_DB = "NEWSBOT_EVENT_STORE_SHADOW_DB"
FEED = "https://feed.example/rss"
TITLES = [
    "Hun Sen opens new bridge across Mekong river",
    "Phnom Penh garment factories report record orders",
    "Angkor Wat visitors increase during dry season",
    "Cambodia rice exports reach new monthly high",
    "Siem Reap airport adds direct flights to Seoul",
    "Kampot pepper growers win geographical award",
]
# Đúng tên biến bot.py đọc (CF cần cả CF_API_TOKEN lẫn CF_ACCOUNT_ID).
AI_KEYS = ("GEMINI_API_KEY", "GEMINI_API_KEYS", "GEMINI_API_KEYS_EXTRA", "GROQ_API_KEY", "CEREBRAS_API_KEY", "OPENROUTER_API_KEY",
           "CF_API_TOKEN", "CF_ACCOUNT_ID")


def shadow() -> Any:
    """The adapter module as the bot sees it right now. Other test files pop it from ``sys.modules``, so a
    module-level import here could be a different object from the one ``bot.shadow_observe`` imports."""
    return importlib.import_module("event_store_shadow_ingest")


def make_item(i: int, now: float, link: str | None = None) -> dict[str, Any]:
    return {
        "id": f"id{i}", "title": TITLES[i], "link": link or f"https://news{i}.example/a/{i}", "desc": f"description {i}",
        "source": "Src", "domain": f"news{i}.example", "ts": int(now) - 60 * (i + 1), "gnews": False, "vn": False,
        "lang": "en",
    }


class Run:
    """One fresh bot module + one ``run_cycle`` with every external edge stubbed and every call recorded."""

    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch, *, db: str | None, chats: tuple[str, ...] = ("1",),
                 items: dict[str, list[int]] | None = None):
        self.tmp = tmp
        tmp.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_abcDEF")
        monkeypatch.setenv("STATE_FILE", str(tmp / "state.json"))
        monkeypatch.setenv("DECISIONS_FILE", str(tmp / "d.jsonl"))
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
        for key in AI_KEYS:
            monkeypatch.delenv(key, raising=False)
        if db is None:
            monkeypatch.delenv(ENV_DB, raising=False)
        else:
            monkeypatch.setenv(ENV_DB, db)
        monkeypatch.chdir(tmp)
        sys.modules.pop("bot", None)
        self.bot = importlib.import_module("bot")
        bot = self.bot
        self.now = time.time()
        self.chats = chats
        self.items = items if items is not None else {cid: [0, 1, 2, 3] for cid in chats}
        self.hook_calls: list[tuple[int, list[str]]] = []
        self.filter_calls: list[tuple[str, list[str], list[str]]] = []
        self.deliver_calls: list[tuple[str, list[str]]] = []
        self.sends: list[tuple[Any, str]] = []

        # --- stubs: network, AI, Telegram, sleep, schedule gates
        # These tests isolate the shadow-store contract; AI behavior is covered by dedicated tests.
        monkeypatch.setattr(bot, "ai_dedupe", lambda entries, _sent, history=(): (entries, []))
        def translate_for_test(items):
            for item in items:
                item["title_vi"] = "Campuchia công bố kế hoạch mới"
            return {item["id"] for item in items}
        monkeypatch.setattr(bot, "translate_titles", translate_for_test)
        monkeypatch.setattr(bot, "fetch_many", lambda urls, prefer_cache=0: {"src:" + FEED: self._feed()})
        monkeypatch.setattr(bot, "should_defer_to_morning", lambda _now: False)
        monkeypatch.setattr(bot, "should_release_morning_queue", lambda _now: False)
        monkeypatch.setattr(bot, "send", lambda to, text, kb=None, silent=False: self._send(to, text))
        monkeypatch.setattr(bot.time, "sleep", lambda _s: None)

        # --- spies that delegate to the real functions
        real_observe, real_filter, real_deliver = bot.shadow_observe, bot.filter_new, bot.deliver

        def observe(entries: list[Any]) -> Any:
            self.hook_calls.append((len(entries), sorted(it["id"] for it, _ in entries)))
            return real_observe(entries)

        def filter_new(cs: dict[str, Any], c: Any, entries: list[Any], now: float) -> Any:
            out = real_filter(cs, c, entries, now)
            self.filter_calls.append((cs["_id"], sorted(it["id"] for it, _ in entries), [it["id"] for it, _ in out]))
            return out

        def deliver(cid: str, cs: Any, c: Any, entries: list[Any], now: float, **kwargs: Any) -> Any:
            self.deliver_calls.append((str(cid), [it["id"] for it, _ in entries]))
            return real_deliver(cid, cs, c, entries, now, **kwargs)

        monkeypatch.setattr(bot, "shadow_observe", observe)
        monkeypatch.setattr(bot, "filter_new", filter_new)
        monkeypatch.setattr(bot, "deliver", deliver)
        for cid in chats:
            cs = bot.chat_state(cid)
            cs.update(keywords=["zzkw"], summary=False, sources=[{"url": FEED, "all": True, "name": "S"}])
        self.cursor = 0

    def _feed(self) -> list[dict[str, Any]]:
        merged: dict[int, dict[str, Any]] = {}
        for ids in self.items.values():
            for i in ids:
                merged[i] = make_item(i, self.now)
        return list(merged.values())

    def _send(self, to: Any, text: str) -> dict[str, int]:
        self.sends.append((to, text))
        return {"message_id": len(self.sends)}

    def cycle(self) -> float:
        """Time of ``run_cycle`` alone (what the bot waits for); then wait for the GD15 writer thread so the test
        can read the DB. The flush is outside the measured time and is skipped when the adapter was never loaded."""
        started = time.monotonic()
        self.bot.run_cycle()
        elapsed = time.monotonic() - started
        mod = sys.modules.get("event_store_shadow_ingest")
        if mod is not None:
            assert mod.flush(30), "shadow writer did not finish"
        return elapsed

    def outcome(self) -> dict[str, Any]:
        """Everything the hook must not influence: filter in/out, delivery lists, send count, sent-state ids."""
        return {
            "filter": sorted(self.filter_calls), "deliver": sorted(self.deliver_calls), "n_sends": len(self.sends),
            "sent": {cid: sorted(self.bot.chat_state(cid)["sent"]) for cid in self.chats},
            "stats_sent": self.bot.SESSION_STATS["sent"],
        }


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(ENV_DB, raising=False)
    shadow().reset_totals()
    yield
    shadow().close_all()
    shadow().reset_totals()
    sys.modules.pop("bot", None)


def rows(db: Path, table: str = "article") -> int:
    con = sqlite3.connect(db)
    try:
        return int(con.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
    finally:
        con.close()


# 1 -------------------------------------------------------------------------------------------------------------
def test_flag_unset_hook_is_inert(tmp_path, monkeypatch):
    for name in [m for m in sys.modules if m.startswith("event_store")]:
        monkeypatch.delitem(sys.modules, name)
    run = Run(tmp_path / "off", monkeypatch, db=None)
    before = sorted(p.name for p in run.tmp.iterdir())
    run.cycle()
    assert run.hook_calls == [(4, ["id0", "id1", "id2", "id3"])]           # hook is reached once, and does nothing
    assert not [m for m in sys.modules if m.startswith("event_store")]       # adapter and store never imported
    new = {p.name for p in run.tmp.iterdir()} - set(before)
    assert not [n for n in new if n.endswith((".db", ".sqlite", ".sqlite3"))] and not (run.tmp / "shadow.db").exists()
    assert run.sends, "the bot still delivered"


# 2 -------------------------------------------------------------------------------------------------------------
def test_flag_set_ingests_candidates_before_filtering(tmp_path, monkeypatch):
    db = tmp_path / "shadow.db"
    run = Run(tmp_path / "on", monkeypatch, db=str(db))
    run.cycle()
    assert rows(db, "article") == 4 and rows(db, "article_identity") == 8
    assert shadow().totals() == {"ingested": 4, "duplicate": 0, "skipped": 0, "failed": 0, "last_failure": None}
    # the hook saw all 4 candidates although the bot's own title filter keeps fewer: shadow observes pre-filter input
    assert run.hook_calls == [(4, ["id0", "id1", "id2", "id3"])]
    assert run.filter_calls and run.filter_calls[0][1] == ["id0", "id1", "id2", "id3"]


# 3 -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["bad_path", "garbage_file", "directory"])
def test_broken_db_does_not_break_the_cycle(tmp_path, monkeypatch, kind, caplog):
    base = Run(tmp_path / "off", monkeypatch, db=None)
    base.cycle()
    if kind == "bad_path":
        target = tmp_path / "no" / "such" / "dir" / "s.db"
    elif kind == "garbage_file":
        target = tmp_path / "garbage.db"
        target.write_bytes(b"this is not a sqlite database" * 50)
    else:
        target = tmp_path / "adir"
        target.mkdir()
    run = Run(tmp_path / "on", monkeypatch, db=str(target))
    with caplog.at_level("INFO"):
        run.cycle()
    assert run.outcome() == base.outcome()
    tot = shadow().totals()
    assert tot["failed"] == 1 and tot["ingested"] == 0 and tot["last_failure"]["stage"] == "open"
    text = caplog.text
    assert "event_store_shadow" in text and str(tmp_path) not in text and "garbage" not in text


# 4 -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["adapter", "ledger"])
def test_adapter_exception_does_not_touch_filter_or_deliver(tmp_path, monkeypatch, where):
    base = Run(tmp_path / "off", monkeypatch, db=None)
    base.cycle()
    run = Run(tmp_path / "on", monkeypatch, db=str(tmp_path / "s.db"))

    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("boom with secret-token-123")

    if where == "adapter":
        monkeypatch.setattr(shadow(), "submit", boom)                 # escapes the adapter: bot's own guard catches it
    else:
        from event_store_a1 import A1Ledger
        monkeypatch.setattr(A1Ledger, "ingest_article", boom)       # raised inside the adapter: adapter catches it
    run.cycle()
    assert run.outcome() == base.outcome()
    assert run.hook_calls == [(4, ["id0", "id1", "id2", "id3"])]
    if where == "ledger":
        tot = shadow().totals()
        assert tot["failed"] == 1 and tot["last_failure"] == {"stage": "write", "error": "RuntimeError"}


def test_hook_survives_a_logging_failure(tmp_path, monkeypatch):
    base = Run(tmp_path / "off", monkeypatch, db=None)
    base.cycle()
    run = Run(tmp_path / "on", monkeypatch, db=str(tmp_path / "no" / "x.db"))

    def bad_log(*_a: Any, **_k: Any) -> None:
        raise OSError("log sink gone")

    monkeypatch.setattr(shadow().log, "warning", bad_log)
    run.cycle()
    assert run.outcome() == base.outcome() and shadow().totals()["failed"] == 1


# 5 -------------------------------------------------------------------------------------------------------------
def test_locked_db_times_out_and_recovers(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow(), "BUSY_TIMEOUT_MS", 250)
    db = tmp_path / "s.db"
    base = Run(tmp_path / "off", monkeypatch, db=None, chats=("1", "2"), items={"1": [0, 1], "2": [2, 3]})
    base.cycle()
    # warm cycle creates the DB and the cached connection (items 0,1,2,3 across two chats)
    warm = Run(tmp_path / "warm", monkeypatch, db=str(db), chats=("1", "2"), items={"1": [0, 1], "2": [2, 3]})
    warm.cycle()
    assert rows(db) == 4
    locker = sqlite3.connect(db, isolation_level=None)
    locker.execute("BEGIN EXCLUSIVE")
    try:
        # same DB, new items so the adapter must write, which blocks on the lock
        locked = Run(tmp_path / "locked", monkeypatch, db=str(db), chats=("1", "2"), items={"1": [4], "2": [5]})
        elapsed = locked.cycle()
    finally:
        locker.execute("ROLLBACK")
        locker.close()
    # Ghi shadow chạy ở luồng nền (GD15) nên run_cycle không chờ khoá; ngưỡng nới rộng (4x) cho máy CI chậm/đang tải,
    # vẫn đủ chặt để bắt trường hợp cycle bị treo chờ khoá EXCLUSIVE (khoá chỉ nhả sau khi cycle trả về).
    assert elapsed < 10.0, f"the cycle must not wait on the locked DB (got {elapsed:.2f}s)"
    assert len(locked.deliver_calls) == 2 and locked.sends                       # the bot delivered anyway
    assert shadow().totals()["failed"] == 2 and rows(db) == 4                      # nothing half written
    # unlocked: next cycle recovers on the same process-wide cache, without duplicates
    again = Run(tmp_path / "again", monkeypatch, db=str(db), chats=("1", "2"), items={"1": [4, 0], "2": [5, 1]})
    again.cycle()
    tot = shadow().totals()
    assert rows(db) == 6 and rows(db, "article_identity") == 12
    # one shared feed => each of the 2 chats observes the whole union: warm 4 new + 4 dup, locked 2 failed calls,
    # recovery 2 new (items 4, 5) + 2 dup (0, 1) for chat 1 and 4 dup for chat 2
    assert (tot["ingested"], tot["duplicate"], tot["failed"]) == (6, 10, 2)


# 6 -------------------------------------------------------------------------------------------------------------
def test_many_chats_call_the_hook_once_each_and_ingest_the_union(tmp_path, monkeypatch):
    db = tmp_path / "s.db"
    chats = ("1", "2", "3")
    items = {"1": [0, 1, 2], "2": [1, 2, 3], "3": [3, 4]}
    run = Run(tmp_path / "on", monkeypatch, db=str(db), chats=chats, items=items)
    # each chat's own feed is the union (one shared source), so every chat sees all 5 distinct items
    run.cycle()
    assert [n for n, _ in run.hook_calls] == [5, 5, 5]                    # one hook call per chat, before its filter_new
    assert len(run.filter_calls) == 3
    assert rows(db) == 5                                                  # union, never double-written
    assert shadow().totals() == {"ingested": 5, "duplicate": 10, "skipped": 0, "failed": 0, "last_failure": None}


# 7 -------------------------------------------------------------------------------------------------------------
def test_filter_and_delivery_identical_with_hook_off_and_on(tmp_path, monkeypatch):
    chats = ("1", "2")
    items = {"1": [0, 1, 2, 3], "2": [0, 1, 4, 5]}
    off = Run(tmp_path / "off", monkeypatch, db=None, chats=chats, items=items)
    off.cycle()
    on = Run(tmp_path / "on", monkeypatch, db=str(tmp_path / "s.db"), chats=chats, items=items)
    on.cycle()
    assert shadow().totals()["ingested"] == 6
    assert on.outcome() == off.outcome()
    assert on.outcome()["n_sends"] > 0 and on.outcome()["filter"]          # the comparison is not vacuous
    # and the persisted bot state is the same (ids sent per chat)
    assert {c: sorted(on.bot.chat_state(c)["sent"]) for c in chats} == {c: sorted(off.bot.chat_state(c)["sent"]) for c in chats}


def test_second_cycle_is_idempotent_and_still_identical(tmp_path, monkeypatch):
    chats = ("1",)
    off = Run(tmp_path / "off", monkeypatch, db=None, chats=chats)
    off.cycle()
    off.cycle()
    on = Run(tmp_path / "on", monkeypatch, db=str(tmp_path / "s.db"), chats=chats)
    on.cycle()
    on.cycle()
    assert on.outcome() == off.outcome()
    assert rows(tmp_path / "s.db") == 4 and shadow().totals()["ingested"] == 4


def test_hook_guard_logs_an_unloadable_adapter_once_not_every_chat(tmp_path, monkeypatch, caplog):
    run = Run(tmp_path / "on", monkeypatch, db=str(tmp_path / "s.db"))
    with monkeypatch.context() as m, caplog.at_level("WARNING", logger="newsbot"):
        m.setitem(sys.modules, "event_store_shadow_ingest", None)               # the import now fails
        for _ in range(5):
            run.bot.shadow_observe([(make_item(0, run.now), set())])
    msgs = [r.getMessage() for r in caplog.records if "event_store_shadow" in r.getMessage()]
    assert len(msgs) == 1 and "ModuleNotFoundError" in msgs[0] and str(tmp_path) not in msgs[0]

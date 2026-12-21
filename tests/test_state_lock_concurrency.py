"""Tests for #8: thread-safe state_lock around queues, save_state snapshot, and getUpdates try-except."""
import datetime as dt
import importlib
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKE_TOKEN = "123456:FAKE-TOKEN_abcDEF"


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    mod.STATE["chats"] = {}
    yield mod
    sys.path.remove(str(ROOT))


def test_concurrent_queue_mutations_and_save_state_no_runtime_error(bot_mod, monkeypatch):
    """Luồng worker sửa pending/translation_pending/ai_review đồng thời với save_state() không gây RuntimeError."""
    cs = bot_mod.chat_state("111")
    now = 1_796_700_000.0
    errors = []
    stop = threading.Event()
    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(0.00005)

    def _fake_drop_irrelevant(entries, held=None):
        if held is not None:
            held.extend((it, tags, True) for it, tags in entries[10:])
        return entries[:10], [it for it, _tags in entries[10:]]

    monkeypatch.setattr(bot_mod, "drop_irrelevant", _fake_drop_irrelevant)
    monkeypatch.setattr(bot_mod, "ai_dedupe", lambda out, _recent, history=(): (out, []))
    monkeypatch.setattr(bot_mod, "recent_titles", lambda _cs: [])

    def _worker_mutations():
        try:
            for i in range(30):
                if stop.is_set():
                    break
                entries = [
                    (
                        {
                            "id": f"k-{i}-{j}",
                            "title": f"Cambodia report {i}-{j}",
                            "link": f"https://example.com/{i}/{j}",
                            "source": "Example",
                            "ts": now - 10,
                            "desc": "",
                        },
                        {"campuchia"},
                    )
                    for j in range(50)
                ]
                bot_mod.queue_deferred_entries(cs, entries, now)
                bot_mod.pending_entries(cs, now + 25 * 3600)
                with bot_mod.state_lock:
                    for j in range(50):
                        cs.setdefault("translation_pending", {})[f"tp-{i}-{j}"] = {
                            "item": {"id": f"tp-{i}-{j}", "title": "T", "ts": now - 10},
                            "tags": ["campuchia"],
                            "queued_at": now - 25 * 3600,
                        }
                bot_mod.restore_translation_pending_entries({}, {"111": {"summary": False}}, now=now)
                bot_mod.filter_new(cs, {"summary": False}, entries, now)
        except Exception as exc:
            errors.append(exc)
        finally:
            stop.set()

    def _main_saver():
        try:
            while not stop.is_set():
                bot_mod.save_state()
        except Exception as exc:
            errors.append(exc)
            stop.set()

    t_worker = threading.Thread(target=_worker_mutations)
    t_saver = threading.Thread(target=_main_saver)
    try:
        t_worker.start()
        t_saver.start()
        t_worker.join(timeout=20)
        stop.set()
        t_saver.join(timeout=20)
    finally:
        sys.setswitchinterval(old_interval)

    assert not t_worker.is_alive() and not t_saver.is_alive()
    assert errors == []


def test_getupdates_loop_recovers_from_exception_and_continues(bot_mod, monkeypatch):
    """Vòng lặp getUpdates trong main() gặp exception thì log và tiếp tục phiên, không dừng sớm."""
    start = dt.datetime(2026, 12, 15, 10, 0, 0, tzinfo=bot_mod.VN_TZ)
    clock = {"now": start.timestamp(), "updates_calls": 0}

    class _FakeDatetime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.fromtimestamp(clock["now"], tz=tz)

    def _fake_tg(method, **kwargs):
        if method == "getMe":
            return {"username": "testbot"}
        if method == "getUpdates":
            clock["updates_calls"] += 1
            if clock["updates_calls"] == 1:
                raise RuntimeError("transient getUpdates failure")
            clock["now"] += 300
            return []
        return {}

    monkeypatch.setattr(bot_mod, "datetime", _FakeDatetime)
    monkeypatch.setattr(bot_mod.time, "time", lambda: clock["now"])
    monkeypatch.setattr(bot_mod, "RUN_MINUTES", 2)
    monkeypatch.setattr(bot_mod, "END_TIME_VN", "")
    monkeypatch.setattr(bot_mod, "tg", _fake_tg)
    monkeypatch.setattr(bot_mod, "save_state", lambda: None)
    monkeypatch.setattr(bot_mod, "setup_profile", lambda: None)
    monkeypatch.setattr(bot_mod, "note_session_start", lambda: None)
    monkeypatch.setattr(bot_mod, "note_session_end", lambda: None)
    monkeypatch.setattr(bot_mod, "log_session_summary", lambda: None)
    monkeypatch.setattr(bot_mod, "ensure_cambodia_preset", lambda: None)
    monkeypatch.setattr(bot_mod, "shadow_shutdown", lambda: None)
    monkeypatch.setattr(bot_mod, "intelligence_shutdown", lambda: None)
    monkeypatch.setattr(bot_mod, "ALL_FEEDS", [])
    monkeypatch.setattr(bot_mod, "LANG_SOURCES", {})
    monkeypatch.setattr(bot_mod, "tg_reader", None)
    monkeypatch.setattr(bot_mod, "worker", lambda: None)
    monkeypatch.setattr(bot_mod, "stop_worker", lambda th, timeout=150: True)

    bot_mod.main()
    assert clock["updates_calls"] >= 2

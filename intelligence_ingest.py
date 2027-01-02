"""Non-blocking background ingest worker for Cambodia OSINT IntelligenceDB.

Enabled only when ``NEWSBOT_INTELLIGENCE_DB`` (or explicit ``db_path``) is set.
Uses a bounded queue and single daemon thread so SQLite persistence and graph/event
extraction never block Telegram polling or message delivery.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from userinfo_scrub import scrub_userinfo_obj

log = logging.getLogger("newsbot.intelligence_ingest")

ENV_DB = "NEWSBOT_INTELLIGENCE_DB"
MAX_PENDING_BATCHES = 32

_state_lock = threading.Lock()
_totals: dict[str, int] = {"ingested": 0, "failed": 0, "dropped_batches": 0}
_last_error: str | None = None
_queue: queue.Queue[tuple[str, list[dict[str, Any]], threading.Event | None]] = queue.Queue(maxsize=MAX_PENDING_BATCHES)
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()
_stop = threading.Event()


def totals() -> dict[str, Any]:
    with _state_lock:
        return {**_totals, "last_error": _last_error, "pending_batches": _queue.qsize()}


def reset_totals() -> None:
    global _last_error
    with _state_lock:
        for k in _totals:
            _totals[k] = 0
        _last_error = None


def _copy_item(it: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id", "title", "desc", "link", "real_link", "domain", "source",
        "source_id", "lang", "official", "ts", "published_at", "published_raw",
        "discovered_at", "time_basis", "period_type", "data_period",
        "monthly_status", "retrieved_at", "discovery", "gnews", "title_vi", "summary",
        "full_text", "pdf_page_count", "pdf_citations", "is_watchlist_primary",
        "source_type", "independence_group",
    )
    # Bỏ 'user:pass@' khỏi mọi chuỗi (kể cả lồng nhau) trước khi bản sao rời bot và được ghi xuống đĩa.
    return scrub_userinfo_obj({k: it[k] for k in keys if k in it})


def _rollback(pipe: Any) -> None:
    try:
        pipe.db.rollback()
    except Exception as exc:
        log.warning("intelligence_ingest: rollback lỗi (%s)", type(exc).__name__)


def _run_worker() -> None:
    import osint_assistant

    pipes: dict[str, osint_assistant.OSINTPipeline] = {}
    try:
        while not _stop.is_set() or not _queue.empty():
            try:
                db_path, batch, done_ev = _queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if db_path == "__FLUSH__":
                    for p in pipes.values():
                        p.run_early_warnings()
                    continue
                pipe = pipes.get(db_path)
                if pipe is None:
                    pipe = osint_assistant.OSINTPipeline(db_path)
                    pipes[db_path] = pipe
                ok_count = 0
                for item in batch:
                    try:
                        pipe.ingest_item(item)
                        ok_count += 1
                    except Exception as exc:
                        # Lỗi giữa chừng: huỷ giao dịch dở dang để không giữ khoá DB và không commit
                        # các dòng mồ côi cùng tin kế tiếp.
                        _rollback(pipe)
                        with _state_lock:
                            _totals["failed"] += 1
                            global _last_error
                            _last_error = type(exc).__name__
                if ok_count:
                    with _state_lock:
                        _totals["ingested"] += ok_count
                    pipe.run_early_warnings()
            except Exception as exc:
                p = pipes.get(db_path)
                if p is not None:
                    _rollback(p)
                with _state_lock:
                    _totals["failed"] += len(batch)
                    _last_error = type(exc).__name__
                log.warning("intelligence_ingest: batch error (%s)", type(exc).__name__)
            finally:
                if done_ev is not None:
                    done_ev.set()
                _queue.task_done()
    finally:
        for p in pipes.values():
            try:
                p.close()
            except Exception:
                pass


def _ensure_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker is not None and _worker.is_alive():
            return
        _stop.clear()
        _worker = threading.Thread(target=_run_worker, name="newsbot-intelligence-ingest", daemon=True)
        _worker.start()


def submit(items: Iterable[dict[str, Any]], *, db_path: str | Path | None = None) -> bool:
    """Copy and enqueue approved items asynchronously. Returns False if disabled or dropped."""
    target = str(db_path or os.environ.get(ENV_DB, "")).strip()
    if not target:
        return False
    batch = [_copy_item(it) for it in items if isinstance(it, dict) and (it.get("title") or it.get("link"))]
    if not batch:
        return False
    _ensure_worker()
    try:
        _queue.put_nowait((target, batch, None))
        return True
    except queue.Full:
        with _state_lock:
            _totals["dropped_batches"] += 1
        return False


def flush(timeout: float = 10.0) -> bool:
    """Wait up to ``timeout`` seconds for currently queued batches to finish."""
    with _worker_lock:
        w = _worker
    if w is None or not w.is_alive():
        return True
    ev = threading.Event()
    try:
        _queue.put(("__FLUSH__", [], ev), timeout=max(0.2, min(2.0, timeout / 2)))
    except queue.Full:
        return False
    return ev.wait(timeout=max(0.1, float(timeout)))


def shutdown(timeout: float = 10.0) -> bool:
    """Drain queued items up to ``timeout`` seconds and stop the background thread."""
    global _worker
    with _worker_lock:
        w = _worker
    if w is None or not w.is_alive():
        return True
    ok = flush(timeout=max(0.5, float(timeout) * 0.7))
    _stop.set()
    w.join(timeout=max(0.5, float(timeout) * 0.3))
    alive = w.is_alive()
    if not alive:
        with _worker_lock:
            _worker = None
    return ok and not alive

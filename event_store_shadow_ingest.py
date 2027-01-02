"""Opt-in shadow ingest of fetched items into the EventStore (PR219 integration, default OFF).

Enabled only when ``NEWSBOT_EVENT_STORE_SHADOW_DB`` names a SQLite file. Unset or empty: nothing is
imported, opened or written. Shadow means write-only observation: the bot never reads from the store, so
its decisions, dedupe state and Telegram output cannot depend on it. Every failure is contained here and
reported to the caller as ``None``; the caller must never let it break a run.

Observability (GD11): every call updates cumulative counters (``totals()``: ingested / duplicate / skipped /
failed) and every failure is logged once per stage and error class per interval (``LOG_INTERVAL_S``), with the
stage and the exception class only: never the message, the path or any item content. Counting and logging are
themselves exception-safe and cannot change what the caller returns.

Scope: article rows plus two identity keys (canonical URL, content hash) per item, written atomically with
``A1Ledger.ingest_article``. No decisions, events or assessments. The database is created and provisioned on
first use (one system bootstrap actor, one ingest actor limited to ``CAP_LEDGER_APPEND``).

Threading (GD15, GD11 finding F5): the bot calls ``submit`` only. It copies the few fields the store needs and puts
them on a bounded queue without ever blocking; one daemon thread drains the queue through ``shadow_ingest``. A
filesystem that stops answering therefore stalls only that thread: the bot keeps fetching, filtering and sending.
While the worker is stuck, new batches fill the queue (``MAX_PENDING_BATCHES``) and further batches are dropped and
counted (``worker_stats()["dropped_batches"]``): shadow is observation only, so losing observations is the safe failure.
``flush`` / ``shutdown`` wait for the queue with a timeout and never wait for a hung write.

Connections are ``sqlite3`` objects bound to the thread that opened them (``check_same_thread``): a cached session
is closed only by its own thread. ``close_all`` / ``shutdown`` therefore hand the worker a close job that the worker
runs itself, and close the calling thread's own sessions directly. The store uses SQLite's default rollback
journal (no WAL), so closing releases the file handles; there is no WAL to checkpoint.
"""
from __future__ import annotations

import hashlib
import logging
import os
import queue
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import (
    parse_qsl,
    quote,
    unquote_plus,
    urlencode,
    urlparse,
    urlsplit,
    urlunparse,
)

log = logging.getLogger("newsbot.event_store_shadow")

ENV_DB = "NEWSBOT_EVENT_STORE_SHADOW_DB"
BUSY_TIMEOUT_MS = 1000     # was the EventStore default of 3000: caps the stall per locked-DB call (see GD11 report F3)
LOG_INTERVAL_S = 300.0     # a repeating failure is logged once per (stage, error class) per interval
BOOTSTRAP_ACTOR = "newsbot:bootstrap"
INGEST_ACTOR = "newsbot:shadow-ingest"
URL_NORMALIZATION = "shadow-url-v1"
CONTENT_NORMALIZATION = "shadow-content-v1"

_lock = threading.Lock()
_open: dict[str, tuple[Any, Any]] = {}
_owners: dict[str, int] = {}   # path -> threading.get_ident() of the thread that opened the cached session
_stats_lock = threading.Lock()
_totals: dict[str, int] = {"ingested": 0, "duplicate": 0, "skipped": 0, "failed": 0}
_last_failure: dict[str, Any] | None = None
_log_seen: dict[tuple[str, str], list[float]] = {}   # (stage, error class) -> [last logged at, suppressed since]
_recovering = False
_clock = time.monotonic


@dataclass
class ShadowStats:
    ingested: int = 0
    duplicate: int = 0
    skipped: int = 0
    failed: int = 0


def totals() -> dict[str, Any]:
    """Cumulative counters since process start (or ``reset_totals``) plus the last failure (stage, class)."""
    with _stats_lock:
        return {**_totals, "last_failure": dict(_last_failure) if _last_failure else None}


def reset_totals() -> None:
    global _last_failure, _recovering
    with _stats_lock:
        for key in _totals:
            _totals[key] = 0
        _last_failure = None
        _recovering = False
        _log_seen.clear()
    with _pending_cv:
        for key in _wstats:
            _wstats[key] = 0


def _count(key: str, n: int = 1) -> None:
    with _stats_lock:
        _totals[key] += n


def _error_name(exc: BaseException) -> str:
    name = type(exc).__name__
    code = getattr(exc, "sqlite_errorname", None)
    return f"{name}/{code}" if isinstance(code, str) else name


def _note(stage: str, reason: str, *, failure: bool) -> None:
    """Rate-limited log line. Never raises and never carries a message, path or item content."""
    global _last_failure, _recovering
    try:
        now = _clock()
        with _stats_lock:
            if failure:
                _last_failure = {"stage": stage, "error": reason}
                _recovering = True
            entry = _log_seen.get((stage, reason))
            if entry is not None and now - entry[0] < LOG_INTERVAL_S:
                entry[1] += 1
                return
            suppressed = int(entry[1]) if entry else 0
            if len(_log_seen) >= 64:
                _log_seen.clear()
            _log_seen[(stage, reason)] = [now, 0]
        log.warning("event_store_shadow: %s ở công đoạn %s (%s)%s", "lỗi" if failure else "bỏ qua", stage, reason,
                    f"; lặp lại {suppressed} lần trong khoảng vừa qua" if suppressed else "")
    except Exception:
        pass


def _summarize(stats: ShadowStats) -> None:
    """One INFO line per completed call (counts only: no path, URL or item content). Never raises."""
    try:
        if stats.ingested or stats.duplicate or stats.skipped:
            log.info("event_store_shadow: phiên xong ingested=%d duplicate=%d skipped=%d",
                     stats.ingested, stats.duplicate, stats.skipped)
    except Exception:
        pass


def _note_recovered() -> None:
    global _recovering
    try:
        with _stats_lock:
            was, _recovering = _recovering, False
        if was:
            log.info("event_store_shadow: đã ghi lại được sau lỗi trước đó")
    except Exception:
        pass


def enabled() -> str | None:
    path = os.environ.get(ENV_DB, "").strip()
    return path or None


_DEFAULT_PORTS = {"http": 80, "https": 443}
_SESSION_KEYS = frozenset({"phpsessid", "jsessionid", "sessionid", "session_id"})
_TOKEN_KEYS = frozenset({"token", "access_token"})
_SESSION_PATH_PARAM = re.compile(r";jsessionid=[^;/]*", re.IGNORECASE)
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


def _normalize_escapes(path: str) -> str:
    """RFC 3986 §6.2.2: decode escaped unreserved characters, upper-case the other escapes, escape non-ASCII.
    Escaped reserved characters (%2F, %3B, %3F, ...) stay escaped."""
    def one(match: re.Match[str]) -> str:
        char = chr(int(match[1], 16))
        return char if char in _UNRESERVED else "%" + match[1].upper()

    return re.sub(r"%([0-9A-Fa-f]{2})", one, re.sub(r"[^\x00-\x7f]+", lambda m: quote(m[0]), path))


def canonical_url(
    link: str, tracking_keys: Iterable[str], *, normalize_escapes: bool = True, keep_tokens: bool = False,
) -> str:
    """Lower-case scheme/host, drop fragment, userinfo, tracking, session and token params and trailing slash; keep a
    non-default port and ``;params``; normalize percent-encoding in the path; sort the remaining query.

    ``normalize_escapes=False`` keeps the path's escapes as written: the spelling rows were stored under before
    escapes were normalized; ``keep_tokens=True`` keeps ``token`` / ``access_token``: the spelling rows were stored
    under before those were dropped. Both are used only for the duplicate lookup."""
    drop = {k.lower() for k in tracking_keys} | _SESSION_KEYS
    if not keep_tokens:
        drop |= _TOKEN_KEYS
    parts = urlsplit(link)          # urlsplit keeps ";params" in the path
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in drop)
    path = _SESSION_PATH_PARAM.sub("", parts.path)
    if normalize_escapes:
        path = _normalize_escapes(path)
    path = path.rstrip("/") or "/"
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"          # IPv6 literal
    port = parts.port               # ValueError on a malformed port: the caller skips the item
    if port is not None and port != _DEFAULT_PORTS.get(scheme):
        host = f"{host}:{port}"     # distinct ports are distinct resources; userinfo is still dropped
    return urlunparse((scheme, host, path, "", urlencode(query), ""))


def strip_userinfo(link: str) -> str:
    """Return ``link`` without ``user:password@`` for storage as ``original_url``.

    Only the userinfo of the authority is removed (up to the last ``@``, so a password containing ``@`` goes too).
    A link without userinfo is returned unchanged, byte for byte; scheme, host, port, path, query and fragment
    of a link with userinfo are kept as written. This does not touch ``canonical_url`` or ``article_id``, which
    already ignore userinfo."""
    netloc = urlsplit(link).netloc
    if "@" not in netloc:
        return link
    bare = netloc.rsplit("@", 1)[1]
    if "//" + netloc in link:
        return link.replace("//" + netloc, "//" + bare, 1)
    return urlsplit(link)._replace(netloc=bare).geturl()   # urlsplit dropped control characters: rebuild


def strip_token_params(link: str) -> str:
    """Return ``link`` without ``token`` / ``access_token`` in its query, fragment, matrix path, or nested URLs.
    The other parameters are kept as written; a link without those tokens is returned unchanged, byte for byte."""
    from urllib.parse import quote, unquote

    def clean_seq(text: str) -> str:
        if not text:
            return text
        tokens = re.split(r"([&;])", text)
        kept: list[tuple[str, str]] = []
        pending_sep = ""
        for tok in tokens:
            if tok in ("&", ";"):
                pending_sep = tok
                continue
            if not tok:
                continue
            k, eq, v = tok.partition("=")
            if unquote_plus(k).lower() in _TOKEN_KEYS:
                pending_sep = ""
                continue
            if eq:
                dec_v = unquote(v)
                if "://" in v:
                    new_v = strip_token_params(strip_userinfo(v))
                    if new_v != v:
                        tok = k + eq + new_v
                elif "://" in dec_v and ("%3a%2f%2f" in v.lower() or "%3f" in v.lower() or "%23" in v.lower()):
                    cleaned_dec = strip_token_params(strip_userinfo(dec_v))
                    if cleaned_dec != dec_v:
                        tok = k + eq + quote(cleaned_dec, safe="")
            kept.append((pending_sep if kept else "", tok))
            pending_sep = ""
        return "".join(sep + part for sep, part in kept)

    def clean_fragment(frag: str) -> str:
        if "?" in frag:
            f_head, f_q, f_qs = frag.partition("?")
            cleaned_qs = clean_seq(f_qs)
            return f_head + ((f_q + cleaned_qs) if cleaned_qs else "")
        return clean_seq(frag)

    def clean_base(b: str) -> str:
        if ";" not in b:
            return b
        head, _, tail = b.partition(";")
        cleaned_tail = clean_seq(tail)
        return head + ((";" + cleaned_tail) if cleaned_tail else "")

    rest, hash_sign, fragment = link.partition("#")
    base, question, query = rest.partition("?")
    new_base = clean_base(base)
    new_query = clean_seq(query)
    new_fragment = clean_fragment(fragment)
    if (new_base, new_query, new_fragment) == (base, query, fragment):
        return link
    if query and not new_query:
        question = ""
    if fragment and not new_fragment:
        hash_sign = ""
    return new_base + question + new_query + hash_sign + new_fragment


def build_rows(
    item: dict[str, Any], *, normalize: Callable[[str], str], tracking_keys: Iterable[str], now: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    link, title = item["link"], item["title"]
    if not isinstance(link, str) or not isinstance(title, str):
        raise TypeError("link/title must be str")
    if not urlparse(link).hostname:
        raise ValueError("link has no host")      # empty / relative links would all collapse into one article
    from event_store_text import validate_language_tag

    language = validate_language_tag(item.get("lang") or "und")   # else the write fails for it on every cycle
    canonical = canonical_url(link, tracking_keys)
    article_id = "ART-" + hashlib.sha1(canonical.encode()).hexdigest()[:16]
    article = {
        "article_id": article_id, "canonical_url": canonical, "original_url": strip_token_params(strip_userinfo(link)),
        "title_original": item["title"], "title_normalized": normalize(item["title"]),
        "source_name": item.get("source"), "language": language, "ingested_at": now,
    }
    content_hash = hashlib.sha256(normalize(item["title"] + "\n" + (item.get("desc") or "")).encode()).hexdigest()
    identities = [
        {"identity_id": "IDN-U-" + article_id, "identity_type": "canonical_url_version", "identity_value": canonical,
         "normalization_version": URL_NORMALIZATION, "observed_at": now},
        {"identity_id": "IDN-C-" + article_id, "identity_type": "content_hash", "identity_value": content_hash,
         "normalization_version": CONTENT_NORMALIZATION, "observed_at": now},
    ]
    return article, identities


def _context(actor_id: str) -> Any:
    from event_store_write import TrustedActorContext

    return TrustedActorContext(actor_id, "newsbot-shadow-service", "service:" + actor_id)


def _provision(path: str, now: str) -> None:
    import event_store_ledger as ledger
    from event_store import EventStore

    boot = EventStore(path, actor_context=_context(BOOTSTRAP_ACTOR), busy_timeout_ms=BUSY_TIMEOUT_MS)
    try:
        if boot.connection.execute("SELECT count(*) FROM actor").fetchone()[0] == 0:
            boot.bootstrap(actor_type="system", display_label="Newsbot shadow bootstrap", created_at=now)
        if boot.connection.execute("SELECT 1 FROM actor WHERE actor_id=?", (INGEST_ACTOR,)).fetchone() is None:
            boot.register_actor(
                actor_id=INGEST_ACTOR, actor_type="system", display_label="Newsbot shadow ingest", created_at=now,
                created_by_actor_id=BOOTSTRAP_ACTOR, capabilities=(ledger.CAP_LEDGER_APPEND,),
            )
    finally:
        boot.close()


def _alive(session: tuple[Any, Any]) -> bool:
    """A cached connection is usable only if it answers a trivial query and holds no stray transaction."""
    try:
        connection = session[0].connection
        connection.execute("SELECT 1").fetchone()
        return not connection.in_transaction
    except Exception:
        return False


def _evict(path: str) -> None:
    """Drop a cached session (caller holds ``_lock``) so the next call rebuilds it.

    Closing releases the SQLite file descriptor even if the connection is mid-transaction (the open transaction
    is rolled back), so a repeated failure does not leak descriptors (GD11 finding F2).
    """
    session = _open.pop(path, None)
    _owners.pop(path, None)
    if session is not None:
        try:
            session[0].close()
        except Exception:
            pass


def _session(path: str, now: str) -> tuple[Any, Any]:
    cached = _open.get(path)
    if cached is not None:
        if _alive(cached):
            return cached
        _evict(path)
    from event_store import EventStore
    from event_store_a1 import A1Ledger

    _provision(path, now)
    store = EventStore(path, actor_context=_context(INGEST_ACTOR), busy_timeout_ms=BUSY_TIMEOUT_MS)
    try:
        session = (store, A1Ledger(store, actor_id=INGEST_ACTOR))
    except BaseException:
        store.close()
        raise
    _open[path] = session
    _owners[path] = threading.get_ident()
    return session


def _close_owned() -> None:
    """Close, in this thread, every cached session this thread opened (caller holds ``_lock``)."""
    me = threading.get_ident()
    for path in [p for p in _open if _owners.get(p) == me]:
        _evict(path)


def close_all(timeout: float = 10.0) -> bool:
    """Close every cached session in the thread that opened it, then empty the cache.

    The worker's sessions are closed by the worker itself (a close job on its queue); the calling thread's own
    sessions directly. Sessions of any other thread cannot be closed from here (``check_same_thread``) and are
    only dropped. False, leaving the worker's sessions untouched, if the worker did not reach the close job
    within ``timeout`` (hung write or full queue)."""
    deadline = time.monotonic() + max(0.0, timeout)
    worker = _worker
    worker_ok = True
    if worker is not None and worker.is_alive() and worker is not threading.current_thread():
        worker_ok = _close_in_worker(timeout)
    if not _lock.acquire(timeout=max(0.0, deadline - time.monotonic())):
        return False
    try:
        _close_owned()
        worker_ident = worker.ident if worker is not None else None
        for path in list(_open):
            if worker_ok or _owners.get(path) != worker_ident:
                _evict(path)
    finally:
        _lock.release()
    return worker_ok


def shadow_ingest(
    items: Iterable[dict[str, Any]], *, normalize: Callable[[str], str], tracking_keys: Iterable[str],
    path: str | None = None,
) -> ShadowStats | None:
    """Write items to the shadow store, synchronously, in the calling thread. None when disabled or on any
    failure; never raises. The bot does not call this directly (it would block on a hung disk): it calls ``submit``.

    ``path`` defaults to the flag's value at call time; the worker passes the value captured at ``submit`` time.
    An error that belongs to one item (ValueError, TypeError, IntegrityError) costs that item only: a UNIQUE conflict
    counts as ``duplicate``, the rest as ``failed``. Any other failure aborts the rest of the batch (counted once in
    ``failed``, logged with its stage); items already committed stay, and a later retry skips them as duplicates. ``ShadowStats`` is returned only for a call that
    ran to the end; ``totals()`` has the cumulative picture including failures.
    """
    path = path or enabled()
    if path is None:
        return None
    stats = ShadowStats()
    stage = "setup"
    try:
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        keys = tuple(tracking_keys)
        with _lock:
            try:
                stage = "open"
                store, a1 = _session(path, now)
                for item in items:
                    stage = "build"
                    try:
                        article, identities = build_rows(item, normalize=normalize, tracking_keys=keys, now=now)
                    except Exception as exc:
                        stats.skipped += 1
                        _count("skipped")
                        _note("build", _error_name(exc), failure=False)
                        continue
                    stage = "lookup"
                    known = store.connection.execute(
                        "SELECT 1 FROM article_identity WHERE identity_type='canonical_url_version' "
                        "AND identity_value IN (?,?,?) AND normalization_version=?",
                        (article["canonical_url"], canonical_url(item["link"], keys, keep_tokens=True),
                         canonical_url(item["link"], keys, normalize_escapes=False, keep_tokens=True),
                         URL_NORMALIZATION),
                    ).fetchone()
                    if known is not None:
                        stats.duplicate += 1
                        _count("duplicate")
                        continue
                    stage = "write"
                    try:
                        a1.ingest_article(article=article, identities=identities)
                    except (ValueError, TypeError, sqlite3.IntegrityError) as exc:
                        if isinstance(exc, sqlite3.IntegrityError) and str(exc).startswith("UNIQUE constraint failed"):
                            stats.duplicate += 1
                            _count("duplicate")
                        else:
                            stats.failed += 1
                            _count("failed")
                            _note("write", _error_name(exc), failure=True)
                        continue
                    stats.ingested += 1
                    _count("ingested")
            except BaseException:
                if path in _open and not _alive(_open[path]):
                    _evict(path)      # closed / broken / mid-transaction connection: rebuilt on the next call
                raise
        if (stats.ingested or stats.duplicate) and not stats.failed:
            _note_recovered()
        _summarize(stats)
        return stats
    except Exception as exc:
        _count("failed")
        _note(stage, _error_name(exc), failure=True)
        return None


# ---- GD15 / F5: dedicated writer thread ------------------------------------------------------------------------
MAX_PENDING_BATCHES = 64   # one batch = one chat's candidates in one cycle; beyond this the worker is clearly stuck
STALL_WARN_S = 60.0        # a batch running longer than this is reported (rate-limited) at the next submit
_ITEM_FIELDS = ("link", "title", "desc", "source", "lang")   # everything build_rows reads, nothing else

_queue: queue.Queue[tuple[str, list[dict[str, Any]], Callable[[str], str], tuple[str, ...]]] = \
    queue.Queue(maxsize=MAX_PENDING_BATCHES)
# Close job: the worker closes the sessions it opened, in its own thread (identity-compared, never written).
_CLOSE_JOB: tuple[str, list[dict[str, Any]], Callable[[str], str], tuple[str, ...]] = ("", [], str, ())
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()
_pending_cv = threading.Condition()   # guards _pending, _busy_since and _wstats
_pending = 0                          # batches accepted and not yet finished (queued + running)
_busy_since: float | None = None
_wstats: dict[str, int] = {"submitted_items": 0, "dropped_items": 0, "dropped_batches": 0, "batches_done": 0}


def worker_stats() -> dict[str, Any]:
    """Queue/worker counters (counts only). ``busy``: a batch is being written right now."""
    with _pending_cv:
        return {"pending": _pending, "busy": _busy_since is not None, **_wstats}


def _snapshot(item: Any) -> dict[str, Any]:
    """Copy the fields the store reads, so the bot may keep mutating its own dict. A non-dict becomes ``{}``,
    which ``build_rows`` rejects (counted as skipped), exactly as before."""
    try:
        return {key: item[key] for key in _ITEM_FIELDS if key in item}
    except Exception:
        return {}


def _process(job: tuple[str, list[dict[str, Any]], Callable[[str], str], tuple[str, ...]]) -> None:
    path, batch, normalize, keys = job
    shadow_ingest(batch, normalize=normalize, tracking_keys=keys, path=path)


def _run() -> None:
    global _pending, _busy_since
    while True:
        job = _queue.get()
        with _pending_cv:
            _busy_since = _clock()
        try:
            if job is _CLOSE_JOB:
                with _lock:
                    _close_owned()
            else:
                _process(job)
        except BaseException as exc:          # shadow_ingest never raises; this guards the loop itself
            _note("worker", _error_name(exc), failure=True)
        finally:
            with _pending_cv:
                _busy_since = None
                _pending -= 1
                if job is not _CLOSE_JOB:
                    _wstats["batches_done"] += 1
                _pending_cv.notify_all()


def _close_in_worker(timeout: float) -> bool:
    """Queue the close job and wait (bounded) until the worker has run it and everything queued before it."""
    global _pending
    with _pending_cv:
        try:
            _queue.put_nowait(_CLOSE_JOB)
        except queue.Full:
            return False
        _pending += 1
    return flush(timeout)


def _ensure_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="newsbot-event-store-shadow", daemon=True)
            _worker.start()


def submit(
    items: Iterable[Any], *, normalize: Callable[[str], str], tracking_keys: Iterable[str],
) -> bool:
    """Hand a batch to the writer thread. Never blocks on I/O and never raises.

    False when the flag is off (nothing imported, opened or started), when the queue is full (batch dropped,
    counted, logged once per interval) or on an unexpected error. ``normalize`` runs in the writer thread, so it
    must be a pure function (the bot passes ``norm``)."""
    global _pending
    path = enabled()
    if path is None:
        return False
    try:
        batch = [_snapshot(item) for item in items]
        if not batch:
            return True
        keys = tuple(tracking_keys)
        _ensure_worker()
        with _pending_cv:
            busy_since = _busy_since
            try:
                _queue.put_nowait((path, batch, normalize, keys))
            except queue.Full:
                _wstats["dropped_items"] += len(batch)
                _wstats["dropped_batches"] += 1
                accepted = False
            else:
                _pending += 1
                _wstats["submitted_items"] += len(batch)
                accepted = True
        if not accepted:
            _note("queue", "Full", failure=True)
        if busy_since is not None and _clock() - busy_since > STALL_WARN_S:
            _note("worker", "Stalled", failure=True)
        return accepted
    except Exception as exc:
        _note("submit", _error_name(exc), failure=True)
        return False


def flush(timeout: float) -> bool:
    """Wait until every accepted batch is written (or failed). False on timeout; never waits longer."""
    deadline = time.monotonic() + max(0.0, timeout)
    with _pending_cv:
        while _pending > 0:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            _pending_cv.wait(remaining)
    return True


def shutdown(timeout: float) -> bool:
    """Bounded exit path: flush, then close the cached connections, each in the thread that opened it (the
    worker closes its own; see ``close_all``). False, with nothing closed, if the worker is still stuck when
    ``timeout`` runs out; the daemon thread then dies with the process."""
    deadline = time.monotonic() + max(0.0, timeout)
    if not flush(timeout):
        return False
    return close_all(max(0.0, deadline - time.monotonic()))

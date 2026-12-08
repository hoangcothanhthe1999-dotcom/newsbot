# PR219 GD15 – F5: shadow writes moved off the bot thread – 2026-12-08

Branch `rnd/pr219-integration-20261208` (draft CI-only PR #273, do not merge). Closes GD11 finding F5, the last
precondition listed for enabling shadow in production.

## Problem (reproduced)
`bot.shadow_observe` called `shadow_ingest` inline in `run_cycle`. With every A1 write blocked for 4 s (simulated
hung filesystem), one real `run_cycle` took **4.05 s**: fetching, filtering and Telegram delivery waited for the
disk. `BUSY_TIMEOUT_MS` only bounds SQLite lock waits, not a hung `read`/`write`/`fsync`.

## Fix
- `event_store_shadow_ingest.submit(items, normalize, tracking_keys)`: copies the five fields the store reads
  (`link, title, desc, source, lang`) and `put_nowait`s one batch on a bounded queue (`MAX_PENDING_BATCHES` = 64).
  Never blocks, never raises. Flag off: returns False, imports and starts nothing.
- One daemon thread `newsbot-event-store-shadow` drains the queue in order through the unchanged `shadow_ingest`
  (now takes `path=` captured at submit time). The loop survives any exception.
- Full queue: batch dropped, counted (`worker_stats()`), WARNING `queue (Full)` once per 5 min. Batch running
  > 60 s: WARNING `worker (Stalled)` at the next submit. Logs carry stage and class only.
- `flush(timeout)`, `shutdown(timeout)`: bounded waits; `shutdown` closes connections (WAL checkpoint) only if
  the writer is idle, else returns False and the daemon thread dies with the process.
- `bot.py` (2 small edits, inside the existing default-OFF hook): `shadow_observe` calls `submit`;
  new `shadow_shutdown(10)` called at the end of `main()`'s `finally`, after `save_state()`. It does not import
  the adapter when the session never used it.

## Tests
`tests/test_gd15_f5_shadow_worker.py`, 8 tests, all FAIL on pre-GD15 code (`run_cycle` waited the full 30 s
hang) and PASS now: cycle < 5 s with a hung write and identical filter/deliver/sent outcome; nothing lost after
the disk returns; queue bound + counted drops + one log line; stall warning; bounded `shutdown` and
`bot.shadow_shutdown`; item snapshot (later mutation of the bot's dict cannot leak in); bad items / flag off;
worker survives an exception. Existing hook tests now `flush` after `run_cycle` (outside the timed part).

Results (sandbox, Python 3.13): full suite **1604 passed, 6 failed** (the same 6 DNS-only failures as before);
the 6 shadow test files 8 runs in a row, 101/101 each; ruff 0.16.9 and pyright 1.1.414 clean.

## Limits
- The hang is simulated (a write blocked on an Event); a real stuck NFS/disk was not produced.
- Observations still queued at exit (max 10 s wait) or dropped while the queue is full are lost. Shadow is
  observation-only, so this is the chosen failure mode; the drop counters make it visible.
- Production unchanged: flag still OFF by default, no workflow, Telegram config or data touched.

## Rollback
`git revert` the GD15 commit. No data format change.

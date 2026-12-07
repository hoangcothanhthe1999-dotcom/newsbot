# PR219 follow-up: shadow ingest hook, backup and migration plan (2026-12-07)

## What this adds
- `event_store_shadow_ingest.py`: write-only adapter. Active only when `NEWSBOT_EVENT_STORE_SHADOW_DB` is set.
- `bot.shadow_observe(...)`: one call before `filter_new` per chat. Flag unset: returns at once, imports nothing.
- Adapter errors never reach the bot (the adapter returns `None`; the hook swallows anything that still escapes), and the
  bot never reads from the store. Since GD11 a failure is *counted and logged*, not silent: see "Monitoring" below.

## What it does NOT do
Flag is not set anywhere (no workflow/secret changed). No deploy. No production DB touched. It stores articles and
two identity keys only: no decisions, events or assessments. Golden-16 replay, AI-filter step and real-news
verification remain unverified.

## Before enabling (Boss decision)
1. Persistence: GitHub Actions runners are ephemeral; choose where the SQLite file lives (artifact/cache/branch/host).
   Until decided, enabling it would only produce a throwaway DB.
2. Backup: before each run that writes, take a consistent copy (`sqlite3 db ".backup 'b.db'"`, or without the CLI:
   `src = sqlite3.connect(db); dst = sqlite3.connect('b.db'); src.backup(dst)`); keep last N.
3. Migration: the adapter creates schema v8 on a NEW file only. Never point it at an existing production file.
4. Enable on a test chat first. `article` rows count *candidates seen before filtering* (items later dropped as
   duplicate or off-topic are included), so they are NOT the bot's sent count; compare with `totals()` instead.

## Rollback
Unset `NEWSBOT_EVENT_STORE_SHADOW_DB` (no code change; takes effect on the next process start, a running process keeps its cached connection). The shadow DB can be deleted; the bot does not depend on it.


## Monitoring (GD11)
- `event_store_shadow_ingest.totals()` returns cumulative `ingested`, `duplicate`, `skipped`, `failed` plus `last_failure`
  (`{"stage", "error"}`). `failed` counts failed calls (a failure aborts the rest of that batch; committed items stay and a
  retry sees them as duplicates). `skipped` counts items with no usable link/title.
- Logger `newsbot.event_store_shadow`: one WARNING per (stage, error class) per 5 minutes with a repeat count, stage in
  `open | build | lookup | write`. Only the stage and the exception class are logged: never a path, message or item content.
  One INFO line when writing works again after a failure.
- A cached connection that is closed, broken, owned by another thread or stuck in a transaction is dropped and rebuilt on
  the next call.
- Lock wait: the shadow connections wait at most `BUSY_TIMEOUT_MS` (1000 ms; was 3000 ms) for a locked DB, per chat per
  cycle. This is SQLite's lock timeout only; it does not guard against a hung filesystem (no watchdog exists for that).

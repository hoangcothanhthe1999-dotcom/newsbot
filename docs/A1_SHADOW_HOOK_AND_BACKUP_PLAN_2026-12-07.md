# PR219 follow-up: shadow ingest hook, backup and migration plan (2026-12-07)

## What this adds
- `event_store_shadow_ingest.py`: write-only adapter. Active only when `NEWSBOT_EVENT_STORE_SHADOW_DB` is set.
- `bot.shadow_observe(...)`: one call before `filter_new` per chat. Flag unset: returns at once, imports nothing.
- All adapter errors are swallowed (logged as a warning); the bot never reads from the store.

## What it does NOT do
Flag is not set anywhere (no workflow/secret changed). No deploy. No production DB touched. It stores articles and
two identity keys only: no decisions, events or assessments. Golden-16 replay, AI-filter step and real-news
verification remain unverified.

## Before enabling (Boss decision)
1. Persistence: GitHub Actions runners are ephemeral; choose where the SQLite file lives (artifact/cache/branch/host).
   Until decided, enabling it would only produce a throwaway DB.
2. Backup: copy the DB file (`sqlite3 db ".backup 'b.db'"`) before each run that writes; keep last N.
3. Migration: the adapter creates schema v8 on a NEW file only. Never point it at an existing production file.
4. Enable on a test chat first; compare `article` counts with bot sent-count.

## Rollback
Unset `NEWSBOT_EVENT_STORE_SHADOW_DB` (instant, no code change). The shadow DB can be deleted; the bot does not depend on it.

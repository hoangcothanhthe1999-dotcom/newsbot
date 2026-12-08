# PR219 phase 5 — isolated shadow integration (2026-12-07)

Branch `claude/pr219-a1-integration`. Evidence tier: **real bot filter code + real labelled golden titles + synthetic links/items → temporary local SQLite v8**. No production DB, state file, Telegram, network, AI provider or workflow was touched; `bot.py` is imported read-only with a fake token and a throw-away decisions file.

## What was run (`tests/event_store_shadow.py`, `tests/test_event_store_shadow_integration.py`, 12 tests, all pass)
| Check | Result |
|---|---|
| `bot.pre_decide` on 40 golden/holdout titles vs labels | 0 contradictions (7 keep→True, 9 drop→False; 24 undecided by hard rules = need AI, not run) |
| Items the bot drops never reach the store | pass |
| Rerun of the same feed | 0 new rows, ledger head unchanged, state hash equal |
| URL with `utm_*`/`fbclid`/fragment variant | recognised as the same article via `canonical_url_version` identity |
| Same input order into two fresh stores | identical state hash |
| Real `SIGKILL` of a worker mid-run, then resume | ledger audit clean after the kill; resume converges to the uninterrupted run (same article/identity keys) |
| Backup (`sqlite3` backup API) → live drifts → restore file → resume | converges to the state the live DB reached; audit clean |
| Non-v8 SQLite file | rejected before DDL, file bytes unchanged |
| Import isolation | (superseded by GD11: `bot.shadow_observe` lazily imports `event_store_shadow_ingest` only when `NEWSBOT_EVENT_STORE_SHADOW_DB` is set; default OFF, never raises. The store itself does not import `bot`) |
| Golden-16 | capability check only (expected classes are representable); replay NOT run |
| Mutation check | disabling the dedupe step turns 3 tests red |

Throughput in the sandbox: 1500 synthetic articles in ~29 s (~52/s), DB 4.3 MB, ledger head 4502. Sandbox disk behaviour ≠ production disk; use for order of magnitude only.

## Findings
1. **Article and its identity keys are separate ledger batches.** `EventStore.append("article")` and `A1Ledger.record_article_identity` each open their own batch, and A1 refuses to join an external transaction, so one ingest = 3 ledger entries (article + 2 identities) and a death between them leaves an article with no identity (reproduced by failure injection; the ledger itself stays consistent and `audit()` is clean). Mitigation in the harness: the ingest re-run detects the article already present and only writes the missing identities (`repaired`). Proper fix (not done here, touches the core append path): an atomic `A1Ledger.record_article` that inserts the article and identities in one scoped batch. Decision for Boss.
2. `audit()` does not flag articles without identity, because the legacy generic `append("article")` legitimately creates them; the harness exposes `orphan_articles()` instead.
3. Ledger growth: 3 entries per ingested article.
4. Ruff 0.17.x reports 25 style findings on files outside this PR's changes; the pinned 0.16.9 used by the project reports none.

## Not verified (explicit limits)
- No live feed, no production state/DB copy, the store is wired into `bot.py` only through the opt-in shadow hook (default OFF, see GD11 report); enabling it in production needs Boss approval.
- AI-dependent filter stages and Golden-16 classifier replay.
- Real-disk durability/performance, multi-day volume, and v7→v8 migration (none exists).
- G Chrome / C independent review of the final SHA.

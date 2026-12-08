# PR219 GD17 – Review of `bot.py` + `userinfo_scrub.py` before merge – 2026-12-08

Scope: everything in RC1 that runs even with shadow OFF (`bot.py` diff vs `main` 1a1ce11, `userinfo_scrub.py`).
Method: line-by-line read, adversarial inputs, profiling, differential fuzzing. Reviewer: C (Opus). Not a second
person: the fixes reviewed are C's own, so this is a fresh adversarial pass, not an independent human review.

## Findings
| ID | Sev | Finding | Status |
|---|---|---|---|
| R17-1 | **High** | Credential leak + text corruption. `_strip_userinfo` removed scheme spans and schemeless spans as two separately ordered groups; a schemeless `user:pass@host` before a `scheme://user:pass@host` in the same string shifted indices: `"user:secretpw@a.com see https://bob:hunter2@b.com/x"` gave `"a.com see https://bob:hunter2@b."`. Hits 1.4% of random fuzz strings. Missed by GD13-C..F audits. | **FIXED**: spans sorted by position, overlaps merged, removed right to left |
| R17-2 | Medium | O(n²) scan (DoS). 18 KB of `http://a@` took 16 s; every RSS title, log line, `state.json` and `decisions.jsonl` value goes through it, so one hostile feed title could stall the bot. Causes: `_SCHEME.finditer` retries on long `[a-z0-9+.-]` runs, per-scheme rescans to the token end, `_host_at`/IDNA repeated per '@'. | **FIXED**: per-call index of '@', ':' and token ends; each '@' host-checked once per mode; first valid '@' by bisect; scheme matches found from each `://`. 18 KB: 16 s -> 29 ms; 180 KB: 0.45 s |
| R17-3 | Low | A schemeless `u:p@host` placed after a scheme URL in the same token (no whitespace, e.g. `...com;g:h@i.com`) is not removed (treated as part of the URL). Pre-existing design, contrived input. | OPEN (documented) |
| R17-4 | Low | A per-chat source whose URL carries `user:pass@` would lose the credentials at the next save/load (state is scrubbed), so a Basic-Auth feed would start failing. No code path lets users add such a source (only manual `state.json` edits). Chosen: never persist secrets. | ACCEPTED (documented) |
| R17-5 | Info | `save_state` scrubs the whole state under `state_lock`: about 120 ms on a 6.4 MB synthetic state. | ACCEPTED, re-measure on real state |

No other defect found in the `bot.py` diff. Checked: every `_sk()` key lookup and write uses the same normalisation
(health, resolved, pg, pg_sig, source health); item ids are SHA-1 of the in-memory link (unchanged, so dedup and
`sent` are not affected); scrub happens before truncation everywhere; the log formatter cannot raise;
the trace worker uses a per-call report (thread-safe); the shadow hook and `shadow_shutdown` are inert when the flag is unset.

## Proof
- Exact-equivalence: the reference is the original algorithm with ONLY the R17-1 fix. Random strings from 60 risky
  fragments: 240,000 short + 75,000 long strings, **0 differences** with the optimised version. Same corpus vs
  the unfixed code: 287 of 20,000 differ (fuzzer reaches R17-1).
- `tests/test_gd17_scrub_review.py` (20 tests): 10 fail on the old module (leak cases; hostile input times out at
  60 s in a subprocess), all pass now. All 296 earlier userinfo tests pass unchanged.
- Full suite (sandbox): 1626 passed, 6 failed (the known DNS-only 6). ruff, pyright clean.

## Rollback
`git revert` the GD17 commit (returns to RC1 behaviour, including R17-1).

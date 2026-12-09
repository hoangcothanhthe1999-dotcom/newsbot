# Cambodia development-finance coverage fix — 2026-12-09

## Production evidence

Inspected GitHub Actions NewsBot runs and job logs on 2026-12-09.

- Run #198 (job 147981760820; 09:00–14:50 Vietnam time): ADB's official $30 million Siem Reap financing item was collected from the ADB/px:ADB route but logged as `age/dropped/too_old`. The ADB source exposes a date-only publication label, which was interpreted at 00:00 and exceeded the 6-hour freshness window. Multiple Cambodian publishers also carried the same story. Several copies were sent to relevance evaluation, but AI unavailability caused `ai_unavailable_strict_drop` decisions; the persistent AI-review path was later able to retry.
- Run #199 (job 148137899132; through 15:50 Vietnam time): the DAP News version passed relevance and was actually sent (`send|sent|sent`). Other copies were deduplicated against that sent story. This establishes that the event was not permanently absent from the bot; delivery was delayed until the next successful AI evaluation.
- Run #200 (job 148169428349): further copies were correctly suppressed as duplicates. Google News requests for ADB queries were blocked by robots.txt at `news.google.com`; the direct ADB page also showed a robots/HTTP 403 health failure, while `px:ADB` returned six items.

## Root cause

The immediate delay was not simply a missing ADB keyword. It was the combination of:

1. ADB's date-only timestamp being treated as midnight and rejected by the 6-hour freshness gate.
2. AI-provider unavailability making relevant Cambodian publisher copies fail the strict fallback decision until the review queue could retry.
3. Google News and the direct ADB page being intermittently unavailable, leaving the proxy and Cambodian publishers as the working paths.

The event deduplication itself behaved as designed: after DAP News was sent, later copies were suppressed. This change intentionally does not weaken event deduplication.

## Changes in this branch

- Add an 18-hour feed-lag allowance for `adb.org` date-only publication timestamps. With the workflow's 6-hour maximum age, same-day ADB items can be evaluated for up to 24 hours; older items remain stale.
- Add development-finance and external-assistance signals to deterministic AI-outage fallback, including English, Khmer, Thai and Chinese terms.
- Add Cambodian province/city anchors (including Siem Reap) so Khmer headlines that omit the country name can still pass the fallback scope check.
- Add focused Google News searches for ADB, AIIB, World Bank and JICA development financing in English, Thai and Chinese.
- Add regression tests for the ADB $30 million story, unrelated-country loan stories, date-only freshness and finance discovery coverage.

## Safety and rollout

- Changes are isolated on `fix/financial-news-resilience-20261209`; no Production workflow, secrets, runtime state, Telegram credentials or schedule were changed.
- No attempt is made to bypass robots.txt. Existing compliant alternative paths remain in use.
- Production rollout is not part of this branch. Merge/deploy only after CI and independent review pass.
